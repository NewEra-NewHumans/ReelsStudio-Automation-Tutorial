'use strict';
/* ReelsStudio 桌面客户端渲染进程：纯本地界面，数据全部经 window.api（preload IPC）。 */

// 注意：preload 用 contextBridge 把 window.api 设为不可配置的全局属性，
/* 这里绝不能再声明 const api，否则整个脚本 SyntaxError、状态永远加载不完。 */
const desktopApi = window.api || null;
const i18n = window.I18N || null;
function t(key, vars) { return i18n ? i18n.t(key, vars) : key; }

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
  if (!e) return t('common.unknownError');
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
  const locale = i18n && i18n.getLang() === 'en' ? 'en-US' : (i18n && i18n.getLang() === 'fil' ? 'fil-PH' : 'zh-CN');
  return isNaN(d.getTime()) ? String(mtime) : d.toLocaleString(locale, { hour12: false });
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

/* ---------------- 界面语言 ---------------- */
function applyLanguage(lang) {
  if (!i18n) return;
  i18n.setLang(lang);
  i18n.apply(document);
  const sel = $('#settingLanguage');
  if (sel) sel.value = i18n.getLang();
  $('#logCount').textContent = t('log.count', { n: state.logLines });
  syncSemitones();
  renderExtractFiles();
  if (state.status) {
    renderStatus();
    if (state.status.env) $('#wizardEnv').innerHTML = envRows(state.status.env);
  }
  if (state.outputsLoaded) loadOutputs(null);
}

function requireApi() {
  if (desktopApi) return true;
  toast(t('common.noApi'), 'error');
  return false;
}

