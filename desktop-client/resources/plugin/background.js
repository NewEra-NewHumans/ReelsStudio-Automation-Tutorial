/**
 * ReelsStudio · Muse 零驻守唤醒轻插件 (Manifest V3 Service Worker v2.0.0)
 * 职责红线：
 *   1. 不在本地驻守跑业务，仅通过工作台 Cookie 调用 GET /api/wake/pending 与 POST /api/wake/plugin-heartbeat。
 *   2. 严格模板注入：仅注入经过数字校验的「处理服务器任务 #12」或合并多单「处理服务器任务 #12 #13」，绝不发送任意自由文本。
 *   3. 具备多标签页探活、Stop/停止生成 忙碌排队、ProseMirror/React 双兼容写入、发送后 3s 输入框清空核验与失败自动重试。
 */

const POLL_ALARM = 'reelsstudio-wake-poll';
const POLL_PERIOD_MINUTES = 0.25; // 15s (开发者模式解压加载支持 15s 级唤醒)
const TASK_COOLDOWN_MS = 20000;

let pollInFlight = null;
const lastAttemptByTask = new Map();

function ensureAlarm() {
  chrome.alarms.get(POLL_ALARM, (existing) => {
    if (!existing) {
      chrome.alarms.create(POLL_ALARM, { periodInMinutes: POLL_PERIOD_MINUTES });
    }
  });
}

chrome.runtime.onInstalled.addListener(() => {
  ensureAlarm();
  triggerPoll('onInstalled').catch(() => {});
});

chrome.runtime.onStartup.addListener(() => {
  ensureAlarm();
  triggerPoll('onStartup').catch(() => {});
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm?.name === POLL_ALARM) {
    triggerPoll('alarm').catch(() => {});
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) return false; // 只接受本扩展页面消息
  if (msg?.type === 'POLL_NOW') {
    ensureAlarm();
    triggerPoll('manual')
      .then((summary) => sendResponse({ ok: true, summary }))
      .catch((err) => sendResponse({ ok: false, error: String(err?.message || err) }));
    return true;
  }
  return false;
});

/**
 * 在目标 Muse 页面上下文中执行：登录态检查 + 忙碌检测 + 多框架写值 + 发送验证。
 * 注意：此函数会被序列化注入目标标签页，必须完全自包含、无外部作用域依赖。
 */
