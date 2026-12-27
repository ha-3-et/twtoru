const $ = (id) => document.getElementById(id);

let currentView = 'account'; // 'account' | 'search' | 'follow' | 'history' | 'accounts'
let mode = 'account'; // 'account' | 'search' | 'follow'
let followRelation = 'following'; // 'following' | 'followers'
let previousLogs = [];
let logClearedCount = 0;
let localValidationMessage = false;
let outputCustomized = false;
let defaultDataDir = 'data';

const navButtons = {
  account: $('nav-account'),
  search: $('nav-search'),
  follow: $('nav-follow'),
  history: $('nav-history'),
  accounts: $('nav-accounts'),
};
const fetchView = $('fetch-view');
const historyView = $('history-view');
const accountsView = $('accounts-view');
const historyList = $('history-list');
const viewTitle = $('view-title');
const viewSubtitle = $('view-subtitle');

const queryLabel = $('query-label');
const queryInput = $('query');
const outputLabel = $('output-label');
const outputInput = $('output');
const outputMeta = $('output-meta');
const outputMetaText = $('output-meta-text');
const resetStateButton = $('reset-state-button');
const limitInput = $('limit');
const periodGroup = $('period-group');
const followOptions = $('follow-options');
const startInput = $('start');
const endInput = $('end');
const actionRow = $('action-row');
const fetchButton = $('fetch-button');
const recheckButton = $('recheck-button');
const stopButton = $('stop-button');
const openFolderButton = $('open-folder-button');
const progress = $('progress');
const statusCard = $('status-card');
const statusLabel = $('status');
let lastOutputPath = '';
const logOutput = $('log');
const logCount = $('log-count');
const accountCountBadge = $('account-count-badge');
const accountList = $('account-list');
const accountMessage = $('account-message');

const VIEW_META = {
  account: {
    title: 'アカウント投稿',
    subtitle: 'ユーザー名を指定して投稿と返信を取得します',
  },
  search: {
    title: '検索結果',
    subtitle: 'キーワードや X 検索演算子で投稿を検索して保存します',
  },
  follow: {
    title: 'フォロー・フォロワー',
    subtitle: '特定ユーザーのフォロー中・フォロワー情報を JSONL で保存します',
  },
  history: {
    title: '取得履歴',
    subtitle: '過去の取得条件の確認・再設定・フォルダー確認ができます',
  },
  accounts: {
    title: 'Cookieアカウント',
    subtitle: 'twscrape で使う X アカウントを管理します',
  },
};

/* ---------- Theme ---------- */
const THEME_KEY = 'tsuitoru-theme';
const themeMedia = window.matchMedia('(prefers-color-scheme: dark)');

function applyTheme(pref) {
  const valid = ['light', 'dark', 'system'].includes(pref) ? pref : 'system';
  const resolved = valid === 'system' ? (themeMedia.matches ? 'dark' : 'light') : valid;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themePref = valid;
  document.documentElement.style.colorScheme = resolved;
  try {
    localStorage.setItem(THEME_KEY, valid);
  } catch (_) {}
  for (const btn of document.querySelectorAll('[data-theme-pref]')) {
    const active = btn.dataset.themePref === valid;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
  }
}

for (const btn of document.querySelectorAll('[data-theme-pref]')) {
  btn.addEventListener('click', () => applyTheme(btn.dataset.themePref));
}
themeMedia.addEventListener('change', () => {
  if ((document.documentElement.dataset.themePref || 'system') === 'system') {
    applyTheme('system');
  }
});
applyTheme(document.documentElement.dataset.themePref || 'system');

/* ---------- Validation & Defaults ---------- */
function showValidationMessage(message) {
  localValidationMessage = true;
  statusCard.classList.remove('hidden');
  statusLabel.textContent = message;
  statusLabel.classList.add('is-error');
}

function clearValidationMessage() {
  localValidationMessage = false;
  statusLabel.classList.remove('is-error');
}

for (const input of [queryInput, outputInput, limitInput, startInput, endInput]) {
  input.addEventListener('input', clearValidationMessage);
  input.addEventListener('change', clearValidationMessage);
}

let outputInfoTimer = null;
let hasExistingPosts = false;
let isJobRunning = false;

function updateRecheckButton() {
  const search = mode === 'search';
  const follow = mode === 'follow';
  if (isJobRunning) {
    recheckButton.disabled = true;
    recheckButton.title = '';
    return;
  }
  if (search || follow) {
    recheckButton.textContent = '全期間を再確認';
    recheckButton.disabled = true;
    recheckButton.title = '';
  } else if (startInput.value || endInput.value) {
    recheckButton.textContent = '期間指定中は対象外';
    recheckButton.disabled = true;
    recheckButton.title = '期間をクリアすると全期間を再確認できます';
  } else if (!hasExistingPosts) {
    recheckButton.textContent = '全期間を再確認';
    recheckButton.disabled = true;
    recheckButton.title = '先に投稿を取得してから再確認できます';
  } else {
    recheckButton.textContent = '全期間を再確認';
    recheckButton.disabled = false;
    recheckButton.title = '';
  }
}

