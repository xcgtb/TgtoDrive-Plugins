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
  if (!s.token_saved) parts.push('<b>未填 OpenAPI 令牌</b>，请到本页「设置」标签填写保存');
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
    ? on + ' 部追更中 · ' + (subs.length - on) + ' 部已暂停 · 定时心跳按每部间隔检查'
    : '还没有订阅';
  if (!subs.length) {
    $('#cd-main').innerHTML = '<div class="cd-empty"><strong>还没有订阅</strong>' +
      '在影视发现点开作品详情，点「加入频道监控」旁的「追更订阅」加入；' +
      '也可以点右上「添加订阅」搜索片名添加。</div>';
    return;
  }
  $('#cd-main').innerHTML = '<div class="cd-grid">' + subs.map((x) => {
    const badge = !x.enabled
      ? '<span class="cd-badge"><i></i>已暂停</span>'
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
      '<div class="cd-card-actions">' +
      '<button type="button" class="cd-btn small" data-edit="' + x.id + '">编辑</button>' +
      '<button type="button" class="cd-btn small" data-check="' + x.id + '">立即检查</button>' +
      '<button type="button" class="cd-btn small" data-togglebtn="' + x.id + '">' +
      (x.enabled ? '暂停' : '继续追更') + '</button>' +
      '<button type="button" class="cd-btn small danger" data-delete="' + x.id + '">取消订阅</button>' +
      '</div></div>' +
      '<div class="cd-switch"><button type="button" role="switch" data-toggle="' + x.id +
      '" aria-checked="' + (x.enabled ? 'true' : 'false') +
      '" aria-label="' + (x.enabled ? '暂停' : '继续追更') + esc(x.title) + '"></button>' +
      '<span>' + (x.enabled ? '追更中' : '已暂停') + '</span></div></article>';
  }).join('') + '</div>';
  root.querySelectorAll('[data-toggle]').forEach((b) =>
    b.addEventListener('click', () => toggle(b)));
  root.querySelectorAll('[data-togglebtn]').forEach((b) =>
    b.addEventListener('click', () => toggle(b, Number(b.dataset.togglebtn))));
  root.querySelectorAll('[data-edit]').forEach((b) =>
    b.addEventListener('click', () => openEdit(Number(b.dataset.edit))));
  root.querySelectorAll('[data-check]').forEach((b) =>
    b.addEventListener('click', () => confirmCheck(Number(b.dataset.check))));
  root.querySelectorAll('[data-delete]').forEach((b) =>
    b.addEventListener('click', () => confirmDelete(Number(b.dataset.delete))));
}

