'use strict';
const CONFIG = {
  "fields": [
    {"name": "enable_115", "label": "115 资源", "type": "boolean"},
    {"name": "enable_guangya", "label": "光鸭资源", "type": "boolean"},
    {"name": "enable_magnet", "label": "磁力资源", "type": "boolean",
     "help": "解锁后离线。"},
    {"name": "enable_ed2k", "label": "ED2K 资源", "type": "boolean",
     "help": "解锁后离线。"},
    {"name": "ed2k_target", "label": "离线目标网盘", "type": "select",
     "help": "ED2K/磁力离线目标。",
     "options": [{"label": "115", "value": "115"},
                 {"label": "光鸭", "value": "guangya"}]},
    {"name": "auto_checkin", "label": "每日自动签到", "type": "boolean",
     "help": "到点自动签，心跳每 5 分钟检查。"},
    {"name": "checkin_mode", "label": "签到方式", "type": "select",
     "help": "赌狗随机倍数，可能扣分。",
     "options": [{"label": "普通", "value": "normal"},
                 {"label": "赌狗", "value": "gamble"}]},
    {"name": "checkin_time", "label": "签到时间", "type": "text",
     "help": "北京时间，HH:MM。", "validate": "hhmm", "placeholder": "00:05"},
    {"name": "notify_checkin", "label": "签到通知", "type": "boolean",
     "help": "签到后推送，需填令牌。"},
    {"name": "msg_bot", "label": "机器人及消息接口", "type": "boolean",
     "help": "/hdhaven 优先按 TMDB 匹配，保存后同步菜单。"},
    {"name": "msg_channel", "label": "频道监控", "type": "boolean",
     "help": "频道链接自动识别转存。"},
    {"name": "msg_max_points", "label": "单条资源上限", "type": "number",
     "min": 0, "max": 100000, "help": "0 = 仅免费资源。"},
    {"name": "msg_daily_points", "label": "每日积分上限", "type": "number",
     "min": 0, "max": 100000, "help": "机器人与频道共用，零点重置。"}
  ],
  "buttons": [
    {"action": "test", "label": "测试连接", "saveFirst": true},
    {"action": "checkin", "label": "立即签到", "saveFirst": true},
    {"action": "notify_test", "label": "通知测试", "saveFirst": true}
  ]
};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>\"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '\"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
let baseline = null;
let loaded = false;
let loadFailed = false;
let busyFlag = false;
let busyBtn = null;
let attempted = false;
let bannerTimer = null;
let formRendered = false;
let configOpen = false;
let messageAvailable = false; // 本体机器人/频道开关读不到时禁用该组，防误关 // 设置展开状态：刷新不折叠、不闪
const touched = new Set();
// 读动作可安全重试；写动作只在明确 PLUGIN_BUSY（未执行）时重试，
// busy 文案/超时结果不明不盲重发，防重复提交。
const READ_ACTIONS = new Set(['get_settings', 'test']);
const BUSY_TEXT_RE = /正在运行|请稍候|正在处理其他操作|稍后重试|busy/i;
function errCodeOf(e, msg) {
  // 错误码优先于文案：文案里的 PLUGIN_BUSY/PLUGIN_TIMEOUT token、
  // code/error_code 及嵌套 data/error/response.data 都算明确错误码；
  // 带非 busy 错误码时文案像 busy 也不重试。
  const token = /\b(PLUGIN_BUSY|PLUGIN_TIMEOUT)\b/i.exec(msg || '');
  if (token) return token[1].toUpperCase();
  const nodes = [e, e && e.data, e && e.error,
    e && e.response && e.response.data];
  for (const n of nodes) {
    if (n && typeof n === 'object') {
      const code = n.code != null ? n.code : n.error_code;
      if (code != null && String(code) !== '') return String(code).toUpperCase();
    }
  }
  return '';
}
function isBusyRetry(action, e, msg) {
  const code = errCodeOf(e, msg);
  if (code) return code === 'PLUGIN_BUSY';
  return READ_ACTIONS.has(action) && BUSY_TEXT_RE.test(msg || '');
}
function call(action, payload) {
  const run = async () => {
    for (let i = 0; ; i++) {
      try { return await TTD.call(action, payload); }
      catch (e) {
        const msg = String((e && e.message) || e || '');
        if (isBusyRetry(action, e, msg) && i < 20) {
          await new Promise((r) =>
            setTimeout(r, Math.min(500 * (i + 1), 2000)));
          continue;
        }
        const code = errCodeOf(e, msg);
        if (!READ_ACTIONS.has(action)
            && (code === 'PLUGIN_TIMEOUT'
              || (!code && /timeout|timed out|超时/i.test(msg)))) {
          throw new Error('请求超时，结果可能已提交，请刷新核实，不要重复操作');
        }
        if ((!code || code === 'PLUGIN_BUSY') && BUSY_TEXT_RE.test(msg)) {
          throw new Error(!READ_ACTIONS.has(action) && !code
            ? '上一项还在处理中，结果未确认，请刷新核实，不要重复操作'
            : '上一项还在处理中，请稍等几秒再试');
        }
        throw e;
      }
    }
  };
  const p = chain.then(run, run);
  chain = p.catch(() => {});
  return p;
}
function banner(msg, cls, autoHide) {
  const el = $('#sp-banner');
  if (!el) return;
  if (bannerTimer) { clearTimeout(bannerTimer); bannerTimer = null; }
  el.hidden = !msg; el.textContent = msg || '';
  el.className = 'sp-banner' + (cls ? ' ' + cls : '');
  if (msg && autoHide) bannerTimer = setTimeout(() => { el.hidden = true; }, 2600);
}
function checkinSummary(v) {
  if (!v) return '';
  const mode = v.checkin_mode === 'gamble' ? '赌狗' : '普通';
  return v.auto_checkin ? '每天 ' + (v.checkin_time || '00:05') + ' · ' + mode + '签到 · 北京时间' : '每日自动签到已关闭';
}
function fmtNum(n) {
  return (typeof n === 'number' && isFinite(n)) ? n.toLocaleString('zh-CN') : '—';
}
function fmtClock(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const p = (x) => String(x).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes());
}
function kpi(label, value, sub, cls, bar) {
  return '<div class="sp-kpi' + (cls ? ' ' + cls : '') + '">' +
    '<div class="sp-kpi-label">' + esc(label) + '</div>' +
    '<div class="sp-kpi-value">' + esc(value) + '</div>' +
    (bar || '') +
    (sub ? '<div class="sp-kpi-sub">' + esc(sub) + '</div>' : '') + '</div>';
}
function renderPanel(p, values, lines) {
  const pill = $('#sp-auth-pill');
  pill.hidden = false;
  pill.textContent = p.authorized ? '已授权' : '未授权';
  pill.className = 'sp-pill ' + (p.authorized ? 'ok' : 'warn');
  const sub = $('#sp-head-sub');
  const who = [p.nickname, p.level].filter(Boolean).join(' · ');
  sub.textContent = who || (p.authorized ? '签到与积分' : '请在基础配置登录栖影');
  const c = p.checkin || {};
  const q = p.quota || {};
  const cards = [];
  let checkinSub;
  if (c.done) {
    checkinSub = (c.streak ? '连续 ' + c.streak + ' 天 · ' : '') +
      (c.mode === 'gamble' ? '赌狗' : '普通') + '签到';
  } else if (!p.authorized) {
    checkinSub = '去基础配置登录授权';
  } else if (c.auto) {
    checkinSub = '计划 ' + (c.time || '00:05') + ' · ' +
      (c.mode === 'gamble' ? '赌狗' : '普通') + '签到';
  } else {
    checkinSub = '自动签到已关闭';
  }
  cards.push(kpi('今日签到', c.done ? '已签' : '未签', checkinSub,
    c.done ? 'ok' : ''));
  let bar = '', quotaSub = '零点重置 · 检索/详情/解锁计数';
  if (q.limit) {
    const pct = Math.min(100, Math.round((q.used || 0) / q.limit * 100));
    const tone = q.exceeded || pct >= 100 ? 'full' : (pct >= 80 ? 'high' : '');
    bar = '<div class="sp-bar"><span class="' + tone +
      '" style="width:' + pct + '%"></span></div>';
    quotaSub = q.exceeded ? '今日已用完，零点重置'
      : '剩余 ' + fmtNum(q.remaining) + ' 次 · 零点重置';
  }
  cards.push(kpi('今日额度',
    fmtNum(q.used) + (q.limit ? ' / ' + fmtNum(q.limit) : ''),
    quotaSub, q.exceeded ? 'warn' : '', bar));
  cards.push(kpi('积分余额',
    p.points == null ? '未同步' : fmtNum(p.points),
    p.points == null ? '基础配置刷新账号后显示'
      : (p.account_at ? '账号数据 ' + fmtClock(p.account_at) + ' 同步' : '账号缓存'),
    ''));
  let hbValue = '待运行', hbSub = '每 5 分钟检查一次', hbCls = '';
  if (p.heartbeat_at) {
    const mins = Math.max(0, Math.floor(Date.now() / 1000 - p.heartbeat_at) / 60 | 0);
    hbValue = mins < 1 ? '刚刚' : mins < 60 ? mins + ' 分钟前' : mins < 1440 ? Math.floor(mins / 60) + ' 小时前' : Math.floor(mins / 1440) + ' 天前';
    hbCls = mins < 11 ? 'ok' : 'warn';
    hbSub = mins < 11 ? '心跳正常' : '检查插件启用/定时计划';
  }
  cards.push(kpi('心跳', hbValue, hbSub, hbCls));
  const kpis = $('#sp-kpis');
  kpis.innerHTML = cards.join('');
  kpis.hidden = false;
  const res = p.resources || [];
  $('#sp-resources').innerHTML = chips(res);
  const types = res.filter((r) => r.on && ['ED2K', '磁力'].includes(r.label));
  routes(types.length ? [[types.map((r) => r.label).join(' / '), p.offline_target || '115']] : []);
  if (!res.some((r) => r.on)) $('#sp-res-note').textContent = '全部关闭，可在设置开启。';
  $('#sp-res-panel').hidden = !res.length;
  const rows = [
    ['栖影授权', p.authorized ? '已授权' : '未授权，去基础配置登录', p.authorized],
    ['OpenAPI 令牌', p.token_saved ? '已保存（仅签到通知用）'
      : '未填（不发机器人通知）', p.token_saved],
    ['签到通知', c.notify ? '开' : '关', c.notify],
    ['机器人 /hdhaven', (p.message_settings && p.message_settings.available)
      ? (p.message_settings.bot ? '开' : '关，在下方设置打开')
      : '未知（需 OpenAPI 令牌）',
     !!(p.message_settings && p.message_settings.available && p.message_settings.bot)],
    ['频道监控', (p.message_settings && p.message_settings.available)
      ? (p.message_settings.channel ? '开' : '关')
      : '未知（需 OpenAPI 令牌）',
     !!(p.message_settings && p.message_settings.available && p.message_settings.channel)],
  ];
  let html = rows.map((r) =>
    '<div class="sp-row"><span class="sp-dot' + (r[2] ? ' ok' : '') +
    '"></span><span class="sp-row-k">' + esc(r[0]) + '</span>' +
    '<span class="sp-row-v">' + esc(r[1]) + '</span></div>').join('');
  const err = (lines || []).filter((s) => s.indexOf('设置文件') === 0);
  html += err.map((s) => '<div class="sp-row warn">' + esc(s) + '</div>').join('');
  html += diagnostics(lines);
  const el = $('#sp-status');
  el.innerHTML = html;
  $('#sp-status-panel').hidden = false;
  const sum = $('#sp-checkin');
  sum.textContent = checkinSummary(values);
  sum.hidden = !sum.textContent;
}
function renderStatus(lines) {
  const el = $('#sp-status');
  const main = lines.filter((s) => !s.startsWith('定时自检'));
  el.innerHTML = main.map((s) => '<div>' + esc(s) + '</div>').join('') + diagnostics(lines);
  $('#sp-status-panel').hidden = !lines.length;
}
function settingsHtml(values) {
  const groups = [
    ['资源与离线', (f) => f.name.startsWith('enable_') || f.name.startsWith('ed2k_')],
    ['签到与通知', (f) => f.name.includes('checkin')],
    ['机器人与频道', (f) => MSG_FIELDS.includes(f.name)]
  ];
  return groups.map(([title, match]) =>
    '<section class="sp-group"><h3>' + title + '</h3>' +
    CONFIG.fields.filter(match).map((f) => fieldHtml(f, values)).join('') +
    '</section>').join('');
}
function diagnostics(lines) {
  const rows = (lines || []).filter((s) => s.startsWith('定时自检'));
  if (!rows.length) return '';
  const prev = $('#sp-selfcheck');
  const count = rows.filter((s) => s.includes('✗')).length;
  const wasOpen = prev ? prev.open : count > 0;
  const note = count ? count + ' 项需检查'
    : rows.every((s) => s.includes('✓')) ? '全部正常' : '等待运行';
  return '<details id="sp-selfcheck" class="sp-details"' + (wasOpen ? ' open' : '') +
    '><summary>定时自检<span class="' + (count ? 'warn' : '') + '">' + note + '</span></summary>' +
    rows.map((s) => '<div>' + esc(s.replace(/^定时自检\s*[①②③]?/, '')) + '</div>').join('') +
    '</details>';
}
function chips(items) {
  return items.map((r) => '<span class="sp-chip' + (r.on ? ' on' : '') +
    '"><i aria-hidden="true"></i>' + esc(r.label) +
    (!r.on ? '<small>关</small>' : '') + '</span>').join('');
}
function routes(items) {
  $('#sp-res-note').innerHTML = items.map(([label, target]) =>
    '<span>' + esc(label) + ' <b>→ ' + esc(target) + '</b></span>').join('');
}
function fieldHtml(f, values) {
  const v = values[f.name];
  const help = f.help ? '<div class="help">' + esc(f.help) + '</div>' : '';
  const error = '<div class="sp-error" id="err-' + f.name + '" hidden></div>';
  if (f.type === 'boolean') {
    return '<div class="sp-field sp-switch" data-field="' + f.name + '"><div>' +
      '<label for="f-' + f.name + '">' + esc(f.label) + '</label>' + help + '</div>' +
      '<label class="sp-toggle"><input type="checkbox" id="f-' + f.name + '"' +
      (v ? ' checked' : '') + '><span class="sp-track"><span class="sp-thumb"></span></span></label></div>';
  }
  let input;
  if (f.type === 'select' && f.options.length <= 3) {
    input = '<input type="hidden" id="f-' + f.name + '" value="' + esc(v == null ? '' : v) + '">' +
      '<div class="sp-seg" role="radiogroup" aria-label="' + esc(f.label) + '">' +
      f.options.map((o) => {
        const on = String(v) === String(o.value);
        return '<button type="button" class="sp-seg-btn' + (on ? ' active' : '') +
          '" data-seg="' + f.name + '" data-value="' + esc(o.value) +
          '" role="radio" aria-checked="' + (on ? 'true' : 'false') + '">' +
          esc(o.label) + '</button>';
      }).join('') + '</div>';
  } else {
    const attrs = f.type === 'number'
      ? ' min="' + f.min + '" max="' + f.max + '" step="1" inputmode="numeric"' : '';
    input = '<input type="' + (f.type === 'number' ? 'number' : 'text') +
      '" id="f-' + f.name + '"' + attrs +
      (f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : '') +
      ' value="' + esc(v == null ? '' : v) + '">';
  }
  return '<div class="sp-field" data-field="' + f.name + '"><label for="f-' + f.name + '">' +
    esc(f.label) + '</label>' + input + help + error + '</div>';
}
const MSG_FIELDS = ['msg_bot', 'msg_channel', 'msg_max_points', 'msg_daily_points'];
function applyMessageState(ms) {
  messageAvailable = !!(ms && ms.available);
  MSG_FIELDS.forEach((n) => {
    const el = $('#f-' + n);
    if (el) el.disabled = !messageAvailable;
    const w = root.querySelector('[data-field="' + n + '"]');
    if (w) w.classList.toggle('sp-disabled', !messageAvailable);
  });
}
function collect() {
  const out = {};
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el) continue;
    if (MSG_FIELDS.indexOf(f.name) >= 0 && !messageAvailable) continue;
    out[f.name] = f.type === 'boolean' ? el.checked
      : (f.type === 'number' ? (el.value === '' ? '' : Number(el.value)) : el.value);
  }
  return out;
}
function snapshot() { return JSON.stringify(collect()); }
function isDirty() { return baseline !== null && snapshot() !== baseline; }
function fieldError(f) {
  const el = $('#f-' + f.name);
  if (!el || f.type === 'boolean') return '';
  if (MSG_FIELDS.indexOf(f.name) >= 0 && !messageAvailable) return '';
  const raw = el.value == null ? '' : String(el.value);
  if (f.validate === 'hhmm' && !/^([01]?\d|2[0-3]):[0-5]\d$/.test(raw.trim())) {
    return '签到时间填 HH:MM，如 00:05';
  }
  if (f.type === 'number' && f.min != null) {
    const n = Number(raw);
    if (raw.trim() === '' || !Number.isInteger(n) || n < f.min || n > f.max) {
      return f.label + '填 ' + f.min + '–' + f.max + ' 的整数';
    }
  }
  if (f.type === 'select' && f.options &&
      !f.options.some((o) => String(o.value) === raw)) return '请选择' + f.label;
  return '';
}
function firstError() {
  for (const f of CONFIG.fields) {
    const msg = fieldError(f);
    if (msg) return { name: f.name, msg: msg };
  }
  return null;
}
function renderErrors() {
  for (const f of CONFIG.fields) {
    const msg = fieldError(f);
    const show = !!msg && (attempted || touched.has(f.name));
    const err = $('#err-' + f.name);
    if (err) { err.hidden = !show; err.textContent = show ? msg : ''; }
    const wrap = root.querySelector('[data-field="' + f.name + '"]');
    if (wrap) wrap.classList.toggle('invalid', show);
  }
}
function focusField(name) {
  let el = $('#f-' + name);
  if (el && el.type === 'hidden') el = root.querySelector('[data-seg="' + name + '"]');
  if (!el) return;
  try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) { /* 忽略 */ }
  el.focus({ preventScroll: true });
}
function validate(focus) {
  if (focus) attempted = true;
  renderErrors();
  const err = firstError();
  if (err && focus) { configBox.open = true; focusField(err.name); refreshSaveBar(); }
  return err;
}
function refreshSaveBar() {
  const btn = $('#sp-save');
  if (!btn) return;
  let hint = $('#sp-save-hint');
  if (!hint) {
    hint = document.createElement('span');
    hint.id = 'sp-save-hint'; hint.className = 'sp-save-hint';
    $('#sp-btns').prepend(hint);
  }
  renderErrors();
  const err = loaded ? firstError() : null;
  let text, hintText = '', hintCls = '';
  if (loadFailed) text = '加载失败';
  else if (!loaded) text = '加载中…';
  else if (err) { text = '保存改动'; hintText = err.msg; hintCls = ' err'; }
  else if (isDirty()) { text = '保存改动'; hintText = '有未保存改动'; }
  else text = '已保存';
  if (btn !== busyBtn) btn.textContent = text;
  btn.disabled = busyFlag || !loaded || loadFailed || (!err && !isDirty());
  $('#sp-config').classList.toggle('sp-dirty', !!hintText);
  hint.textContent = hintText;
  hint.className = 'sp-save-hint' + hintCls;
}
function applyValues(values) {
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el || !(f.name in values)) continue;
    if (f.type === 'boolean') el.checked = !!values[f.name];
    else if (f.type === 'select') selectSegment(f.name, String(values[f.name]), false);
    else if (root.activeElement !== el) el.value = values[f.name] == null ? '' : values[f.name];
  }
}
async function load(silent) {
  const refresh = !!(silent && formRendered);
  if (!silent) $('#sp-refresh').disabled = true;
  if (!refresh) { loaded = false; loadFailed = false; refreshSaveBar(); banner('正在加载状态…'); }
  try {
    const r = await call('get_settings');
    const keepDraft = formRendered && isDirty();
    if (!formRendered) {
      $('#sp-form').innerHTML = settingsHtml(r.values || {});
      formRendered = true;
    } else if (!keepDraft) {
      applyValues(r.values || {});
    }
    applyMessageState(r.message_settings);
    if (!keepDraft) {
      baseline = snapshot(); touched.clear(); attempted = false;
    }
    loaded = true; loadFailed = false;
    if (r.panel) renderPanel(r.panel, r.values, r.status || []);
    else {
      renderStatus(r.status || []);
      const sum = $('#sp-checkin');
      sum.textContent = checkinSummary(r.values);
      sum.hidden = !sum.textContent;
    }
    const cfg = $('#sp-config');
    if (cfg && cfg.open !== configOpen) cfg.open = configOpen;
    if (!refresh) banner('');
    refreshSaveBar();
    return true;
  } catch (e) {
    if (!refresh) {
      loadFailed = true; refreshSaveBar();
      banner('加载失败：' + ((e && e.message) || e), 'err');
    }
    return false;
  } finally {
    if (!silent && !busyFlag) $('#sp-refresh').disabled = false;
  }
}
async function save() {
  const err = validate(true);
  if (err) {
    const e = new Error(err.msg); e.isValidation = true; throw e;
  }
  const payload = collect();
  const submitted = JSON.stringify(payload);
  const r = await call('save_settings', payload);
  // 回执只确认发出的快照，不能把请求期间的编辑覆盖或误记为已保存。
  if (snapshot() !== submitted) {
    baseline = submitted;
    banner('已保存上次提交，后续改动还未保存。');
    refreshSaveBar();
    return r;
  }
  applyMessageState(r.message_settings);
  if (r.values) applyValues(r.values);
  baseline = snapshot(); attempted = false;
  banner(r.message || '设置已保存', 'ok', true);
  refreshSaveBar();
  await load(true); // KPI/chips/概览按新设置原地刷新，展开不折叠
  return r;
}
function busy(btn, on) {
  busyFlag = on; busyBtn = on ? btn : null;
  root.querySelectorAll('.sp-btn').forEach((b) => { b.disabled = on; });
  if (btn && on) { btn.dataset.old = btn.textContent; btn.textContent = '处理中…'; }
  if (btn && !on && btn.dataset.old) {
    btn.textContent = btn.dataset.old; delete btn.dataset.old;
  }
  refreshSaveBar();
}
function selectSegment(name, value, focusBtn) {
  const el = $('#f-' + name);
  if (!el) return;
  el.value = value; touched.add(name);
  root.querySelectorAll('[data-seg="' + name + '"]').forEach((b) => {
    const on = b.dataset.value === value;
    b.classList.toggle('active', on);
    b.setAttribute('aria-checked', on ? 'true' : 'false');
    if (on && focusBtn) b.focus();
  });
  refreshSaveBar();
}
function showResult(r) {
  const el = $('#sp-result');
  if (!r || !r.message) { el.hidden = true; return; }
  el.textContent = r.message;
  el.hidden = false;
}
const form = $('#sp-form');
function onFieldEvent(ev) {
  const wrap = ev.target.closest && ev.target.closest('[data-field]');
  if (wrap) touched.add(wrap.dataset.field);
  refreshSaveBar();
}
form.addEventListener('input', onFieldEvent);
form.addEventListener('change', onFieldEvent);
form.addEventListener('focusout', onFieldEvent);
form.addEventListener('click', (ev) => {
  const seg = ev.target.closest && ev.target.closest('[data-seg]');
  if (seg) selectSegment(seg.dataset.seg, seg.dataset.value, true);
});
form.addEventListener('keydown', (ev) => {
  const seg = ev.target.closest && ev.target.closest('[data-seg]');
  if (!seg || ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].indexOf(ev.key) < 0) return;
  ev.preventDefault();
  const btns = Array.from(root.querySelectorAll('[data-seg="' + seg.dataset.seg + '"]'));
  const step = (ev.key === 'ArrowRight' || ev.key === 'ArrowDown') ? 1 : -1;
  const next = btns[(btns.indexOf(seg) + step + btns.length) % btns.length];
  selectSegment(seg.dataset.seg, next.dataset.value, true);
});
const configBox = $('#sp-config');
$('#sp-edit').addEventListener('click', () => {
  configOpen = configBox.open = true;
  configBox.querySelector('summary').focus({ preventScroll: true });
  configBox.scrollIntoView({ block: 'start' });
});
if (configBox) configBox.addEventListener('toggle', () => { configOpen = configBox.open; });
$('#sp-save').addEventListener('click', async (ev) => {
  busy(ev.currentTarget, true);
  try { await save(); }
  catch (e) {
    if (!e.isValidation) banner('保存失败：' + ((e && e.message) || e), 'err');
  } finally { busy(ev.currentTarget, false); }
});
CONFIG.buttons.forEach((b) => {
  const btn = document.createElement('button');
  btn.type = 'button'; btn.className = 'sp-btn';
  btn.dataset.action = b.action;
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst && isDirty()) await save();
      if (b.saveFirst && isDirty()) {
        banner('设置又有改动，请保存后再执行。');
        return;
      }
      const r = await call(b.action, collect());
      showResult(r);
      banner((r && r.message) || '完成', 'ok');
      await load(true);
    } catch (e) {
      if (!e.isValidation) banner('失败：' + ((e && e.message) || e), 'err');
    } finally { busy(btn, false); }
  });
  $('#sp-actions').insertBefore(btn, $('#sp-refresh'));
});
const refreshBtn = $('#sp-refresh');
if (refreshBtn) refreshBtn.addEventListener('click', () => load());
refreshSaveBar();
load();
