const workspaceInput = document.getElementById('workspace-url');
const newAgentInput = document.getElementById('new-agent');
const newUrlInput = document.getElementById('new-url');
const bindingsListEl = document.getElementById('bindings-list');
const globalMsgEl = document.getElementById('global-msg');

let state = {
  workspaceUrl: '',
  agentTabs: {},
  lastStatus: null,
};

function statusPillFor(agentState) {
  if (!agentState) return '<span class="pill warn">等待首次探活</span>';
  if (!agentState.tab_open) return '<span class="pill err">标签页已关闭</span>';
  if (!agentState.logged_in) return '<span class="pill err">Muse 未登录</span>';
  if (!agentState.input_ready) return '<span class="pill err">未找到输入框</span>';
  if (agentState.busy) return '<span class="pill warn">回复生成中（排队）</span>';
  return '<span class="pill ok">就绪空闲</span>';
}

function renderBindings() {
  const entries = Object.entries(state.agentTabs || {});
  if (entries.length === 0) {
    bindingsListEl.innerHTML = '<div class="sub">暂未绑定 Muse 标签页，请在下方添加。</div>';
    return;
  }
  const agentsStatus = state.lastStatus?.agents || {};
  bindingsListEl.innerHTML = '';
  for (const [name, prefix] of entries) {
    const st = agentsStatus[name];
    const div = document.createElement('div');
    div.className = 'binding-item';

    const head = document.createElement('div');
    head.className = 'binding-head';
    const title = document.createElement('strong');
    title.textContent = name;
    head.appendChild(title);

    const right = document.createElement('div');
    right.className = 'row';
    right.innerHTML = statusPillFor(st);
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn-sm';
    delBtn.textContent = '移除';
    delBtn.addEventListener('click', async () => {
      delete state.agentTabs[name];
      await chrome.storage.local.set({ agentTabs: state.agentTabs });
      renderBindings();
    });
    right.appendChild(delBtn);
    head.appendChild(right);
    div.appendChild(head);

    const urlLine = document.createElement('div');
    urlLine.style.fontSize = '11px';
    urlLine.style.color = '#5C5B66';
    urlLine.style.wordBreak = 'break-all';
    urlLine.textContent = prefix;
    div.appendChild(urlLine);

    if (st?.alert_reason) {
      const reasonEl = document.createElement('div');
      reasonEl.style.fontSize = '11px';
      reasonEl.style.color = '#9F1239';
      reasonEl.style.marginTop = '3px';
      reasonEl.textContent = st.alert_reason;
      div.appendChild(reasonEl);
    }
    bindingsListEl.appendChild(div);
  }
}

function renderGlobalStatus() {
  if (!state.lastStatus) {
    globalMsgEl.textContent = '';
    return;
  }
  const ts = state.lastStatus.updated_at ? new Date(state.lastStatus.updated_at).toLocaleTimeString() : '';
  if (state.lastStatus.error) {
    globalMsgEl.style.color = '#9F1239';
    globalMsgEl.textContent = `${state.lastStatus.error} (${ts})`;
  } else {
    globalMsgEl.style.color = '#166534';
    const inj = (state.lastStatus.injected_ids || []).length;
    globalMsgEl.textContent = `探活正常 (${ts})${inj ? ` · 刚刚唤醒 ${inj} 条任务` : ''}`;
  }
}


function validHttpsUrl(raw) {
  try {
    const u = new URL(String(raw || '').trim());
    return u.protocol === 'https:' && !!u.hostname && !u.username && !u.password;
  } catch { return false; }
}
function showErr(msg) { globalMsgEl.style.color = '#9F1239'; globalMsgEl.textContent = msg; }

async function loadState() {
  const res = await chrome.storage.local.get(['workspaceUrl', 'agentTabs', 'lastStatus']);
  state.workspaceUrl = res.workspaceUrl || '';
  state.agentTabs = res.agentTabs && typeof res.agentTabs === 'object' ? res.agentTabs : {};
  state.lastStatus = res.lastStatus || null;
  workspaceInput.value = state.workspaceUrl;
  renderBindings();
  renderGlobalStatus();
}

document.getElementById('save-cfg-btn').addEventListener('click', async () => {
  if (!validHttpsUrl(workspaceInput.value)) { showErr('工作台地址必须是完整 https 网址（带域名、无账号密码）'); return; }
  state.workspaceUrl = workspaceInput.value.trim().replace(/\/+$/, '');
  await chrome.storage.local.set({ workspaceUrl: state.workspaceUrl, agentTabs: state.agentTabs });
  globalMsgEl.style.color = '#166534';
  globalMsgEl.textContent = '工作台地址已保存';
});

document.getElementById('fill-current-tab-btn').addEventListener('click', async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const curUrl = tabs?.[0]?.url || '';
  if (curUrl.startsWith('http')) {
    try {
      const u = new URL(curUrl);
      newUrlInput.value = `${u.origin}${u.pathname}`;
    } catch {
      newUrlInput.value = curUrl;
    }
  }
});

document.getElementById('add-binding-btn').addEventListener('click', async () => {
  const name = newAgentInput.value.trim();
  const prefix = newUrlInput.value.trim();
  if (!name || !prefix) {
    showErr('请填写 Muse 名称与网页 URL 前缀');
    return;
  }
  if (!validHttpsUrl(prefix)) { showErr('Muse 网页地址必须是完整 https 网址（带域名），不能只填 https:// 这类前缀'); return; }
  if (workspaceInput.value.trim() && !validHttpsUrl(workspaceInput.value)) { showErr('工作台地址必须是完整 https 网址'); return; }
  state.agentTabs[name] = prefix;
  await chrome.storage.local.set({ workspaceUrl: workspaceInput.value.trim().replace(/\/+$/, ''), agentTabs: state.agentTabs });
  newAgentInput.value = '';
  newUrlInput.value = '';
  renderBindings();
  globalMsgEl.style.color = '#166534';
  globalMsgEl.textContent = `已绑定 ${name}`;
});

document.getElementById('poll-now-btn').addEventListener('click', async () => {
  globalMsgEl.style.color = '#47464E';
  globalMsgEl.textContent = '正在探活中…';
  await chrome.storage.local.set({ workspaceUrl: workspaceInput.value.trim().replace(/\/+$/, ''), agentTabs: state.agentTabs });
  const resp = await chrome.runtime.sendMessage({ type: 'POLL_NOW' });
  await loadState();
  if (!resp?.ok && resp?.error) {
    globalMsgEl.style.color = '#9F1239';
    globalMsgEl.textContent = resp.error;
  }
});

loadState();
