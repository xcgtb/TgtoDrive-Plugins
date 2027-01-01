(function () {
  var root = TTD.root.querySelector('#ps-root');
  var kw = root.querySelector('#ps-kw'), status = root.querySelector('#ps-status'),
      list = root.querySelector('#ps-list'), go = root.querySelector('#ps-go'),
      clear = root.querySelector('#ps-clear'), empty = root.querySelector('#ps-empty');
  var logo = TTD.asset ? TTD.asset('icons/sidebar.svg') : '';
  if (logo) root.querySelector('#ps-logo').src = logo;
  // 来源只由右上角设置开关决定：侧栏只展示已打开的，关掉的直接隐藏，
  // 打开的自动弹出；侧栏不点选、不本地记忆/恢复选择。
  var chips = Array.from(root.querySelectorAll('#ps-types .ps-source'));
  function shownTypes() {
    return chips.filter(function (b) { return !b.hidden; })
      .map(function (b) { return b.dataset.t; });
  }
  var TYPE_LABEL = { '115': '115', '123': '123', guangya: '光鸭', magnet: '磁力', ed2k: 'ED2K' };
  var subtitle = root.querySelector('#ps-subtitle'),
      configNote = root.querySelector('#ps-config-note');
  function typeLabels(types) {
    return types.map(function (t) { return TYPE_LABEL[t] || t; }).join(' / ');
  }
  function updateSubtitle() {
    var sel = shownTypes();
    subtitle.textContent = sel.length ? typeLabels(sel) + ' 聚合搜索'
      : '未打开来源，去右上角设置打开';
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
      var on = enabled.indexOf(b.dataset.t) >= 0;
      if (on && b.hidden) {  // 新打开的来源弹出显示
        b.hidden = false;
        b.classList.remove('ps-pop');
        void b.offsetWidth;
        b.classList.add('ps-pop');
      } else if (!on) {
        b.hidden = true;  // 关掉的直接隐藏，不留变灰占位
        b.classList.remove('ps-pop');
      }
    });
    updateSubtitle();
  }
  var statusAt = 0;
  function refreshStatus() {
    statusAt = Date.now();
    return TTD.call('status', {}).then(function (st) {
      applyEnabled(st.enabled_types); renderConfigNote(st);
    }).catch(function () {
      // 状态读不到按设置默认值（全开）展示；后端搜索仍按设置过滤，不造假令牌标注
      if (!shownTypes().length) applyEnabled(Object.keys(TYPE_LABEL));
    });
  }
  try { localStorage.removeItem('ttd-pansou-prefs-v1'); } catch (e) {}  // 清旧版选择记忆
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
  var itemState = Object.create(null);  // 资源标识和类型，切筛选和重搜时保留
  var lastTypes = [];
  var kindFilter = 'all', lastItems = [], lastQuery = '';  // 筛选不记忆，每次进来默认全部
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
  var multi = root.querySelector('#ps-multi'), batch = root.querySelector('#ps-batch'),
      pickAll = root.querySelector('#ps-select-visible'), exit = root.querySelector('#ps-exit'),
      submit = root.querySelector('#ps-submit'), more = root.querySelector('#ps-more'),
      progress = root.querySelector('#ps-progress'), preview = root.querySelector('#ps-preview'),
      summary = root.querySelector('#ps-summary');
  var mode = 'single', selected = new Map(), failures = new Map(), stopRequested = false;
  function keyOf(it) { return (it.transfer_key || it.url) + '|' + it.type; }
  function visibleItems() {
    return kindFilter === 'all' ? lastItems : lastItems.filter(function (it) { return it._kind === kindFilter; });
  }
  function available() { return visibleItems().filter(function (it) { return !itemState[keyOf(it)]; }); }
  function destination(it) {
    return it.type === 'magnet' || it.type === 'ed2k' ? '离线到 115' : TYPE_LABEL[it.type] || it.type;
  }
  function paintBatch() {
    var choosing = mode === 'choose', reviewing = mode === 'review', running = mode === 'running';
    multi.hidden = mode !== 'single' || !lastItems.length;
    multi.disabled = searching || Object.values(itemState).includes('pending') ||
      !lastItems.some(function (it) { return !itemState[keyOf(it)]; });
    batch.hidden = mode === 'single';
    if (batch.hidden) return;
    pickAll.parentElement.hidden = !choosing;
    progress.hidden = choosing;
    preview.hidden = !reviewing;
    // 确认键移到清单下方，避免连点直接提交。
    if (reviewing) batch.appendChild(submit);
    else if (choosing) exit.parentElement.appendChild(submit);
    exit.textContent = running ? (stopRequested ? '停止中…' : '停止') : reviewing ? '返回' : '取消';
    exit.disabled = running && stopRequested;
    submit.hidden = running;
    submit.disabled = !selected.size;
    submit.textContent = reviewing ? '确认转存' : '转存（' + selected.size + '）';
    if (choosing) {
      var keys = new Set(available().map(keyOf)), count = 0;
      keys.forEach(function (key) { if (selected.has(key)) count++; });
      pickAll.checked = count > 0 && count === keys.size;
      pickAll.indeterminate = count > 0 && count < keys.size;
      pickAll.disabled = !keys.size;
      var outside = selected.size - count;
      more.textContent = outside ? '含其他分类已选 ' + outside + ' 条' : '';
    } else if (reviewing) {
      progress.textContent = '核对 ' + selected.size + ' 条资源';
      more.textContent = '将按下列顺序提交，请保持页面打开。';
    }
    more.hidden = !more.textContent;
  }
  function changeMode(next) {
    mode = next;
    go.disabled = kw.disabled = clear.disabled = mode !== 'single';
    kindBtns.forEach(function (b) { b.disabled = mode === 'review' || mode === 'running'; });
    if (mode === 'single') {
      selected.clear();
      preview.textContent = '';
    }
    renderItems();
  }
  multi.addEventListener('click', function () {
    if (multi.disabled || searching || mode !== 'single') return;
    summary.hidden = true;
    changeMode('choose');
  });
  pickAll.addEventListener('change', function () {
    if (mode !== 'choose') return;
    available().forEach(function (it) {
      if (pickAll.checked) selected.set(keyOf(it), it);
      else selected.delete(keyOf(it));
    });
    paintSelection();
  });
  function paintSelection() {
    list.querySelectorAll('.ps-pick').forEach(function (box) {
      box.checked = selected.has(box.psKey);
      box.closest('.ps-item').classList.toggle('picked', box.checked);
    });
    paintBatch();
  }
  exit.addEventListener('click', function () {
    if (mode === 'running') {
      stopRequested = true;
      more.textContent = '当前请求结束后停止，已提交的任务会继续执行。';
      paintBatch();
    } else changeMode(mode === 'review' ? 'choose' : 'single');
  });
  submit.addEventListener('click', function () {
    if (!selected.size) return;
    if (mode === 'choose') {
      preview.textContent = '';
      selected.forEach(function (it) {
        var row = document.createElement('li');
        row.textContent = destination(it) + ' · ' + (it.collection ? '合集大包 · ' : '') + it.title;
        preview.appendChild(row);
      });
      changeMode('review');
      preview.scrollTop = 0;
    } else if (mode === 'review') runBatch();
  });
  async function runBatch() {
    var queue = Array.from(selected.values()), done = 0, failed = 0, unknown = 0;
    stopRequested = false;
    changeMode('running');
    try {
      for (var i = 0; i < queue.length && !stopRequested; i++) {
        var it = queue[i];
        progress.textContent = '正在提交 ' + (i + 1) + ' / ' + queue.length;
        more.textContent = destination(it) + ' · ' + it.title;
        more.hidden = false;
        var result = await transfer(it);
        if (result.uncertain) unknown++;
        else if (result.error) failed++;
        else done++;
      }
    } finally {
      var left = queue.length - done - failed - unknown;
      summary.textContent = ['已提交 ' + done + ' 条', failed && '失败 ' + failed + ' 条',
        unknown && '待核对 ' + unknown + ' 条', left && '未提交 ' + left + ' 条'].filter(Boolean).join(' · ') +
        (unknown ? '。请先在本体核对待确认的任务。' : '');
      summary.hidden = false;
      changeMode('single');
      summary.scrollIntoView({ block: 'nearest' });
    }
  }
  function paintTransfer(button, stateKey) {
    var done = itemState[stateKey] === 'done';
    var pending = itemState[stateKey] === 'pending';
    var uncertain = itemState[stateKey] === 'unknown';
    button.disabled = done || pending || uncertain;
    button.textContent = done ? '已提交' : pending ? '提交中…' : uncertain ? '待核对' : '转存';
    var note = button.closest('.ps-item').querySelector('.ps-error');
    note.textContent = failures.get(stateKey) || '';
    note.hidden = !note.textContent;
    button.classList.toggle('done', done);
  }
  function syncTransfer(stateKey) {
    // 筛选和重搜会重建按钮，按资源标识同步当前列表中的所有副本。
    list.querySelectorAll('.ps-btns .primary').forEach(function (current) {
      if (current.psKey !== stateKey) return;
      paintTransfer(current, stateKey);
      if (mode === 'running') {
        var card = current.closest('.ps-item');
        var box = card.querySelector('.ps-pick');
        if (box) box.hidden = true;
        card.classList.remove('selectable', 'picked');
        current.parentElement.hidden = false;
        current.disabled = true;
      }
    });
  }
  async function transfer(it) {
    var stateKey = keyOf(it);
    if (itemState[stateKey]) return { error: '该资源已在处理中' };
    itemState[stateKey] = 'pending';
    failures.delete(stateKey);
    syncTransfer(stateKey);
    paintBatch();
    var rr;
    try {
      rr = await TTD.call('transfer', { url: it.url, type: it.type, password: it.password || '' });
    } catch (e) {
      rr = { error: e.message || '请求中断', uncertain: true };
    }
    if (!rr || (!rr.error && rr.ok !== true)) rr = { error: '回执无法确认', uncertain: true };
    if (rr.error || rr.uncertain) {
      if (rr.uncertain) itemState[stateKey] = 'unknown';
      else delete itemState[stateKey];
      failures.set(stateKey, (rr.uncertain ? '请在本体核对 · ' : '') + (rr.error || '回执无法确认'));
    } else { itemState[stateKey] = 'done'; }
    syncTransfer(stateKey);
    paintBatch();
    return rr;
  }
  function renderItems() {
    var shown = visibleItems();
    list.innerHTML = '';
    if (lastItems.length) status.textContent = '「' + lastQuery + '」共 ' + lastItems.length + ' 条' +
      (lastTypes.length ? '（' + typeLabels(lastTypes) + '）' : '') +
      (kindFilter === 'all' ? '' : '，' + KIND_LABEL[kindFilter] + ' ' + shown.length + ' 条');
    empty.hidden = shown.length > 0;
    if (!shown.length) empty.textContent = lastItems.length ?
      '这一类没有结果，切到全部看看。' : '没搜到，换个关键词试试，或到右上角设置多打开几个来源。';
    shown.forEach(function (it) {
      var el = document.createElement('div'); el.className = 'ps-item';
      var tags = [it.type_label].concat((it.source_tags || []).slice(0, 4));
      if (it.size) tags.push(it.size);
      tags = tags.filter(function (x, i) { return x && tags.indexOf(x) === i; });
      el.innerHTML = '<div class="ps-title">' + esc(it.title) + '</div>' +
        '<div class="ps-tags">' + tags.map(function (t) { return '<span class="ps-tag">' + esc(t) + '</span>'; }).join('') +
        (it.collection ? '<span class="ps-tag warn">合集大包</span>' : '') + '<span class="ps-tag kind">' + KIND_LABEL[it._kind] + '</span>' + '</div>' +
        '<div class="ps-meta">' + esc([it.sharer, (it.published_at || '').slice(0, 10)].filter(Boolean).join(' · ')) + '</div>' +
        '<div class="ps-btns"><button type="button" class="primary">转存</button><button type="button">复制链接</button></div>';
      el.querySelector('.ps-title').title = it.title || '';
      var btns = el.querySelectorAll('button');
      var stateKey = keyOf(it);
      el.insertAdjacentHTML('beforeend', '<div class="ps-error" hidden></div>');
      btns[0].psKey = stateKey;
      paintTransfer(btns[0], stateKey);
      if (mode !== 'single' && !itemState[stateKey]) {
        el.querySelector('.ps-btns').hidden = true;
        var box = document.createElement('input');
        box.type = 'checkbox';
        box.className = 'ps-pick';
        box.psKey = stateKey;
        box.disabled = mode !== 'choose';
        box.setAttribute('aria-label', '选择 ' + it.title);
        el.prepend(box);
        el.classList.add('selectable');
        el.addEventListener('click', function (e) {
          if (e.target !== box && !box.disabled) box.click();
        });
        box.addEventListener('change', function () {
          if (mode !== 'choose') return;
          if (box.checked) selected.set(stateKey, it);
          else selected.delete(stateKey);
          paintSelection();
        });
      }
      btns[0].addEventListener('click', async function () {
        if (mode !== 'single' || btns[0].disabled || itemState[stateKey]) return;
        summary.hidden = true;
        var rr = await transfer(it);
        TTD.notify(rr.error || rr.message || '已提交转存', rr.error ? 'error' : 'success');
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
    paintSelection();
  }
  // 首页填充：最近搜索（本地记忆）+ 使用说明，搜出结果后收起
  var home = root.querySelector('#ps-home'),
      recentCard = root.querySelector('#ps-recent-card'),
      recentBox = root.querySelector('#ps-recent');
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
  renderRecent();
  var statusPromise = refreshStatus();
  function maybeRefresh() {
    if (Date.now() - statusAt > 1000) statusPromise = refreshStatus();
  }
  window.addEventListener('focus', maybeRefresh);
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) maybeRefresh();
  });
  var searching = false;
  async function search() {
    if (searching) return;
    if (mode !== 'single') return;
    var q = kw.value.trim(); if (!q) { status.textContent = '先输入关键词'; kw.focus(); return; }
    searching = true;
    multi.disabled = true;
    await statusPromise;
    var types = shownTypes();
    if (!types.length) { searching = false; paintBatch(); status.textContent = '来源都关了，到右上角设置打开需要的来源再搜。'; return; }
    go.disabled = true; go.classList.add('loading'); go.textContent = '搜索中…';
    status.textContent = '搜索中…（' + typeLabels(types) + '）'; pushRecent(q);
    try {
      var r = await TTD.call('search', { kw: q, types: types });
      renderConfigNote(r);
      if (r.error) { status.textContent = r.error; }
      else {
        var items = r.items || [];
        summary.hidden = true;
        lastItems = items; lastQuery = q; lastTypes = r.types || types;
        items.forEach(function (it) { it._kind = classify(it.title); });
        updateKindCounts();
        renderItems();
        home.hidden = items.length > 0;
        if (!items.length) status.textContent = '「' + q + '」共 0 条（' + typeLabels(lastTypes) + '）';
      }
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
    searching = false;
    paintBatch();
    go.disabled = false; go.classList.remove('loading'); go.textContent = '搜索';
  }
  go.addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter') search(); });
})();