/* ---------------- 导航 ---------------- */
function gotoPage(page) {
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + page));
  $('#mainScroll').scrollTop = 0;
  if (page === 'outputs' && !state.outputsLoaded) loadOutputs();
  if (page === 'settings' && !state.settingsLoaded) loadSettings();
  if (page === 'models') loadModels();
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
  $('#logCount').textContent = t('log.count', { n: 0 });
  $('#logLast').textContent = '';
});
function appendLog(source, line) {
  const span = document.createElement('span');
  span.innerHTML = '<span class="log-src">[' + esc(source || 'log') + ']</span> ' + esc(line) + '\n';
  logLinesEl.appendChild(span);
  state.logLines++;
  $('#logCount').textContent = t('log.count', { n: state.logLines });
  $('#logLast').textContent = String(line || '');
  if (!logBody.hidden) logBody.scrollTop = logBody.scrollHeight;
}
if (desktopApi && typeof desktopApi.onLog === 'function') {
  desktopApi.onLog(payload => {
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
    $('#modalOk').textContent = okText || t('modal.ok');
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
  if (!env) return '<p class="muted">' + esc(t('env.none')) + '</p>';
  const items = [
    ['Python', env.python], ['FFmpeg', env.ffmpeg], ['Node', env.node],
  ];
  return items.map(([name, item]) => {
    if (!item) return kv(name, pill('idle', t('env.notChecked')));
    if (item.ok) {
      return kv(name, pill('ok', t('env.ok')) + ' ' + esc(item.version || '') +
        (item.path ? '<span class="kv-sub">' + esc(item.path) + '</span>' : ''));
    }
    return kv(name, pill('err', t('env.notFound')) + ' <span class="muted">' + esc(t('env.installHint')) + '</span>');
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
    kv(t('st.workbenchAddr'), s.workbenchUrl ? esc(s.workbenchUrl) : pill('warn', t('st.notConfigured'))) +
    kv(t('st.connState'), s.tokenBound
      ? pill('ok', t('st.boundVerified')) + ' <span class="muted">' + esc(t('st.boundVerifiedNote')) + '</span>'
      : pill('warn', t('st.pendingBind')) + ' <span class="muted">' + esc(t('st.pendingBindNote')) + '</span>') +
    kv(t('st.wizard'), s.wizardDone ? pill('ok', t('st.done')) : pill('warn', t('st.pending')));

  // 首页：令牌与插件
  const plugin = s.plugin || {};
  $('#homeTokenPlugin').innerHTML =
    kv(t('st.tokenBoundLabel'), s.tokenBound ? pill('ok', t('st.bound')) : pill('warn', t('st.unbound'))) +
    kv(t('st.pluginState'), plugin.online == null
      ? pill('idle', t('st.pendingIntegration')) + ' <span class="muted">' + esc(t('st.pluginOnlineNote')) + '</span>'
      : (plugin.online ? pill('ok', t('st.online')) : pill('warn', t('st.offline')))) +
    kv(t('st.pluginFolder'), plugin.folder ? esc(plugin.folder) : pill('idle', t('common.unknown'))) +
    (plugin.online == null ? kv(t('st.note'), '<span class="muted">' + esc(t('st.pluginNoteMain')) + '</span>') : (plugin.note ? kv(t('st.note'), '<span class="muted">' + esc(plugin.note) + '</span>') : ''));

  $('#homeEnv').innerHTML = envRows(s.env);

  const engine = s.engine || {};
  $('#homeEngine').innerHTML =
    kv(t('st.engineState'), engine.installed ? pill('ok', t('st.installed')) : pill('warn', t('st.notInstalled'))) +
    kv(t('st.engineVersion'), engine.version ? esc(engine.version) : '<span class="muted">' + esc(t('common.unknown')) + '</span>') +
    kv(t('st.engineDir'), engine.dir ? esc(engine.dir) : '<span class="muted">' + esc(t('common.unknown')) + '</span>') +
    kv(t('st.updateSource'), s.updateRepo
      ? pill('ok', t('st.configured')) + ' ' + esc(s.updateRepo)
      : pill('idle', t('st.pendingUpdateSource')) + ' <span class="muted">' + esc(t('st.fillRepoHint')) + '</span>') +
    kv(t('st.outputDir'), s.outputDir ? esc(s.outputDir) : pill('warn', t('st.notConfigured')));
  $('#btnOpenEngineDir').disabled = !engine.dir;
  const langSel = $('#localLanguage');
  if (langSel && Array.isArray(s.targetLanguages) && !langSel.options.length) {
    langSel.innerHTML = s.targetLanguages.map(l =>
      '<option value="' + esc(l.code) + '">' + esc(l.label) + (l.subtitleLibraryPending ? '（字幕库待补）' : '') + '</option>').join('');
    langSel.value = 'my';
  }

  // 最近任务（结构以主进程为准，做宽容渲染）
  const tasks = Array.isArray(s.recentTasks) ? s.recentTasks : [];
  $('#homeRecentTasks').innerHTML = tasks.length
    ? '<div class="rows">' + tasks.map(task => {
        if (task == null) return '';
        if (typeof task !== 'object') {
          return '<div class="row-item"><div class="row-main"><div class="row-name">' + esc(task) + '</div></div></div>';
        }
        const title = task.title || task.name || task.summary || (task.taskId != null ? t('st.taskNum', { id: task.taskId }) : (task.id != null ? t('st.taskNum', { id: task.id }) : t('st.task')));
        const meta = [task.status, task.line, task.time || task.updatedAt || task.createdAt].filter(Boolean).join(' · ');
        return '<div class="row-item"><div class="row-main"><div class="row-name">' + esc(title) + '</div>' +
          (meta ? '<div class="row-meta">' + esc(meta) + '</div>' : '') + '</div></div>';
      }).join('') + '</div>'
    : '<p class="empty-note">' + esc(t('st.noRecent')) + '</p>';

  // 向导 / 设置页共用信息
  $('#wizardWorkbenchUrl').textContent = workbenchManageUrl() || t('st.noWorkbenchUrl');
  $('#wizardPluginFolder').textContent = plugin.folder || t('st.unknownParen');
  $('#settingsPluginFolder').textContent = plugin.folder || t('st.unknownParen');
  $('#wizardTokenState').innerHTML = kv(t('st.currentState'),
    s.tokenBound ? pill('ok', t('st.bound')) + ' <span class="muted">' + esc(t('st.rebindNote')) + '</span>' : pill('warn', t('st.unbound')));
  $('#settingsTokenState').innerHTML = kv(t('st.tokenState'),
    s.tokenBound ? pill('ok', t('st.bound')) : pill('warn', t('st.unbound')));
  $('#btnUnbindToken').disabled = !s.tokenBound;
  $('#outputDirPath').textContent = s.outputDir || t('st.notConfiguredParen');
  $('#updateState').innerHTML =
    kv(t('st.currentVersion'), esc(s.version || t('common.unknown'))) +
    kv(t('st.updateSource'), s.updateRepo ? esc(s.updateRepo) : pill('idle', t('st.pendingUpdateSource')));
  $('#sideStatus').textContent =
    (s.tokenBound ? t('st.sideBound') : t('st.sideUnbound')) + ' · ' +
    (engine.installed ? t('st.sideEngineInstalled') : t('st.sideEngineNot')) + ' · ' +
    (s.wizardDone ? t('st.sideWizardDone') : t('st.sideWizardPending'));

  renderMode();
  refreshTaskButtons();
}

function refreshTaskButtons() {
  const bound = !!(state.status && state.status.tokenBound);
  const online = !!(state.status && state.status.mode === 'muse');
  $('#tasksTokenAlert').hidden = (bound && online) || !state.status;
  const runBtn = $('#btnRunTask');
  if (!runBtn.querySelector('.spinner')) runBtn.disabled = !(bound && online);
  $$('.engine-btn').forEach(b => {
    if (b.querySelector('.spinner')) return;
    const localCmd = ['selftest', 'doctor', 'doctor-full'].includes(b.dataset.engine);
    b.disabled = localCmd ? false : !(bound && online);
  });
}
function renderMode() {
  const st = state.status || state.settings || {};
  const online = st.mode === 'muse';
  ['btnModeOffline', 'btnModeOffline2'].forEach(id => { const el = document.getElementById(id); if (el) el.classList.toggle('active', !online); });
  ['btnModeOnline', 'btnModeOnline2'].forEach(id => { const el = document.getElementById(id); if (el) el.classList.toggle('active', online); });
  const note = online ? t('mode.onlineNote') : t('mode.offlineNote');
  if ($('#modeState')) $('#modeState').textContent = (online ? t('mode.online') : t('mode.offline')) + ' · ' + note;
  if ($('#modeNote')) $('#modeNote').textContent = note;
  const subs = [['subWorkbench', st.workbenchSync], ['subMuse', st.museCollab], ['subUpdate', st.onlineUpdateCheck]];
  subs.forEach(([id, v]) => { const el = document.getElementById(id); if (el) { el.checked = !!v && online; el.disabled = !online; } });
  if ($('#modelsOfflineHint')) $('#modelsOfflineHint').hidden = online;
}

async function refreshStatus(btn) {
  if (!requireApi()) return;
  hideAlert($('#homeError'));
  try {
    await withLoading(btn, async () => {
      state.status = await Promise.race([
        desktopApi.getStatus(),
        new Promise((_, reject) => setTimeout(() => reject(new Error(t('st.timeout'))), 15000)),
      ]);
    });
    renderStatus();
  } catch (e) {
    showAlert($('#homeError'), t('st.loadFail', { msg: errMsg(e) }));
    toast(t('st.loadFail', { msg: errMsg(e) }), 'error');
  }
}
$('#btnRefreshStatus').addEventListener('click', e => refreshStatus(e.currentTarget));

async function checkEnvInto(btn) {
  if (!requireApi()) return;
  try {
    const env = await withLoading(btn, () => desktopApi.checkEnv());
    if (state.status) state.status.env = env;
    $('#homeEnv').innerHTML = envRows(env);
    $('#wizardEnv').innerHTML = envRows(env);
    const allOk = env && ['python', 'ffmpeg', 'node'].every(k => env[k] && env[k].ok);
    toast(allOk ? t('env.pass') : t('env.partial'), allOk ? 'ok' : 'warn');
  } catch (e) {
    toast(t('env.fail', { msg: errMsg(e) }), 'error');
  }
}
$('#btnCheckEnv').addEventListener('click', e => checkEnvInto(e.currentTarget));
$('#btnWizardCheckEnv').addEventListener('click', e => checkEnvInto(e.currentTarget));

async function openWorkbench(btn) {
  if (!requireApi()) return;
  const url = workbenchManageUrl();
  if (!url) { toast(t('wb.notConfigured'), 'warn'); return; }
  try {
    await withLoading(btn, () => desktopApi.openExternal(url));
  } catch (e) {
    toast(t('wb.openFail', { msg: errMsg(e) }), 'error');
  }
}
$('#btnOpenWorkbench').addEventListener('click', e => openWorkbench(e.currentTarget));
$('#btnWizardOpenWorkbench').addEventListener('click', e => openWorkbench(e.currentTarget));

async function openPluginFolder(btn) {
  if (!requireApi()) return;
  try {
    const res = await withLoading(btn, () => desktopApi.openPluginFolder());
    if (res && res.via === 'showItemInFolder') toast(t('plugin.openFail', { msg: res.path }), 'warn');
  } catch (e) {
    toast(t('plugin.openFail', { msg: errMsg(e) }), 'error');
  }
}
$('#btnOpenPluginFolder').addEventListener('click', e => openPluginFolder(e.currentTarget));
$('#btnOpenPluginFolder2').addEventListener('click', e => openPluginFolder(e.currentTarget));
async function copyPluginFolder() {
  const folder = state.status && state.status.plugin && state.status.plugin.folder;
  if (!folder) { toast(t('plugin.folderUnknown'), 'warn'); return; }
  try { await navigator.clipboard.writeText(folder); toast(t('plugin.copied') + ': ' + folder, 'ok'); }
  catch (_) { toast(folder, 'warn'); }
}
['btnCopyPluginFolder', 'btnCopyPluginFolder2'].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener('click', copyPluginFolder); });

$('#btnOpenEngineDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  const dir = state.status && state.status.engine && state.status.engine.dir;
  if (!dir) { toast(t('engine.dirUnknown'), 'warn'); return; }
  try {
    await withLoading(e.currentTarget, () => desktopApi.openPath(dir));
  } catch (err) {
    toast(t('engine.openDirFail', { msg: errMsg(err) }), 'error');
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
  toast(t('wizard.rerunToast'));
});

$('#btnBindToken').addEventListener('click', async e => {
  if (!requireApi()) return;
  const input = $('#wizardTokenInput');
  const token = input.value.trim();
  hideAlert($('#wizardBindError'));
  hideAlert($('#wizardBindOk'));
  if (!token) { showAlert($('#wizardBindError'), t('wizard.pasteToken')); input.focus(); return; }
  try {
    const res = await withLoading(e.currentTarget, () => desktopApi.bindToken(token));
    input.value = '';
    const summary = res && res.whoamiSummary ? '（' + res.whoamiSummary + '）' : '';
    showAlert($('#wizardBindOk'), t('wizard.bindOk', { summary }));
    toast(t('wizard.bindToast'), 'ok');
    await refreshStatus(null);
  } catch (err) {
    // 显示真实报错，不假装成功；令牌不回显
    showAlert($('#wizardBindError'), t('wizard.bindFail', { msg: errMsg(err) }));
    toast(t('wizard.bindFailToast'), 'error');
  }
});

async function completeWizard(btn) {
  await withLoading(btn, () => desktopApi.completeWizard());
  toast(t('wizard.doneToast'), 'ok');
  await refreshStatus(null);
  gotoPage('home');
}
$('#btnWizardDoctor').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#wizardDoctorResult');
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () => desktopApi.runEngine('doctor'));
    state.doctorAttempted = true;
    if (res && res.ok) {
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('wizard.doctorPass')) + '</div>';
      await completeWizard(null);
    } else {
      const tail = res && res.tail ? '：' + res.tail : '';
      resultEl.innerHTML = '<div class="alert alert-warn">' + esc(t('wizard.doctorFail', {
        code: res && res.exitCode != null ? res.exitCode : t('common.unknown'), tail })) + '</div>';
      $('#btnWizardCompleteAnyway').hidden = false;
    }
  } catch (err) {
    state.doctorAttempted = true;
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('wizard.doctorRunFail', { msg: errMsg(err) })) + '</div>';
    $('#btnWizardCompleteAnyway').hidden = false;
  }
});
$('#btnWizardCompleteAnyway').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    await completeWizard(e.currentTarget);
  } catch (err) {
    toast(t('wizard.completeFail', { msg: errMsg(err) }), 'error');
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
  $('#semitonesHint').textContent = hasShift ? t('extract.semShift') : t('extract.semNoShift');
}
$$('input[name="extractMode"]').forEach(r => r.addEventListener('change', syncSemitones));
syncSemitones();

