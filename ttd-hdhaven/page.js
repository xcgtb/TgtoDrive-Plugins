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
function checkinSummary(v) {
  if (!v) return '';
  const mode = v.checkin_mode === 'gamble' ? '赌狗' : '普通';
  return '签到概览：自动签到 ' + (v.auto_checkin ? '开' : '关') + ' · ' + mode +
    ' · ' + (v.checkin_time || '00:05') + ' · 通知 ' + (v.notify_checkin ? '开' : '关');
}
let loaded = false;
function renderStatus(lines) {
  const el = $('#sp-status');
  const prev = $('#sp-selfcheck');
  const wasOpen = prev ? prev.open : true;  // 展开状态保留，刷新不折叠
  const main = lines.filter((s) => s.indexOf('定时自检') !== 0);
  const self = lines.filter((s) => s.indexOf('定时自检') === 0);
  let html = main.map((s) => '<div>' + esc(s) + '</div>').join('');
  if (self.length) {
    html += '<details id="sp-selfcheck" class="sp-details"' +
      (wasOpen ? ' open' : '') + '><summary>定时自检</summary>' +
      self.map((s) => '<div>' + esc(s) + '</div>').join('') + '</details>';
  }
  el.innerHTML = html;
  el.hidden = !lines.length;
}
async function load() {
  if (!loaded) banner('正在加载状态…');  // 刷新时保留旧内容，不闪空
  try {
    const r = await TTD.call('get_settings');
    renderStatus(r.status || []);
    const sum = $('#sp-checkin');
    sum.textContent = checkinSummary(r.values);
    sum.hidden = !sum.textContent;
    loaded = true;
    banner('');
  } catch (e) { banner('加载失败：' + ((e && e.message) || e), 'err'); }
}
load();
const refreshBtn = $('#sp-refresh');
if (refreshBtn) refreshBtn.addEventListener('click', load);
const openBtn = $('#sp-open-settings');
if (openBtn) openBtn.addEventListener('click', () => {
  if (typeof TTD.openSettings === 'function') TTD.openSettings();
  else banner('请到「实用工具 → 我的插件 → 栖影」改签到设置。', 'err');
});
