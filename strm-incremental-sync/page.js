'use strict';
const CONFIG = {
  "fields": [
    {
      "name": "provider",
      "label": "网盘类型",
      "type": "select",
      "options": [
        {
          "label": "115",
          "value": "115"
        },
        {
          "label": "123",
          "value": "123"
        },
        {
          "label": "光鸭",
          "value": "guangya"
        }
      ]
    },
    {
      "name": "only",
      "label": "只同步目录（可留空）",
      "type": "text",
      "help": "空=全部，填关键词只同步匹配组。"
    },
    {
      "name": "wait_seconds",
      "label": "等待上限（秒）",
      "type": "number",
      "help": "同网盘任务最多等几秒，0=不等待。",
      "min": 0,
      "max": 420
    }
  ],
  "buttons": [
    {
      "action": "run_now",
      "label": "立即同步",
      "primary": true,
      "saveFirst": true
    }
  ]
};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
let tokenSaved = false;
let configOpen = false;
let lastLoadKey = null;
let baseline = null;
let loaded = false;
let loadFailed = false;
let busyFlag = false;
let busyBtn = null;
let attempted = false;
let bannerTimer = null;
const touched = new Set();
// 读动作可安全重试；写动作只在明确 PLUGIN_BUSY（未执行）时重试，
// busy 文案/超时结果不明不盲重发，防重复提交。
const READ_ACTIONS = new Set(['get_settings']);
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
function collect() {
  const out = {};
  for (const f of CONFIG.fields) {
    const el = $('#f-' + f.name);
    if (!el) continue;
    if (f.type === 'boolean') out[f.name] = el.checked;
    else if (f.type === 'number') out[f.name] = el.value === '' ? '' : Number(el.value);
    else out[f.name] = el.value;
  }
  return out;
}
function snapshot() { return JSON.stringify(collect()); }
function isDirty() { return baseline !== null && snapshot() !== baseline; }
function fieldError(f) {
  const el = $('#f-' + f.name);
  if (!el || f.type === 'boolean') return '';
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
  const cfgEl = $('#sp-config');
  if (cfgEl) { cfgEl.open = true; configOpen = true; }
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
  // 加载未完成/失败时「立即同步」不可点，避免误报令牌未填
  root.querySelectorAll('.sp-action').forEach((b) => {
    if (b !== busyBtn) b.disabled = busyFlag || !loaded || loadFailed;
  });
}
function providerLabel(value) {
  const f = CONFIG.fields.find((x) => x.name === 'provider');
  const opt = f && (f.options || []).find((o) => String(o.value) === String(value));
  return opt ? opt.label : (value || '115');
}
function tileHtml(label, value, cls, sub) {
  return '<div class="sp-tile"><span class="sp-tile-label">' + esc(label) +
    '</span><span class="sp-tile-value' + (cls ? ' ' + cls : '') + '" title="' +
    esc(value) + '">' + esc(value) + '</span>' +
    (sub ? '<span class="sp-tile-sub">' + esc(sub) + '</span>' : '') + '</div>';
}
function renderStatus() {
  const el = $('#sp-status');
  if (!el) return;
  const cur = $('#f-provider');
  const provider = cur ? cur.value : '115';
  const onlyEl = $('#f-only');
  const only = onlyEl ? String(onlyEl.value || '').trim() : '';
  const waitEl = $('#f-wait_seconds');
  const waitRaw = waitEl ? String(waitEl.value || '').trim() : '';
  const waitText = waitRaw === '' ? '—'
    : (Number(waitRaw) === 0 ? '不等待' : waitRaw + ' 秒');
  el.innerHTML =
    tileHtml('网盘', providerLabel(provider)) +
    tileHtml('同步范围', only ? '含「' + only + '」' : '全部已保存组',
      '', only ? '只同步匹配组' : '不填目录关键词') +
    tileHtml('等待上限', waitText, '', '同网盘任务冲突时') +
    tileHtml('OpenAPI 令牌', tokenSaved ? '已保存 ✓' : '未填 ✗',
      tokenSaved ? 'ok' : 'warn',
      tokenSaved ? '在实用工具配置' : '到实用工具填写');
  const summary = $('#sp-config-summary');
  if (summary) summary.textContent = providerLabel(provider) + ' · ' +
    (only ? '含「' + only + '」' : '全部组') + ' · 等待 ' + waitText +
    '，令牌在实用工具填';
  const note = $('#sp-scope-note');
  if (note) {
    const dirty = loaded && isDirty();
    note.textContent = dirty ? '有未保存改动，保存后生效'
      : (tokenSaved ? '就绪，可立即同步' : '填好令牌后可同步');
    note.className = 'sp-scope-note' + (dirty ? ' dirty' : '');
  }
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
  el.innerHTML = html
    ? '<div class="sp-result-title">同步结果</div>' + html : '';
  el.hidden = !html;
}
async function load() {
  const first = !loaded;
  if (first) { refreshSaveBar(); banner('正在加载设置…'); }
  try {
    const r = await call('get_settings');
    tokenSaved = !!r.token_saved;
    const key = JSON.stringify([r.values || {}, tokenSaved]);
    if (!first && key === lastLoadKey) { renderStatus(); return; }
    if (!first && isDirty()) { renderStatus(); return; }
    lastLoadKey = key;
    const cfgEl = $('#sp-config');
    if (cfgEl) configOpen = cfgEl.open;
    $('#sp-form').innerHTML = CONFIG.fields.map((f) =>
      fieldHtml(f, r.values || {})).join('');
    if (cfgEl) cfgEl.open = configOpen;
    baseline = snapshot(); touched.clear(); attempted = false; loaded = true;
    loadFailed = false;
    renderStatus();
    banner('');
    refreshSaveBar();
  } catch (e) {
    if (first) {
      loadFailed = true; refreshSaveBar();
      banner('加载失败：' + ((e && e.message) || e), 'err');
    }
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
  tokenSaved = !!r.token_saved;
  lastLoadKey = JSON.stringify([r.values || {}, tokenSaved]);
  baseline = snapshot(); attempted = false;
  renderStatus();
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
  renderStatus();
  refreshSaveBar();
}
const form = $('#sp-form');
function onFieldEvent(ev) {
  const wrap = ev.target.closest && ev.target.closest('[data-field]');
  if (wrap) touched.add(wrap.dataset.field);
  if (loaded) renderStatus();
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
const cfgDetails = $('#sp-config');
if (cfgDetails) cfgDetails.addEventListener('toggle', () => {
  configOpen = cfgDetails.open;
});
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
  btn.type = 'button';
  btn.className = 'sp-btn sp-action' + (b.primary ? ' primary' : '');
  btn.disabled = true;
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    if (b.confirm && !confirm(b.confirm)) return;
    if (!tokenSaved) {
      banner('OpenAPI 令牌未填：请到实用工具填写保存。', 'err');
      return;
    }
    const payload = collect();
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst) await save();
      if (b.saveFirst && isDirty()) {
        banner('设置又有改动，请保存后再执行。');
        return;
      }
      const r = await call(b.action, payload);
      showResult(r);
      if (r && typeof r.token_saved === 'boolean') tokenSaved = r.token_saved;
      renderStatus();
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
