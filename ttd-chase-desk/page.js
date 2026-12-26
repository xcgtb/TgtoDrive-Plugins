'use strict';
const root = TTD.root;
const $ = (s) => root.querySelector(s);
const esc = (x) => String(x == null ? '' : x).replace(/[&<>"']/g, (k) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
const DISKS = { '115': '115 网盘', guangya: '光鸭云盘', '123': '123 云盘' };
const STATUS = { running: '检查中', success: '已完成', pending: '待检查',
  failed: '检查失败', skipped: '已跳过', partial: '部分完成',
  no_update: '暂无更新', transferred: '已转存' };
let tab = 'subs';
let data = null;

const fmtTime = (v) => {
  if (!v) return '';
  const d = new Date(typeof v === 'number' && v < 1e12 ? v * 1000 : v);
  return isNaN(+d) ? String(v) : d.toLocaleString('zh-CN',
    { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
};
const fmtInterval = (m) => !m ? '默认间隔'
  : m % 1440 === 0 ? '每 ' + (m / 1440) + ' 天'
  : m % 60 === 0 ? '每 ' + (m / 60) + ' 小时' : '每 ' + m + ' 分钟';

function banner(s) {
  const el = $('#cd-banner');
  if (!s) { el.hidden = true; return; }
  const parts = [];
  if (!s.token_saved) parts.push('<b>未填 OpenAPI 令牌</b>，请到「追更设置」填写保存');
  parts.push('栖影联动' + (s.hdhaven_enabled ? '开' : '关'));
  parts.push('真实运行');
  parts.push('栖影全局积分上限 ' + s.hdhaven_global_max_points +
    (s.hdhaven_global_max_points === 0 ? '（只转免费/已解锁）' : ' 分'));
  el.innerHTML = parts.join(' · ');
  el.hidden = false;
}

function renderSubs() {
  const subs = (data && data.subs) || [];
  const on = subs.filter((x) => x.enabled).length;
  $('#cd-summary').textContent = subs.length
    ? on + ' 部追更中 · ' + (subs.length - on) + ' 部已停用 · 定时心跳按每部间隔检查'
    : '还没有订阅';
  if (!subs.length) {
    $('#cd-main').innerHTML = '<div class="cd-empty"><strong>还没有订阅</strong>' +
      '在影视发现点开海报加入追更，或在本体订阅里添加后回来刷新。</div>';
    return;
  }
  $('#cd-main').innerHTML = '<div class="cd-grid">' + subs.map((x) => {
    const badge = !x.enabled
      ? '<span class="cd-badge"><i></i>已停用</span>'
      : x.status === 'failed'
        ? '<span class="cd-badge warn"><i></i>检查失败</span>'
        : '<span class="cd-badge on"><i></i>追更中</span>';
    const meta = [x.media_type === 'movie' ? '电影' : '剧集',
      x.season ? '第 ' + x.season + ' 季' : '', x.year || '',
      fmtInterval(x.interval_minutes),
      x.enabled && x.next_check_at ? '下次 ' + fmtTime(x.next_check_at) : '',
      STATUS[x.status] || ''].filter(Boolean).join(' · ');
    const targets = (x.targets || []).map((t) =>
      '<div><b>' + esc(DISKS[t.provider] || t.provider) + '</b> 已有 ' +
      (t.have_ep >= 999 ? '全集' : '第 ' + (t.have_ep || 0) + ' 集') +
      (t.max_points != null ? ' · 积分上限 ' + t.max_points + ' 分' : '') + '</div>').join('');
    return '<article class="cd-card' + (x.enabled ? '' : ' off') + '">' +
      '<div class="cd-poster">' + esc(x.title) +
      (x.poster_url ? '<img loading="lazy" referrerpolicy="no-referrer" src="' +
        esc(x.poster_url) + '" alt="">' : '') + '</div>' +
      '<div class="cd-info"><div class="cd-title">' + esc(x.title) + '</div>' +
      '<div class="cd-meta">' + esc(meta) + '</div>' +
      '<div class="cd-badges">' + badge +
      (x.pending ? '<span class="cd-badge">待转候选 ' + x.pending + '</span>' : '') +
      '</div><div class="cd-targets">' + targets + '</div></div>' +
      '<div class="cd-switch"><button type="button" role="switch" data-toggle="' + x.id +
      '" aria-checked="' + (x.enabled ? 'true' : 'false') +
      '" aria-label="' + (x.enabled ? '停用' : '启用') + esc(x.title) + '"></button>' +
      '<span>' + (x.enabled ? '追更中' : '已停用') + '</span></div></article>';
  }).join('') + '</div>';
  root.querySelectorAll('[data-toggle]').forEach((b) =>
    b.addEventListener('click', () => toggle(b)));
}

async function toggle(btn) {
  const id = Number(btn.dataset.toggle);
  const sub = (data.subs || []).find((x) => x.id === id);
  if (!sub) return;
  const next = !sub.enabled;
  btn.disabled = true;
  try {
    const r = await TTD.call('toggle_sub', { id: id, enabled: next });
    sub.enabled = r.enabled;
    renderSubs();
    TTD.notify('《' + sub.title + '》' + r.message, 'success');
  } catch (e) {
    TTD.notify(e.message || '操作失败', 'error');
    btn.disabled = false;
  }
}

function renderHistory(h) {
  const runs = h.runs || [], ledger = h.ledger || [], body = h.body || [];
  let html = '<div class="cd-sec">追更运行记录</div>';
  html += runs.length ? '<div class="cd-logs">' + runs.map((r) =>
    '<div class="cd-log"><div class="cd-log-head"><b>' +
    (r.drill ? '演练' : '追更检查') + '</b><time>' + esc(fmtTime(r.at)) +
    '</time></div><p>' + esc(r.message) + '</p></div>').join('') + '</div>'
    : '<div class="cd-empty">还没有插件运行记录，定时心跳或手动运行后会出现在这里。</div>';
  if (ledger.length) {
    const titles = {};
    ((data && data.subs) || []).forEach((x) => { titles[x.id] = x.title; });
    html += '<div class="cd-sec">栖影解锁账本</div><div class="cd-logs">' +
      ledger.map((e) => '<div class="cd-log"><div class="cd-log-head"><b>' +
        esc(titles[e.subscription_id] || '订阅') + '</b>' +
        '<span class="cd-badge' + (e.transferred ? ' on' : ' warn') + '"><i></i>' +
        (e.transferred ? '已转存' : '待转存') + '</span><time>' +
        esc(fmtTime(e.at)) + '</time></div><p>' +
        esc(DISKS[e.target] || e.target || '') + ' 第 ' + (e.episode || 0) +
        ' 集 · ' + (e.points || 0) + ' 分</p></div>').join('') + '</div>';
  }
  if (body.length) {
    html += '<div class="cd-sec">本体订阅检查记录</div><div class="cd-logs">' +
      body.map((b) => '<div class="cd-log"><div class="cd-log-head"><b>' +
        esc(b.title || '到期检查') + '</b><span class="cd-badge">' +
        esc(STATUS[b.status] || b.status || '') + '</span><time>' +
        esc(fmtTime(b.started_at)) + '</time></div><p>' +
        esc([b.trigger_type === 'scheduled' ? '定时' : '手动',
          '候选 ' + (b.selected_count == null ? 0 : b.selected_count),
          '转存 ' + (b.transferred_count == null ? 0 : b.transferred_count),
          b.message || ''].filter(Boolean).join(' · ')) +
        '</p></div>').join('') + '</div>';
  }
  $('#cd-main').innerHTML = html;
}

async function load() {
  $('#cd-main').innerHTML = '<div class="cd-loading">正在加载…</div>';
  try {
    data = await TTD.call('list_subs');
    banner(data.settings);
    if (tab === 'subs') renderSubs();
    else renderHistory(await TTD.call('history'));
  } catch (e) {
    $('#cd-summary').textContent = '加载失败';
    $('#cd-main').innerHTML = '<div class="cd-empty"><strong>加载失败</strong>' +
      esc(e.message || '请检查令牌设置后刷新。') + '</div>';
  }
}

root.querySelectorAll('[data-tab]').forEach((b) =>
  b.addEventListener('click', async () => {
    tab = b.dataset.tab;
    root.querySelectorAll('[data-tab]').forEach((x) =>
      x.classList.toggle('on', x === b));
    if (tab === 'subs') { if (data) renderSubs(); else load(); return; }
    $('#cd-main').innerHTML = '<div class="cd-loading">正在加载…</div>';
    try { renderHistory(await TTD.call('history')); }
    catch (e) { TTD.notify(e.message || '读取记录失败', 'error'); }
  }));

$('#cd-refresh').addEventListener('click', load);
$('#cd-settings').addEventListener('click', () => TTD.navigate('settings'));
$('#cd-run').addEventListener('click', async () => {
  try {
    const r = await TTD.call('run_now');
    TTD.notify(r.message, 'info');
    TTD.navigate('settings');
  } catch (e) { TTD.notify(e.message || '操作失败', 'error'); }
});
root.addEventListener('error', (e) => {
  if (e.target && e.target.tagName === 'IMG') e.target.remove();
}, true);

load();
