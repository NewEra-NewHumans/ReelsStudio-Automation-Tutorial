'use strict';
/* ReelsStudio 桌面客户端渲染进程：纯本地界面，数据全部经 window.api（preload IPC）。 */

const api = window.api || null;

const state = {
  status: null,          // getStatus() 缓存
  settings: null,        // getSettings() 缓存
  extractFiles: [],      // 待提取文件绝对路径
  wizardStep: 1,
  wizardVisited: new Set([1]),
  doctorAttempted: false,
  logLines: 0,
  outputsLoaded: false,
  settingsLoaded: false,
};

const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function errMsg(e) {
  if (!e) return '未知错误';
  return e.message ? String(e.message) : String(e);
}
function fmtBytes(n) {
  if (n == null || isNaN(n)) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = Number(n), i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return (i === 0 ? v : v.toFixed(1)) + ' ' + units[i];
}
function fmtTime(mtime) {
  if (!mtime) return '—';
  const d = new Date(mtime);
  return isNaN(d.getTime()) ? String(mtime) : d.toLocaleString('zh-CN', { hour12: false });
}
function baseName(p) {
  const parts = String(p || '').split(/[\\/]/);
  return parts[parts.length - 1] || String(p || '');
}
function pill(kind, text) {
  return '<span class="pill pill-' + kind + '">' + esc(text) + '</span>';
}
function kv(label, valueHtml) {
  return '<div class="kv"><span class="kv-label">' + esc(label) + '</span><span class="kv-value">' + valueHtml + '</span></div>';
}
function showAlert(el, text) { el.textContent = text; el.hidden = false; }
function hideAlert(el) { el.hidden = true; el.textContent = ''; }

function toast(text, kind) {
  const wrap = $('#toastWrap');
  const div = document.createElement('div');
  div.className = 'toast' + (kind ? ' toast-' + kind : '');
  div.textContent = text;
  wrap.appendChild(div);
  setTimeout(() => { div.remove(); }, kind === 'error' ? 7000 : 4200);
}

/* 按钮 loading 态：执行期间禁用并显示转圈，结束后恢复原文案。 */
async function withLoading(btn, fn) {
  if (!btn) return fn();
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner" aria-hidden="true"></span>' + esc(btn.textContent.trim()) + '…';
  try {
    return await fn();
  } finally {
    btn.innerHTML = original;
    btn.disabled = false;
    refreshTaskButtons(); // 恢复后按令牌状态重新决定禁用与否
  }
}

function requireApi() {
  if (api) return true;
  toast('未检测到桌面端接口（window.api），请在 ReelsStudio 桌面客户端里打开本页。', 'error');
  return false;
}

/* ---------------- 导航 ---------------- */
function gotoPage(page) {
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + page));
  $('#mainScroll').scrollTop = 0;
  if (page === 'outputs' && !state.outputsLoaded) loadOutputs();
  if (page === 'settings' && !state.settingsLoaded) loadSettings();
}
$$('.nav-item').forEach(b => b.addEventListener('click', () => gotoPage(b.dataset.page)));
document.addEventListener('click', e => {
  const t = e.target.closest('[data-goto]');
  if (t) gotoPage(t.dataset.goto);
});

/* ---------------- 日志面板 ---------------- */
const logPanel = $('#logPanel'), logBody = $('#logBody'), logLinesEl = $('#logLines');
function setLogExpanded(expanded) {
  logPanel.classList.toggle('expanded', expanded);
  logPanel.classList.toggle('collapsed', !expanded);
  logBody.hidden = !expanded;
  $('#btnToggleLog').setAttribute('aria-expanded', String(expanded));
  if (expanded) logBody.scrollTop = logBody.scrollHeight;
}
$('#btnToggleLog').addEventListener('click', () => setLogExpanded(logBody.hidden));
$('#btnClearLog').addEventListener('click', () => {
  logLinesEl.textContent = '';
  state.logLines = 0;
  $('#logCount').textContent = '0 行';
  $('#logLast').textContent = '';
});
function appendLog(source, line) {
  const span = document.createElement('span');
  span.innerHTML = '<span class="log-src">[' + esc(source || 'log') + ']</span> ' + esc(line) + '\n';
  logLinesEl.appendChild(span);
  state.logLines++;
  $('#logCount').textContent = state.logLines + ' 行';
  $('#logLast').textContent = String(line || '');
  if (!logBody.hidden) logBody.scrollTop = logBody.scrollHeight;
}
if (api && typeof api.onLog === 'function') {
  api.onLog(payload => {
    if (!payload) return;
    appendLog(payload.source, payload.line);
  });
}

