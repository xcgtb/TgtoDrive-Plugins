'use strict';
const CONFIG = {
  "fields": [
    {
      "name": "enable_115",
      "label": "115 资源",
      "type": "boolean"
    },
    {
      "name": "enable_guangya",
      "label": "光鸭资源",
      "type": "boolean"
    },
    {
      "name": "enable_123",
      "label": "123 资源",
      "type": "boolean"
    },
    {
      "name": "enable_magnet",
      "label": "磁力资源",
      "type": "boolean",
      "help": "离线到下方磁力目标。"
    },
    {
      "name": "enable_ed2k",
      "label": "ED2K 资源",
      "type": "boolean",
      "help": "离线到下方 ED2K 目标（115/光鸭）。"
    },
    {
      "name": "ed2k_target",
      "label": "磁力离线目标",
      "type": "select",
      "help": "磁力可选 115/光鸭/123。",
      "options": [
        {
          "label": "115",
          "value": "115"
        },
        {
          "label": "光鸭",
          "value": "guangya"
        },
        {
          "label": "123",
          "value": "123"
        }
      ]
    },
    {
      "name": "ed2k_offline_target",
      "label": "ED2K 离线目标",
      "type": "select",
      "help": "ED2K 不支持 123，可选 115/光鸭。",
      "options": [
        {
          "label": "115",
          "value": "115"
        },
        {
          "label": "光鸭",
          "value": "guangya"
        }
      ]
    },
    {
      "name": "auto_checkin",
      "label": "每日自动签到",
      "type": "boolean",
      "help": "到点自动签，当天已签跳过。"
    },
    {
      "name": "checkin_time",
      "label": "签到时间",
      "type": "text",
      "help": "北京时间，HH:MM。",
      "validate": "hhmm",
      "placeholder": "00:05"
    },
    {
      "name": "notify_checkin",
      "label": "签到通知",
      "type": "boolean",
      "help": "签到后机器人推送，令牌在实用工具填。"
    },
    {"name": "msg_bot", "label": "机器人及消息接口", "type": "boolean",
     "help": "/juying 优先按 TMDB 匹配，保存后同步菜单。"},
    {"name": "msg_channel", "label": "频道监控", "type": "boolean",
     "help": "频道链接自动识别转存。"},
    {"name": "msg_max_points", "label": "单条资源上限", "type": "number",
     "min": 0, "max": 100000, "help": "0 = 仅免费资源。"},
    {"name": "msg_daily_points", "label": "每日积分上限", "type": "number",
     "min": 0, "max": 100000, "help": "机器人与频道共用，零点重置。"}
  ],
  "buttons": [
    {
      "action": "test",
      "label": "测试连接",
      "saveFirst": true
    },
    {
      "action": "checkin",
      "label": "立即签到",
      "saveFirst": true
    },
    {
      "action": "notify_test",
      "label": "通知测试",
      "saveFirst": true
    }
  ]
};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
let secretSaved = {};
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
// 来源文案按开关动态生成，不写死来源清单
function sourceText(v) {
  return v.auto_checkin ? '每日签到 · ' + (v.checkin_time || '00:05') + ' 北京时间' : '自动签到已关闭';
}
function updateSources(values) {
  const v = values || collect();
  $('#sp-sources').textContent = secretSaved.api_key ? sourceText(v) : '请在实用工具填写个人 Key';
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
    (r.on == null ? '<small>未知</small>' : r.on ? '' : '<small>关</small>') + '</span>').join('');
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
  if (f.type === 'password') {
    input = '<input type="password" id="f-' + f.name + '" autocomplete="new-password" spellcheck="false">';
  } else if (f.type === 'select' && f.options.length <= 3) {
    input = '<input type="hidden" id="f-' + f.name + '" value="' + esc(v == null ? '' : v) + '">' +
      '<div class="sp-seg" role="radiogroup" aria-label="' + esc(f.label) + '">' +
      f.options.map((o) => {
        const on = String(v) === String(o.value);
        return '<button type="button" class="sp-seg-btn' + (on ? ' active' : '') +
          '" data-seg="' + f.name + '" data-value="' + esc(o.value) +
          '" role="radio" aria-checked="' + (on ? 'true' : 'false') + '">' +
          esc(o.label) + '</button>';
      }).join('') + '</div>';
  } else if (f.type === 'select') {
    input = '<select id="f-' + f.name + '">' + f.options.map((o) =>
      '<option value="' + esc(o.value) + '"' + (String(v) === String(o.value) ? ' selected' : '') +
      '>' + esc(o.label) + '</option>').join('') + '</select>';
  } else {
    const attrs = f.type === 'number'
      ? ' min="' + f.min + '" max="' + f.max + '" step="1" inputmode="numeric"' : '';
    input = '<input type="' + (f.type === 'number' ? 'number' : 'text') + '" id="f-' + f.name +
      '"' + attrs + (f.placeholder ? ' placeholder="' + esc(f.placeholder) + '"' : '') +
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
// 响应缺少资源开关时，避免下次保存把未知值写成关闭。
function syncSourceFields(values) {
  for (const f of CONFIG.fields) {
    if (f.type !== 'boolean' || !f.name.startsWith('enable_')) continue;
    const el = $('#f-' + f.name);
    if (!el) continue;
    const unknown = typeof values[f.name] !== 'boolean';
    el.disabled = el.indeterminate = unknown;
    if (unknown) el.checked = false;
  }
}
function collect() {
  const out = {};
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el || el.indeterminate || f.type === 'password') continue;
    if (MSG_FIELDS.indexOf(f.name) >= 0 && !messageAvailable) continue;
    if (f.type === 'boolean') out[f.name] = el.checked;
    else if (f.type === 'number') out[f.name] = el.value === '' ? '' : Number(el.value);
    else out[f.name] = el.value;
  }
  return out;
}
function snapshot() { return JSON.stringify(collect()); }
function isDirty() {
  return baseline !== null && snapshot() !== baseline;
}
function fieldError(f) {
  const el = $('#f-' + f.name);
  if (!el || f.type === 'boolean') return '';
  if (MSG_FIELDS.indexOf(f.name) >= 0 && !messageAvailable) return '';
  const raw = el.value == null ? '' : String(el.value);
  if (f.required && !raw.trim()) return f.requiredMsg || (f.label + '必填，请先填写');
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
    const el = $('#f-' + f.name);
    if (el && el.type !== 'hidden') el.setAttribute('aria-invalid', show ? 'true' : 'false');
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

function renderKpis(kpis) {
  const el = $('#sp-kpis');
  if (!el || !kpis || !kpis.length) return;
  el.innerHTML = kpis.map((k) =>
    '<div class="sp-kpi' + (k.cls ? ' ' + esc(k.cls) : '') + '">' +
    '<div class="sp-kpi-label">' + esc(k.label) + '</div>' +
    '<div class="sp-kpi-value">' + esc(k.value) + '</div>' +
    (k.sub ? '<div class="sp-kpi-sub">' + esc(k.sub) + '</div>' : '') + '</div>').join('');
  el.hidden = false;
}
function renderChips(v) {
  const panel = $('#sp-res-panel'), el = $('#sp-resources');
  if (!panel || !el) return;
  const labels = [['enable_115', '115'], ['enable_guangya', '光鸭'], ['enable_123', '123'],
    ['enable_magnet', '磁力'], ['enable_ed2k', 'ED2K']];
  el.innerHTML = chips(labels.map(([n, label]) => ({ label, on: typeof v[n] === 'boolean' ? v[n] : null })));
  const targets = [];
  const disk = (n) => n === 'guangya' ? '光鸭' : n === '123' ? '123' : n === '115' ? '115' : '未知';
  if (v.enable_magnet === true) targets.push(['磁力', disk(v.ed2k_target)]);
  const ed2k = v.ed2k_offline_target;
  if (v.enable_ed2k === true) targets.push(['ED2K', disk(ed2k === '123' ? null : ed2k)]);
  routes(targets);
  panel.hidden = false;
}
function renderPill() {
  const el = $('#sp-key-pill');
  if (!el) return;
  const ok = !!secretSaved.api_key;
  el.textContent = ok ? 'Key 已保存' : 'Key 未填';
  el.className = 'sp-pill ' + (ok ? 'ok' : 'warn');
  el.hidden = false;
}
function renderStatus(lines, rows) {
  const panel = $('#sp-status-panel'), el = $('#sp-status');
  if (!el) return;
  lines = lines || [];
  let html = (rows || []).map((r) =>
    '<div class="sp-row"><span class="sp-dot' + (r.ok ? ' ok' : '') +
    '"></span><span class="sp-row-k">' + esc(r.label) + '</span>' +
    '<span class="sp-row-v">' + esc(r.value) + '</span></div>').join('');
  const warn = lines.filter((x) => x.indexOf('设置文件') === 0 || x.indexOf('冷静期') === 0);
  html += warn.map((x) => '<div class="sp-row warn">' + esc(x) + '</div>').join('');
  html += diagnostics(lines);
  el.innerHTML = html;
  if (panel) panel.hidden = !html;
  $('.sp-bot-hint').hidden = (rows || []).some((r) => r.label.includes('/juying') && r.ok);
}
function showResult(r) {
  const el = $('#sp-result');
  if (!r) { el.hidden = true; return; }
  let html = '';
  if (r.message) html += esc(r.message);
  if (r.link) html += (html ? '\n' : '') + '<a href="' + esc(r.link) +
    '" target="_blank" rel="noopener">打开链接</a>\n' + esc(r.link);
  if (r.records && r.records.length) {
    html += r.records.map((x) => '<div class="sp-rec"><div class="t">' + esc(x[0]) +
      '</div><b>' + esc(x[1]) + '</b> ' + esc(x[2]) + '<div>' + esc(x[3]) + '</div></div>').join('');
  }
  el.innerHTML = html; el.hidden = !html;
}
function applyValues(values) {
  // 刷新原地更新控件值，不重建 DOM：展开状态、滚动、焦点都不丢
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el || f.type === 'password' || !(f.name in values)) continue;
    if (f.type === 'boolean') el.checked = !!values[f.name];
    else if (f.type === 'select') selectSegment(f.name, String(values[f.name]), false);
    else if (root.activeElement !== el) el.value = values[f.name] == null ? '' : values[f.name];
  }
}
async function load(silent) {
  const refresh = !!(silent && formRendered);
  if (!silent) $('#sp-refresh').disabled = true;
  if (!refresh) { loaded = false; loadFailed = false; refreshSaveBar(); banner('正在加载设置…'); }
  try {
    const r = await call('get_settings');
    secretSaved = r.secret_saved || {};
    const keepDraft = formRendered && isDirty();
    if (!formRendered) {
      $('#sp-form').innerHTML = settingsHtml(r.values || {});
      formRendered = true;
    } else if (!keepDraft) {
      applyValues(r.values || {});
    }
    applyMessageState(r.message_settings);
    if (!keepDraft) {
      syncSourceFields(r.values || {});
      baseline = snapshot(); touched.clear(); attempted = false;
    }
    loaded = true; loadFailed = false;
    renderStatus(r.status, r.status_rows);
    renderKpis(r.kpis); renderChips(r.values || {}); renderPill();
    updateSources(r.values || {});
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
  secretSaved = r.secret_saved || secretSaved;
  applyMessageState(r.message_settings);
  if (r.values) { applyValues(r.values); syncSourceFields(r.values); }
  baseline = snapshot(); attempted = false;
  renderStatus(r.status, r.status_rows); renderKpis(r.kpis); renderChips(r.values || {}); renderPill();
  updateSources();
  banner(r.message || '设置已保存', 'ok', true);
  refreshSaveBar();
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
$('#sp-btns').classList.add('sp-savebar');
$('#sp-save').addEventListener('click', async (ev) => {
  busy(ev.currentTarget, true);
  try { await save(); }
  catch (e) {
    if (!e.isValidation) banner('保存失败：' + ((e && e.message) || e), 'err');
  } finally { busy(ev.currentTarget, false); }
});
CONFIG.buttons.forEach((b) => {
  const btn = document.createElement('button');
  btn.type = 'button'; btn.className = 'sp-btn' + (b.primary ? ' primary' : '');
  btn.dataset.action = b.action;
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    if (b.confirm && !confirm(b.confirm)) return;
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst && isDirty()) await save();
      await load(true); // 静默刷新已保存/未填，展开不折叠不闪
      if (!secretSaved.api_key) {
        banner('请先在实用工具填写聚影 API Key 并保存。', 'err');
        return;
      }
      if (b.saveFirst && isDirty()) {
        banner('设置又有改动，请保存后再执行。');
        return;
      }
      const r = await call(b.action, collect());
      showResult(r);
      if (r && r.status) renderStatus(r.status, r.status_rows);
      if (r && r.kpis) renderKpis(r.kpis);
      banner((r && r.message) || '完成', 'ok');
      if (b.reload || b.action === 'checkin' || b.action === 'test') await load(true);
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