function scheduleOutputInfo() {
  clearTimeout(outputInfoTimer);
  outputInfoTimer = setTimeout(refreshOutputInfo, 250);
}

async function refreshOutputInfo() {
  const path = outputInput.value.trim();
  if (!path || currentView === 'accounts') {
    hasExistingPosts = false;
    outputMeta.classList.add('hidden');
    updateRecheckButton();
    return;
  }
  try {
    const response = await fetch(`/api/output-info?path=${encodeURIComponent(path)}`, { cache: 'no-store' });
    if (!response.ok) return;
    const info = await response.json();
    hasExistingPosts = Boolean(info.exists && info.count > 0);
    updateRecheckButton();
    const parts = [];
    if (info.exists) {
      parts.push(`保存済み: ${info.count.toLocaleString()} 件`);
    }
    const hasState = info.has_state || info.has_recheck_state;
    if (hasState) {
      parts.push('続きから再開できます');
    }
    if (!parts.length) {
      outputMeta.classList.add('hidden');
      return;
    }
    outputMetaText.textContent = parts.join(' · ');
    resetStateButton.classList.toggle('hidden', !hasState);
    outputMeta.classList.remove('hidden');
  } catch (_) {
    // Ignore transient server restart errors.
  }
}

outputInput.addEventListener('input', () => {
  outputCustomized = true;
  scheduleOutputInfo();
});

resetStateButton.addEventListener('click', async () => {
  const path = outputInput.value.trim();
  if (!path || !window.confirm('再開状態（.state.json / .recheck.json）を削除して、次回から先頭から取得しますか？\n※保存済みJSONLデータは消えません。')) {
    return;
  }
  try {
    const response = await fetch('/api/reset-state', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '再開状態をリセットできませんでした');
    statusCard.classList.remove('hidden');
    statusLabel.classList.remove('is-error');
    statusLabel.textContent = '再開状態をリセットしました。';
    await refreshOutputInfo();
  } catch (error) {
    showValidationMessage(error.message);
  }
});

function joinOutputPath(subdir, filename) {
  if (defaultDataDir === 'data') {
    return `data/${subdir}/${filename}`;
  }
  const sep = defaultDataDir.includes('\\') ? '\\' : '/';
  const trimmed = defaultDataDir.replace(/[\\/]+$/, '');
  return `${trimmed}${sep}${subdir}${sep}${filename}`;
}

