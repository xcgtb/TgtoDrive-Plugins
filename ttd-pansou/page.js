(function () {
  var root = TTD.root.querySelector('#ps-root');
  var kw = root.querySelector('#ps-kw'), status = root.querySelector('#ps-status'),
      list = root.querySelector('#ps-list');
  var logo = TTD.asset ? TTD.asset('icons/pansou.png') : '';
  if (logo) root.querySelector('#ps-logo').src = logo;
  root.querySelectorAll('#ps-types button').forEach(function (b) {
    b.addEventListener('click', function () { b.classList.toggle('on'); });
  });
  function esc(s) { var d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return; } catch (e) { /* iframe 可能拦截，落兜底 */ }
    var ta = document.createElement('textarea');
    ta.value = text; ta.readOnly = true;
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select(); ta.setSelectionRange(0, text.length);
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    ta.remove();
    if (!ok) throw new Error('copy failed');
  }
  async function search() {
    var q = kw.value.trim(); if (!q) { status.textContent = '先输入关键词'; return; }
    var types = Array.from(root.querySelectorAll('#ps-types button.on')).map(function (b) { return b.dataset.t; });
    status.textContent = '搜索中…'; list.innerHTML = '';
    try {
      var r = await TTD.call('search', { kw: q, types: types });
      var items = r.items || [];
      status.textContent = r.error || ('「' + q + '」共 ' + items.length + ' 条');
      items.forEach(function (it) {
        var el = document.createElement('div'); el.className = 'ps-item';
        var tags = [it.type_label].concat(it.source_tags || []);
        if (it.size) tags.push(it.size);
        el.innerHTML = '<div class="ps-title">' + esc(it.title) + '</div>' +
          '<div class="ps-tags">' + tags.map(function (t) { return '<span class="ps-tag">' + esc(t) + '</span>'; }).join('') +
          (it.collection ? '<span class="ps-tag warn">合集大包</span>' : '') + '</div>' +
          '<div class="ps-meta">' + esc([it.sharer, (it.published_at || '').slice(0, 10)].filter(Boolean).join(' · ')) + '</div>' +
          '<div class="ps-btns"><button class="primary">转存</button><button>复制链接</button></div>';
        var btns = el.querySelectorAll('button');
        btns[0].addEventListener('click', async function () {
          btns[0].disabled = true; btns[0].textContent = '提交中…';
          try {
            var rr = await TTD.call('transfer', { url: it.url, type: it.type, password: it.password || '' });
            TTD.notify(rr.error || rr.message || '已提交转存', rr.error ? 'error' : 'success');
            btns[0].textContent = rr.error ? '转存' : '已提交';
          } catch (e) { TTD.notify(e.message, 'error'); btns[0].textContent = '转存'; }
          btns[0].disabled = false;
        });
        btns[1].addEventListener('click', function () {
          var text = it.password ? it.url + ' 提取码:' + it.password : it.url;
          copy(text).then(function () { TTD.notify('链接已复制', 'success'); })
            .catch(function () {
              TTD.notify('复制失败，请手动复制链接', 'error');
              try { window.prompt('复制失败，请手动复制：', text); }
              catch (e) { status.textContent = text; }
            });
        });
        list.appendChild(el);
      });
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
  }
  root.querySelector('#ps-go').addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter') search(); });
})();