function renderExtractFiles() {
  const list = $('#extractFileList');
  $('#extractFileCount').textContent = state.extractFiles.length
    ? t('extract.filesAdded', { n: state.extractFiles.length })
    : t('extract.noFiles');
  list.innerHTML = state.extractFiles.map((f, i) =>
    '<li class="file-item"><span class="file-path" title="' + esc(f) + '">' + esc(f) + '</span>' +
    '<button class="btn btn-small btn-ghost" type="button" data-remove-file="' + i + '">' + esc(t('extract.remove')) + '</button></li>'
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
    const paths = await withLoading(btn, () => desktopApi.pickFiles());
    if (paths && paths.length) {
      const added = addExtractFiles(paths);
      toast(added ? t('extract.addedToast', { n: added }) : t('extract.alreadyInList'), added ? 'ok' : 'warn');
    }
  } catch (e) {
    toast(t('extract.pickFail', { msg: errMsg(e) }), 'error');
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
      const p = desktopApi.getPathForFile(f);
      if (p) paths.push(p);
    } catch (err) { /* 单个文件取路径失败则跳过，下面统一提示 */ }
  });
  if (!paths.length) {
    toast(t('extract.dropNoPath'), 'error');
    return;
  }
  const added = addExtractFiles(paths);
  toast(added ? t('extract.addedToast', { n: added }) : t('extract.dropAlready'), added ? 'ok' : 'warn');
});
// 防止拖到页面其他位置时浏览器直接打开文件
['dragover', 'drop'].forEach(ev => document.addEventListener(ev, e => e.preventDefault()));

