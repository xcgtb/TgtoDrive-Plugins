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
function fmtNum(n) {
  return (typeof n === 'number' && isFinite(n)) ? n.toLocaleString('zh-CN') : '—';
}
function fmtClock(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  const p = (x) => String(x).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes());
}
function kpi(label, value, sub, cls, bar) {
  return '<div class="sp-kpi' + (cls ? ' ' + cls : '') + '">' +
    '<div class="sp-kpi-label">' + esc(label) + '</div>' +
    '<div class="sp-kpi-value">' + esc(value) + '</div>' +
    (bar || '') +
    (sub ? '<div class="sp-kpi-sub">' + esc(sub) + '</div>' : '') + '</div>';
}
function renderPanel(p, values, lines) {
  const pill = $('#sp-auth-pill');
  pill.hidden = false;
  pill.textContent = p.authorized ? '已授权' : '未授权';
  pill.className = 'sp-pill ' + (p.authorized ? 'ok' : 'warn');
  const sub = $('#sp-head-sub');
  const who = [p.nickname, p.level].filter(Boolean).join(' · ');
  sub.textContent = who || '签到与资源开关在设置里改。';

  const c = p.checkin || {};
  const q = p.quota || {};
  const cards = [];
  // 签到卡：已签显示连续天数（仅最近签到时，防过期数据冒充），未签显示计划
  let checkinSub;
  if (c.done) {
    checkinSub = (c.streak ? '连续 ' + c.streak + ' 天 · ' : '') +
      (c.mode === 'gamble' ? '赌狗' : '普通') + '签到';
  } else if (!p.authorized) {
    checkinSub = '去基础配置登录授权';
  } else if (c.auto) {
    checkinSub = '计划 ' + (c.time || '00:05') + ' · ' +
      (c.mode === 'gamble' ? '赌狗' : '普通') + '签到';
  } else {
    checkinSub = '自动签到已关闭';
  }
  cards.push(kpi('今日签到', c.done ? '已签' : '未签', checkinSub,
    c.done ? 'ok' : ''));
  // 额度卡：本地计数/已知上限，进度条按真实比例
  let bar = '', quotaSub = '零点重置 · 检索/详情/解锁计数';
  if (q.limit) {
    const pct = Math.min(100, Math.round((q.used || 0) / q.limit * 100));
    const tone = q.exceeded || pct >= 100 ? 'full' : (pct >= 80 ? 'high' : '');
    bar = '<div class="sp-bar"><span class="' + tone +
      '" style="width:' + pct + '%"></span></div>';
    quotaSub = q.exceeded ? '今日已用完，零点重置'
      : '剩余 ' + fmtNum(q.remaining) + ' 次 · 零点重置';
  }
  cards.push(kpi('今日额度',
    fmtNum(q.used) + (q.limit ? ' / ' + fmtNum(q.limit) : ''),
    quotaSub, q.exceeded ? 'warn' : '', bar));
  // 积分卡：/me 缓存值，标注同步时间，不冒充实时
  cards.push(kpi('积分余额',
    p.points == null ? '未同步' : fmtNum(p.points),
    p.points == null ? '基础配置刷新账号后显示'
      : (p.account_at ? '账号数据 ' + fmtClock(p.account_at) + ' 同步' : '账号缓存'),
    ''));
  // 心跳卡：上次定时动作距今
  let hbValue = '未跑', hbSub = '启用后每 5 分钟自动跑', hbCls = '';
  if (p.heartbeat_at) {
    const mins = Math.max(0, Math.floor(Date.now() / 1000 - p.heartbeat_at) / 60 | 0);
    hbValue = mins < 1 ? '刚刚' : mins + ' 分钟前';
    hbCls = mins < 11 ? 'ok' : 'warn';
    hbSub = mins < 11 ? '定时签到在跑' : '检查插件启用/定时计划';
  }
  cards.push(kpi('心跳', hbValue, hbSub, hbCls));
  const kpis = $('#sp-kpis');
  kpis.innerHTML = cards.join('');
  kpis.hidden = false;

  // 资源 chips：按实际开关亮/灭
  const res = p.resources || [];
  $('#sp-resources').innerHTML = res.map((r) =>
    '<span class="sp-chip' + (r.on ? ' on' : '') + '"><i></i>' +
    esc(r.label) + '</span>').join('');
  const offlineOn = res.some((r) => r.on && (r.label === 'ED2K' || r.label === '磁力'));
  $('#sp-res-note').textContent = !res.some((r) => r.on)
    ? '全部关闭，去设置开启。'
    : (offlineOn ? 'ED2K/磁力离线到 ' + (p.offline_target || '115') + '。' : '');
  $('#sp-res-panel').hidden = !res.length;

  // 状态行：授权/令牌标注/通知 + 定时自检折叠（展开保留）
  const rows = [
    ['栖影授权', p.authorized ? '已授权' : '未授权，去基础配置登录', p.authorized],
    ['OpenAPI 令牌', p.token_saved ? '已保存（仅签到通知用）'
      : '未填（不发机器人通知）', p.token_saved],
    ['签到通知', c.notify ? '开' : '关', c.notify],
  ];
  let html = rows.map((r) =>
    '<div class="sp-row"><span class="sp-dot' + (r[2] ? ' ok' : '') +
    '"></span><span class="sp-row-k">' + esc(r[0]) + '</span>' +
    '<span class="sp-row-v">' + esc(r[1]) + '</span></div>').join('');
  const err = (lines || []).filter((s) => s.indexOf('设置文件') === 0);
  html += err.map((s) => '<div class="sp-row warn">' + esc(s) + '</div>').join('');
  const self = (lines || []).filter((s) => s.indexOf('定时自检') === 0);
  if (self.length) {
    const prev = $('#sp-selfcheck');
    const wasOpen = prev ? prev.open : true;  // 展开状态保留，刷新不折叠
    html += '<details id="sp-selfcheck" class="sp-details"' +
      (wasOpen ? ' open' : '') + '><summary>定时自检</summary>' +
      self.map((s) => '<div>' + esc(s) + '</div>').join('') + '</details>';
  }
  const el = $('#sp-status');
  el.innerHTML = html;
  el.hidden = false;

  const sum = $('#sp-checkin');
  sum.textContent = checkinSummary(values);
  sum.hidden = !sum.textContent;
}
function renderStatus(lines) {
  // 旧后端无 panel 时的兜底：原样列状态行
  const el = $('#sp-status');
  const prev = $('#sp-selfcheck');
  const wasOpen = prev ? prev.open : true;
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
let loaded = false;
async function load() {
  if (!loaded) banner('正在加载状态…');  // 刷新时保留旧内容，不闪空
  try {
    const r = await TTD.call('get_settings');
    if (r.panel) renderPanel(r.panel, r.values, r.status || []);
    else {
      renderStatus(r.status || []);
      const sum = $('#sp-checkin');
      sum.textContent = checkinSummary(r.values);
      sum.hidden = !sum.textContent;
    }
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
