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
// 本体会为每次忙响应弹提示，拉开读取间隔，避免短时间叠加。
const READ_DELAYS = [5000, 12000, 25000];
function call(action, payload, onWait) {
  const delays = READ_ACTIONS.has(action) ? READ_DELAYS : [5000];
  const run = async () => {
    for (let i = 0; ; i++) {
      try {
        const result = await TTD.call(action, payload);
        if (result && (result.error_code === 'PLUGIN_BUSY' || result.code === 'PLUGIN_BUSY')) {
          throw Object.assign(new Error('正在运行'), {code:'PLUGIN_BUSY'});
        }
        if (result && (result.error || result.error_code)) {
          throw Object.assign(new Error(result.error || result.message || result.error_code),
            {code: result.error_code || 'ACTION_FAILED'});
        }
        return result;
      }
      catch (e) {
        const msg = String((e && e.message) || e || '');
        if (isBusyRetry(action, e, msg) && i < delays.length) {
          if (onWait) onWait(delays[i]);
          await new Promise((r) => setTimeout(r, delays[i]));
          continue;
        }
        const code = errCodeOf(e, msg);
        if (!READ_ACTIONS.has(action)
            && (code === 'PLUGIN_TIMEOUT'
              || (!code && /timeout|timed out|超时/i.test(msg)))) {
          throw new Error('请求超时，结果可能已提交，请刷新核实，不要重复操作');
        }
        if (code === 'PLUGIN_BUSY' || (!code && BUSY_TEXT_RE.test(msg))) {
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
let ready = false, loading = false, acting = false;
function cacheOverview(values) {
  if (!TTD.setState) return;
  // 仅缓存开关与时间配置，不写令牌、监控目录或历史。
  const overview = {};
  for (const f of CONFIG.fields) {
    if (f.type === 'boolean' || f.type === 'number') overview[f.name] = values[f.name];
  }
  Promise.resolve().then(() => TTD.setState({overview, at: Date.now()})).catch(() => {});
}
// 展示不需要运行插件。未知值不推断为关闭，快照不进入可提交表单。
function preview(state) {
  const values = state?.overview || {};
  const rows = CONFIG.fields.filter(f => f.type === 'boolean').map(f => {
    const value = values[f.name];
    const label = value === true ? '已开启' : value === false ? '已关闭' : '待同步';
    return '<div class="sp-field sp-switch sp-preview"><div><b>' + esc(f.label) + '</b>' +
      (f.help ? '<div class="help">' + esc(f.help) + '</div>' : '') + '</div>' +
      '<span class="sp-pill' + (value === true ? ' ok' : '') + '">' + label + '</span></div>';
  });
  if (state) {
    const lines = ['只读快照 · ' + new Date(state.at).toLocaleString()];
    if (Number.isFinite(values.interval_minutes) && Number.isFinite(values.backup_retention_days)) {
      lines.push('检查间隔 ' + values.interval_minutes + ' 分钟 · 备份保留 ' +
        values.backup_retention_days + ' 天');
    }
    renderStatus(lines);
  }
  $('#sp-form').innerHTML = rows.join('');
  $('#sp-form').hidden = false;
}
async function showOverview() {
  preview(null);
  if (!TTD.getState) return;
  try {
    const state = await TTD.getState();
    if (!ready && state?.overview && Number.isFinite(state.at)) preview(state);
  } catch (_) { /* 没有快照时保留设置说明 */ }
}
function offerSettings() {
  $('#sp-native').hidden = typeof TTD.openSettings !== 'function';
}
$('#sp-native').addEventListener('click', async () => {
  try { await TTD.openSettings(); }
  catch (_) { if (!ready) banner('请用右上角齿轮打开本体设置。', 'wait'); }
});
function renderSettings(r) {
    if (!r?.values || !CONFIG.fields.every(f => Object.prototype.hasOwnProperty.call(r.values, f.name))) {
      throw new Error('未读到完整设置，请稍后重试');
    }
    const values = r.values, saved = r.secret_saved || {};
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
    $('#sp-form').hidden = false;
    cacheOverview(values);
}
async function load() {
  if (loading || acting || ready) return;
  loading = true;
  busy(null, true);
  $('#sp-retry').hidden = true;
  banner('正在同步设置，读取后可编辑。', 'wait');
  try {
    const r = await call('get_settings', {}, ms => {
      offerSettings();
      banner('守门任务进行中，' + ms / 1000 + ' 秒后自动读取最新设置。', 'wait');
    });
    renderSettings(r);
    ready = true;
    $('#sp-native').hidden = true;
    $('#sp-btns').hidden = false;
    banner('');
  } catch (e) {
    banner(e.message || '暂时无法读取设置，请稍后重试', 'err');
    offerSettings();
    $('#sp-retry').hidden = false;
  } finally {
    loading = false;
    busy(null, false);
  }
}
$('#sp-retry').addEventListener('click', load);
async function save() {
  const r = await call('save_settings', collect());
  renderSettings(r);
  banner(r.message || '设置已保存', 'ok');
  return r;
}
function busy(btn, on) {
  acting = on;
  $('#sp-form').inert = ready && on;
  $('#sp-btns').querySelectorAll('.sp-btn').forEach((b) => { b.disabled = on || !ready; });
  if (btn && on) {
    btn.dataset.old = btn.textContent;
    btn.textContent = '处理中…';
  }
  if (btn && !on && btn.dataset.old) btn.textContent = btn.dataset.old;
}
$('#sp-save').addEventListener('click', async (ev) => {
  if (!ready || acting) return;
  const btn = ev.currentTarget;
  busy(btn, true);
  try { await save(); }
  catch (e) { banner('保存失败：' + ((e && e.message) || e), 'err'); }
  busy(btn, false);
});
CONFIG.buttons.forEach((b) => {
  const btn = document.createElement('button');
  btn.type = 'button'; btn.className = 'sp-btn' + (b.primary ? ' primary' : '');
  btn.textContent = b.label;
  btn.addEventListener('click', async () => {
    if (!ready || acting) return;
    if (b.confirm && !confirm(b.confirm)) return;
    busy(btn, true); banner(''); showResult(null);
    try {
      if (b.saveFirst) await save();
      const r = await call(b.action, collect());
      showResult(r);
      if (r && r.status) renderStatus(r.status);
      banner((r && r.message) || '完成', 'ok');
    } catch (e) { banner('失败：' + ((e && e.message) || e), 'err'); }
    busy(btn, false);
  });
  $('#sp-btns').appendChild(btn);
});
showOverview();
load();