async function injectedPageDriver(commandText) {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function findComposer() {
    const selectors = [
      'textarea[placeholder]',
      'div[contenteditable="true"][role="textbox"]',
      'div[contenteditable="true"]',
      'textarea',
      '[role="textbox"]',
    ];
    let bestEl = null;
    let bestBottom = -1;
    let fallbackEl = null;
    for (const sel of selectors) {
      const nodes = document.querySelectorAll(sel);
      for (const el of nodes) {
        if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
        const rect = el.getBoundingClientRect();
        if (rect.width <= 80 || rect.height <= 10) continue;
        if (!fallbackEl) fallbackEl = el;
        // 优先取页面中下部（排除顶部搜索框）
        if (rect.bottom > window.innerHeight * 0.35 && rect.bottom > bestBottom) {
          bestBottom = rect.bottom;
          bestEl = el;
        }
      }
    }
    return bestEl || fallbackEl;
  }

  function findSendButton(composer) {
    const buttons = Array.from(document.querySelectorAll('button'));
    const labelMatchers = ['send', '发送', 'submit', 'send prompt', 'send message'];
    for (const btn of buttons) {
      const rect = btn.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      const meta = [
        btn.getAttribute('aria-label') || '',
        btn.getAttribute('title') || '',
        btn.getAttribute('data-testid') || '',
        btn.getAttribute('type') === 'submit' ? 'submit' : '',
      ].join(' ').toLowerCase();
      if (labelMatchers.some((kw) => meta.includes(kw))) {
        return btn;
      }
    }
    if (composer) {
      const cr = composer.getBoundingClientRect();
      let spatialBest = null;
      let bestDist = Infinity;
      for (const btn of buttons) {
        const r = btn.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        if (Math.abs(r.top - cr.top) < 140 && r.left >= cr.left) {
          const dist = Math.abs(r.right - cr.right) + Math.abs(r.bottom - cr.bottom);
          if (dist < bestDist) {
            bestDist = dist;
            spatialBest = btn;
          }
        }
      }
      if (spatialBest) return spatialBest;
    }
    return null;
  }

  function isBusy() {
    const buttons = document.querySelectorAll('button, [role="button"]');
    for (const btn of buttons) {
      const rect = btn.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      const meta = [
        btn.getAttribute('aria-label') || '',
        btn.getAttribute('title') || '',
        btn.getAttribute('data-testid') || '',
        btn.textContent || '',
      ].join(' ').toLowerCase();
      if (
        meta.includes('stop generating')
        || meta.includes('stop streaming')
        || meta.includes('stop response')
        || meta.includes('stop-button')
        || meta.includes('停止生成')
        || meta.includes('停止回复')
        || (/\bstop\b/.test(meta) && rect.bottom > window.innerHeight * 0.35)
      ) {
        return true;
      }
    }
    return false;
  }

  function checkLoggedIn(composer) {
    if (document.querySelector('input[type="password"]')) return false;
    if (composer) return true;
    const snippet = document.body ? document.body.innerText.slice(0, 3500) : '';
    if (/\b(log in|sign in|sign up)\b|登录|立即注册/i.test(snippet)) return false;
    return false;
  }

  function getComposerValue(el) {
    if (!el) return '';
    return String(el.value !== undefined ? el.value : (el.innerText || el.textContent || '')).trim();
  }

  function writeComposerValue(el, value) {
    el.focus();
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
      const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) setter.call(el, value);
      else el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }
    // ProseMirror / Slate / Lexical contenteditable 兼容写入
    let applied = false;
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      sel?.removeAllRanges();
      sel?.addRange(range);
      applied = document.execCommand('insertText', false, value);
    } catch {
      applied = false;
    }
    if (!applied || getComposerValue(el) !== value.trim()) {
      el.textContent = value;
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: value }));
    }
  }

  const initialComposer = findComposer();
  const loggedIn = checkLoggedIn(initialComposer);
  const inputReady = Boolean(initialComposer);
  const busyNow = isBusy();

  if (!loggedIn || !inputReady) {
    return {
      logged_in: loggedIn,
      input_ready: inputReady,
      busy: busyNow,
      injected: false,
      reason: !loggedIn ? 'login_required' : 'composer_missing',
    };
  }

  if (!commandText) {
    return {
      logged_in: true,
      input_ready: true,
      busy: busyNow,
      injected: false,
      reason: busyNow ? 'busy_idle_probe' : 'ok',
    };
  }

  if (commandText && getComposerValue(initialComposer)) {
    // 输入框有用户未发送草稿时绝不覆盖，排队等清空
    return { logged_in: true, input_ready: true, busy: true, injected: false, reason: 'composer_not_empty' };
  }

  if (busyNow) {
    // Muse 正在回复时绝不打断，也不消耗 inject_count；下一轮 15s 自动续发
    return {
      logged_in: true,
      input_ready: true,
      busy: true,
      injected: false,
      reason: 'busy_waiting',
    };
  }

  async function trySendOnce() {
    const comp = findComposer();
    if (!comp) return { ok: false, reason: 'composer_missing' };
    writeComposerValue(comp, commandText);
    await sleep(320);

    const sendBtn = findSendButton(comp);
    if (sendBtn && !sendBtn.disabled) {
      sendBtn.click();
    } else {
      comp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
    }

    // 验证发送生效：等待 3s 内输入框清空或进入 Stop/生成中 状态
    for (let round = 0; round < 10; round += 1) {
      await sleep(300);
      const latestComp = findComposer();
      if (!latestComp || getComposerValue(latestComp) === '' || isBusy()) {
        return { ok: true, reason: 'sent_verified' };
      }
    }
    return { ok: false, reason: 'not_cleared' };
  }

  let sendRes = await trySendOnce();
  if (!sendRes.ok && sendRes.reason === 'not_cleared' && !isBusy()) {
    sendRes = await trySendOnce();
  }

  return {
    logged_in: true,
    input_ready: true,
    busy: isBusy(),
    injected: Boolean(sendRes.ok),
    reason: sendRes.reason,
  };
}

function normalizeWakeIds(wakes) {
  const cleanIds = [];
  const seen = new Set();
  for (const w of wakes || []) {
    const numStr = String(w?.id ?? '').replace(/[^0-9]/g, '');
    if (!numStr || seen.has(numStr)) continue;
    seen.add(numStr);
    cleanIds.push(numStr);
  }
  return cleanIds;
}

function buildSafeWakeSentence(cleanIds) {
  if (!cleanIds.length) return '';
  return `处理服务器任务 ${cleanIds.map((id) => `#${id}`).join(' ')}`;
}

