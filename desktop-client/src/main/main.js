'use strict';

const fs = require('fs');
const path = require('path');
const { app, BrowserWindow, Menu, dialog, shell, ipcMain, safeStorage } = require('electron');
const { createStore } = require('./store');
const { ensureEngineInstalled } = require('./engine');
const { registerIpc } = require('./ipc');

const APP_NAME = 'ReelsStudio 桌面客户端';
app.setName(APP_NAME);
// 显式固定 userData 目录，避免 dev/打包、改名时数据目录漂移
try {
  app.setPath('userData', path.join(app.getPath('appData'), 'ReelsStudioDesktop'));
} catch (_) {}

const projectRoot = path.join(__dirname, '..', '..');
// dev 模式 resources 用项目根 resources/，打包后用 process.resourcesPath（extraResources）
const resourcesDir = app.isPackaged ? process.resourcesPath : path.join(projectRoot, 'resources');

let mainWindow = null;
let ipcApi = null;

function getVersion() {
  try {
    const v = app.getVersion();
    if (v && v !== '0.0.0') return v;
  } catch (_) {}
  return '0.2.0';
}

function buildMenu() {
  const isMac = process.platform === 'darwin';
  const template = [];
  if (isMac) {
    template.push({
      label: APP_NAME,
      submenu: [
        { role: 'about', label: `关于 ${APP_NAME}` },
        { type: 'separator' },
        { role: 'hide', label: '隐藏' },
        { role: 'hideOthers', label: '隐藏其他' },
        { role: 'unhide', label: '全部显示' },
        { type: 'separator' },
        { role: 'quit', label: '退出' },
      ],
    });
  }
  template.push(
    {
      label: '文件',
      submenu: [
        isMac ? { role: 'close', label: '关闭窗口' } : { role: 'quit', label: '退出' },
      ],
    },
    {
      label: '编辑',
      submenu: [
        { role: 'undo', label: '撤销' },
        { role: 'redo', label: '重做' },
        { type: 'separator' },
        { role: 'cut', label: '剪切' },
        { role: 'copy', label: '复制' },
        { role: 'paste', label: '粘贴' },
        { role: 'selectAll', label: '全选' },
      ],
    },
    {
      label: '视图',
      submenu: [
        { role: 'reload', label: '重新加载' },
        ...(app.isPackaged ? [] : [{ role: 'toggleDevTools', label: '开发者工具' }]),
        { type: 'separator' },
        { role: 'resetZoom', label: '实际大小' },
        { role: 'zoomIn', label: '放大' },
        { role: 'zoomOut', label: '缩小' },
        { type: 'separator' },
        { role: 'togglefullscreen', label: '全屏' },
      ],
    },
    {
      label: '窗口',
      submenu: [
        { role: 'minimize', label: '最小化' },
        { role: 'zoom', label: '缩放' },
        ...(isMac ? [{ type: 'separator' }, { role: 'front', label: '前置全部窗口' }] : [{ role: 'close', label: '关闭' }]),
      ],
    },
    {
      label: '帮助',
      submenu: [
        {
          label: '打开工作台（浏览器）',
          click: () => {
            // 地址以设置里的工作台为准，菜单点击时经 IPC 同一份 store 读取不便，
            // 这里打开默认工作台；设置改过地址时请从界面内打开。
            shell.openExternal('https://reelsstudio-muse-harness.mmreels-studio.workers.dev');
          },
        },
      ],
    },
  );
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 840,
    minWidth: 960,
    minHeight: 640,
    title: APP_NAME,
    autoHideMenuBar: process.platform !== 'darwin',
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  // 外部链接拦截：新窗口一律不开，https 交给系统浏览器，其余拒绝
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === 'https:' && !parsed.username && !parsed.password) {
        shell.openExternal(parsed.toString());
      }
    } catch (_) {}
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    let parsed;
    try { parsed = new URL(url); } catch (_) { event.preventDefault(); return; }
    if (parsed.protocol === 'file:' && decodeURIComponent(parsed.pathname).endsWith('/renderer/index.html')) return; // 仅本地界面本身
    event.preventDefault();
    if (parsed.protocol === 'https:' && !parsed.username && !parsed.password) {
      shell.openExternal(parsed.toString());
    }
  });

  const indexHtml = path.join(__dirname, '..', 'renderer', 'index.html');
  if (fs.existsSync(indexHtml)) {
    mainWindow.loadFile(indexHtml);
  } else {
    const html = '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
      + `<title>${APP_NAME}</title>`
      + '<body style="font-family:sans-serif;padding:40px">'
      + '<h2>界面文件缺失</h2><p>未找到 src/renderer/index.html，安装包可能不完整，请重新安装。</p>'
      + '</body></html>';
    mainWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
  }

  mainWindow.on('closed', () => { mainWindow = null; });
  return mainWindow;
}

// 单实例锁
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    const userDataDir = app.getPath('userData');
    const engineDir = path.join(userDataDir, 'engine');
    const updatesDir = path.join(userDataDir, 'updates');
    const pluginFolder = path.join(userDataDir, 'plugin');
    const pluginSourceDir = path.join(resourcesDir, 'plugin');

    let documentsDir = userDataDir;
    try { documentsDir = app.getPath('documents'); } catch (_) {}

    const store = createStore({ userDataDir, documentsDir, safeStorage });

    ipcApi = registerIpc({
      ipcMain,
      dialog,
      shell,
      store,
      version: getVersion(),
      engineDir,
      pluginFolder,
      pluginSourceDir,
      updatesDir,
      userDataDir,
      // macOS 包内 extraResources/runtimes（whisper-cli 官方源码 CI 构建）；dev/Windows 无此目录则为空
      bundledRuntimesDir: path.join(resourcesDir, 'runtimes'),
      getWindow: () => mainWindow,
    });

    // 首次运行把 resources/engine 复制到 userData/engine（已有不覆盖，仅补齐缺失）
    try {
      ensureEngineInstalled(resourcesDir, engineDir, ipcApi.emitLog);
    } catch (err) {
      console.error('引擎文件补齐失败：', err.message);
    }

    buildMenu();
    createWindow();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
}
