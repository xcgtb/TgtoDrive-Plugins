(function () {
  var root = TTD.root.querySelector('#hb-root');
  var tabsEl = root.querySelector('#hb-tabs'), grid = root.querySelector('#hb-grid');
  var status = root.querySelector('#hb-status'), detail = root.querySelector('#hb-detail');
  var srcsEl = root.querySelector('#hb-srcs');
  var boards = [], cat = 'recommend', sort = 'hot', src = '';
  var SORTS = [['hot', '⇅ 最热排序'], ['score', '⇅ 评分排序'], ['year', '⇅ 最新排序']];
  var SRCS = ['', '豆瓣', '猫眼', '腾讯'];
  function esc(s) { var d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }
  function badge(it) {
    var p = [];
    if (it.episodes) p.push((it.status === 'Ended' ? '全' : '共') + it.episodes + '集');
    if (it.year) p.push(it.year);
    if (it.country) p.push(it.country);
    return p.join(' · ');
  }
  function items() {
    var b = boards.filter(function (x) { return x.key === cat; })[0];
    var list = (b ? b.items : []).slice();
    if (src) list = list.filter(function (it) {
      return (it.sources || []).some(function (s) { return s.indexOf(src) === 0; });
    });
    if (sort === 'score') list.sort(function (a, b2) { return (b2.score || 0) - (a.score || 0); });
    if (sort === 'year') list.sort(function (a, b2) {
      return String(b2.release_date || b2.year).localeCompare(String(a.release_date || a.year));
    });
    return list;
  }
  function card(it, wide) {
    var el = document.createElement('div');
    el.className = 'hb-card' + (wide ? ' wide' : '');
    var img = wide && it.backdrop ? it.backdrop : it.poster;
    el.innerHTML = '<div class="hb-poster">' +
      (img ? '<img loading="lazy" src="' + esc(img) + '" alt="">' : '') +
      (badge(it) ? '<span class="hb-badge">' + esc(badge(it)) + '</span>' : '') +
      (it.score ? '<span class="hb-score">⭐' + it.score + '</span>' : '') +
      '</div><div class="hb-name">' + esc(it.title) + '</div>';
    el.addEventListener('click', function () { openDetail(it); });
    return el;
  }
  function render() {
    tabsEl.innerHTML = '';
    boards.forEach(function (b) {
      var btn = document.createElement('button');
      btn.textContent = b.title;
      if (b.key === cat) btn.className = 'on';
      btn.addEventListener('click', function () { cat = b.key; render(); });
      tabsEl.appendChild(btn);
    });
    var cur = boards.filter(function (x) { return x.key === cat; })[0];
    root.querySelector('#hb-title').textContent = cur ? cur.title : '';
    grid.innerHTML = '';
    var list = items();
    if (!list.length) {
      grid.innerHTML = '<p class="hb-empty">' +
        (cat === 'short' ? '本体榜单暂无短剧源，短集长作品上榜后自动出现。' : '这个分类暂无榜单数据。') + '</p>';
      return;
    }
    list.forEach(function (it, i) {
      grid.appendChild(card(it, cat === 'recommend' && sort === 'hot' && !src && i < 2));
    });
  }
  async function load(force) {
    status.textContent = '加载榜单中…';
    try {
      var r = await TTD.call('boards', { force: !!force });
      if (r.error) { status.textContent = r.error; return; }
      boards = r.boards || [];
      status.textContent = r.cached ? '榜单缓存（30 分钟内），点 ↻ 重拉' : '';
      render();
    } catch (e) { status.textContent = '加载失败：' + e.message; }
  }
  async function openDetail(it) {
    grid.hidden = true; tabsEl.hidden = true;
    root.querySelector('.hb-bar').hidden = true; srcsEl.hidden = true; status.hidden = true;
    detail.hidden = false;
    root.querySelector('#hb-dtitle').textContent = it.title;
    root.querySelector('#hb-dmeta').textContent =
      [badge(it), it.score ? '⭐' + it.score : '', (it.genres || []).join('/'),
       (it.sources || []).join(' + ')].filter(Boolean).join(' · ');
    root.querySelector('#hb-dover').textContent = it.overview || '';
    var ds = root.querySelector('#hb-dstatus'), res = root.querySelector('#hb-res');
    ds.textContent = '搜资源中…'; res.innerHTML = '';
    try {
      var r = await TTD.call('search', { title: it.title, media_type: it.media_type, tmdb_id: it.tmdb_id });
      if (r.error) { ds.textContent = r.error; return; }
      var list = r.items || [];
      ds.textContent = list.length ? ('共 ' + list.length + ' 条，零分优先，点转存才扣分') : '没搜到资源';
      list.forEach(function (x) {
        var el = document.createElement('div'); el.className = 'hb-item';
        var pts = x.points_known ? (x.points + ' 分') : '价格未知';
        el.innerHTML = '<div class="t">' + esc(x.title) + '</div>' +
          '<div class="hb-tags"><span class="hb-tag">' + esc(x.provider_label) + '</span>' +
          '<span class="hb-tag pts">' + pts + '</span>' +
          (x.size ? '<span class="hb-tag">' + esc(x.size) + '</span>' : '') +
          (x.quality ? '<span class="hb-tag">' + esc(x.quality) + '</span>' : '') + '</div>' +
          '<div class="hb-meta">' + esc([x.remark, x.sharer].filter(Boolean).join(' · ')) + '</div>' +
          '<div class="hb-btns"><button>转存（' + pts + '）</button></div>';
        var btn = el.querySelector('button');
        btn.addEventListener('click', async function () {
          if (!x.points_known) { TTD.notify('价格未知，去影视探索确认', 'warning'); return; }
          if (!window.confirm('转存《' + it.title + '》这条，花 ' + x.points + ' 分？')) return;
          btn.disabled = true; btn.textContent = '提交中…';
          try {
            var rr = await TTD.call('transfer', x);
            TTD.notify(rr.error || rr.message || '已提交转存', rr.error ? 'error' : 'success');
            btn.textContent = rr.error ? '转存（' + pts + '）' : '已提交';
          } catch (e) { TTD.notify(e.message, 'error'); btn.textContent = '转存（' + pts + '）'; }
          btn.disabled = false;
        });
        res.appendChild(el);
      });
    } catch (e) { ds.textContent = '搜资源失败：' + e.message; }
  }
  root.querySelector('#hb-back').addEventListener('click', function () {
    detail.hidden = true; grid.hidden = false; tabsEl.hidden = false;
    root.querySelector('.hb-bar').hidden = false; status.hidden = false;
  });
  root.querySelector('#hb-refresh').addEventListener('click', function () { load(true); });
  root.querySelector('#hb-sort').addEventListener('click', function () {
    var i = SORTS.map(function (s) { return s[0]; }).indexOf(sort);
    var next = SORTS[(i + 1) % SORTS.length];
    sort = next[0]; this.textContent = next[1]; render();
  });
  root.querySelector('#hb-filter').addEventListener('click', function () {
    srcsEl.hidden = !srcsEl.hidden;
    if (!srcsEl.innerHTML) {
      SRCS.forEach(function (s) {
        var b = document.createElement('button');
        b.textContent = s ? s + '榜' : '全部来源';
        if (s === src) b.className = 'on';
        b.addEventListener('click', function () {
          src = s;
          srcsEl.querySelectorAll('button').forEach(function (x) { x.classList.remove('on'); });
          b.classList.add('on'); render();
        });
        srcsEl.appendChild(b);
      });
    }
  });
  load(false);
})();