async function pollAndInjectWakes(triggerSource = 'alarm') {
  const cfg = await chrome.storage.local.get(['workspaceUrl', 'agentTabs']);
  const baseUrl = String(cfg.workspaceUrl || '').trim().replace(/\/+$/, '');
  const agentTabs = cfg.agentTabs && typeof cfg.agentTabs === 'object' ? cfg.agentTabs : {};
  const agentEntries = Object.entries(agentTabs).filter(([k, v]) => String(k).trim() && String(v).trim());

  if (!baseUrl || agentEntries.length === 0) {
    const status = {
      ok: false,
      trigger: triggerSource,
      error: '尚未配置工作台地址或 Muse 标签页绑定',
      updated_at: new Date().toISOString(),
      agents: {},
    };
    await chrome.storage.local.set({ lastStatus: status });
    return status;
  }

  const pendingRes = await fetch(`${baseUrl}/api/wake/pending`, { credentials: 'include' });
  if (!pendingRes.ok) {
    const errMsg = pendingRes.status === 401
      ? '工作台登录态已失效（HTTP 401），请在浏览器重新登录工作台'
      : `拉取待唤醒列表失败 (HTTP ${pendingRes.status})`;
    const status = {
      ok: false,
      trigger: triggerSource,
      error: errMsg,
      updated_at: new Date().toISOString(),
      agents: {},
    };
    await chrome.storage.local.set({ lastStatus: status });
    return status;
  }

  const pendingJson = await pendingRes.json();
  const dueByAgent = new Map();
  const nowMs = Date.now();
  for (const w of pendingJson.due_wakes || []) {
    const name = String(w?.agent_name || '').trim();
    const wid = Number(w?.id || 0);
    if (!name || !Number.isInteger(wid) || wid <= 0) continue;
    const lastAttempt = lastAttemptByTask.get(wid) || 0;
    if (lastAttempt && nowMs - lastAttempt < TASK_COOLDOWN_MS) continue;
    if (!dueByAgent.has(name)) dueByAgent.set(name, []);
    dueByAgent.get(name).push(w);
  }

  const allTabs = await chrome.tabs.query({});
  const agentStates = {};
  const injectedIds = [];

  for (const [agentName, urlPrefix] of agentEntries) {
    const cleanPrefix = String(urlPrefix || '').trim();
    // 按 origin+路径段边界匹配，防 claude.ai.evil.com / claude.ai@evil.com 前缀仿冒
    const matchedTabs = allTabs.filter((t) => {
      try {
        const want = new URL(cleanPrefix);
        const got = new URL(String(t.url || ''));
        if (want.protocol !== 'https:' || got.origin !== want.origin) return false;
        const wp = want.pathname.replace(/\/+$/, '');
        return !wp || got.pathname === wp || got.pathname.startsWith(wp + '/');
      } catch { return false; }
    });
    const tab = matchedTabs.find((t) => t.active) || matchedTabs[0] || null;
    if (!tab?.id) {
      agentStates[agentName] = {
        tab_open: false,
        logged_in: false,
        input_ready: false,
        busy: false,
        alert_reason: 'Muse 网页标签页已关闭',
      };
      continue;
    }

    const dueList = dueByAgent.get(agentName) || [];
    const cleanIds = normalizeWakeIds(dueList);
    const commandText = buildSafeWakeSentence(cleanIds);

    let probeRes = null;
    try {
      const execOut = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        args: [commandText],
        func: injectedPageDriver,
      });
      probeRes = execOut?.[0]?.result || null;
    } catch (err) {
      agentStates[agentName] = {
        tab_open: true,
        logged_in: false,
        input_ready: false,
        busy: false,
        alert_reason: `脚本探活失败: ${String(err?.message || err).slice(0, 80)}`,
      };
      continue;
    }

    const loggedIn = Boolean(probeRes?.logged_in);
    const inputReady = Boolean(probeRes?.input_ready);
    const busy = Boolean(probeRes?.busy);
    const injected = Boolean(probeRes?.injected);
    let alertReason = '';
    if (!loggedIn) alertReason = 'Muse 登录已过期';
    else if (!inputReady) alertReason = '未找到 Muse 对话输入框';
    else if (probeRes?.reason === 'composer_not_empty' && cleanIds.length > 0) alertReason = 'Muse 输入框有未发送草稿，唤醒排队等待（不覆盖草稿）';
    else if (busy && cleanIds.length > 0) alertReason = `Muse 正在生成中，#${cleanIds.join('/#')} 排队等空闲自动发送`;
    else if (cleanIds.length > 0 && !injected && probeRes?.reason === 'not_cleared') alertReason = '发送唤醒句后输入框未清空，下轮重试';

    agentStates[agentName] = {
      tab_open: true,
      logged_in: loggedIn,
      input_ready: inputReady,
      busy,
      ...(alertReason ? { alert_reason: alertReason } : {}),
    };

    if (cleanIds.length > 0 && injected) {
      for (const idStr of cleanIds) {
        const nid = Number(idStr);
        lastAttemptByTask.set(nid, Date.now());
        injectedIds.push(nid);
      }
    }
  }

  await fetch(`${baseUrl}/api/wake/plugin-heartbeat`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ agent_states: agentStates, injected_ids: injectedIds }),
  });

  const status = {
    ok: true,
    trigger: triggerSource,
    error: '',
    updated_at: new Date().toISOString(),
    injected_ids: injectedIds,
    agents: agentStates,
  };
  await chrome.storage.local.set({ lastStatus: status });
  return status;
}

function triggerPoll(source) {
  if (!pollInFlight) {
    pollInFlight = pollAndInjectWakes(source).finally(() => {
      pollInFlight = null;
    });
  }
  return pollInFlight;
}