function updateDefaultOutput() {
  if (outputCustomized) return;
  if (mode === 'search') {
    const now = new Date();
    const today = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, '0')}${String(now.getDate()).padStart(2, '0')}`;
    outputInput.value = joinOutputPath('search', `search_${today}.jsonl`);
    scheduleOutputInfo();
    return;
  }
  const username = queryInput.value
    .trim()
    .replace(/^[@＠]/, '')
    .replace(/[<>:"\/\\|?*\x00-\x1f]/g, '_')
    .replace(/[. ]+$/, '');
  if (mode === 'follow') {
    const base = username ? `${username}_${followRelation}` : followRelation;
    outputInput.value = joinOutputPath(followRelation, `${base}.jsonl`);
    scheduleOutputInfo();
    return;
  }
  outputInput.value = joinOutputPath('accounts', username ? `${username}_tweets.jsonl` : 'tweets.jsonl');
  scheduleOutputInfo();
}

const queryHistoryEl = $('query-history');
const USERNAME_HISTORY_KEY = 'twtoru-username-history';
const SEARCH_HISTORY_KEY = 'twtoru-search-history';

function loadInputHistory(key) {
  try {
    const parsed = JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(parsed) ? parsed.filter(item => typeof item === 'string' && item.trim()) : [];
  } catch {
    return [];
  }
}

function saveInputHistory(key, items) {
  try {
    localStorage.setItem(key, JSON.stringify(items));
  } catch {
    // ignore storage errors
  }
}

function rememberInputHistory(targetMode, raw) {
  const isSearch = targetMode === 'search';
  const clean = isSearch ? raw.trim() : raw.trim().replace(/^@/, '');
  if (!clean) return;
  const key = isSearch ? SEARCH_HISTORY_KEY : USERNAME_HISTORY_KEY;
  const prev = loadInputHistory(key);
  const next = [clean, ...prev.filter(item => item.toLowerCase() !== clean.toLowerCase())].slice(0, 15);
  saveInputHistory(key, next);
  renderInputHistory();
}

function removeInputHistory(targetMode, target) {
  const isSearch = targetMode === 'search';
  const key = isSearch ? SEARCH_HISTORY_KEY : USERNAME_HISTORY_KEY;
  const next = loadInputHistory(key).filter(item => item !== target);
  saveInputHistory(key, next);
  renderInputHistory();
}

function renderInputHistory() {
  if (!queryHistoryEl) return;
  const isSearch = mode === 'search';
  const key = isSearch ? SEARCH_HISTORY_KEY : USERNAME_HISTORY_KEY;
  const items = loadInputHistory(key);
  queryHistoryEl.innerHTML = '';
  queryHistoryEl.classList.toggle('hidden', items.length === 0);
  queryHistoryEl.setAttribute('aria-label', isSearch ? '検索履歴' : '入力履歴');
  for (const item of items) {
    const chip = document.createElement('span');
    chip.className = 'history-chip';

    const label = document.createElement('button');
    label.type = 'button';
    label.className = 'history-chip-label';
    label.textContent = isSearch ? item : `@${item}`;
    label.disabled = isJobRunning;
    label.addEventListener('click', () => {
      queryInput.value = item;
      updateDefaultOutput();
      queryInput.focus();
    });

    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'history-chip-remove';
    remove.textContent = '×';
    remove.setAttribute('aria-label', `${item}を履歴から削除`);
    remove.addEventListener('click', () => removeInputHistory(mode, item));

    chip.append(label, remove);
    queryHistoryEl.append(chip);
  }
}

function updateMode() {
  const search = mode === 'search';
  const follow = mode === 'follow';
  updateDefaultOutput();
  periodGroup.classList.toggle('hidden', follow);
  followOptions.classList.toggle('hidden', !follow);
  actionRow.classList.toggle('search-mode', search || follow);
  queryLabel.textContent = search ? '検索キーワード / 検索演算子' : 'X ユーザー名';
  queryInput.placeholder = search ? '例: 猫 lang:ja' : '例: @example_user';
  if (outputLabel) {
    outputLabel.textContent = '保存先（JSONL）';
  }
  const fetchText = search
    ? '検索結果を取得'
    : (follow ? (followRelation === 'following' ? 'フォロー中を取得' : 'フォロワーを取得') : '投稿を取得 / 続きから取得');
  const fetchButtonLabel = $('fetch-button-label');
  if (fetchButtonLabel) {
    fetchButtonLabel.textContent = fetchText;
  } else {
    fetchButton.textContent = fetchText;
  }
  updateRecheckButton();
  renderInputHistory();
}

function switchView(view) {
  currentView = view;
  const meta = VIEW_META[view];
  viewTitle.textContent = meta.title;
  viewSubtitle.textContent = meta.subtitle;

  for (const [key, btn] of Object.entries(navButtons)) {
    const active = key === view;
    btn.classList.toggle('active', active);
    if (active) {
      btn.setAttribute('aria-current', 'page');
    } else {
      btn.removeAttribute('aria-current');
    }
  }

  if (view === 'accounts') {
    fetchView.classList.add('hidden');
    historyView.classList.add('hidden');
    accountsView.classList.remove('hidden');
    refreshAccounts().catch((error) => {
      accountMessage.textContent = error.message;
      accountMessage.classList.add('error');
    });
  } else if (view === 'history') {
    fetchView.classList.add('hidden');
    accountsView.classList.add('hidden');
    historyView.classList.remove('hidden');
    refreshHistory().catch(() => {});
  } else {
    mode = view;
    historyView.classList.add('hidden');
    accountsView.classList.add('hidden');
    fetchView.classList.remove('hidden');
    updateMode();
  }
}

navButtons.account.addEventListener('click', () => switchView('account'));
navButtons.search.addEventListener('click', () => switchView('search'));
navButtons.follow.addEventListener('click', () => switchView('follow'));
navButtons.history.addEventListener('click', () => switchView('history'));
navButtons.accounts.addEventListener('click', () => switchView('accounts'));

for (const btn of document.querySelectorAll('[data-relation]')) {
  btn.addEventListener('click', () => {
    followRelation = btn.dataset.relation;
    for (const b of document.querySelectorAll('[data-relation]')) {
      b.classList.toggle('active', b === btn);
    }
    outputCustomized = false;
    updateMode();
  });
}

queryInput.addEventListener('input', updateDefaultOutput);
startInput.addEventListener('change', updateMode);
endInput.addEventListener('change', updateMode);

$('clear-dates').addEventListener('click', () => {
  startInput.value = '';
  endInput.value = '';
  clearValidationMessage();
  updateMode();
});

/* ---------- Logs ---------- */
function updateLogCount() {
  const visible = Math.max(0, previousLogs.length - logClearedCount);
  logCount.textContent = `${visible} 行`;
}

$('clear-log').addEventListener('click', async () => {
  logClearedCount = previousLogs.length;
  logOutput.textContent = '';
  updateLogCount();
  try {
    const response = await fetch('/api/logs/clear', { method: 'POST' });
    if (response.ok) {
      previousLogs = [];
      logClearedCount = 0;
      updateLogCount();
    }
  } catch (_) {
    // Fallback: logClearedCount keeps cleared lines hidden on the client.
  }
});

$('copy-log').addEventListener('click', async () => {
  const btn = $('copy-log');
  const label = btn.querySelector('.btn-label') || btn;
  if (!logOutput.textContent) return;
  try {
    await navigator.clipboard.writeText(logOutput.textContent);
    label.textContent = 'コピー済み';
    setTimeout(() => { label.textContent = 'コピー'; }, 1400);
  } catch (_) {
    label.textContent = '失敗';
    setTimeout(() => { label.textContent = 'コピー'; }, 1400);
  }
});

/* ---------- Schedules ---------- */
const scheduleListEl = $('schedule-list');
const scheduleCountEl = $('schedule-count');
const scheduleTypeEl = $('schedule-type');
const scheduleIntervalGroupEl = $('schedule-interval-group');
const scheduleIntervalValueEl = $('schedule-interval-value');
const scheduleIntervalUnitEl = $('schedule-interval-unit');
const scheduleDailyGroupEl = $('schedule-daily-group');
const scheduleRunTimeEl = $('schedule-run-time');
const scheduleIntervalDaysEl = $('schedule-interval-days');
const addScheduleButton = $('add-schedule-button');
const backgroundEnabledEl = $('background-enabled');

async function loadAppSettings() {
  if (!backgroundEnabledEl) return;
  try {
    const response = await fetch('/api/settings', { cache: 'no-store' });
    if (!response.ok) return;
    const data = await response.json();
    backgroundEnabledEl.checked = Boolean(data.background_enabled);
  } catch {
    // ignore
  }
}

if (backgroundEnabledEl) {
  backgroundEnabledEl.addEventListener('change', async () => {
    try {
      await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ background_enabled: backgroundEnabledEl.checked }),
      });
    } catch {
      // ignore
    }
  });
  loadAppSettings();
}

function updateScheduleInputs() {
  const isDaily = scheduleTypeEl?.value === 'daily';
  scheduleIntervalGroupEl?.classList.toggle('hidden', isDaily);
  scheduleDailyGroupEl?.classList.toggle('hidden', !isDaily);
}

if (scheduleTypeEl) {
  scheduleTypeEl.addEventListener('change', updateScheduleInputs);
  updateScheduleInputs();
}

function formatScheduleRule(item) {
  if (item.schedule_type === 'daily') {
    const days = Number(item.interval_days || 1);
    const dayLabel = days === 1 ? '毎日' : `${days}日ごと`;
    return `${dayLabel} ${item.run_time || '09:00'}`;
  }
  const minutes = Number(item.interval_minutes || 60);
  if (minutes >= 60 && minutes % 60 === 0) return `${minutes / 60}時間ごと`;
  return `${minutes}分ごと`;
}

async function loadSchedules() {
  if (!scheduleListEl) return;
  try {
    const response = await fetch('/api/schedules', { cache: 'no-store' });
    if (!response.ok) return;
    const items = await response.json();
    renderSchedules(Array.isArray(items) ? items : []);
  } catch {
    // ignore
  }
}

function renderSchedules(items) {
  if (!scheduleListEl) return;
  if (scheduleCountEl) scheduleCountEl.textContent = `${items.length} 件`;
  scheduleListEl.innerHTML = '';
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'empty-hint';
    empty.textContent = '定期実行の登録はまだありません。';
    scheduleListEl.append(empty);
    return;
  }
  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'schedule-item';

    const info = document.createElement('div');
    info.className = 'schedule-info';

    const top = document.createElement('div');
    top.className = 'schedule-top';

    const badge = document.createElement('span');
    badge.className = 'history-mode-badge';
    badge.textContent = item.mode === 'search' ? '検索' : item.mode === 'follow' ? (item.relation === 'followers' ? 'フォロワー' : 'フォロー') : 'アカウント';

    const status = document.createElement('span');
    status.className = `account-status ${item.enabled ? 'ok' : 'warn'}`;
    status.textContent = item.enabled ? '有効' : '停止中';

    const q = document.createElement('strong');
    q.textContent = item.value || '(未指定)';

    top.append(badge, status, q);

    const meta = document.createElement('div');
    meta.className = 'history-detail';
    const parts = [formatScheduleRule(item)];
    if (item.limit) parts.push(`上限: ${Number(item.limit).toLocaleString()} 件`);
    if (item.enabled && item.next_run_at) parts.push(`次回: ${item.next_run_at}`);
    if (item.last_run_at) {
      const resultLabel = item.last_status === 'done'
        ? '成功'
        : item.last_status === 'cancelled'
          ? '中止'
          : item.last_status === 'error'
            ? '失敗'
            : '';
      parts.push(`前回: ${item.last_run_at}${resultLabel ? `（${resultLabel}）` : ''}`);
    }
    meta.textContent = parts.join(' · ');

    info.append(top, meta);
    if (item.last_status === 'error' && item.last_message) {
      const errLine = document.createElement('div');
      errLine.className = 'account-error';
      errLine.textContent = item.last_message;
      info.append(errLine);
    }

    const actions = document.createElement('div');
    actions.className = 'history-item-actions';

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'soft-button compact';
    toggle.textContent = item.enabled ? '停止' : '再開';
    toggle.addEventListener('click', async () => {
      await fetch(`/api/schedules/${encodeURIComponent(item.id)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !item.enabled }),
      });
      await loadSchedules();
    });

    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'soft-button compact';
    del.textContent = '削除';
    del.addEventListener('click', async () => {
      await fetch(`/api/schedules/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      await loadSchedules();
    });

    if (Array.isArray(item.last_logs) && item.last_logs.length > 0) {
      const logBox = document.createElement('pre');
      logBox.className = 'inline-log-preview hidden';
      logBox.textContent = item.last_logs.join('\n');
      const logBtn = document.createElement('button');
      logBtn.type = 'button';
      logBtn.className = 'soft-button compact';
      logBtn.textContent = '前回のログ';
      logBtn.addEventListener('click', () => {
        const hidden = logBox.classList.toggle('hidden');
        logBtn.textContent = hidden ? '前回のログ' : 'ログを閉じる';
      });
      actions.append(logBtn, toggle, del);
      row.append(info, actions, logBox);
    } else {
      actions.append(toggle, del);
      row.append(info, actions);
    }
    scheduleListEl.append(row);
  }
}

if (addScheduleButton) {
  addScheduleButton.addEventListener('click', async () => {
    const value = queryInput.value.trim();
    const output = outputInput.value.trim();
    if (!value || !output) {
      showValidationMessage(!value ? 'ユーザー名または検索語を入力してください' : '保存先を入力してください');
      return;
    }
    clearValidationMessage();
    const rawLimit = limitInput.value.trim();
    const limit = rawLimit ? Number.parseInt(rawLimit, 10) : 1000;
    const schedule_type = scheduleTypeEl?.value === 'daily' ? 'daily' : 'interval';
    const intervalVal = Math.max(1, Number.parseInt(scheduleIntervalValueEl?.value || '1', 10) || 1);
    const interval_minutes = scheduleIntervalUnitEl?.value === 'hours' ? intervalVal * 60 : Math.max(5, intervalVal);
    const run_time = scheduleRunTimeEl?.value || '09:00';
    const interval_days = Math.max(1, Number.parseInt(scheduleIntervalDaysEl?.value || '1', 10) || 1);
    const response = await fetch('/api/schedules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode,
        value,
        output,
        relation: followRelation,
        limit: Number.isFinite(limit) && limit > 0 ? limit : 1000,
        schedule_type,
        interval_minutes,
        run_time,
        interval_days,
      }),
    });
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      showValidationMessage(err.detail || '定期実行の登録に失敗しました');
      return;
    }
    await loadSchedules();
  });
}

loadSchedules();

/* ---------- Fetch ---------- */
async function startFetch(recheck = false) {
  const value = queryInput.value.trim();
  const output = outputInput.value.trim();
  if (!value || !output) {
    showValidationMessage(!value ? 'ユーザー名または検索語を入力してください' : '保存先を入力してください');
    return;
  }
  if (mode !== 'follow' && !!startInput.value !== !!endInput.value) {
    showValidationMessage('期間を指定する場合は開始日と終了日の両方を選んでください');
    return;
  }
  if (mode !== 'follow' && startInput.value && endInput.value < startInput.value) {
    showValidationMessage('終了日は開始日以降にしてください');
    return;
  }
  const rawLimit = limitInput.value.trim();
  const limit = rawLimit ? Number.parseInt(rawLimit, 10) : 0;
  if (rawLimit && (!Number.isFinite(limit) || limit < 1)) {
    showValidationMessage('取得上限は 1 以上の整数で入力してください');
    return;
  }
  clearValidationMessage();
  rememberInputHistory(mode, value);
  previousLogs = [];
  logClearedCount = 0;
  logOutput.textContent = '';
  updateLogCount();
  statusCard.classList.remove('hidden');
  progress.classList.remove('hidden');
  openFolderButton.classList.add('hidden');
  statusLabel.textContent = mode === 'search'
    ? '検索結果を取得中...'
    : (mode === 'follow'
        ? (followRelation === 'following' ? 'フォロー中を取得中...' : 'フォロワーを取得中...')
        : (startInput.value ? '期間指定で取得中...' : (recheck ? '全期間を再確認中...' : '投稿を取得中...')));
  fetchButton.disabled = true;
  recheckButton.disabled = true;
  stopButton.classList.remove('hidden');
  stopButton.disabled = false;
  lastOutputPath = output;
  try {
    const response = await fetch('/api/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode,
        value,
        output,
        start: startInput.value,
        end: endInput.value,
        recheck,
        relation: followRelation,
        limit,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '取得を開始できませんでした');
  } catch (error) {
    progress.classList.add('hidden');
    stopButton.classList.add('hidden');
    showValidationMessage(error.message);
    fetchButton.disabled = false;
    updateMode();
  }
}

fetchButton.addEventListener('click', () => startFetch(false));
recheckButton.addEventListener('click', () => startFetch(true));

stopButton.addEventListener('click', async () => {
  stopButton.disabled = true;
  statusCard.classList.remove('hidden');
  statusLabel.textContent = '中止しています…';
  try {
    await fetch('/api/stop', { method: 'POST' });
  } catch (_) {
    stopButton.disabled = false;
  }
});

openFolderButton.addEventListener('click', async () => {
  const path = lastOutputPath || outputInput.value.trim();
  try {
    const response = await fetch('/api/open-folder', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'フォルダーを開けませんでした');
  } catch (error) {
    showValidationMessage(error.message);
  }
});

let wasRunning = false;
async function pollState() {
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    const state = await response.json();
    if (state.logs.length < logClearedCount) {
      logClearedCount = 0;
    }
    const startIndex = Math.max(previousLogs.length, logClearedCount);
    if (state.logs.length > startIndex) {
      for (const line of state.logs.slice(startIndex)) {
        logOutput.textContent += `${line}\n`;
      }
      logOutput.scrollTop = logOutput.scrollHeight;
    }
    previousLogs = state.logs;
    updateLogCount();
    if (state.last_output) {
      lastOutputPath = state.last_output;
    }
    if (!localValidationMessage) {
      const isIdle = !state.running && (!state.status || state.status === '待機中');
      const isError = typeof state.status === 'string' && state.status.startsWith('エラー:');
      statusCard.classList.toggle('hidden', isIdle);
      statusLabel.textContent = isIdle ? '' : state.status;
      statusLabel.classList.toggle('is-error', isError);
      openFolderButton.classList.toggle('hidden', state.running || !state.done);
    }
    if (state.running) {
      wasRunning = true;
      isJobRunning = true;
      progress.classList.remove('hidden');
      stopButton.classList.remove('hidden');
      fetchButton.disabled = true;
      updateRecheckButton();
    } else {
      isJobRunning = false;
      if (wasRunning) {
        wasRunning = false;
        refreshOutputInfo();
      }
      progress.classList.add('hidden');
      stopButton.classList.add('hidden');
      stopButton.disabled = false;
      fetchButton.disabled = false;
      updateMode();
    }
  } catch (_) {
    // The server may be restarting while its files are being edited.
  }
}
setInterval(pollState, 500);
pollState();

/* ---------- Save dialog ---------- */
$('browse-open').addEventListener('click', async () => {
  try {
    const response = await fetch('/api/save-dialog', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ current: outputInput.value.trim() }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '保存先を選べませんでした');
    if (result.path) {
      outputInput.value = result.path;
      outputCustomized = true;
      refreshOutputInfo();
    }
  } catch (error) {
    showValidationMessage(error.message);
  }
});

/* ---------- History ---------- */
const MODE_LABELS = {
  account: 'アカウント投稿',
  search: '検索結果',
  following: 'フォロー中',
  followers: 'フォロワー',
};
const HISTORY_STATUS_LABELS = {
  done: { text: '完了', cls: 'ok' },
  cancelled: { text: '中止', cls: 'warn' },
  error: { text: 'エラー', cls: 'err' },
};

function renderHistory(items) {
  historyList.replaceChildren();
  if (!items.length) {
    const empty = document.createElement('li');
    empty.className = 'account-empty';
    empty.textContent = '取得履歴はまだありません。';
    historyList.append(empty);
    return;
  }

  for (const item of items) {
    const li = document.createElement('li');
    li.className = 'history-item';

    const top = document.createElement('div');
    top.className = 'history-item-top';

    const meta = document.createElement('div');
    meta.className = 'history-meta';

    const modeKey = item.mode === 'follow' ? (item.relation || 'following') : item.mode;
    const modeBadge = document.createElement('span');
    modeBadge.className = 'history-mode';
    modeBadge.textContent = MODE_LABELS[modeKey] || item.mode;

    const statusInfo = HISTORY_STATUS_LABELS[item.status] || { text: item.status || '不明', cls: 'warn' };
    const statusBadge = document.createElement('span');
    statusBadge.className = `account-status ${statusInfo.cls}`;
    statusBadge.textContent = statusInfo.text;

    const queryText = document.createElement('span');
    queryText.className = 'history-query';
    queryText.textContent = item.query || '(未指定)';

    meta.append(modeBadge, statusBadge, queryText);

    const timeEl = document.createElement('span');
    timeEl.className = 'history-time';
    timeEl.textContent = item.timestamp || '';

    top.append(meta, timeEl);

    const detail = document.createElement('div');
    detail.className = 'history-detail';
    const detailParts = [];
    if (typeof item.count === 'number') {
      detailParts.push(`保存件数: ${item.count.toLocaleString()} 件`);
    }
    if (item.limit && item.limit > 0) {
      detailParts.push(`上限: ${item.limit.toLocaleString()} 件`);
    }
    if (item.recheck) {
      detailParts.push('全期間再確認');
    }
    if (item.start && item.end) {
      detailParts.push(`期間: ${item.start} 〜 ${item.end}`);
    }
    if (item.output) {
      detailParts.push(item.output);
    }
    detail.textContent = detailParts.join(' · ');

    li.append(top, detail);

    if (item.status === 'error' && item.message) {
      const errLine = document.createElement('div');
      errLine.className = 'account-error';
      errLine.textContent = item.message;
      li.append(errLine);
    }

    const actions = document.createElement('div');
    actions.className = 'history-item-actions';

    const restoreBtn = document.createElement('button');
    restoreBtn.type = 'button';
    restoreBtn.className = 'soft-button compact';
    restoreBtn.textContent = '条件を復元';
    if (Array.isArray(item.logs) && item.logs.length > 0) {
      const logBox = document.createElement('pre');
      logBox.className = 'inline-log-preview hidden';
      logBox.textContent = item.logs.join('\n');
      const logBtn = document.createElement('button');
      logBtn.type = 'button';
      logBtn.className = 'soft-button compact';
      logBtn.textContent = 'ログを表示';
      logBtn.addEventListener('click', () => {
        const hidden = logBox.classList.toggle('hidden');
        logBtn.textContent = hidden ? 'ログを表示' : 'ログを閉じる';
      });
      actions.append(logBtn);
      li.append(logBox);
    }
    restoreBtn.addEventListener('click', () => {
      const targetMode = ['account', 'search', 'follow'].includes(item.mode) ? item.mode : 'account';
      if (targetMode === 'follow') {
        followRelation = item.relation === 'followers' ? 'followers' : 'following';
        for (const b of document.querySelectorAll('[data-relation]')) {
          b.classList.toggle('active', b.dataset.relation === followRelation);
        }
      }
      queryInput.value = item.query || '';
      startInput.value = item.start || '';
      endInput.value = item.end || '';
      limitInput.value = item.limit && item.limit > 0 ? String(item.limit) : '';
      if (item.output) {
        outputInput.value = item.output;
        outputCustomized = true;
      } else {
        outputCustomized = false;
      }
      switchView(targetMode);
      refreshOutputInfo();
    });

    const folderBtn = document.createElement('button');
    folderBtn.type = 'button';
    folderBtn.className = 'secondary-button compact';
    folderBtn.textContent = 'フォルダー';
    folderBtn.addEventListener('click', async () => {
      try {
        const res = await fetch('/api/open-folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: item.output || '' }),
        });
        if (!res.ok) {
          const data = await res.json();
          throw new Error(data.detail || 'フォルダーを開けませんでした');
        }
      } catch (error) {
        window.alert(error.message);
      }
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'danger-button compact';
    deleteBtn.textContent = '削除';
    deleteBtn.addEventListener('click', async () => {
      if (!item.id) return;
      try {
        await fetch(`/api/history/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
        await refreshHistory();
      } catch (_) {}
    });

    actions.append(restoreBtn, folderBtn, deleteBtn);
    li.append(actions);
    historyList.append(li);
  }
}