/* ---------------- 确认弹窗 ---------------- */
let modalResolve = null;
function confirmModal(title, bodyHtml, okText) {
  return new Promise(resolve => {
    modalResolve = resolve;
    $('#modalTitle').textContent = title;
    $('#modalBody').innerHTML = bodyHtml;
    $('#modalOk').textContent = okText || '确认执行';
    $('#modalBackdrop').hidden = false;
    $('#modalOk').focus();
  });
}
function closeModal(result) {
  $('#modalBackdrop').hidden = true;
  if (modalResolve) { modalResolve(result); modalResolve = null; }
}
$('#modalOk').addEventListener('click', () => closeModal(true));
$('#modalCancel').addEventListener('click', () => closeModal(false));
$('#modalBackdrop').addEventListener('click', e => { if (e.target === e.currentTarget) closeModal(false); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('#modalBackdrop').hidden) closeModal(false);
});

/* ---------------- 状态渲染 ---------------- */
function envRows(env) {
  if (!env) return '<p class="muted">暂无检测结果。</p>';
  const items = [
    ['Python', env.python], ['FFmpeg', env.ffmpeg], ['Node', env.node],
  ];
  return items.map(([name, item]) => {
    if (!item) return kv(name, pill('idle', '未检测'));
    if (item.ok) {
      return kv(name, pill('ok', '正常') + ' ' + esc(item.version || '') +
        (item.path ? '<span class="kv-sub">' + esc(item.path) + '</span>' : ''));
    }
    return kv(name, pill('err', '未找到') + ' <span class="muted">请安装后重新检测</span>');
  }).join('');
}

function workbenchManageUrl() {
  const base = (state.status && state.status.workbenchUrl) || '';
  return base ? base.replace(/\/+$/, '') + '/#/muse/manage' : '';
}

function renderStatus() {
  const s = state.status;
  if (!s) return;
  $('#brandVersion').textContent = s.version ? 'v' + String(s.version).replace(/^v/, '') : '';
  $('#wizardBadge').hidden = !!s.wizardDone;
  $('#wizardDoneBanner').hidden = !s.wizardDone;

  // 首页：工作台连接（不假装实时在线检测，以地址配置 + 令牌绑定验证为准）
  $('#homeWorkbench').innerHTML =
    kv('工作台地址', s.workbenchUrl ? esc(s.workbenchUrl) : pill('warn', '未配置')) +
    kv('连接状态', s.tokenBound
      ? pill('ok', '已绑定验证') + ' <span class="muted">令牌绑定时已向工作台验证</span>'
      : pill('warn', '待绑定') + ' <span class="muted">完成向导绑定令牌后可用</span>') +
    kv('首次向导', s.wizardDone ? pill('ok', '已完成') : pill('warn', '待完成'));

  // 首页：令牌与插件
  const plugin = s.plugin || {};
  $('#homeTokenPlugin').innerHTML =
    kv('令牌绑定', s.tokenBound ? pill('ok', '已绑定') : pill('warn', '未绑定')) +
    kv('插件状态', plugin.online == null
      ? pill('idle', '待接入') + ' <span class="muted">暂时检测不到插件在线状态</span>'
      : (plugin.online ? pill('ok', '在线') : pill('warn', '离线'))) +
    kv('插件文件夹', plugin.folder ? esc(plugin.folder) : pill('idle', '未知')) +
    (plugin.note ? kv('说明', '<span class="muted">' + esc(plugin.note) + '</span>') : '');

  $('#homeEnv').innerHTML = envRows(s.env);

  const engine = s.engine || {};
  $('#homeEngine').innerHTML =
    kv('引擎状态', engine.installed ? pill('ok', '已安装') : pill('warn', '未安装')) +
    kv('引擎版本', engine.version ? esc(engine.version) : '<span class="muted">未知</span>') +
    kv('引擎目录', engine.dir ? esc(engine.dir) : '<span class="muted">未知</span>') +
    kv('更新源', s.updateRepo
      ? pill('ok', '已配置') + ' ' + esc(s.updateRepo)
      : pill('idle', '待配置更新源') + ' <span class="muted">在设置页填写 owner/repo</span>') +
    kv('输出目录', s.outputDir ? esc(s.outputDir) : pill('warn', '未配置'));
  $('#btnOpenEngineDir').disabled = !engine.dir;

  // 最近任务（结构以主进程为准，做宽容渲染）
  const tasks = Array.isArray(s.recentTasks) ? s.recentTasks : [];
  $('#homeRecentTasks').innerHTML = tasks.length
    ? '<div class="rows">' + tasks.map(t => {
        if (t == null) return '';
        if (typeof t !== 'object') {
          return '<div class="row-item"><div class="row-main"><div class="row-name">' + esc(t) + '</div></div></div>';
        }
        const title = t.title || t.name || t.summary || (t.taskId != null ? '任务 #' + t.taskId : (t.id != null ? '任务 #' + t.id : '任务'));
        const meta = [t.status, t.line, t.time || t.updatedAt || t.createdAt].filter(Boolean).join(' · ');
        return '<div class="row-item"><div class="row-main"><div class="row-name">' + esc(title) + '</div>' +
          (meta ? '<div class="row-meta">' + esc(meta) + '</div>' : '') + '</div></div>';
      }).join('') + '</div>'
    : '<p class="empty-note">暂无最近任务记录。去「剪辑任务」执行第一条吧。</p>';

  // 向导 / 设置页共用信息
  $('#wizardWorkbenchUrl').textContent = workbenchManageUrl() || '（尚未配置工作台网址）';
  $('#wizardPluginFolder').textContent = plugin.folder || '（未知）';
  $('#settingsPluginFolder').textContent = plugin.folder || '（未知）';
  $('#wizardTokenState').innerHTML = kv('当前状态',
    s.tokenBound ? pill('ok', '已绑定') + ' <span class="muted">重新绑定会覆盖旧令牌</span>' : pill('warn', '未绑定'));
  $('#settingsTokenState').innerHTML = kv('令牌状态',
    s.tokenBound ? pill('ok', '已绑定') : pill('warn', '未绑定'));
  $('#btnUnbindToken').disabled = !s.tokenBound;
  $('#outputDirPath').textContent = s.outputDir || '（尚未配置）';
  $('#updateState').innerHTML =
    kv('当前版本', esc(s.version || '未知')) +
    kv('更新源', s.updateRepo ? esc(s.updateRepo) : pill('idle', '待配置更新源'));
  $('#sideStatus').textContent =
    (s.tokenBound ? '令牌已绑定' : '令牌未绑定') + ' · ' +
    (engine.installed ? '引擎已安装' : '引擎未安装') + ' · ' +
    (s.wizardDone ? '向导已完成' : '向导待完成');

  refreshTaskButtons();
}

