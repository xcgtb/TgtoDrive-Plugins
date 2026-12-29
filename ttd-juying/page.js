'use strict';
const CONFIG = {
  "fields": [
    {
      "name": "api_key",
      "label": "聚影 API Key（X-API-Key）",
      "type": "password",
      "help": "个人首页验证邮箱后查看，只存本机。",
      "secret": true,
      "required": true,
      "clearable": true,
      "requiredMsg": "请先填写聚影 API Key"
    },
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
      "name": "enable_magnet",
      "label": "磁力资源",
      "type": "boolean",
      "help": "离线到下方目标网盘。"
    },
    {
      "name": "enable_ed2k",
      "label": "ED2K 资源",
      "type": "boolean",
      "help": "离线到下方目标网盘。"
    },
    {
      "name": "ed2k_target",
      "label": "离线目标网盘",
      "type": "select",
      "help": "磁力/ED2K 离线到这里。",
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
      "help": "签到后机器人推送，需下方令牌。"
    },
    {
      "name": "ttd_token",
      "label": "TTD OpenAPI 令牌（可选）",
      "type": "password",
      "help": "仅签到通知用。",
      "secret": true,
      "clearable": true
    }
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
const touched = new Set();
function call(action, payload) {
  const run = async () => {
    for (let i = 0; ; i++) {
      try { return await TTD.call(action, payload); }
      catch (e) {
        const msg = String((e && e.message) || e || '');
        if (/正在处理其他操作|稍后重试|busy/i.test(msg) && i < 20) {
          await new Promise((r) => setTimeout(r, 1500)); continue;
        }
        if (/正在处理其他操作/.test(msg)) throw new Error('上一项还在处理中，请稍等几秒再试');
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
function secretPlaceholder(f) {
  return secretSaved[f.name] ? '已保存，留空不改'
    : (f.required ? '必填，未填写' : '未填写');
}
function fieldHtml(f, values, saved) {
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
  } else if (f.type === 'select') {
    input = '<select id="f-' + f.name + '">' + f.options.map((o) =>
      '<option value="' + esc(o.value) + '"' + (String(v) === String(o.value) ? ' selected' : '') +
      '>' + esc(o.label) + '</option>').join('') + '</select>';
  } else if (f.secret) {
    input = '<div class="sp-pw"><input type="password" id="f-' + f.name +
      '" autocomplete="off" placeholder="' + secretPlaceholder(f) + '">' +
      '<button type="button" class="sp-eye" data-eye="' + f.name +
      '" aria-pressed="false" aria-label="显示或隐藏' + esc(f.label) + '">显示</button></div>' +
      ((f.clearable || !f.required)
        ? '<div class="sp-clear-row" data-clear-row="' + f.name + '"' +
          (saved[f.name] ? '' : ' hidden') +
          '><label class="sp-clear"><input type="checkbox" id="c-' + f.name +
          '"><span class="sp-clear-track"><span class="sp-clear-thumb"></span></span>' +
          '<span>清除已保存</span></label></div>'
        : '');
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
function collect() {
  const out = {};
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el) continue;
    if (f.type === 'boolean') out[f.name] = el.checked;
    else if (f.type === 'number') out[f.name] = el.value === '' ? '' : Number(el.value);
    else out[f.name] = el.value;
    const c = $('#c-' + f.name);
    if (c && c.checked) out['clear_' + f.name] = true;
  }
  return out;
}
function snapshot() { return JSON.stringify(collect()); }
function isDirty() { return baseline !== null && snapshot() !== baseline; }
function fieldError(f) {
  const el = $('#f-' + f.name);
  if (!el || f.type === 'boolean') return '';
  const raw = el.value == null ? '' : String(el.value);
  if (f.secret) {
    return (f.required && !raw.trim() && !secretSaved[f.name])
      ? (f.requiredMsg || (f.label + '必填，请先填写')) : '';
  }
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
  const c = $('#c-' + name);
  let el = (c && c.checked) ? c : $('#f-' + name);
  if (el && el.type === 'hidden') el = root.querySelector('[data-seg="' + name + '"]');
  if (!el) return;
  try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) { /* 忽略 */ }
  el.focus({ preventScroll: true });
}
function validate(focus) {
  if (focus) attempted = true;
  renderErrors();
  const err = firstError();
  if (err && focus) { focusField(err.name); refreshSaveBar(); }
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
  hint.textContent = hintText;
  hint.className = 'sp-save-hint' + hintCls;
}
function renderStatus(lines) {
  const el = $('#sp-status');
  if (!lines || !lines.length) { el.hidden = true; return; }
  el.innerHTML = lines.map((s) => '<div>' + esc(s) + '</div>').join('');
  el.hidden = false;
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
async function load() {
  loaded = false; loadFailed = false; refreshSaveBar();
  banner('正在加载设置…');
  try {
    const r = await call('get_settings');
    secretSaved = r.secret_saved || {};
    $('#sp-form').innerHTML = CONFIG.fields.map((f) =>
      fieldHtml(f, r.values || {}, secretSaved)).join('');
    baseline = snapshot(); touched.clear(); attempted = false; loaded = true;
    renderStatus(r.status);
    banner('');
    refreshSaveBar();
  } catch (e) {
    loadFailed = true; refreshSaveBar();
    banner('加载失败：' + ((e && e.message) || e), 'err');
  }
}
function normalizeSecrets() {
  for (const f of CONFIG.fields) {
    if (!f.secret) continue;
    const el = $('#f-' + f.name);
    if (!el) continue;
    el.value = ''; el.type = 'password'; el.disabled = false;
    el.placeholder = secretPlaceholder(f);
    const eye = root.querySelector('[data-eye="' + f.name + '"]');
    if (eye) { eye.textContent = '显示'; eye.setAttribute('aria-pressed', 'false'); }
    const row = root.querySelector('[data-clear-row="' + f.name + '"]');
    if (row) {
      row.hidden = !(secretSaved[f.name] && (f.clearable || !f.required));
      const c = $('#c-' + f.name);
      if (c) c.checked = false;
    }
  }
}
async function save() {
  const err = validate(true);
  if (err) {
    const e = new Error(err.msg); e.isValidation = true; throw e;
  }
  const r = await call('save_settings', collect());
  secretSaved = r.secret_saved || secretSaved;
  normalizeSecrets();
  baseline = snapshot(); attempted = false;
  renderStatus(r.status);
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
  if (ev.target.id && ev.target.id.indexOf('c-') === 0) {
    const el = $('#f-' + ev.target.id.slice(2));
    if (el) el.disabled = ev.target.checked;
  }
  refreshSaveBar();
}
form.addEventListener('input', onFieldEvent);
form.addEventListener('change', onFieldEvent);
form.addEventListener('focusout', onFieldEvent);
form.addEventListener('click', (ev) => {
  const eye = ev.target.closest && ev.target.closest('[data-eye]');
  if (eye) {
    const el = $('#f-' + eye.dataset.eye);
    if (el) {
      const show = el.type === 'password';
      el.type = show ? 'text' : 'password';
      eye.textContent = show ? '隐藏' : '显示';
      eye.setAttribute('aria-pressed', show ? 'true' : 'false');
    }
    return;
  }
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
const timer = root.querySelector('.sp-timer');
if (timer) timer.innerHTML = '<b>定时签到</b> · 自动心跳每 5 分钟，不用建定时计划。';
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
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    if (b.confirm && !confirm(b.confirm)) return;
    const payload = collect();
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst) await save();
      const r = await call(b.action, payload);
      showResult(r);
      if (r && r.status) renderStatus(r.status);
      banner((r && r.message) || '完成', 'ok');
      if (b.reload) await load();
    } catch (e) {
      if (!e.isValidation) banner('失败：' + ((e && e.message) || e), 'err');
    } finally { busy(btn, false); }
  });
  $('#sp-btns').appendChild(btn);
});
refreshSaveBar();
load();
