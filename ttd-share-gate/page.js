'use strict';
const CONFIG = {"fields": [{"name": "enabled", "label": "启用守门", "type": "boolean"}, {"name": "check_completeness", "label": "检查完整性", "type": "boolean", "help": "集齐才放行；关：有视频直放。"}, {"name": "cleanup_enabled", "label": "启用清理", "type": "boolean", "help": "清理本地 STRM、字幕和旧引用。开启自有优先及画质洗版时，已确认冗余的目录会移入 115 回收站。"}, {"name": "self_share_priority", "label": "自有分享优先", "type": "boolean", "help": "只认自有集齐，第三方全集也生成自有。"}, {"name": "quality_wash", "label": "画质洗版放行", "type": "boolean", "help": "已集齐但新版画质明显更好时整季/整部洗版替换。"}, {"name": "staging_folder_id", "label": "监控目录", "type": "text", "once": true, "help": "真目录，如 影视媒体库/剧集；根目录不整体移动。"}, {"name": "interval_minutes", "label": "检查间隔（分钟）", "type": "number", "once": true, "help": "默认 30；手动立即检查不受限。"}, {"name": "backup_retention_days", "label": "旧strm备份保留（天）", "type": "number", "once": true, "help": "超期自动删；0 不清理。"}], "buttons": [{"action": "run_now", "label": "立即检查", "primary": true, "saveFirst": true}, {"action": "records", "label": "查看记录"}]};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
let chain = Promise.resolve();
let onceOpen = false;
try { onceOpen = sessionStorage.getItem('ttd-share-gate-once') === '1'; } catch (e) {}
// 读动作可安全重试；写动作只在明确 PLUGIN_BUSY（未执行）时重试，
// busy 文案/超时结果不明不盲重发，防重复提交。
const READ_ACTIONS = new Set(['get_settings', 'records']);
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
function banner(msg, cls) {
  const el = $('#sp-banner');
  el.hidden = !msg; el.textContent = msg || '';
  el.className = 'sp-banner' + (cls ? ' ' + cls : '');
}
function fieldHtml(f, values) {
  const v = values[f.name];
  if (f.type === 'boolean') {
    return '<div class="sp-field sp-switch"><div><label>' + esc(f.label) + '</label>' +
      (f.help ? '<div class="help">' + esc(f.help) + '</div>' : '') + '</div>' +
      '<label class="sp-toggle"><input type="checkbox" id="f-' + f.name + '"' +
      (v ? ' checked' : '') + '><span class="sp-track"><span class="sp-thumb"></span></span></label></div>';
  }
  let input;
  if (f.type === 'select') {
    input = '<select id="f-' + f.name + '">' + f.options.map((o) =>
      '<option value="' + esc(o.value) + '"' + (String(v) === String(o.value) ? ' selected' : '') +
      '>' + esc(o.label) + '</option>').join('') + '</select>';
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
    const values = r.values || {}, saved = r.secret_saved || {};
    const main = CONFIG.fields.filter((f) => !f.once);
    const once = CONFIG.fields.filter((f) => f.once);
    const open = onceOpen || !String(values.staging_folder_id || '').trim();
    $('#sp-form').innerHTML =
      '<div class="sp-field sp-token"><label>OpenAPI令牌</label><div>' +
      '<span class="sp-pill' + (saved.token ? ' ok' : '') + '">' +
      (saved.token ? '已保存' : '未填') + '</span>' +
      '<span class="help">只在实用工具填，侧栏不改。</span></div></div>' +
      main.map((f) => fieldHtml(f, values)).join('') +
      '<details class="sp-once" id="sp-once"' + (open ? ' open' : '') +
      '><summary>一次性配置（监控目录/间隔/备份）</summary>' +
      once.map((f) => fieldHtml(f, values)).join('') + '</details>';
    const det = $('#sp-once');
    det.addEventListener('toggle', () => {
      onceOpen = det.open;
      try { sessionStorage.setItem('ttd-share-gate-once', onceOpen ? '1' : '0'); } catch (e) {}
    });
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