function refreshTaskButtons() {
  const bound = !!(state.status && state.status.tokenBound);
  $('#tasksTokenAlert').hidden = bound || !state.status;
  const runBtn = $('#btnRunTask');
  if (!runBtn.querySelector('.spinner')) runBtn.disabled = !bound;
  $$('.engine-btn').forEach(b => { if (!b.querySelector('.spinner')) b.disabled = !bound; });
}

async function refreshStatus(btn) {
  if (!requireApi()) return;
  hideAlert($('#homeError'));
  try {
    await withLoading(btn, async () => {
      state.status = await api.getStatus();
    });
    renderStatus();
  } catch (e) {
    showAlert($('#homeError'), '读取状态失败：' + errMsg(e));
    toast('读取状态失败：' + errMsg(e), 'error');
  }
}
$('#btnRefreshStatus').addEventListener('click', e => refreshStatus(e.currentTarget));

async function checkEnvInto(btn) {
  if (!requireApi()) return;
  try {
    const env = await withLoading(btn, () => api.checkEnv());
    if (state.status) state.status.env = env;
    $('#homeEnv').innerHTML = envRows(env);
    $('#wizardEnv').innerHTML = envRows(env);
    const allOk = env && ['python', 'ffmpeg', 'node'].every(k => env[k] && env[k].ok);
    toast(allOk ? '环境检测通过：Python / FFmpeg / Node 均正常。' : '环境检测完成，有项目未找到，请看列表。', allOk ? 'ok' : 'warn');
  } catch (e) {
    toast('环境检测失败：' + errMsg(e), 'error');
  }
}
$('#btnCheckEnv').addEventListener('click', e => checkEnvInto(e.currentTarget));
$('#btnWizardCheckEnv').addEventListener('click', e => checkEnvInto(e.currentTarget));

async function openWorkbench(btn) {
  if (!requireApi()) return;
  const url = workbenchManageUrl();
  if (!url) { toast('尚未配置工作台网址，请先在设置页填写。', 'warn'); return; }
  try {
    await withLoading(btn, () => api.openExternal(url));
  } catch (e) {
    toast('打开工作台失败：' + errMsg(e), 'error');
  }
}
$('#btnOpenWorkbench').addEventListener('click', e => openWorkbench(e.currentTarget));
$('#btnWizardOpenWorkbench').addEventListener('click', e => openWorkbench(e.currentTarget));