$('#btnStartExtract').addEventListener('click', async e => {
  if (!requireApi()) return;
  hideAlert($('#extractError'));
  if (!state.extractFiles.length) {
    showAlert($('#extractError'), t('extract.addFirst'));
    return;
  }
  const mode = currentMode();
  let semitones = Number($('#semitonesInput').value);
  if (MODES_WITH_SHIFT.has(mode)) {
    if (isNaN(semitones) || semitones < -12 || semitones > 12) {
      showAlert($('#extractError'), t('extract.semRange'));
      $('#semitonesInput').focus();
      return;
    }
  } else {
    semitones = isNaN(semitones) ? 3.6 : semitones;
  }
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () =>
      desktopApi.extract({ files: state.extractFiles.slice(), mode, semitones }));
    renderExtractResults(res);
    const results = (res && res.results) || [];
    const failed = results.filter(r => r && r.error).length;
    if (res && res.ok && !failed) toast(t('extract.done'), 'ok');
    else toast(t('extract.partial', { n: failed }), 'warn');
  } catch (err) {
    showAlert($('#extractError'), t('extract.fail', { msg: errMsg(err) }));
    toast(t('extract.fail', { msg: errMsg(err) }), 'error');
  }
});
function renderExtractResults(res) {
  const card = $('#extractResultCard');
  const results = (res && res.results) || [];
  card.hidden = false;
  if (!results.length) {
    $('#extractResults').innerHTML = '<p class="empty-note">' + esc(t('extract.noResult')) + '</p>';
    return;
  }
  $('#extractResults').innerHTML = results.map(r => {
    const outputs = (r && r.outputs) || [];
    return '<div class="result-item">' +
      '<div class="result-file">' + esc(baseName(r && r.file)) + ' ' +
        (r && r.error ? pill('err', t('extract.failed')) : pill('ok', t('extract.finished'))) + '</div>' +
      (r && r.file ? '<div class="row-meta">' + esc(r.file) + '</div>' : '') +
      (r && r.error ? '<p class="result-error">' + esc(r.error) + '</p>' : '') +
      (outputs.length
        ? '<ul class="result-outputs">' + outputs.map(o =>
            '<li><span class="out-path">' + esc(o) + '</span>' +
            '<button class="btn btn-small btn-ghost" type="button" data-copy-path="' + esc(o) + '">' + esc(t('extract.copyPath')) + '</button></li>'
          ).join('') + '</ul>'
        : (r && r.error ? '' : '<p class="muted">' + esc(t('extract.noOutputs')) + '</p>')) +
      '</div>';
  }).join('');
}
document.addEventListener('click', async e => {
  const t = e.target.closest('[data-copy-path]');
  if (!t) return;
  const path = t.dataset.copyPath;
  try {
    await navigator.clipboard.writeText(path);
    toast(t('extract.copied'), 'ok');
  } catch (err) {
    toast(t('extract.copyFail'), 'warn');
  }
});

/* ---------------- 剪辑任务 ---------------- */
$('#btnParseWake').addEventListener('click', async e => {
  if (!requireApi()) return;
  const text = $('#wakeText').value.trim();
  if (!text) { $('#parseWakeHint').textContent = t('wake.pasteFirst'); return; }
  try {
    const res = await withLoading(e.currentTarget, () => desktopApi.parseWake(text));
    const taskId = res && res.taskId;
    if (taskId != null && taskId !== '') {
      $('#taskIdInput').value = String(taskId);
      $('#parseWakeHint').textContent = t('wake.parsed', { id: taskId });
      toast(t('wake.parsedToast', { id: taskId }), 'ok');
    } else {
      $('#parseWakeHint').textContent = t('wake.none');
      toast(t('wake.noneToast'), 'warn');
    }
  } catch (err) {
    $('#parseWakeHint').textContent = t('wake.fail', { msg: errMsg(err) });
    toast(t('wake.fail', { msg: errMsg(err) }), 'error');
  }
});

