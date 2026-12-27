'use strict';
const CONFIG = {"fields": [{"name": "provider", "label": "网盘类型", "type": "select", "options": [{"label": "115 网盘", "value": "115"}, {"label": "123 云盘", "value": "123"}, {"label": "光鸭云盘", "value": "guangya"}]}, {"name": "only", "label": "只同步这个目录（可留空）", "type": "text", "help": "空=全部组，填关键词只同步匹配组。"}, {"name": "token", "label": "OpenAPI 令牌（必填）", "type": "password", "help": "必填。实用工具 → OpenAPI 创建后填这里。", "secret": true, "required": true}, {"name": "wait_seconds", "label": "等待同网盘任务结束上限（秒）", "type": "number", "help": "整轮共用：同网盘有任务时最多等几秒，0=不等待，上限420。"}], "buttons": [{"action": "run_now", "label": "立即同步", "primary": true, "saveFirst": true}]};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
let lastSaved = {};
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
function banner(msg, cls) {
  const el = $('#sp-banner');
  el.hidden = !msg; el.textContent = msg || '';
  el.className = 'sp-banner' + (cls ? ' ' + cls : '');
}
function fieldHtml(f, values, saved) {
  const v = values[f.name];
  if (f.type === 'boolean') {
    return '<div class="sp-field sp-switch"><div><label>' + esc(f.label) + '</label>' +
      (f.help ? '<div class="help">' + esc(f.help) + '</div>' : '') + '</div>' +
      '<input type="checkbox" id="f-' + f.name + '"' + (v ? ' checked' : '') + '></div>';
  }
  let input;
  if (f.type === 'select') {
    input = '<select id="f-' + f.name + '">' + f.options.map((o) =>
      '<option value="' + esc(o.value) + '"' + (String(v) === String(o.value) ? ' selected' : '') +
      '>' + esc(o.label) + '</option>').join('') + '</select>';
  } else if (f.secret) {
    input = '<input type="password" id="f-' + f.name + '" autocomplete="off" placeholder="' +
      (saved[f.name] ? '已保存，填新令牌可更换' : '必填，未填写') + '">' +
      (saved[f.name] && !f.required ? '<label class="sp-clear"><input type="checkbox" id="c-' + f.name +
        '">清除已保存的值</label>' : '');
  } else {
    input = '<input type="' + (f.type === 'number' ? 'number' : 'text') + '" id="f-' + f.name +
      '" value="' + esc(v == null ? '' : v) + '">';
  }
  return '<div class="sp-field"><label>' + esc(f.label) + '</label>' + input +
    (f.help ? '<div class="help">' + esc(f.help) + '</div>' : '') + '</div>';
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
  banner('正在加载设置…');
  try {
    const r = await call('get_settings');
    lastSaved = r.secret_saved || {};
    $('#sp-form').innerHTML = CONFIG.fields.map((f) =>
      fieldHtml(f, r.values || {}, r.secret_saved || {})).join('');
    renderStatus(r.status);
    banner('');
  } catch (e) { banner('加载失败：' + ((e && e.message) || e), 'err'); }
}
async function save() {
  const payload = collect();
  for (const f of CONFIG.fields) {
    if (f.required && !String(payload[f.name] || '').trim() && !lastSaved[f.name]) {
      throw new Error(f.label + '，请先填写');
    }
  }
  const r = await call('save_settings', payload);
  lastSaved = r.secret_saved || lastSaved;
  renderStatus(r.status);
  banner(r.message || '设置已保存', 'ok');
  return r;
}
function busy(btn, on) {
  root.querySelectorAll('.sp-btn').forEach((b) => { b.disabled = on; });
  if (btn && on) btn.dataset.old = btn.textContent, btn.textContent = '处理中…';
  if (btn && !on && btn.dataset.old) btn.textContent = btn.dataset.old;
}
$('#sp-save').addEventListener('click', async (ev) => {
  busy(ev.currentTarget, true);
  try { await save(); await load(); banner('设置已保存', 'ok'); }
  catch (e) { banner('保存失败：' + ((e && e.message) || e), 'err'); }
  busy(ev.currentTarget, false);
});
CONFIG.buttons.forEach((b) => {
  const btn = document.createElement('button');
  btn.type = 'button'; btn.className = 'sp-btn' + (b.primary ? ' primary' : '');
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    if (b.confirm && !confirm(b.confirm)) return;
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst) await save();
      const r = await call(b.action, collect());
      showResult(r);
      if (r && r.status) renderStatus(r.status);
      banner((r && r.message) || '完成', 'ok');
      if (b.reload) await load();
    } catch (e) { banner('失败：' + ((e && e.message) || e), 'err'); }
    busy(btn, false);
  });
  $('#sp-btns').appendChild(btn);
});
load();