async function openPluginFolder(btn) {
  if (!requireApi()) return;
  const folder = state.status && state.status.plugin && state.status.plugin.folder;
  if (!folder) { toast('插件文件夹位置未知，请先刷新状态。', 'warn'); return; }
  try {
    await withLoading(btn, () => api.openPath(folder));
  } catch (e) {
    toast('打开插件文件夹失败：' + errMsg(e), 'error');
  }
}
$('#btnOpenPluginFolder').addEventListener('click', e => openPluginFolder(e.currentTarget));
$('#btnOpenPluginFolder2').addEventListener('click', e => openPluginFolder(e.currentTarget));

$('#btnOpenEngineDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  const dir = state.status && state.status.engine && state.status.engine.dir;
  if (!dir) { toast('引擎目录未知。', 'warn'); return; }
  try {
    await withLoading(e.currentTarget, () => api.openPath(dir));
  } catch (err) {
    toast('打开引擎目录失败：' + errMsg(err), 'error');
  }
});

/* ---------------- 首次向导 ---------------- */
function setWizardStep(step) {
  state.wizardStep = step;
  state.wizardVisited.add(step);
  $$('#wizardSteps li').forEach(li => {
    const n = Number(li.dataset.step);
    li.classList.toggle('current', n === step);
    li.classList.toggle('done', n !== step && state.wizardVisited.has(n));
  });
  $$('.wizard-panel').forEach(p => { p.hidden = Number(p.dataset.panel) !== step; });
}
$$('#wizardSteps li').forEach(li => li.addEventListener('click', () => setWizardStep(Number(li.dataset.step))));
document.addEventListener('click', e => {
  const t = e.target.closest('[data-wizard-next]');
  if (t) setWizardStep(Number(t.dataset.wizardNext));
});
$('#btnRerunWizard').addEventListener('click', () => {
  state.wizardVisited = new Set([1]);
  state.doctorAttempted = false;
  $('#btnWizardCompleteAnyway').hidden = true;
  $('#wizardDoctorResult').innerHTML = '';
  setWizardStep(1);
  toast('已回到向导第 1 步，可重新走一遍。');
});

$('#btnBindToken').addEventListener('click', async e => {
  if (!requireApi()) return;
  const input = $('#wizardTokenInput');
  const token = input.value.trim();
  hideAlert($('#wizardBindError'));
  hideAlert($('#wizardBindOk'));
  if (!token) { showAlert($('#wizardBindError'), '请先粘贴令牌再绑定。'); input.focus(); return; }
  try {
    const res = await withLoading(e.currentTarget, () => api.bindToken(token));
    input.value = '';
    const summary = res && res.whoamiSummary ? '（' + res.whoamiSummary + '）' : '';
    showAlert($('#wizardBindOk'), '令牌绑定成功' + summary + '，可以继续下一步。');
    toast('令牌绑定成功。', 'ok');
    await refreshStatus(null);
  } catch (err) {
    // 显示真实报错，不假装成功；令牌不回显
    showAlert($('#wizardBindError'), '绑定失败：' + errMsg(err));
    toast('令牌绑定失败，请看向导第 3 步的报错。', 'error');
  }
});

async function completeWizard(btn) {
  await withLoading(btn, () => api.completeWizard());
  toast('向导已完成，可以开始使用。', 'ok');
  await refreshStatus(null);
  gotoPage('home');
}
$('#btnWizardDoctor').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#wizardDoctorResult');
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () => api.runEngine('doctor'));
    state.doctorAttempted = true;
    if (res && res.ok) {
      resultEl.innerHTML = '<div class="alert alert-ok">体检通过，正在完成向导…</div>';
      await completeWizard(null);
    } else {
      const tail = res && res.tail ? '：' + res.tail : '';
      resultEl.innerHTML = '<div class="alert alert-warn">体检未通过（退出码 ' +
        esc(res && res.exitCode != null ? res.exitCode : '未知') + '）' + esc(tail) +
        '。请看底部日志处理后重试，或仍完成向导稍后再修。</div>';
      $('#btnWizardCompleteAnyway').hidden = false;
    }
  } catch (err) {
    state.doctorAttempted = true;
    resultEl.innerHTML = '<div class="alert alert-error">体检运行失败：' + esc(errMsg(err)) + '</div>';
    $('#btnWizardCompleteAnyway').hidden = false;
  }
});
$('#btnWizardCompleteAnyway').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    await completeWizard(e.currentTarget);
  } catch (err) {
    toast('完成向导失败：' + errMsg(err), 'error');
  }
});

/* ---------------- 本地提取 ---------------- */
const MODES_WITH_SHIFT = new Set([1, 2, 5]);
function currentMode() {
  const checked = $('input[name="extractMode"]:checked');
  return checked ? Number(checked.value) : 1;
}
function syncSemitones() {
  const hasShift = MODES_WITH_SHIFT.has(currentMode());
  $('#semitonesInput').disabled = !hasShift;
  $('#semitonesHint').textContent = hasShift
    ? '当前模式含变音，时长保持不变。'
    : '当前模式不含变音，此项不生效。';
}
$$('input[name="extractMode"]').forEach(r => r.addEventListener('change', syncSemitones));
syncSemitones();