async function refreshHistory() {
  const response = await fetch('/api/history', { cache: 'no-store' });
  if (!response.ok) return;
  const items = await response.json();
  renderHistory(items);
}

$('history-refresh').addEventListener('click', () => {
  refreshHistory().catch(() => {});
});

$('history-clear').addEventListener('click', async () => {
  if (!window.confirm('取得履歴をすべて消去しますか？\n※保存済みJSONLデータは消えません。')) return;
  try {
    await fetch('/api/history/clear', { method: 'POST' });
    await refreshHistory();
  } catch (_) {}
});

/* ---------- Accounts ---------- */
function renderAccounts(accounts) {
  const activeCount = accounts.filter((a) => a.active && a.logged_in).length;
  accountCountBadge.textContent = String(accounts.length);
  accountCountBadge.classList.toggle('empty', accounts.length === 0);
  accountCountBadge.title = `登録 ${accounts.length} 件（有効 ${activeCount} 件）`;

  accountList.replaceChildren();
  if (!accounts.length) {
    const empty = document.createElement('li');
    empty.className = 'account-empty';
    empty.textContent = '登録済みアカウントはありません。下のフォームから追加してください。';
    accountList.append(empty);
    return;
  }

  for (const account of accounts) {
    const ok = account.active && account.logged_in;
    const item = document.createElement('li');
    item.className = 'account-item';

    const info = document.createElement('div');
    info.className = 'account-item-info';

    const nameRow = document.createElement('div');
    nameRow.className = 'account-name-row';

    const name = document.createElement('span');
    name.className = 'account-name';
    name.textContent = account.username;

    const badge = document.createElement('span');
    badge.className = `account-status ${ok ? 'ok' : 'warn'}`;
    badge.textContent = ok ? '有効' : '要確認';

    nameRow.append(name, badge);
    info.append(nameRow);

    if (account.error_msg && account.error_msg !== 'None') {
      const errText = document.createElement('span');
      errText.className = 'account-error';
      errText.textContent = account.error_msg;
      info.append(errText);
    }

    const actions = document.createElement('div');
    actions.className = 'account-item-actions';

    if (!ok) {
      const reactivateBtn = document.createElement('button');
      reactivateBtn.type = 'button';
      reactivateBtn.className = 'soft-button compact';
      reactivateBtn.innerHTML =
        '<svg class="btn-icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M20 11a8.1 8.1 0 0 0 -15.5 -2m-.5 -4v4h4" />' +
        '<path d="M4 13a8.1 8.1 0 0 0 15.5 2m.5 4v-4h-4" /></svg><span>再有効化</span>';
      reactivateBtn.addEventListener('click', () => reactivateAccount(account.username));
      actions.append(reactivateBtn);
    }

    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'danger-button compact';
    removeBtn.innerHTML =
      '<svg class="btn-icon-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M4 7l16 0" /><path d="M10 11l0 6" /><path d="M14 11l0 6" />' +
      '<path d="M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2 -2l1 -12" />' +
      '<path d="M9 7v-3a1 1 0 0 1 1 -1h4a1 1 0 0 1 1 1v3" /></svg><span>削除</span>';
    removeBtn.addEventListener('click', () => deleteAccount(account.username));

    actions.append(removeBtn);
    item.append(info, actions);
    accountList.append(item);
  }
}

