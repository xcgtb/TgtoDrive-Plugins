(function () {
  var root = TTD.root.querySelector('#hb-root');
  var status = root.querySelector('#hb-status'), boardsEl = root.querySelector('#hb-boards');
  var detail = root.querySelector('#hb-detail');
  var boards = [], filter = 'all';
  function esc(s) { var d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }
  function render() {
    boardsEl.innerHTML = '';
    boards.forEach(function (b) {
      if (filter !== 'all' && filter !== b.key) return;
      var sec = document.createElement('section'); sec.className = 'hb-board';
      sec.innerHTML = '<h2>' + esc(b.title) + '</h2>';
      var grid = document.createElement('div'); grid.className = 'hb-grid';
      b.items.forEach(function (it) {
        var card = document.createElement('div'); card.className = 'hb-card';
        card.innerHTML = (it.poster ? '<img loading="lazy" src="' + esc(it.poster) + '" alt="">' : '<img alt="">') +
          '<div class="t">' + esc(it.title) + '</div>' +
          '<div class="m">' + esc([it.year, it.score ? '⭐' + it.score : ''].filter(Boolean).join(' · ')) +
          '<br><span class="hb-src">' + esc((it.sources || []).join(' + ')) + '</span></div>';
        card.addEventListener('click', function () { openDetail(it, b); });
        grid.appendChild(card);
      });
      sec.appendChild(grid); boardsEl.appendChild(sec);
    });
  }
  async function load(force) {
    status.textContent = '加载榜单中…';
    try {
      var r = await TTD.call('boards', { force: !!force });
      if (r.error) { status.textContent = r.error; return; }
      boards = r.boards || [];
      status.textContent = r.cached ? '榜单缓存（30 分钟内），点刷新重拉' : '已更新';
      render();
    } catch (e) { status.textContent = '加载失败：' + e.message; }
  }
  async function openDetail(it, board) {
    boardsEl.hidden = true; root.querySelector('#hb-tabs').hidden = true;
    detail.hidden = false;
    root.querySelector('#hb-dtitle').textContent = it.title;
    root.querySelector('#hb-dmeta').textContent =
      [board.title, it.year, it.score ? '⭐' + it.score : '', (it.genres || []).join('/'),
       (it.sources || []).join(' + ')].filter(Boolean).join(' · ');
    root.querySelector('#hb-dover').textContent = it.overview || '';
    var ds = root.querySelector('#hb-dstatus'), res = root.querySelector('#hb-res');
    ds.textContent = '搜资源中…'; res.innerHTML = '';
    try {
      var r = await TTD.call('search', { title: it.title, media_type: it.media_type, tmdb_id: it.tmdb_id });
      if (r.error) { ds.textContent = r.error; return; }
      var items = r.items || [];
      ds.textContent = items.length ? ('共 ' + items.length + ' 条，零分优先，点转存才扣分') : '没搜到资源';
      items.forEach(function (x) {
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
    detail.hidden = true; boardsEl.hidden = false;
    root.querySelector('#hb-tabs').hidden = false;
  });
  root.querySelector('#hb-refresh').addEventListener('click', function () { load(true); });
  root.querySelectorAll('#hb-tabs button').forEach(function (b) {
    b.addEventListener('click', function () {
      root.querySelectorAll('#hb-tabs button').forEach(function (x) { x.classList.remove('on'); });
      b.classList.add('on'); filter = b.dataset.k; render();
    });
  });
  load(false);
})();