function renderExtractFiles() {
  const list = $('#extractFileList');
  $('#extractFileCount').textContent = state.extractFiles.length
    ? '已添加 ' + state.extractFiles.length + ' 个文件'
    : '尚未添加文件';
  list.innerHTML = state.extractFiles.map((f, i) =>
    '<li class="file-item"><span class="file-path" title="' + esc(f) + '">' + esc(f) + '</span>' +
    '<button class="btn btn-small btn-ghost" type="button" data-remove-file="' + i + '">移除</button></li>'
  ).join('');
}
document.addEventListener('click', e => {
  const t = e.target.closest('[data-remove-file]');
  if (!t) return;
  state.extractFiles.splice(Number(t.dataset.removeFile), 1);
  renderExtractFiles();
});
function addExtractFiles(paths) {
  let added = 0;
  (paths || []).forEach(p => {
    if (p && !state.extractFiles.includes(p)) { state.extractFiles.push(p); added++; }
  });
  renderExtractFiles();
  return added;
}
$('#btnClearFiles').addEventListener('click', () => {
  state.extractFiles = [];
  renderExtractFiles();
});
async function pickExtractFiles(btn) {
  if (!requireApi()) return;
  try {
    const paths = await withLoading(btn, () => api.pickFiles());
    if (paths && paths.length) {
      const added = addExtractFiles(paths);
      toast(added ? '已添加 ' + added + ' 个文件。' : '所选文件已在列表中。', added ? 'ok' : 'warn');
    }
  } catch (e) {
    toast('选择文件失败：' + errMsg(e), 'error');
  }
}
$('#btnPickFiles').addEventListener('click', e => pickExtractFiles(e.currentTarget));

const dropzone = $('#dropzone');
dropzone.addEventListener('click', () => pickExtractFiles(null));
dropzone.addEventListener('keydown', e => {
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickExtractFiles(null); }
});
['dragenter', 'dragover'].forEach(ev => dropzone.addEventListener(ev, e => {
  e.preventDefault();
  dropzone.classList.add('dragover');
}));
['dragleave', 'drop'].forEach(ev => dropzone.addEventListener(ev, e => {
  e.preventDefault();
  dropzone.classList.remove('dragover');
}));
dropzone.addEventListener('drop', e => {
  if (!requireApi()) return;
  const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
  if (!files.length) return;
  const paths = [];
  files.forEach(f => {
    try {
      const p = api.getPathForFile(f);
      if (p) paths.push(p);
    } catch (err) { /* 单个文件取路径失败则跳过，下面统一提示 */ }
  });
  if (!paths.length) {
    toast('没能读取拖入文件的路径，请改用「选择文件」按钮。', 'error');
    return;
  }
  const added = addExtractFiles(paths);
  toast(added ? '已添加 ' + added + ' 个文件。' : '拖入的文件已在列表中。', added ? 'ok' : 'warn');
});
// 防止拖到页面其他位置时浏览器直接打开文件
['dragover', 'drop'].forEach(ev => document.addEventListener(ev, e => e.preventDefault()));

