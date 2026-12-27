'use strict';
const CONFIG = {"fields": [{"name": "auth_code", "label": "授权码（手动兜底）", "type": "password", "help": "内网兜底：生成链接授权后粘完整跳转链接，再点完成授权。", "secret": true}, {"name": "enable_115", "label": "启用 115 资源", "type": "boolean"}, {"name": "enable_guangya", "label": "启用光鸭资源", "type": "boolean"}, {"name": "enable_ed2k", "label": "启用 ED2K 资源", "type": "boolean", "help": "解锁后离线到目标网盘。"}, {"name": "enable_magnet", "label": "启用磁力资源", "type": "boolean", "help": "解锁后离线到目标网盘。"}, {"name": "ed2k_target", "label": "ED2K/磁力 离线到", "type": "select", "help": "探索/转发离线到的网盘。", "options": [{"label": "115", "value": "115"}, {"label": "光鸭", "value": "guangya"}]}, {"name": "auto_checkin", "label": "每日自动签到", "type": "boolean", "help": "到签到时间自动签，没建心跳时用插件顺带补签。"}, {"name": "checkin_mode", "label": "签到方式", "type": "select", "help": "普通稳得积分，赌狗随机倍数可能扣分。", "options": [{"label": "普通签到（稳得积分）", "value": "normal"}, {"label": "赌狗签到（可能扣分）", "value": "gamble"}]}, {"name": "checkin_time", "label": "签到时间（北京时间）", "type": "text", "help": "HH:MM，心跳计划 */5 * * * *。"}, {"name": "notify_checkin", "label": "签到机器人通知", "type": "boolean", "help": "签到后机器人推送，需填下方令牌。"}, {"name": "ttd_token", "label": "TTD OpenAPI 令牌（仅签到通知用，可选）", "type": "password", "help": "仅签到通知用，勿分享。", "secret": true}], "buttons": [{"action": "authorize", "label": "① 生成授权链接"}, {"action": "exchange", "label": "② 完成授权", "reload": true}, {"action": "test", "label": "测试连接", "saveFirst": true}, {"action": "checkin", "label": "立即签到", "saveFirst": true}, {"action": "notify_test", "label": "通知测试", "saveFirst": true}]};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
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
      (saved[f.name] ? '已保存，留空不改' : '未填写') + '">' +
      (saved[f.name] ? '<label class="sp-clear"><input type="checkbox" id="c-' + f.name +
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
    $('#sp-form').innerHTML = CONFIG.fields.map((f) =>
      fieldHtml(f, r.values || {}, r.secret_saved || {})).join('');
    renderStatus(r.status);
    banner('');
  } catch (e) { banner('加载失败：' + ((e && e.message) || e), 'err'); }
}
async function save() {
  const r = await call('save_settings', collect());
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

$('#sp-copy-cron').addEventListener('click', async (ev) => {
  const btn = ev.currentTarget;
  try { await navigator.clipboard.writeText('*/5 * * * *'); }
  catch (e) {
    const t = document.createElement('textarea');
    t.value = '*/5 * * * *'; document.body.appendChild(t);
    t.select(); document.execCommand('copy'); t.remove();
  }
  btn.textContent = '已复制 ✓';
  setTimeout(() => { btn.textContent = '复制'; }, 2000);
});