async function reactivateAccount(alias) {
  try {
    const response = await fetch(`/api/accounts/${encodeURIComponent(alias)}/reactivate`, { method: 'POST' });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '再有効化できませんでした');
    accountMessage.textContent = `${alias} を再有効化しました。`;
    accountMessage.classList.remove('error');
    await refreshAccounts();
  } catch (error) {
    accountMessage.textContent = error.message;
    accountMessage.classList.add('error');
  }
}

async function refreshAccounts() {
  const response = await fetch('/api/accounts', { cache: 'no-store' });
  const accounts = await response.json();
  renderAccounts(accounts);
}

async function deleteAccount(alias) {
  if (!alias || !window.confirm(`「${alias}」を accounts.db から削除しますか？`)) return;
  try {
    const response = await fetch(`/api/accounts/${encodeURIComponent(alias)}`, { method: 'DELETE' });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '削除できませんでした');
    accountMessage.textContent = `${alias} を削除しました。`;
    accountMessage.classList.remove('error');
    await refreshAccounts();
  } catch (error) {
    accountMessage.textContent = error.message;
    accountMessage.classList.add('error');
  }
}

$('accounts-refresh').addEventListener('click', () => {
  refreshAccounts().catch((error) => {
    accountMessage.textContent = error.message;
    accountMessage.classList.add('error');
  });
});

