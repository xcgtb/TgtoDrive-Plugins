(function () {
  var root = TTD.root.querySelector('#ps-root');
  var kw = root.querySelector('#ps-kw'), status = root.querySelector('#ps-status'),
      list = root.querySelector('#ps-list'), go = root.querySelector('#ps-go'),
      clear = root.querySelector('#ps-clear'), empty = root.querySelector('#ps-empty');
  var logo = TTD.asset ? TTD.asset('icons/pansou.png') : '';
  if (logo) root.querySelector('#ps-logo').src = logo;
  var chips = Array.from(root.querySelectorAll('#ps-types button'));
  function syncChip(b) { b.setAttribute('aria-pressed', b.classList.contains('on') ? 'true' : 'false'); }
  function selectedTypes() {
    return chips.filter(function (b) { return b.classList.contains('on'); })
      .map(function (b) { return b.dataset.t; });
  }
  function hintIfNone() {
    if (!selectedTypes().length) status.textContent = '至少选一个类型再搜';
  }
  chips.forEach(function (b) {
    b.addEventListener('click', function () { b.classList.toggle('on'); syncChip(b); hintIfNone(); });
  });
  root.querySelector('#ps-all').addEventListener('click', function () {
    chips.forEach(function (b) { b.classList.add('on'); syncChip(b); });
  });
  root.querySelector('#ps-invert').addEventListener('click', function () {
    chips.forEach(function (b) { b.classList.toggle('on'); syncChip(b); });
    hintIfNone();
  });
  function syncClear() { clear.hidden = !kw.value; }
  kw.addEventListener('input', syncClear);
  clear.addEventListener('click', function () { kw.value = ''; syncClear(); kw.focus(); });
  syncClear();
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
  var searching = false;
  async function search() {
    if (searching) return;
    var q = kw.value.trim(); if (!q) { status.textContent = '先输入关键词'; kw.focus(); return; }
    var types = selectedTypes();
    if (!types.length) { status.textContent = '至少选一个类型再搜'; return; }
    searching = true;
    go.disabled = true; go.classList.add('loading'); go.textContent = '搜索中…';
    status.textContent = '搜索中…'; list.innerHTML = ''; empty.hidden = true;
    try {
      var r = await TTD.call('search', { kw: q, types: types });
      var items = r.items || [];
      status.textContent = r.error || ('「' + q + '」共 ' + items.length + ' 条');
      empty.hidden = !(!r.error && !items.length);
      items.forEach(function (it) {
        var el = document.createElement('div'); el.className = 'ps-item';
        var tags = [it.type_label].concat(it.source_tags || []);
        if (it.size) tags.push(it.size);
        el.innerHTML = '<div class="ps-title">' + esc(it.title) + '</div>' +
          '<div class="ps-tags">' + tags.map(function (t) { return '<span class="ps-tag">' + esc(t) + '</span>'; }).join('') +
          (it.collection ? '<span class="ps-tag warn">合集大包</span>' : '') + '</div>' +
          '<div class="ps-meta">' + esc([it.sharer, (it.published_at || '').slice(0, 10)].filter(Boolean).join(' · ')) + '</div>' +
          '<div class="ps-btns"><button type="button" class="primary">转存</button><button type="button">复制链接</button></div>';
        var btns = el.querySelectorAll('button');
        btns[0].addEventListener('click', async function () {
          if (btns[0].disabled) return;
          btns[0].disabled = true; btns[0].textContent = '提交中…';
          try {
            var rr = await TTD.call('transfer', { url: it.url, type: it.type, password: it.password || '' });
            TTD.notify(rr.error || rr.message || '已提交转存', rr.error ? 'error' : 'success');
            if (rr.error) { btns[0].textContent = '转存'; btns[0].disabled = false; }
            else { btns[0].textContent = '已提交'; btns[0].classList.add('done'); }
          } catch (e) {
            TTD.notify(e.message, 'error');
            btns[0].textContent = '转存'; btns[0].disabled = false;
          }
        });
        var copyTimer = null;
        btns[1].addEventListener('click', function () {
          var text = it.password ? it.url + ' 提取码:' + it.password : it.url;
          copy(text).then(function () {
            TTD.notify('链接已复制', 'success');
            btns[1].textContent = '已复制 ✓'; btns[1].classList.add('ok');
            clearTimeout(copyTimer);
            copyTimer = setTimeout(function () {
              btns[1].textContent = '复制链接'; btns[1].classList.remove('ok');
            }, 1500);
          }).catch(function () {
              TTD.notify('复制失败，请手动复制链接', 'error');
              try { window.prompt('复制失败，请手动复制：', text); }
              catch (e) { status.textContent = text; }
            });
        });
        list.appendChild(el);
      });
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
    searching = false;
    go.disabled = false; go.classList.remove('loading'); go.textContent = '搜索';
  }
  go.addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter') search(); });
})();