async function toggle(btn, idArg) {
  const id = idArg || Number(btn.dataset.toggle);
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

// ---------- 设置 / 编辑 / 新增 / 删除 ----------
let providers = null;
function modal(title, body, foot) {
  $('#cd-modal-title').textContent = title;
  $('#cd-modal-body').innerHTML = body;
  $('#cd-modal-foot').innerHTML = foot || '';
  $('#cd-modal').hidden = false;
}
function closeModal() { $('#cd-modal').hidden = true; }
$('#cd-modal-close').addEventListener('click', closeModal);
$('#cd-modal').addEventListener('click', (e) => {
  if (e.target === $('#cd-modal')) closeModal();
});

function renderSettings() {
  const s = (data && data.settings) || {};
  $('#cd-summary').textContent = '插件设置 · 保存后定时心跳自动用新设置';
  $('#cd-main').innerHTML =
    '<form class="cd-form" id="cd-settings-form">' +
    '<label>OpenAPI 令牌（追更必填）<input type="password" id="set-token" ' +
    'placeholder="' + (s.token_saved ? '已保存，留空不改' : '系统工具 → 实用工具 → OpenAPI 创建后填这里') +
    '" autocomplete="off"></label>' +
    '<div class="cd-checks"><label><input type="checkbox" id="set-hd-enabled"' +
    (s.hdhaven_enabled ? ' checked' : '') + '> 栖影联动</label></div>' +
    '<label>栖影全局积分上限<input type="number" id="set-hd-points" min="0" step="1" value="' +
    (s.hdhaven_global_max_points || 0) + '">' +
    '<span class="cd-hint">默认 0 只转免费/已解锁。实际上限 = min(全局, 订阅, 网盘规则)，三级都允许才扣分。</span></label>' +
    '<label>栖影 Token（一般不用填）<input type="password" id="set-hd-token" ' +
    'placeholder="' + (s.hdhaven_token_saved ? '已保存，留空不改' : '留空自动复用栖影插件授权') +
    '" autocomplete="off"></label>' +
    '<div class="cd-checks"><label><input type="checkbox" id="set-hd-clear"> 清除手填栖影 Token</label></div>' +
    '<p class="cd-hint">真实运行，无演练模式。定时：我的插件 → 定时执行，每 5 分钟心跳、复用已保存设置，每部剧按自己间隔查。</p>' +
    '<div><button type="submit" class="cd-btn primary">保存设置</button></div></form>';
  $('#cd-settings-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const r = await TTD.call('save_settings', {
        token: $('#set-token').value,
        hdhaven_enabled: $('#set-hd-enabled').checked,
        hdhaven_global_max_points: Number($('#set-hd-points').value || 0),
        hdhaven_token: $('#set-hd-token').value,
        clear_hdhaven_token: $('#set-hd-clear').checked });
      if (data) data.settings = r.settings;
      banner(r.settings);
      TTD.notify(r.message, 'success');
      renderSettings();
    } catch (err) { TTD.notify(err.message || '保存失败', 'error'); }
  });
}

async function loadProviders() {
  if (!providers) {
    try { providers = (await TTD.call('providers')).targets || {}; }
    catch (e) { providers = {}; }
  }
  return providers;
}

function editForm(x, item) {
  const disks = x ? (x.targets || []).map((t) => t.provider) : ['115'];
  const points = x ? (x.max_points != null ? x.max_points : 0) : 10;
  const interval = x ? (x.interval_minutes || 360) : 360;
  const opts = [30, 60, 180, 360, 720, 1440];
  if (!opts.includes(interval)) opts.push(interval);
  const quality = x && x.resolutions && x.resolutions[0] === '1080p' ? '1080p'
    : x && x.resolutions && x.resolutions[0] === '2160p' ? '2160p' : 'keep';
  return '<form class="cd-form" id="cd-edit-form">' +
    '<div><b>' + esc((x || item).title) + '</b></div>' +
    '<div class="cd-checks"><label><input type="checkbox" id="ed-enabled"' +
    (!x || x.enabled ? ' checked' : '') + '> 启用追更（取消勾选 = 暂停）</label></div>' +
    (((x || item).media_type !== 'movie')
      ? '<label>追更范围（季，0 = 全部季）<input type="number" id="ed-season" min="0" step="1" value="' +
        ((x && x.season) || 0) + '"></label>' : '') +
    '<div><div class="cd-hint">转存到（可多选，分别转存去重）</div><div class="cd-checks">' +
    Object.entries(DISKS).map(([k, v]) =>
      '<label><input type="checkbox" data-disk="' + k + '"' +
      (disks.includes(k) ? ' checked' : '') + '> ' + v +
      (providers && providers[k] && !providers[k].configured ? '（目录未配置）' : '') +
      '</label>').join('') + '</div></div>' +
    '<label>画质偏好<select id="ed-quality">' +
    '<option value="keep"' + (quality === 'keep' ? ' selected' : '') + '>保留原设置</option>' +
    '<option value="2160p"' + (quality === '2160p' ? ' selected' : '') + '>4K 优先</option>' +
    '<option value="1080p"' + (quality === '1080p' ? ' selected' : '') + '>1080P 优先</option></select></label>' +
    '<label>检查间隔<select id="ed-interval">' + opts.map((v) =>
      '<option value="' + v + '"' + (v === interval ? ' selected' : '') + '>' +
      fmtInterval(v) + '</option>').join('') + '</select></label>' +
    '<label>分享者<input type="text" id="ed-sharer" placeholder="留空不限制，默认追最新" value="' +
    esc(x ? x.sharer || '' : '') + '"></label>' +
    '<label>必含关键词<input type="text" id="ed-keywords" placeholder="例如：中字,REMUX，逗号分隔" value="' +
    esc(x ? (x.must_contain || []).join(',') : '') + '"></label>' +
    '<label>每次自动解锁积分上限（每个网盘单独算）<input type="number" id="ed-points" min="0" step="1" value="' +
    points + '"></label>' +
    '<p class="cd-hint">保存后下次检查生效。栖影扣分还受设置页全局上限控制。</p></form>';
}