$('#btnStartExtract').addEventListener('click', async e => {
  if (!requireApi()) return;
  hideAlert($('#extractError'));
  if (!state.extractFiles.length) {
    showAlert($('#extractError'), '请先添加要提取的文件（拖拽或选择文件）。');
    return;
  }
  const mode = currentMode();
  let semitones = Number($('#semitonesInput').value);
  if (MODES_WITH_SHIFT.has(mode)) {
    if (isNaN(semitones) || semitones < -12 || semitones > 12) {
      showAlert($('#extractError'), '变音半音需在 -12 ～ 12 之间，当前填写无效。');
      $('#semitonesInput').focus();
      return;
    }
  } else {
    semitones = isNaN(semitones) ? 3.6 : semitones;
  }
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () =>
      api.extract({ files: state.extractFiles.slice(), mode, semitones }));
    renderExtractResults(res);
    const results = (res && res.results) || [];
    const failed = results.filter(r => r && r.error).length;
    if (res && res.ok && !failed) toast('提取完成，产物路径见结果列表。', 'ok');
    else toast('提取结束，有 ' + failed + ' 个文件失败，请看结果列表与日志。', 'warn');
  } catch (err) {
    showAlert($('#extractError'), '提取失败：' + errMsg(err));
    toast('提取失败：' + errMsg(err), 'error');
  }
});
function renderExtractResults(res) {
  const card = $('#extractResultCard');
  const results = (res && res.results) || [];
  card.hidden = false;
  if (!results.length) {
    $('#extractResults').innerHTML = '<p class="empty-note">没有返回结果，请看底部日志。</p>';
    return;
  }
  $('#extractResults').innerHTML = results.map(r => {
    const outputs = (r && r.outputs) || [];
    return '<div class="result-item">' +
      '<div class="result-file">' + esc(baseName(r && r.file)) + ' ' +
        (r && r.error ? pill('err', '失败') : pill('ok', '完成')) + '</div>' +
      (r && r.file ? '<div class="row-meta">' + esc(r.file) + '</div>' : '') +
      (r && r.error ? '<p class="result-error">' + esc(r.error) + '</p>' : '') +
      (outputs.length
        ? '<ul class="result-outputs">' + outputs.map(o =>
            '<li><span class="out-path">' + esc(o) + '</span>' +
            '<button class="btn btn-small btn-ghost" type="button" data-copy-path="' + esc(o) + '">复制路径</button></li>'
          ).join('') + '</ul>'
        : (r && r.error ? '' : '<p class="muted">无产物路径返回。</p>')) +
      '</div>';
  }).join('');
}
document.addEventListener('click', async e => {
  const t = e.target.closest('[data-copy-path]');
  if (!t) return;
  const path = t.dataset.copyPath;
  try {
    await navigator.clipboard.writeText(path);
    toast('路径已复制。', 'ok');
  } catch (err) {
    toast('复制失败，请手动选中路径复制。', 'warn');
  }
});

/* ---------------- 剪辑任务 ---------------- */
$('#btnParseWake').addEventListener('click', async e => {
  if (!requireApi()) return;
  const text = $('#wakeText').value.trim();
  if (!text) { $('#parseWakeHint').textContent = '请先粘贴唤醒语。'; return; }
  try {
    const res = await withLoading(e.currentTarget, () => api.parseWake(text));
    const taskId = res && res.taskId;
    if (taskId != null && taskId !== '') {
      $('#taskIdInput').value = String(taskId);
      $('#parseWakeHint').textContent = '已解析出任务 ID：' + taskId;
      toast('已解析任务 ID：' + taskId, 'ok');
    } else {
      $('#parseWakeHint').textContent = '没能从这段文字解析出任务 ID，请检查后重试，或直接手动填写。';
      toast('解析不到任务 ID。', 'warn');
    }
  } catch (err) {
    $('#parseWakeHint').textContent = '解析失败：' + errMsg(err);
    toast('解析失败：' + errMsg(err), 'error');
  }
});

$('#btnRunTask').addEventListener('click', async e => {
  if (!requireApi()) return;
  const taskIdRaw = $('#taskIdInput').value.trim().replace(/^#/, '');
  const summary = $('#taskSummaryInput').value.trim();
  const resultEl = $('#taskResult');
  if (!taskIdRaw) { toast('请先填写或解析任务 ID。', 'warn'); $('#taskIdInput').focus(); return; }
  const ok = await confirmModal('确认执行任务 #' + taskIdRaw,
    '<p>将依次执行：<strong>认领任务 → 串跑剪辑流水线 → 回执完成</strong>。</p>' +
    '<p>任一步失败会停下报错且不销单，任务可重试。执行过程日志在底部面板实时显示，期间请勿关闭软件。</p>' +
    (summary ? '<p>回执摘要：' + esc(summary) + '</p>' : ''),
    '确认执行');
  if (!ok) return;
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () =>
      api.runTask({ taskId: taskIdRaw, summary }));
    if (res && res.ok === false) {
      resultEl.innerHTML = '<div class="alert alert-error">任务 #' + esc(taskIdRaw) + ' 未完成' +
        (res.tail ? '：' + esc(res.tail) : '') + '。未销单，可看日志处理后重试。</div>';
      toast('任务未完成，未销单。', 'error');
    } else {
      resultEl.innerHTML = '<div class="alert alert-ok">任务 #' + esc(taskIdRaw) + ' 已执行并回执。成片到「成片管理」查看。</div>';
      toast('任务 #' + taskIdRaw + ' 执行完成。', 'ok');
      state.outputsLoaded = false;
      refreshStatus(null);
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">任务 #' + esc(taskIdRaw) + ' 执行失败：' +
      esc(errMsg(err)) + '。未销单，可看日志处理后重试。</div>';
    toast('任务执行失败，未销单。', 'error');
  }
});

