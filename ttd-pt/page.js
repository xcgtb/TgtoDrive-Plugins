(function () {
  var root = TTD.root.querySelector('#pt-root');
  var kw = root.querySelector('#pt-kw'), status = root.querySelector('#pt-status'),
      list = root.querySelector('#pt-list'), go = root.querySelector('#pt-go'),
      empty = root.querySelector('#pt-empty'), panel = root.querySelector('#pt-panel'),
      note = root.querySelector('#pt-config-note');
  var chain = Promise.resolve();
  function call(action, payload) {
    function run() {
      return TTD.call(action, payload).catch(function (e) {
        if (['panel', 'search', 'status'].includes(action) && /正在运行|409/.test(e.message || '')) {
          return new Promise(function (res) { setTimeout(res, 1600); })
            .then(function () { return TTD.call(action, payload); });
        }
        throw e;
      });
    }
    chain = chain.then(run, run);
    return chain;
  }
  function esc(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : s; return d.innerHTML; }
  function get(id) { return root.querySelector('#pt-' + id); }
  var sessionState = '';
  var refresh = get('refresh'), login = get('login'), account = get('account');
  function renderNote(st) {
    if (!st || typeof st.cookie_saved !== 'boolean') return;
    get('policy').textContent = st.only_free ? '只下免费' : '允许非免费';
    login.hidden = st.cookie_saved;
    note.textContent = [st.pt_base, st.cookie_saved ? '手填 Cookie' : '', 'qB 密码' + (st.qb_password_saved ? '已保存' : '未填'),
      'RSS ' + (st.rss_saved ? '已保存' : '未填')].filter(Boolean).join(' · ');
  }
  function stats(rows) {
    return '<div class="pt-grid">' + rows.map(function (r) {
      return '<div><small>' + r[0] + '</small><strong>' + esc(r[1] == null ? '—' : r[1]) + '</strong></div>';
    }).join('') + '</div>';
  }
  function renderPanel(p) {
    renderNote(p.status);
    var a = p.account || {}, pend = p.pending_upload || [];
    var labels = {active: '已登录', expired: '需登录', unknown: '待确认',
      missing: p.status.pt_login_saved ? '待登录' : '未配置'};
    sessionState = a.session;
    get('session').textContent = labels[sessionState] || '待确认';
    var counts = p.task_counts || {};
    var summary = Object.keys(counts).filter(function (k) { return k !== '做种'; })
      .map(function (k) { return esc(k) + ' ' + esc(counts[k]); }).join(' · ');
    if (p.qb_error) panel.textContent = p.qb_error;
    else {
      var port = Number(p.status.listen_port_guard) === 0 ? '守卫关闭' :
        p.listen_port == null ? '未知' : p.port_ok ? '正常' : '偏离设置';
      panel.innerHTML = stats([['正在做种', p.seeding_count], ['其中免费标签', p.free_seed_count],
        ['下载速度', p.dl_speed], ['上传速度', p.up_speed]]) +
        (summary ? '<p>' + summary + '</p>' : '') +
        '<p>qB ' + esc(p.qb_version) + ' · 共 ' + esc(p.torrent_count) + ' 个任务 · 端口 ' +
        esc(p.listen_port) + ' ' + port + '</p>' +
        '<details><summary>PT 待秒传 · ' + pend.length + ' 个</summary>' +
        '<p>仅列出已完成的 PT 任务，需手动上传。不会自动删种。</p>' +
        '<ol>' + pend.map(function (t) { return '<li>' + esc(t.name) + '</li>'; }).join('') + '</ol></details>';
    }
    if (a.message) account.textContent = a.message;
    else account.innerHTML = stats([['分享率', a.ratio], ['上传量', a.uploaded], ['下载量', a.downloaded], ['魔力 / 憨豆', a.bonus]]);
    if (!p.status.cookie_saved && ['expired', 'missing'].includes(a.session)) login.open = true;
  }
  async function refreshPanel() {
    if (refresh.disabled) return;
    refresh.disabled = true;
    try { renderPanel(await call('panel', {})); }
    catch (e) {
      panel.textContent = '面板读取失败：' + e.message;
      get('session').textContent = '待确认';
      account.textContent = '请稍后刷新状态';
      sessionState = 'unknown';
    }
    finally { refresh.disabled = false; }
  }
  refresh.addEventListener('click', refreshPanel);
  var capImg = root.querySelector('#pt-captcha-img'),
      capIn = root.querySelector('#pt-captcha'),
      capGo = root.querySelector('#pt-captcha-go'),
      loginGo = root.querySelector('#pt-login-go'),
      loginState = root.querySelector('#pt-login-state'), imagehash = '';
  capGo.addEventListener('click', async function () {
    if (capGo.disabled || loginGo.disabled) return;
    imagehash = ''; capIn.value = ''; capImg.hidden = capIn.hidden = loginGo.hidden = true;
    capGo.disabled = true; loginState.textContent = '取验证码中…';
    try {
      var r = await call('captcha', {});
      if (r.error) { loginState.textContent = r.error; }
      else if (!r.need_captcha) {
        loginState.textContent = '站点不要验证码，直接点登录';
        loginGo.hidden = false; imagehash = '';
      } else {
        imagehash = r.imagehash; capImg.src = r.image; capImg.hidden = false;
        capIn.hidden = false; loginGo.hidden = false; capIn.focus();
        loginState.textContent = '输图里的验证码，点登录';
      }
    } catch (e) { loginState.textContent = '取验证码失败：' + e.message; }
    capGo.disabled = false;
  });
  loginGo.addEventListener('click', async function () {
    if (loginGo.disabled || loginGo.hidden) return;
    if (imagehash && !capIn.value.trim()) { capIn.focus(); return; }
    capGo.disabled = loginGo.disabled = true; loginState.textContent = '登录中…';
    try {
      var r = await call('login', { imagestring: capIn.value.trim(), imagehash: imagehash });
      if (r.error) { loginState.textContent = r.error; }
      else {
        login.open = false;
        capIn.value = ''; capImg.hidden = capIn.hidden = loginGo.hidden = true;
        loginState.textContent = r.message; renderNote(r); get('session').textContent = '正在核实'; refreshPanel();
        TTD.notify(r.message, 'success');
      }
    } catch (e) { loginState.textContent = '登录失败：' + e.message; }
    capGo.disabled = loginGo.disabled = false;
  });
  capIn.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.isComposing) loginGo.click();
  });
  refreshPanel();
  var searching = false, result = null, states = new Map();
  var free = get('free'), active = get('active'), sort = get('sort'), tools = get('tools');
  function pressed(button) { return button.getAttribute('aria-pressed') === 'true'; }
  [free, active].forEach(function (b) {
    b.addEventListener('click', function () {
      b.setAttribute('aria-pressed', String(!pressed(b)));
      renderResults();
    });
  });
  sort.addEventListener('change', renderResults);
  function renderResults() {
    if (!result) return;
    var query = result;
    var all = query.items || [];
    var items = all.filter(function (it) {
      return (!pressed(free) || it.free) && (!pressed(active) || it.seeders > 0);
    });
    if (sort.value === 'small') {
      items.sort(function (a,b) { return (a.size_bytes || Infinity) - (b.size_bytes || Infinity); });
    } else if (sort.value) {
      items.sort(function (a,b) { return (b[sort.value] || 0) - (a[sort.value] || 0); });
    }
    status.textContent = '「' + query.kw + '」显示 ' + items.length + ' / ' + all.length +
      ' 条 · 免费 ' + all.filter(function (i) { return i.free; }).length + ' 条';
    empty.hidden = items.length > 0;
    empty.textContent = all.length ? '没有符合筛选条件的资源' : '没搜到，换个关键词试试。';
    tools.hidden = !all.length;
    list.innerHTML = '';
    items.forEach(function (it) {
      var key = query.pt_base + '#' + it.id;
      var el = document.createElement('div'); el.className = 'pt-item';
      var until = it.free_until || '';
      var badge = it.free ? '免费' + (until ? (/^剩余/.test(until) ? ' · ' : '至 ') + until : '') : '非免费';
      var tags = ['<span class="pt-tag ' + (it.free ? 'free' : 'paid') + '">' + esc(badge) + '</span>'];
      if (it.size) tags.push('<span class="pt-tag">' + esc(it.size) + '</span>');
      tags.push('<span class="pt-tag">做种 ' + esc(it.seeders) + '</span>');
      tags.push('<span class="pt-tag">下载中 ' + esc(it.leechers) + '</span>');
      el.innerHTML = '<div><h3>' + esc(it.title) + '</h3><div class="pt-tags">' + tags.join('') +
        '</div></div><button type="button" class="primary"></button>';
      var btn = el.querySelector('button');
      function update() {
        var state = states.get(key) || (query.only_free && !it.free ? '仅限免费' : '');
        btn.disabled = !!state;
        btn.textContent = state || '加入 qB';
      }
      btn.addEventListener('click', async function () {
        if (btn.disabled || states.has(key) || query !== result) return;
        states.set(key, '加入中…'); update();
        try {
          var rr = await call('add', { id: it.id, title: it.title, free: !!it.free, kw: query.kw, pt_base: query.pt_base });
          if (rr.ok) {
            states.set(key, rr.already ? '已有任务' : '已加入');
            refreshPanel();
          } else if (rr.uncertain || !rr.error) states.set(key, '请核对 qB');
          else states.delete(key);
          TTD.notify(rr.error || rr.message || '未确认加入结果，请检查 qB', rr.ok ? 'success' : 'error');
        } catch (e) {
          if (/正在运行|409/.test(e.message || '')) states.delete(key);
          else states.set(key, '请核对 qB');
          TTD.notify(e.message || '加入结果未知，请核对 qB', 'error');
        } finally {
          if (list.contains(el)) update();
          else renderResults();
        }
      });
      update();
      list.appendChild(el);
    });
  }
  async function search() {
    if (searching) return;
    var q = kw.value.trim();
    if (!q) { status.textContent = '先输入关键词'; kw.focus(); return; }
    searching = go.disabled = true;
    result = null; list.innerHTML = ''; empty.hidden = tools.hidden = true;
    go.textContent = '搜索中…'; status.textContent = '正在检索站点…';
    try {
      var r = await call('search', { kw: q });
      if (r.error) status.textContent = r.error;
      else {
        result = r; renderNote(r); renderResults();
        if (r.cookie_cached && ['expired', 'missing'].includes(sessionState)) refreshPanel();
      }
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
    finally { searching = go.disabled = false; go.textContent = '搜索'; }
  }
  go.addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.isComposing) search(); });
})();