function collectEdit() {
  return {
    enabled: $('#ed-enabled').checked,
    season: $('#ed-season') ? Number($('#ed-season').value || 0) : 0,
    disks: Array.from(root.querySelectorAll('[data-disk]:checked'))
      .map((c) => c.dataset.disk),
    quality: $('#ed-quality').value,
    interval: Number($('#ed-interval').value),
    sharer: $('#ed-sharer').value,
    keywords: $('#ed-keywords').value,
    points: Number($('#ed-points').value || 0) };
}

async function openEdit(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  await loadProviders();
  modal('编辑订阅', editForm(x),
    '<button type="button" class="cd-btn" id="ed-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="ed-save">保存修改</button>');
  $('#ed-cancel').addEventListener('click', closeModal);
  $('#ed-save').addEventListener('click', async () => {
    try {
      const r = await TTD.call('edit_sub', { id: id, ...collectEdit() });
      closeModal();
      TTD.notify(r.message, 'success');
      await load();
    } catch (e) { TTD.notify(e.message || '保存失败', 'error'); }
  });
}

function confirmDelete(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  modal('取消订阅', '<p>将移除《' + esc(x.title) +
    '》和关联候选记录，已转存的网盘文件会保留。</p>',
    '<button type="button" class="cd-btn" id="del-cancel">取消</button>' +
    '<button type="button" class="cd-btn danger" id="del-ok">确认取消订阅</button>');
  $('#del-cancel').addEventListener('click', closeModal);
  $('#del-ok').addEventListener('click', async () => {
    try {
      const r = await TTD.call('delete_sub', { id: id });
      closeModal();
      TTD.notify(r.message, 'success');
      await load();
    } catch (e) { TTD.notify(e.message || '删除失败', 'error'); }
  });
}

function confirmCheck(id) {
  const x = (data.subs || []).find((v) => v.id === id);
  if (!x) return;
  modal('立即检查', '<p>检查《' + esc(x.title) +
    '》。TTD 会按现有规则自动转存，可能消耗积分。</p>',
    '<button type="button" class="cd-btn" id="chk-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="chk-ok">确认立即检查</button>');
  $('#chk-cancel').addEventListener('click', closeModal);
  $('#chk-ok').addEventListener('click', async () => {
    try {
      const r = await TTD.call('check_sub', { id: id });
      closeModal();
      TTD.notify(r.message, 'success');
      await load();
    } catch (e) { TTD.notify(e.message || '检查失败', 'error'); }
  });
}