const ENGINE_LABELS = {
  'selftest': '一键自检', 'doctor': 'doctor 体检', 'doctor-full': '深度体检',
  'setup-aligner': '安装对齐模型', 'update': '更新引擎', 'status': '查看状态',
};
$$('.engine-btn').forEach(btn => btn.addEventListener('click', async () => {
  if (!requireApi()) return;
  const cmd = btn.dataset.engine;
  const label = ENGINE_LABELS[cmd] || cmd;
  const resultEl = $('#engineResult');
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(btn, () => api.runEngine(cmd));
    if (res && res.ok) {
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(label) + '完成。</div>';
      toast(label + '完成。', 'ok');
      if (cmd === 'update' || cmd === 'setup-aligner') refreshStatus(null);
    } else {
      resultEl.innerHTML = '<div class="alert alert-warn">' + esc(label) + '未通过（退出码 ' +
        esc(res && res.exitCode != null ? res.exitCode : '未知') + '）' +
        (res && res.tail ? '：' + esc(res.tail) : '') + '。详情看底部日志。</div>';
      toast(label + '未通过，请看日志。', 'warn');
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(label) + '失败：' + esc(errMsg(err)) + '</div>';
    toast(label + '失败：' + errMsg(err), 'error');
  }
}));

/* ---------------- 成片管理 ---------------- */
async function loadOutputs(btn) {
  if (!requireApi()) return;
  hideAlert($('#outputsError'));
  try {
    const items = await withLoading(btn, () => api.listOutputs());
    state.outputsLoaded = true;
    const list = Array.isArray(items) ? items : [];
    $('#outputsList').innerHTML = list.length
      ? '<div class="rows">' + list.map(item =>
          '<div class="row-item">' +
            '<div class="row-main"><div class="row-name">' + esc(item.name) + '</div>' +
            '<div class="row-meta">' + esc(item.path) + '</div></div>' +
            '<span class="tag">' + (item.isDir ? '文件夹' : fmtBytes(item.size)) + '</span>' +
            '<span class="tag">' + esc(fmtTime(item.mtime)) + '</span>' +
            '<button class="btn btn-small" type="button" data-open-output="' + esc(item.path) + '">打开</button>' +
            '<button class="btn btn-small btn-ghost" type="button" data-reveal-output="' + esc(item.path) + '">定位文件</button>' +
          '</div>'
        ).join('') + '</div>'
      : '<p class="empty-note">输出目录暂无文件。剪辑任务完成后的成片会出现在这里。</p>';
  } catch (e) {
    showAlert($('#outputsError'), '读取输出目录失败：' + errMsg(e));
    $('#outputsList').innerHTML = '<p class="empty-note">列表加载失败。</p>';
  }
}
$('#btnRefreshOutputs').addEventListener('click', e => loadOutputs(e.currentTarget));
$('#btnOpenOutputDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  const dir = state.status && state.status.outputDir;
  if (!dir) { toast('尚未配置输出目录，请先在设置页填写。', 'warn'); return; }
  try {
    await withLoading(e.currentTarget, () => api.openPath(dir));
  } catch (err) {
    toast('打开输出文件夹失败：' + errMsg(err), 'error');
  }
});
document.addEventListener('click', async e => {
  const openBtn = e.target.closest('[data-open-output]');
  const revealBtn = e.target.closest('[data-reveal-output]');
  if (!openBtn && !revealBtn) return;
  if (!requireApi()) return;
  const btn = openBtn || revealBtn;
  const path = openBtn ? openBtn.dataset.openOutput : revealBtn.dataset.revealOutput;
  try {
    await withLoading(btn, () => openBtn ? api.openPath(path) : api.revealPath(path));
  } catch (err) {
    toast((openBtn ? '打开' : '定位') + '失败：' + errMsg(err), 'error');
  }
});

/* ---------------- 设置 ---------------- */
async function loadSettings(btn) {
  if (!requireApi()) return;
  hideAlert($('#settingsError'));
  hideAlert($('#settingsOk'));
  try {
    const s = await withLoading(btn, () => api.getSettings());
    state.settings = s || {};
    state.settingsLoaded = true;
    $('#settingWorkbenchUrl').value = state.settings.workbenchUrl || '';
    $('#settingOutputDir').value = state.settings.outputDir || '';
    $('#settingUpdateRepo').value = state.settings.updateRepo || '';
  } catch (e) {
    showAlert($('#settingsError'), '读取设置失败：' + errMsg(e));
  }
}
$('#btnReloadSettings').addEventListener('click', e => loadSettings(e.currentTarget));

$('#btnPickOutputDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    const path = await withLoading(e.currentTarget, () => api.pickFolder());
    if (path) {
      $('#settingOutputDir').value = path;
      toast('已选择输出目录，记得点「保存设置」。');
    }
  } catch (err) {
    toast('选择文件夹失败：' + errMsg(err), 'error');
  }
});