$('#btnRunTask').addEventListener('click', async e => {
  if (!requireApi()) return;
  const taskIdRaw = $('#taskIdInput').value.trim().replace(/^#/, '');
  const summary = $('#taskSummaryInput').value.trim();
  const resultEl = $('#taskResult');
  if (!taskIdRaw) { toast(t('task.fillId'), 'warn'); $('#taskIdInput').focus(); return; }
  const ok = await confirmModal(t('task.confirmTitle', { id: taskIdRaw }),
    t('task.confirmBody') +
    (summary ? '<p>' + esc(t('task.confirmSummary', { summary })) + '</p>' : ''),
    t('modal.ok'));
  if (!ok) return;
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () =>
      desktopApi.runTask({ taskId: taskIdRaw, summary }));
    if (res && res.ok === false) {
      resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('task.notDone', {
        id: taskIdRaw, tail: res.tail ? '：' + res.tail : '' })) + '</div>';
      toast(t('task.notDoneToast'), 'error');
    } else {
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('task.done', { id: taskIdRaw })) + '</div>';
      toast(t('task.doneToast', { id: taskIdRaw }), 'ok');
      state.outputsLoaded = false;
      refreshStatus(null);
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('task.fail', { id: taskIdRaw, msg: errMsg(err) })) + '</div>';
    toast(t('task.failToast'), 'error');
  }
});

const ENGINE_LABEL_KEYS = {
  'selftest': 'engine.selftest', 'doctor': 'engine.doctor', 'doctor-full': 'engine.doctorFull',
  'setup-aligner': 'engine.setupAligner', 'update': 'engine.update', 'status': 'engine.status',
};
$$('.engine-btn').forEach(btn => btn.addEventListener('click', async () => {
  if (!requireApi()) return;
  const cmd = btn.dataset.engine;
  const label = ENGINE_LABEL_KEYS[cmd] ? t(ENGINE_LABEL_KEYS[cmd]) : cmd;
  const resultEl = $('#engineResult');
  resultEl.innerHTML = '';
  setLogExpanded(true);
  try {
    const res = await withLoading(btn, () => desktopApi.runEngine(cmd));
    if (res && res.ok) {
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('engine.done', { label })) + '</div>';
      toast(t('engine.doneToast', { label }), 'ok');
      if (cmd === 'update' || cmd === 'setup-aligner') refreshStatus(null);
    } else {
      resultEl.innerHTML = '<div class="alert alert-warn">' + esc(t('engine.notPassed', {
        label, code: res && res.exitCode != null ? res.exitCode : t('common.unknown'),
        tail: res && res.tail ? '：' + res.tail : '' })) + '</div>';
      toast(t('engine.notPassedToast', { label }), 'warn');
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('engine.fail', { label, msg: errMsg(err) })) + '</div>';
    toast(t('engine.failToast', { label, msg: errMsg(err) }), 'error');
  }
}));

/* ---------------- 成片管理 ---------------- */
async function loadOutputs(btn) {
  if (!requireApi()) return;
  hideAlert($('#outputsError'));
  try {
    const items = await withLoading(btn, () => desktopApi.listOutputs());
    state.outputsLoaded = true;
    const list = Array.isArray(items) ? items : [];
    $('#outputsList').innerHTML = list.length
      ? '<div class="rows">' + list.map(item =>
          '<div class="row-item">' +
            '<div class="row-main"><div class="row-name">' + esc(item.name) + '</div>' +
            '<div class="row-meta">' + esc(item.path) + '</div></div>' +
            '<span class="tag">' + (item.isDir ? esc(t('outputs.folder')) : fmtBytes(item.size)) + '</span>' +
            '<span class="tag">' + esc(fmtTime(item.mtime)) + '</span>' +
            '<button class="btn btn-small" type="button" data-open-output="' + esc(item.path) + '">' + esc(t('outputs.open')) + '</button>' +
            '<button class="btn btn-small btn-ghost" type="button" data-reveal-output="' + esc(item.path) + '">' + esc(t('outputs.reveal')) + '</button>' +
          '</div>'
        ).join('') + '</div>'
      : '<p class="empty-note">' + esc(t('outputs.empty')) + '</p>';
  } catch (e) {
    showAlert($('#outputsError'), t('outputs.readFail', { msg: errMsg(e) }));
    $('#outputsList').innerHTML = '<p class="empty-note">' + esc(t('outputs.loadFail')) + '</p>';
  }
}
$('#btnRefreshOutputs').addEventListener('click', e => loadOutputs(e.currentTarget));
$('#btnOpenOutputDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  const dir = state.status && state.status.outputDir;
  if (!dir) { toast(t('outputs.noDir'), 'warn'); return; }
  try {
    await withLoading(e.currentTarget, () => desktopApi.openPath(dir));
  } catch (err) {
    toast(t('outputs.openDirFail', { msg: errMsg(err) }), 'error');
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
    await withLoading(btn, () => openBtn ? desktopApi.openPath(path) : desktopApi.revealPath(path));
  } catch (err) {
    toast(t(openBtn ? 'outputs.openFail' : 'outputs.revealFail', { msg: errMsg(err) }), 'error');
  }
});

/* ---------------- 设置 ---------------- */
async function loadSettings(btn) {
  if (!requireApi()) return;
  hideAlert($('#settingsError'));
  hideAlert($('#settingsOk'));
  try {
    const s = await withLoading(btn, () => desktopApi.getSettings());
    state.settings = s || {};
    state.settingsLoaded = true;
    $('#settingWorkbenchUrl').value = state.settings.workbenchUrl || '';
    $('#settingOutputDir').value = state.settings.outputDir || '';
    $('#settingUpdateRepo').value = state.settings.updateRepo || '';
    renderMode();
    if (i18n && i18n.normalize(state.settings.language) !== i18n.getLang()) {
      applyLanguage(state.settings.language);
    } else if ($('#settingLanguage')) {
      $('#settingLanguage').value = i18n ? i18n.getLang() : 'zh';
    }
  } catch (e) {
    showAlert($('#settingsError'), t('settings.readFail', { msg: errMsg(e) }));
  }
}
$('#btnReloadSettings').addEventListener('click', e => loadSettings(e.currentTarget));