async function openAdd(prefill) {
  await loadProviders();
  const type = prefill && prefill.media_type === 'movie' ? 'movie' : 'tv';
  modal('添加订阅',
    '<form class="cd-form" id="cd-search-form"><div class="cd-checks">' +
    '<label><input type="radio" name="add-type" value="tv"' +
    (type === 'tv' ? ' checked' : '') + '> 剧集</label>' +
    '<label><input type="radio" name="add-type" value="movie"' +
    (type === 'movie' ? ' checked' : '') + '> 电影</label></div>' +
    '<label>片名<input type="search" id="add-q" placeholder="输入影视名称" value="' +
    esc(prefill ? prefill.title || '' : '') + '"></label>' +
    (prefill && prefill.year
      ? '<p class="cd-hint">来自详情页：' + esc(prefill.title) + '（' +
        esc(prefill.year) + '），请核对年份选对作品。</p>' : '') +
    '<div><button type="submit" class="cd-btn primary">搜索</button></div></form>' +
    '<div id="add-results" class="cd-results"></div>', '');
  const doSearch = async () => {
    const box = $('#add-results');
    box.innerHTML = '<div class="cd-loading">正在搜索…</div>';
    try {
      const mediaType = root.querySelector('[name=add-type]:checked').value;
      const r = await TTD.call('search_media',
        { q: $('#add-q').value, media_type: mediaType });
      const items = r.items || [];
      box.innerHTML = items.length ? items.map((it, i) =>
        '<button type="button" class="cd-result" data-pick="' + i + '">' +
        (it.poster_url ? '<img src="' + esc(it.poster_url) + '" alt="">' : '') +
        '<span><b>' + esc(it.title) + '</b><small>' +
        esc([it.year, it.media_type === 'movie' ? '电影' : '剧集']
          .filter(Boolean).join(' · ')) + '</small></span></button>').join('')
        : '<div class="cd-empty">没有找到作品</div>';
      box.querySelectorAll('[data-pick]').forEach((b) =>
        b.addEventListener('click', () => openAddForm(items[Number(b.dataset.pick)])));
    } catch (err) {
      box.innerHTML = '<div class="cd-empty">' + esc(err.message || '搜索失败') + '</div>';
    }
  };
  $('#cd-search-form').addEventListener('submit', (e) => {
    e.preventDefault();
    doSearch();
  });
  if (prefill && prefill.title) doSearch();
}

function openAddForm(item) {
  modal('确认订阅', editForm(null, item),
    '<button type="button" class="cd-btn" id="add-cancel">取消</button>' +
    '<button type="button" class="cd-btn primary" id="add-save">开启自动追更</button>');
  $('#add-cancel').addEventListener('click', closeModal);
  $('#add-save').addEventListener('click', async () => {
    try {
      const r = await TTD.call('add_sub', { item: item, ...collectEdit() });
      closeModal();
      TTD.notify(r.message, 'success');
      tab = 'subs';
      root.querySelectorAll('[data-tab]').forEach((x) =>
        x.classList.toggle('on', x.dataset.tab === 'subs'));
      await load();
    } catch (e) { TTD.notify(e.message || '添加失败', 'error'); }
  });
}

let pendingChecked = false;
async function load() {
  $('#cd-main').innerHTML = '<div class="cd-loading">正在加载…</div>';
  try {
    data = await TTD.call('list_subs');
    banner(data.settings);
    if (tab === 'subs') renderSubs();
    else if (tab === 'settings') renderSettings();
    else renderHistory(await TTD.call('history'));
    if (!pendingChecked) {
      pendingChecked = true;
      // 详情页「追更订阅」按钮带过来的片名：自动打开添加并搜索
      try {
        const r = await TTD.call('pending_add', {});
        if (r && r.pending && r.pending.title) openAdd(r.pending);
      } catch (e) { /* 无待添加记录时静默 */ }
    }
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
    if (tab === 'settings') { if (data) renderSettings(); else load(); return; }
    $('#cd-main').innerHTML = '<div class="cd-loading">正在加载…</div>';
    try { renderHistory(await TTD.call('history')); }
    catch (e) { TTD.notify(e.message || '读取记录失败', 'error'); }
  }));

$('#cd-refresh').addEventListener('click', load);
$('#cd-add').addEventListener('click', openAdd);
$('#cd-run').addEventListener('click', async () => {
  try {
    const r = await TTD.call('run_now');
    TTD.notify(r.message, 'success');
  } catch (e) { TTD.notify(e.message || '操作失败', 'error'); }
});
root.addEventListener('error', (e) => {
  if (e.target && e.target.tagName === 'IMG') e.target.remove();
}, true);

load();