const EYE_ICON =
  '<svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M10 12a2 2 0 1 0 4 0a2 2 0 0 0 -4 0" />' +
  '<path d="M21 12c-2.4 4 -5.4 6 -9 6c-3.6 0 -6.6 -2 -9 -6c2.4 -4 5.4 -6 9 -6c3.6 0 6.6 2 9 6" /></svg>';
const EYE_OFF_ICON =
  '<svg class="btn-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M10.585 10.587a2 2 0 0 0 2.829 2.828" />' +
  '<path d="M16.681 16.673a8.717 8.717 0 0 1 -4.681 1.327c-3.6 0 -6.6 -2 -9 -6c1.272 -2.12 2.712 -3.678 4.32 -4.674m2.86 -1.146a9.055 9.055 0 0 1 1.82 -.18c3.6 0 6.6 2 9 6c-.666 1.11 -1.379 2.067 -2.138 2.87" />' +
  '<path d="M3 3l18 18" /></svg>';

for (const toggle of document.querySelectorAll('.toggle-secret')) {
  toggle.addEventListener('click', () => {
    const input = $(toggle.dataset.target);
    const showing = input.type === 'text';
    input.type = showing ? 'password' : 'text';
    toggle.innerHTML = showing ? EYE_ICON : EYE_OFF_ICON;
    toggle.setAttribute('aria-label', showing ? '値を表示' : '値を隠す');
  });
}