$('#btnPickOutputDir').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    const path = await withLoading(e.currentTarget, () => desktopApi.pickFolder());
    if (path) {
      $('#settingOutputDir').value = path;
      toast(t('settings.pickedDir'));
    }
  } catch (err) {
    toast(t('settings.pickFolderFail', { msg: errMsg(err) }), 'error');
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
    showAlert($('#settingsError'), t('settings.urlHttps'));
    $('#settingWorkbenchUrl').focus();
    return;
  }
  if (updateRepo && !/^[^/\s]+\/[^/\s]+$/.test(updateRepo)) {
    showAlert($('#settingsError'), t('settings.repoFormat'));
    $('#settingUpdateRepo').focus();
    return;
  }
  try {
    const saved = await withLoading(e.currentTarget, () =>
      desktopApi.saveSettings({ workbenchUrl, outputDir, updateRepo, language: $('#settingLanguage').value }));
    state.settings = (saved && saved.settings) || saved || { workbenchUrl, outputDir, updateRepo, language: $('#settingLanguage').value };
    if (state.settings.updateRepo) $('#settingUpdateRepo').value = state.settings.updateRepo;
    state.outputsLoaded = false;
    showAlert($('#settingsOk'), t('settings.saved') + (updateRepo ? '' : t('settings.savedDefaultRepo')));
    toast(t('settings.saved'), 'ok');
    await refreshStatus(null);
  } catch (err) {
    showAlert($('#settingsError'), t('settings.saveFail', { msg: errMsg(err) }));
    toast(t('settings.saveFailToast', { msg: errMsg(err) }), 'error');
  }
});

$('#settingLanguage').addEventListener('change', async e => {
  const lang = e.currentTarget.value;
  applyLanguage(lang); // 即时生效，不需重启
  if (!desktopApi) return;
  try {
    const saved = await desktopApi.saveSettings({ language: lang });
    state.settings = (saved && saved.settings) || saved || state.settings;
    toast(t('settings.languageSaved'), 'ok');
  } catch (err) {
    toast(t('settings.saveFailToast', { msg: errMsg(err) }), 'error');
  }
});

$('#btnUnbindToken').addEventListener('click', async e => {
  if (!requireApi()) return;
  const ok = await confirmModal(t('token.unbindTitle'), t('token.unbindBody'), t('token.unbindOk'));
  if (!ok) return;
  try {
    await withLoading(e.currentTarget, () => desktopApi.unbindToken());
    toast(t('token.unboundToast'), 'ok');
    await refreshStatus(null);
  } catch (err) {
    toast(t('token.unbindFail', { msg: errMsg(err) }), 'error');
  }
});

$('#btnCheckUpdate').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#updateResult');
  resultEl.innerHTML = '';
  $('#btnDownloadUpdate').hidden = true;
  try {
    const res = await withLoading(e.currentTarget, () => desktopApi.checkUpdate());
    if (!res || !res.configured) {
      resultEl.innerHTML = '<div class="alert alert-warn">' + esc(t('update.pendingSource')) + '</div>';
      return;
    }
    if (res.hasUpdate) {
      const assetName = res.asset && (res.asset.name || res.asset);
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('update.found', {
        latest: res.latest || '', current: res.current || t('common.unknown'),
        asset: assetName ? t('update.asset', { name: assetName }) : '' })) + '</div>';
      $('#btnDownloadUpdate').hidden = false;
    } else {
      resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('update.latest', {
        current: res.current || res.latest || t('common.unknown') })) + '</div>';
    }
    if (res.note) {
      resultEl.innerHTML += '<p class="muted">' + esc(res.note) + '</p>';
    }
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('update.checkFail', { msg: errMsg(err) })) + '</div>';
    toast(t('update.checkFail', { msg: errMsg(err) }), 'error');
  }
});
$('#btnDownloadUpdate').addEventListener('click', async e => {
  if (!requireApi()) return;
  const resultEl = $('#updateResult');
  setLogExpanded(true);
  try {
    const res = await withLoading(e.currentTarget, () => desktopApi.downloadUpdate());
    resultEl.innerHTML = '<div class="alert alert-ok">' + esc(t('update.downloaded', { path: (res && res.path) || '' })) + '</div>';
    toast(t('update.downloadToast'), 'ok');
  } catch (err) {
    resultEl.innerHTML = '<div class="alert alert-error">' + esc(t('update.downloadFail', { msg: errMsg(err) })) + '</div>';
    toast(t('update.downloadFail', { msg: errMsg(err) }), 'error');
  }
});

/* ---------------- 初始化 ---------------- */
renderExtractFiles();
setWizardStep(1);
if (!desktopApi) {
  showAlert($('#homeError'), t('common.noApi'));
  $('#sideStatus').textContent = t('init.sideNoApi');
} else {
  loadSettings(null).then(() => refreshStatus(null)).then(() => {
    if (state.status && state.status.env) {
      $('#wizardEnv').innerHTML = envRows(state.status.env);
    }
    if (state.status && !state.status.wizardDone) {
      toast(t('init.firstWizard'), 'warn');
    }
  });
}

