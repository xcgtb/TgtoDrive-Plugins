'use strict';
const CONFIG = {"fields": [{"name": "action", "label": "运行动作", "type": "select", "help": "保存保持「定时守门检查」，心跳每 5 分钟按间隔跑；立即检查点侧栏按钮。", "options": [{"label": "手动守门检查（立即）", "value": "check"}, {"label": "定时守门检查（按间隔）", "value": "scheduled"}, {"label": "查看守门记录", "value": "status"}]}, {"name": "token", "label": "OpenAPI令牌（必填）", "type": "password", "help": "实用工具 → OpenAPI 创建。", "secret": true}, {"name": "staging_folder_id", "label": "监控目录（真目录，只填这一个）", "type": "text", "help": "填真目录 ID 或路径，如 影视媒体库/剧集。"}, {"name": "target_folder_id", "label": "本体中转目录（自动读取，勿填）", "type": "text", "help": "勿填，插件自动读本体中转空目录。"}, {"name": "interval_minutes", "label": "检查间隔（分钟）", "type": "number", "help": "心跳/定时检查最小间隔，手动立即检查不受限。"}, {"name": "enabled", "label": "启用守门", "type": "boolean"}, {"name": "check_completeness", "label": "检查完整性", "type": "boolean", "help": "开：按季集齐才放行；关：有视频直放。"}, {"name": "cleanup_enabled", "label": "启用清理", "type": "boolean", "help": "含本地普通STRM/字幕/附属与第三方旧引用；关则不清理。"}, {"name": "self_share_priority", "label": "自有分享优先", "type": "boolean", "help": "开：只认自有集齐，第三方全集也生成自有换旧引用，自有全集并存旧引用备份移出；关：全集就跳过。"}, {"name": "backup_retention_days", "label": "旧strm备份保留（天）", "type": "number", "help": "自有优先旧strm备份保留天数，超期自动删；0不清理。"}, {"name": "cleanup_delay_minutes", "label": "无视频无变化清理（分钟）", "type": "number", "help": "无视频且无变化满此分钟才删。"}, {"name": "local_strm_root", "label": "本地普通strm库路径（可空）", "type": "text", "help": "留空按本体映射自动找。"}, {"name": "dry_run", "label": "演练模式（只判断不移动不删除）", "type": "boolean"}, {"name": "single_item_mode", "label": "监控目录是单个片目（整体移动）", "type": "boolean", "help": "监控目录本身就是单个片目时才开；不开则根目录永不整体移动，散装视频按文件识别。"}, {"name": "emby_url", "label": "Emby地址", "type": "text", "help": "留空读本体已配地址。"}, {"name": "emby_api_key", "label": "Emby API密钥（可空）", "type": "password", "help": "留空读本体已配密钥，勿分享。", "secret": true}, {"name": "emby_path_prefix", "label": "Emby侧strm根路径", "type": "text", "help": "留空读本体路径映射。"}, {"name": "emby_host_prefix", "label": "本机strm根路径（可空）", "type": "text", "help": "留空自动认。"}], "buttons": [{"action": "run_now", "label": "立即检查", "primary": true, "saveFirst": true}, {"action": "records", "label": "查看记录"}]};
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
