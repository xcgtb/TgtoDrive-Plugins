'use strict';
const CONFIG = {"fields": [], "buttons": []};
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
function banner(msg, cls) {
  const el = $('#sp-banner');
  el.hidden = !msg; el.textContent = msg || '';
  el.className = 'sp-banner' + (cls ? ' ' + cls : '');
}
async function load() {
  banner('正在加载状态…');
  try {
    const r = await TTD.call('get_settings');
    const el = $('#sp-status');
    const lines = r.status || [];
    el.innerHTML = lines.map((s) => '<div>' + esc(s) + '</div>').join('');
    el.hidden = !lines.length;
    banner('');
  } catch (e) { banner('加载失败：' + ((e && e.message) || e), 'err'); }
}
load();
const openBtn = $('#sp-open-settings');
if (openBtn) openBtn.addEventListener('click', () => {
  if (typeof TTD.openSettings === 'function') TTD.openSettings();
  else banner('请到「实用工具 → 我的插件 → 栖影」改签到设置。', 'err');
});