/* ---------------- v0.2.0 联网模式 / 本地任务 / 模型 ---------------- */
let currentLocalTaskId = null;
async function setMode(mode) {
  if (!requireApi()) return;
  const cur = (state.status && state.status.mode) || (state.settings && state.settings.mode) || 'offline';
  if (cur === mode) { renderMode(); return; }
  if (mode === 'muse') {
    const ok = await confirmModal(t('mode.confirmTitle'), t('mode.confirmBody'), t('mode.confirmOk'));
    if (!ok) { renderMode(); return; }
  }
  try {
    const patch = mode === 'muse'
      ? { mode, workbenchSync: true, museCollab: true, onlineUpdateCheck: true }
      : { mode };
    const saved = await desktopApi.saveSettings(patch);
    state.settings = (saved && saved.settings) || saved || state.settings;
    toast(mode === 'muse' ? t('mode.switchedOnline') : t('mode.switchedOffline'), 'ok');
    await refreshStatus(null);
    if (state.settingsLoaded) loadSettings(null);
  } catch (err) { toast(errMsg(err), 'error'); renderMode(); }
}
['btnModeOffline', 'btnModeOffline2'].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener('click', () => setMode('offline')); });
['btnModeOnline', 'btnModeOnline2'].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener('click', () => setMode('muse')); });
[['subWorkbench', 'workbenchSync'], ['subMuse', 'museCollab'], ['subUpdate', 'onlineUpdateCheck']].forEach(([id, key]) => {
  const el = document.getElementById(id);
  if (el) el.addEventListener('change', async () => {
    try { await desktopApi.saveSettings({ [key]: el.checked }); await refreshStatus(null); }
    catch (err) { toast(errMsg(err), 'error'); }
  });
});

function renderLocalTasks(tasks) {
  const el = $('#localTaskList'); if (!el) return;
  el.innerHTML = (tasks && tasks.length)
    ? '<div class="rows">' + tasks.map(x => '<div class="row-item"><div class="row-main"><div class="row-name">' +
      esc(x.title) + '</div><div class="row-meta">' + esc(x.line) + ' · ' + esc(x.language || 'my') + ' · ' + esc(x.status) + ' · ' + esc(x.id) + '</div></div>' +
      '<button class="btn btn-small" data-local-pick="' + esc(x.id) + '" type="button">' + esc(t('local.run')) + '</button></div>').join('') + '</div>'
    : '';
  el.querySelectorAll('[data-local-pick]').forEach(b => b.addEventListener('click', () => { currentLocalTaskId = b.dataset.localPick; runLocal(); }));
}
async function refreshLocalTasks() {
  if (!desktopApi || !desktopApi.listLocalTasks) return;
  try { renderLocalTasks(await desktopApi.listLocalTasks()); } catch (_) {}
}
async function runLocal() {
  if (!requireApi() || !currentLocalTaskId) { toast(t('local.create'), 'warn'); return; }
  setLogExpanded(true);
  try {
    const res = await desktopApi.runLocalTask(currentLocalTaskId);
    $('#localResult').innerHTML = '<div class="alert ' + (res && res.ok ? 'alert-ok' : 'alert-warn') + '">' +
      esc(t('local.done')) + ' ' + esc((res && res.note) || '') + '</div>';
    await refreshLocalTasks();
  } catch (err) { toast(errMsg(err), 'error'); }
}
if ($('#btnCreateLocal')) $('#btnCreateLocal').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    const task = await withLoading(e.currentTarget, () => desktopApi.createLocalTask({
      line: $('#localLine').value, language: ($('#localLanguage') && $('#localLanguage').value) || 'my', title: $('#localTitle').value.trim(),
      script: $('#localScript').value,
      materials: $('#localMaterials').value.split(/\r?\n/).map(x => x.trim()).filter(Boolean),
    }));
    currentLocalTaskId = task.id;
    toast(t('local.created'), 'ok');
    await refreshLocalTasks();
  } catch (err) { toast(errMsg(err), 'error'); }
});
if ($('#btnRunLocal')) $('#btnRunLocal').addEventListener('click', runLocal);
if ($('#btnExportHandoff')) $('#btnExportHandoff').addEventListener('click', async () => {
  if (!requireApi() || !currentLocalTaskId) { toast(t('local.create'), 'warn'); return; }
  try {
    const res = await desktopApi.exportHandoff({ taskId: currentLocalTaskId, includeScript: true });
    $('#localResult').innerHTML = '<div class="alert alert-ok">' + esc(t('local.exported', { path: res.path })) +
      '<br>' + esc((res.contents || []).join('、')) + '</div>';
  } catch (err) { toast(errMsg(err), 'error'); }
});
if ($('#btnImportResult')) $('#btnImportResult').addEventListener('click', async () => {
  if (!requireApi()) return;
  try {
    const file = await desktopApi.pickPackageFile(); if (!file) return;
    const res = await desktopApi.importResultPackage(file);
    $('#localResult').innerHTML = '<div class="alert alert-ok">' + esc(t('local.imported', { path: res.dir })) + '</div>';
  } catch (err) { toast(errMsg(err), 'error'); }
});
if ($('#btnImportUpdate')) $('#btnImportUpdate').addEventListener('click', async e => {
  if (!requireApi()) return;
  try {
    const file = await desktopApi.pickPackageFile(); if (!file) return;
    let res = await withLoading(e.currentTarget, () => desktopApi.importUpdatePackage(file, {}));
    if (res && !res.ok && res.needsConfirm) {
      const ok = await confirmModal(t('settings.importUpdate'), esc(res.message), t('modal.ok'));
      if (!ok) return;
      res = await desktopApi.importUpdatePackage(file, { confirmDowngrade: true });
    }
    $('#updateResult').innerHTML = '<div class="alert ' + (res && res.ok ? 'alert-ok' : 'alert-warn') + '">' +
      esc((res && (res.message || res.note)) || '') + ' ' + esc((res && res.path) || '') + '</div>';
  } catch (err) { toast(errMsg(err), 'error'); }
});

