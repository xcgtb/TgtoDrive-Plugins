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
  var TYPE_LABEL = { '115': '115', '123': '123', guangya: '光鸭', magnet: '磁力', ed2k: 'ED2K' };
  var subtitle = root.querySelector('#ps-subtitle'),
      configNote = root.querySelector('#ps-config-note');
  function typeLabels(types) {
    return types.map(function (t) { return TYPE_LABEL[t] || t; }).join(' / ');
  }
  function updateSubtitle() {
    var sel = selectedTypes();
    subtitle.textContent = sel.length ? typeLabels(sel) + ' 聚合搜索' : '聚合搜索';
  }
  function renderConfigNote(st) {
    if (!st || typeof st.token_saved !== 'boolean') return;
    configNote.textContent = '令牌：' + (st.token_saved ? '已保存 ✓（在实用工具改）' : '未填（侧栏转存前到实用工具填）') +
      (st.base ? ' · 服务：' + st.base : '');
    configNote.hidden = false;
  }
  function applyEnabled(enabled) {
    if (!Array.isArray(enabled)) return;
    chips.forEach(function (b) {
      var off = enabled.indexOf(b.dataset.t) < 0;
      b.disabled = off;
      b.title = off ? '已在实用工具关闭' : '';
      if (off) { b.classList.remove('on'); syncChip(b); }
    });
    if (!selectedTypes().length) {
      var first = chips.filter(function (b) { return !b.disabled; })[0];
      if (first) { first.classList.add('on'); syncChip(first); }
    }
    updateSubtitle();
  }
  TTD.call('status', {}).then(function (st) {
    applyEnabled(st.enabled_types); renderConfigNote(st);
  }).catch(function () { /* 状态读不到就不标注，不造假 */ });
  // 来源/类型选择记忆：下次进来自动恢复（如只留 115+ED2K）
  var PREF_KEY = 'ttd-pansou-prefs-v1';
  function loadPrefs() {
    try { return JSON.parse(localStorage.getItem(PREF_KEY) || '{}') || {}; }
    catch (e) { return {}; }
  }
  function savePrefs() {
    try {
      localStorage.setItem(PREF_KEY, JSON.stringify({
        types: selectedTypes(), kind: kindFilter
      }));
    } catch (e) { /* 存储不可用时不影响搜索 */ }
  }
  var savedPrefs = loadPrefs();
  if (Array.isArray(savedPrefs.types) && savedPrefs.types.length) {
    chips.forEach(function (b) {
      b.classList.toggle('on', savedPrefs.types.indexOf(b.dataset.t) >= 0);
      syncChip(b);
    });
    if (!selectedTypes().length) chips.forEach(function (b) { b.classList.add('on'); syncChip(b); });
  }
  updateSubtitle();
  chips.forEach(function (b) {
    b.addEventListener('click', function () {
      if (b.classList.contains('on') && selectedTypes().length === 1) {
        status.textContent = '至少保留一个来源';
        return;
      }
      b.classList.toggle('on'); syncChip(b); savePrefs(); updateSubtitle();
    });
  });
  function syncClear() { clear.hidden = !kw.value; }
  kw.addEventListener('input', syncClear);
  clear.addEventListener('click', function () { kw.value = ''; syncClear(); kw.focus(); });
  syncClear();
  function esc(s) { var d = document.createElement('div'); d.textContent = s || ''; return d.innerHTML; }
  // 按标题特征分电影/剧集，拿不准归未分类，不乱删
  function classify(title) {
    var t = String(title || '');
    var tvStrong = /S\d{1,2}\s*E\d{1,3}|EP?\d{1,3}\s*[-~至]\s*EP?\d{1,3}|第\s*[0-9一二三四五六七八九十百]+\s*[集话期]|第\s*[0-9一二三四五六七八九十]+\s*季|Season\s*\d|全\s*\d+\s*[集话]|\d+\s*[集话]\s*(全|完结)|更新至\s*\d|连载|完结篇?\s*\[?\d|\[\d{2,3}\s*[-~]\s*\d{2,3}\s*(TV|集)?\]|TV\s*版|电视剧|剧集|综艺|动漫\s*\d+\s*集/i;
    if (tvStrong.test(t)) return 'tv';
    if (/电影|剧场版|Movie|Film|正片|院线|大电影/i.test(t)) return 'movie';
    if (/[集话季]|完结|全集|合集.*\d+\s*集/i.test(t)) return 'tv';
    return 'unknown';
  }
  var kindBtns = Array.from(root.querySelectorAll('#ps-kind button'));
  var itemState = {};  // url|type -> 已提交，切筛选重渲染保留
  var lastTypes = [];
  var kindFilter = ['all', 'movie', 'tv', 'unknown'].indexOf(savedPrefs.kind) >= 0 ? savedPrefs.kind : 'all', lastItems = [], lastQuery = '';
  kindBtns.forEach(function (x) {
    x.classList.toggle('on', x.dataset.k === kindFilter);
    x.setAttribute('aria-pressed', x.dataset.k === kindFilter ? 'true' : 'false');
  });
  var KIND_LABEL = { movie: '电影', tv: '剧集', unknown: '未分类' };
  kindBtns.forEach(function (b) {
    b.addEventListener('click', function () {
      kindFilter = b.dataset.k;
      kindBtns.forEach(function (x) {
        x.classList.toggle('on', x === b);
        x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
      });
      savePrefs();
      renderItems();
    });
  });
  function updateKindCounts() {
    var c = { all: lastItems.length, movie: 0, tv: 0, unknown: 0 };
    lastItems.forEach(function (it) { c[it._kind]++; });
    kindBtns.forEach(function (b) {
      b.textContent = (b.dataset.k === 'all' ? '全部' : KIND_LABEL[b.dataset.k]) +
        (lastItems.length ? ' ' + c[b.dataset.k] : '');
    });
  }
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
  function renderItems() {
    var shown = kindFilter === 'all' ? lastItems : lastItems.filter(function (it) { return it._kind === kindFilter; });
    list.innerHTML = '';
    if (lastItems.length) status.textContent = '「' + lastQuery + '」共 ' + lastItems.length + ' 条' +
      (lastTypes.length ? '（' + typeLabels(lastTypes) + '）' : '') +
      (kindFilter === 'all' ? '' : '，' + KIND_LABEL[kindFilter] + ' ' + shown.length + ' 条');
    empty.hidden = shown.length > 0;
    if (!shown.length) empty.textContent = lastItems.length ?
      '这一类没有结果，切到全部看看。' : '没搜到，换个关键词或多选几个来源试试。';
    shown.forEach(function (it) {
      var el = document.createElement('div'); el.className = 'ps-item';
      var tags = [it.type_label].concat(it.source_tags || []);
      if (it.size) tags.push(it.size);
      el.innerHTML = '<div class="ps-title">' + esc(it.title) + '</div>' +
        '<div class="ps-tags">' + tags.map(function (t) { return '<span class="ps-tag">' + esc(t) + '</span>'; }).join('') +
        (it.collection ? '<span class="ps-tag warn">合集大包</span>' : '') + '<span class="ps-tag kind">' + KIND_LABEL[it._kind] + '</span>' + '</div>' +
        '<div class="ps-meta">' + esc([it.sharer, (it.published_at || '').slice(0, 10)].filter(Boolean).join(' · ')) + '</div>' +
        '<div class="ps-btns"><button type="button" class="primary">转存</button><button type="button">复制链接</button></div>';
      var btns = el.querySelectorAll('button');
      var stateKey = it.url + '|' + it.type;
      if (itemState[stateKey] === 'done') {
        btns[0].textContent = '已提交'; btns[0].disabled = true; btns[0].classList.add('done');
      }
      btns[0].addEventListener('click', async function () {
        if (btns[0].disabled) return;
        btns[0].disabled = true; btns[0].textContent = '提交中…';
        try {
          var rr = await TTD.call('transfer', { url: it.url, type: it.type, password: it.password || '' });
          TTD.notify(rr.error || rr.message || '已提交转存', rr.error ? 'error' : 'success');
          if (rr.error) { btns[0].textContent = '转存'; btns[0].disabled = false; }
          else { itemState[stateKey] = 'done'; btns[0].textContent = '已提交'; btns[0].classList.add('done'); }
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
  }
  // 首页填充：最近搜索（本地记忆）+ 快捷词，搜出结果后收起
  var home = root.querySelector('#ps-home'),
      recentCard = root.querySelector('#ps-recent-card'),
      recentBox = root.querySelector('#ps-recent'),
      hotBox = root.querySelector('#ps-hot');
  var RECENT_KEY = 'ttd-pansou-recent-v1';
  function loadRecent() {
    try { var a = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); return Array.isArray(a) ? a.filter(Boolean).slice(0, 12) : []; }
    catch (e) { return []; }
  }
  function renderRecent() {
    var arr = loadRecent();
    recentCard.hidden = !arr.length;
    recentBox.innerHTML = '';
    arr.forEach(function (q) {
      var b = document.createElement('button'); b.type = 'button'; b.textContent = q;
      b.addEventListener('click', function () { kw.value = q; syncClear(); search(); });
      recentBox.appendChild(b);
    });
  }
  function pushRecent(q) {
    try {
      var arr = loadRecent().filter(function (x) { return x !== q; });
      arr.unshift(q);
      localStorage.setItem(RECENT_KEY, JSON.stringify(arr.slice(0, 12)));
    } catch (e) {}
    renderRecent();
  }
  root.querySelector('#ps-recent-clear').addEventListener('click', function () {
    try { localStorage.removeItem(RECENT_KEY); } catch (e) {}
    renderRecent();
  });
  ['2160p', '4K', '杜比视界', 'HDR', '国语', '中字', '全集', '完结'].forEach(function (w) {
    var b = document.createElement('button'); b.type = 'button'; b.textContent = w;
    b.addEventListener('click', function () {
      kw.value = kw.value.trim() ? kw.value.trim() + ' ' + w : w;
      syncClear(); kw.focus();
    });
    hotBox.appendChild(b);
  });
  renderRecent();
  var searching = false;
  async function search() {
    if (searching) return;
    var q = kw.value.trim(); if (!q) { status.textContent = '先输入关键词'; kw.focus(); return; }
    var types = selectedTypes();
    if (!types.length) { status.textContent = '至少选一个类型再搜'; return; }
    searching = true;
    go.disabled = true; go.classList.add('loading'); go.textContent = '搜索中…';
    status.textContent = '搜索中…（' + typeLabels(types) + '）'; pushRecent(q);
    try {
      var r = await TTD.call('search', { kw: q, types: types });
      renderConfigNote(r);
      if (r.error) { status.textContent = r.error; }
      else {
        var items = r.items || [];
        lastItems = items; lastQuery = q; lastTypes = r.types || types;
        items.forEach(function (it) { it._kind = classify(it.title); });
        updateKindCounts();
        renderItems();
        home.hidden = items.length > 0;
        if (!items.length) status.textContent = '「' + q + '」共 0 条（' + typeLabels(lastTypes) + '）';
      }
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
    searching = false;
    go.disabled = false; go.classList.remove('loading'); go.textContent = '搜索';
  }
  go.addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter') search(); });
})();
