'use strict';

// sandbox:true 下 preload 只能用 electron 的 contextBridge / ipcRenderer / webUtils。
const { contextBridge, ipcRenderer, webUtils } = require('electron');

const invoke = (name, ...args) => ipcRenderer.invoke(`api:${name}`, ...args);

contextBridge.exposeInMainWorld('api', {
  getStatus: () => invoke('getStatus'),
  checkEnv: () => invoke('checkEnv'),
  openExternal: (url) => invoke('openExternal', url),
  bindToken: (token) => invoke('bindToken', token),
  unbindToken: () => invoke('unbindToken'),
  runEngine: (cmd, opts) => invoke('runEngine', cmd, opts),
  runTask: (task) => invoke('runTask', task),
  parseWake: (text) => invoke('parseWake', text),
  extract: (input) => invoke('extract', input),
  pickFiles: () => invoke('pickFiles'),
  pickFolder: () => invoke('pickFolder'),
  listOutputs: () => invoke('listOutputs'),
  openPath: (path) => invoke('openPath', path),
  revealPath: (path) => invoke('revealPath', path),
  getSettings: () => invoke('getSettings'),
  saveSettings: (settings) => invoke('saveSettings', settings),
  checkUpdate: () => invoke('checkUpdate'),
  downloadUpdate: () => invoke('downloadUpdate'),
  completeWizard: () => invoke('completeWizard'),

  onLog: (cb) => {
    if (typeof cb !== 'function') throw new Error('onLog 需要传入回调函数');
    const handler = (_event, payload) => cb(payload);
    ipcRenderer.on('api:log', handler);
    return () => ipcRenderer.removeListener('api:log', handler);
  },

  // 拖拽文件取真实路径（Electron webUtils，渲染进程无 Node 权限时的正规途径）
  getPathForFile: (file) => webUtils.getPathForFile(file),
});