$('account-add').addEventListener('click', async () => {
  const alias = $('account-alias').value.trim();
  const authToken = $('auth-token').value.trim();
  const ct0 = $('ct0-token').value.trim();
  if (!alias || !authToken || !ct0) {
    accountMessage.textContent = '登録名、auth_token、ct0 を入力してください。';
    accountMessage.classList.add('error');
    return;
  }
  const cookies = `auth_token=${authToken}; ct0=${ct0}`;
  try {
    const response = await fetch('/api/accounts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ alias, cookies }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || '登録できませんでした');
    $('account-alias').value = '';
    $('auth-token').value = '';
    $('ct0-token').value = '';
    accountMessage.textContent = `${alias} を登録しました。`;
    accountMessage.classList.remove('error');
    await refreshAccounts();
  } catch (error) {
    accountMessage.textContent = error.message;
    accountMessage.classList.add('error');
  }
});

/* ---------- Init ---------- */
async function loadConfig() {
  try {
    const response = await fetch('/api/config', { cache: 'no-store' });
    if (!response.ok) return;
    const cfg = await response.json();
    if (cfg.data_dir) {
      defaultDataDir = cfg.data_dir;
      if (!outputCustomized) {
        updateDefaultOutput();
      }
    }
  } catch (_) {}
}

updateMode();
loadConfig();
refreshAccounts().catch(() => {});

/* ---------- Live reload ---------- */
let frontendVersion = null;
async function checkFrontendChanges() {
  try {
    const response = await fetch('/api/version', { cache: 'no-store' });
    const version = JSON.stringify(await response.json());
    if (frontendVersion === null) {
      frontendVersion = version;
    } else if (version !== frontendVersion) {
      window.location.reload();
    }
  } catch (_) {
    // The server may be restarting while Python files are being edited.
  }
}
checkFrontendChanges();
setInterval(checkFrontendChanges, 1000);