$('#btnSaveSettings').addEventListener('click', async e => {
  if (!requireApi()) return;
  hideAlert($('#settingsError'));
  hideAlert($('#settingsOk'));
  const workbenchUrl = $('#settingWorkbenchUrl').value.trim();
  const outputDir = $('#settingOutputDir').value.trim();
  const updateRepo = $('#settingUpdateRepo').value.trim();
  if (workbenchUrl && !/^https:\/\//i.test(workbenchUrl)) {
    showAlert($('#settingsError'), '工作台网址必须以 https:// 开头。');
    $('#settingWorkbenchUrl').focus();
    return;
  }
  if (updateRepo && !/^[^/\s]+\/[^/\s]+$/.test(updateRepo)) {
    showAlert($('#settingsError'), '更新仓库格式应为 owner/repo，或留空恢复默认更新源。');
    $('#settingUpdateRepo').focus();
    return;
  }
  try {
    const saved = await withLoading(e.currentTarget, () =>
      api.saveSettings({ workbenchUrl, outputDir, updateRepo }));
    state.settings = (saved && saved.settings) || saved || { workbenchUrl, outputDir, updateRepo };
    if (state.settings.updateRepo) $('#settingUpdateRepo').value = state.settings.updateRepo;
    state.outputsLoaded = false;
    showAlert($('#settingsOk'), '设置已保存。' + (updateRepo ? '' : '更新仓库已恢复默认更新源。'));
    toast('设置已保存。', 'ok');
    await refreshStatus(null);
  } catch (err) {
    showAlert($('#settingsError'), '保存失败：' + errMsg(err));
    toast('保存设置失败：' + errMsg(err), 'error');
  }
});

$('#btnUnbindToken').addEventListener('click', async e => {
  if (!requireApi()) return;
  const ok = await confirmModal('解绑令牌',
    '<p>解绑后剪辑任务与引擎命令将不可用，需要重新走向导绑定才能恢复。确定解绑吗？</p>',
    '确认解绑');
  if (!ok) return;
  try {
    await withLoading(e.currentTarget, () => api.unbindToken());
    toast('令牌已解绑。', 'ok');
    await refreshStatus(null);
  } catch (err) {
    toast('解绑失败：' + errMsg(err), 'error');
  }
});

$('#btnCheckUpdate').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#updateResult');
  resultEl.innerHTML = '';
  $('#btnDownloadUpdate').hidden = true;
  try {
    const res = await withLoading(e.currentTarget, () => api.checkUpdate());
    if (!res || !res.configured) {
      resultEl.innerHTML = '<div class="alert alert-warn">待配置更新源：请先在上方填写更新仓库（owner/repo）并保存，再检查更新。</div>';
      return;
    }
    if (res.hasUpdate) {
      const assetName = res.asset && (res.asset.name || res.asset);
      resultEl.innerHTML = '<div class="alert alert-ok">发现新版本 ' + esc(res.latest || '') +
        '（当前 ' + esc(res.current || '未知') + '）' +
        (assetName ? '，安装包：' + esc(assetName) : '') + '。</div>';
      $('#btnDownloadUpdate').hidden = false;
    } else {
      resultEl.innerHTML = '<div class="alert alert-ok">已是最新版本（当前 ' +
        esc(res.current || res.latest || '未知') + '）。</div>';
    }
    if (res.note) {
      resultEl.innerHTML += '<p class="muted">' + esc(res.note) + '</p>';
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">检查更新失败：' + esc(errMsg(err)) + '</div>';
    toast('检查更新失败：' + errMsg(err), 'error');
  }
});
$('#btnDownloadUpdate').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#updateResult');
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () => api.downloadUpdate());
    resultEl.innerHTML = '<div class="alert alert-ok">更新包已下载并通过 SHA256 校验：' +
      esc((res && res.path) || '') + '。请手动运行安装（自动安装待真机验证，软件不会自动执行）。</div>';
    toast('更新包下载完成，请手动安装。', 'ok');
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">下载更新失败：' + esc(errMsg(err)) + '</div>';
    toast('下载更新失败：' + errMsg(err), 'error');
  }
});

/* ---------------- 初始化 ---------------- */
renderExtractFiles();
setWizardStep(1);
if (!api) {
  showAlert($('#homeError'), '未检测到桌面端接口（window.api），请在 ReelsStudio 桌面客户端里打开本页。');
  $('#sideStatus').textContent = '接口未接入';
} else {
  refreshStatus(null).then(() => {
    if (state.status && state.status.env) {
      $('#wizardEnv').innerHTML = envRows(state.status.env);
    }
    if (state.status && !state.status.wizardDone) {
      toast('首次使用建议先走一遍「首次向导」。', 'warn');
    }
  });
}