async function loadModels() {
  if (!requireApi()) return;
  renderMode();
  try {
    const data = await desktopApi.listModels();
    const online = state.status && state.status.mode === 'muse';
    $('#modelsList').innerHTML = (data.models || []).map(m =>
      '<div class="card"><h2>' + esc(m.name) + ' ' + pill(m.installed ? 'ok' : 'idle',
        m.installed ? t('models.installed') : t('models.notInstalled')) + '</h2>' +
      kv(t('models.size'), fmtBytes(m.totalSize)) +
      kv(t('models.source'), esc(m.source)) +
      kv(t('models.hardware'), esc(m.hardware)) +
      kv(t('models.runtime'), esc(m.runtime)) +
      (m.licenseWarning ? '<div class="alert alert-warn">' + esc(m.licenseWarning) + '</div>' : '') +
      (m.files || []).map(f => kv(f.name, 'SHA256 ' + esc(String(f.sha256).slice(0, 16)) + '… ' + fmtBytes(f.size))).join('') +
      '<div class="btn-row"><button class="btn btn-primary" data-model-dl="' + esc(m.id) + '" type="button"' +
      (online ? '' : ' disabled') + '>' + esc(t('models.download')) + '</button>' +
      '<button class="btn btn-ghost" data-model-del="' + esc(m.id) + '" type="button">' + esc(t('models.delete')) + '</button></div></div>'
    ).join('');
    const rtEl = $('#runtimesList');
    if (rtEl) {
      rtEl.innerHTML = '<h2>' + esc(t('models.runtimes')) + '</h2>' + (data.runtimes || []).map(r =>
        '<div class="card"><h2>' + esc(r.name) + ' ' + esc(r.version) + ' ' + pill(r.installed ? 'ok' : 'idle',
          r.bundled ? t('models.runtimeBundled') : (r.installed ? t('models.installed') : t('models.notInstalled'))) + '</h2>' +
        kv(t('models.source'), esc(r.source)) + kv('License', esc(r.license)) +
        (r.package ? kv(r.package.file, fmtBytes(r.package.size) + ' · SHA256 ' + esc(r.package.sha256.slice(0, 16)) + '…') : '') +
        (r.bundled ? '<div class="alert alert-ok">' + esc(t('models.runtimeBundledHint')) + '</div>' : '') +
        (r.unavailableNote ? '<div class="alert alert-warn">' + esc(r.unavailableNote) + '</div>' : '') +
        (r.installed ? kv(t('models.runtimePath'), esc(r.executable || r.dir)) + kv(t('models.runtimeDisk'), fmtBytes(r.diskSize)) : '') +
        // 内置运行时不提供下载/导入/删除，避免误删或被未知副本遮蔽
        (r.bundled ? '' :
        '<div class="btn-row"><button class="btn btn-primary" data-rt-dl="' + esc(r.id) + '" type="button"' +
        ((online && r.package) ? '' : ' disabled') + '>' + esc(r.installed ? t('models.runtimeReinstall') : t('models.download')) + '</button>' +
        '<button class="btn" data-rt-import="' + esc(r.id) + '" type="button">' + esc(t('models.runtimeImport')) + '</button>' +
        '<button class="btn btn-ghost" data-rt-del="' + esc(r.id) + '" type="button">' + esc(t('models.delete')) + '</button></div>') + '</div>'
      ).join('');
      $$('[data-rt-dl]').forEach(b => b.addEventListener('click', async () => {
        setLogExpanded(true);
        try { await withLoading(b, () => desktopApi.downloadRuntime(b.dataset.rtDl)); loadModels(); }
        catch (err) { toast(errMsg(err), 'error'); }
      }));
      $$('[data-rt-import]').forEach(b => b.addEventListener('click', async () => {
        try {
          const file = await desktopApi.pickPackageFile(); if (!file) return;
          let res = await desktopApi.importRuntime(b.dataset.rtImport, file, {});
          if (res && !res.ok && res.needsConfirm) {
            const ok = await confirmModal(t('models.runtimeImport'), esc(res.message), t('modal.ok'));
            if (!ok) return;
            res = await desktopApi.importRuntime(b.dataset.rtImport, file, { confirmUnverified: true });
          }
          if (res && !res.ok) toast(res.message, 'error'); else { toast(t('models.installed'), 'ok'); loadModels(); }
        } catch (err) { toast(errMsg(err), 'error'); }
      }));
      $$('[data-rt-del]').forEach(b => b.addEventListener('click', async () => {
        try { await desktopApi.deleteRuntime(b.dataset.rtDel); loadModels(); }
        catch (err) { toast(errMsg(err), 'error'); }
      }));
    }
    $$('[data-model-dl]').forEach(b => b.addEventListener('click', async () => {
      setLogExpanded(true);
      try { await withLoading(b, () => desktopApi.downloadModel(b.dataset.modelDl)); loadModels(); }
      catch (err) { toast(errMsg(err), 'error'); }
    }));
    $$('[data-model-del]').forEach(b => b.addEventListener('click', async () => {
      try { await desktopApi.deleteModel(b.dataset.modelDel); loadModels(); }
      catch (err) { toast(errMsg(err), 'error'); }
    }));
  } catch (err) { $('#modelsList').innerHTML = '<div class="alert alert-error">' + esc(errMsg(err)) + '</div>'; }
}
refreshLocalTasks();
