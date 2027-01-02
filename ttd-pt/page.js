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
        if (/正在运行|409/.test(e.message || '')) {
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
  function renderNote(st) {
    if (!st || typeof st.cookie_saved !== 'boolean') return;
    note.textContent = 'PT账号：' + (st.pt_login_saved ? '已保存 ✓' : '未填') +
      ' · 登录态：' + (st.cookie_cached ? '已缓存 ✓' : '未登录') +
      ' · Cookie：' + (st.cookie_saved ? '已保存 ✓' : '未填') +
      ' · qB 密码：' + (st.qb_password_saved ? '已保存 ✓' : '未填') +
      ' · RSS：' + (st.rss_saved ? '已保存 ✓' : '未填') +
      ' · 站点：' + (st.pt_base || '') +
      ' · 只下免费：' + (st.only_free ? '开' : '关') +
      '（在右上角设置改，密钥不回显）';
  }
  function renderPanel(p) {
    renderNote(p.status);
    var lines = [];
    if (p.qb_error) lines.push('qB：<b>' + esc(p.qb_error) + '</b>');
    else lines.push('qB <b>' + esc(p.qb_version || '') + '</b> · 种子 <b>' + p.torrent_count +
      '</b> · 做种 <b>' + p.seeding_count + '</b> · 免费种做种 <b>' + p.free_seed_count +
      '</b><br>下载 <b>' + esc(p.dl_speed) + '</b> · 上传 <b>' + esc(p.up_speed) +
      '</b> · 端口 <b>' + esc(p.listen_port) + (p.port_ok ? ' ✓' : '（偏离守卫，心跳会改回）') + '</b>');
    var a = p.account || {};
    if (!a.configured) lines.push('考核：' + esc(a.message || '未登录'));
    else if (a.message) lines.push('考核：' + esc(a.message));
    else lines.push('考核：上传 <b>' + esc(a.uploaded || '-') + '</b> · 下载 <b>' +
      esc(a.downloaded || '-') + '</b> · 分享率 <b>' + esc(a.ratio || '-') +
      '</b> · 憨豆 <b>' + esc(a.bonus || '-') + '</b>');
    var pend = p.pending_upload || [];
    lines.push('已完成待秒传：<b>' + pend.length + '</b> 个（待上传确认，不自动上传、不删本地）');
    pend.slice(0, 10).forEach(function (t) { lines.push('· ' + esc(t.name)); });
    panel.innerHTML = lines.join('<br>');
  }
  function refreshPanel() {
    return call('panel', {}).then(renderPanel).catch(function (e) {
      panel.textContent = '面板读取失败：' + e.message;
    });
  }
  root.querySelector('#pt-refresh').addEventListener('click', refreshPanel);
  var capImg = root.querySelector('#pt-captcha-img'),
      capIn = root.querySelector('#pt-captcha'),
      capGo = root.querySelector('#pt-captcha-go'),
      loginGo = root.querySelector('#pt-login-go'),
      loginState = root.querySelector('#pt-login-state'), imagehash = '';
  capGo.addEventListener('click', async function () {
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
    loginGo.disabled = true; loginState.textContent = '登录中…';
    try {
      var r = await call('login', { imagestring: capIn.value.trim(), imagehash: imagehash });
      if (r.error) { loginState.textContent = r.error + '（验证码可能已过期，重新获取）'; }
      else {
        loginState.textContent = r.message; renderNote(r); refreshPanel();
        TTD.notify(r.message, 'success');
      }
    } catch (e) { loginState.textContent = '登录失败：' + e.message; }
    loginGo.disabled = false;
  });
  refreshPanel();
  var searching = false, doneIds = {};
  async function search() {
    if (searching) return;
    var q = kw.value.trim();
    if (!q) { status.textContent = '先输入关键词'; kw.focus(); return; }
    searching = true; go.disabled = true; go.textContent = '搜索中…';
    status.textContent = '搜索中…';
    try {
      var r = await call('search', { kw: q });
      renderNote(r);
      if (r.error) { status.textContent = r.error; list.innerHTML = ''; empty.hidden = true; }
      else {
        var items = r.items || [];
        status.textContent = '「' + q + '」共 ' + items.length + ' 条，免费 ' +
          items.filter(function (i) { return i.free; }).length + ' 条';
        empty.hidden = items.length > 0;
        list.innerHTML = '';
        items.forEach(function (it) {
          var el = document.createElement('div'); el.className = 'pt-item';
          var tags = ['<span class="pt-tag ' + (it.free ? 'free' : 'paid') + '">' +
            (it.free ? '免费' + (it.free_until ? '至 ' + esc(it.free_until) : '') : '非免费') + '</span>'];
          if (it.size) tags.push('<span class="pt-tag">' + esc(it.size) + '</span>');
          tags.push('<span class="pt-tag">做种 ' + esc(it.seeders) + '</span>');
          el.innerHTML = '<div class="pt-title" title="' + esc(it.title) + '">' + esc(it.title) +
            '</div><div class="pt-tags">' + tags.join('') +
            '</div><div class="pt-btns"><button type="button" class="primary">加入 qB</button></div>';
          var btn = el.querySelector('button');
          if (doneIds[it.id]) { btn.textContent = '已加入'; btn.disabled = true; btn.classList.add('done'); }
          btn.addEventListener('click', async function () {
            if (btn.disabled) return;
            btn.disabled = true; btn.textContent = '加入中…';
            try {
              var rr = await call('add', { id: it.id, title: it.title, free: !!it.free });
              TTD.notify(rr.error || rr.message || '已加入 qB', rr.error ? 'error' : 'success');
              if (rr.error) { btn.textContent = '加入 qB'; btn.disabled = false; }
              else { doneIds[it.id] = 1; btn.textContent = '已加入'; btn.classList.add('done'); refreshPanel(); }
            } catch (e) {
              TTD.notify(e.message, 'error');
              btn.textContent = '加入 qB'; btn.disabled = false;
            }
          });
          list.appendChild(el);
        });
      }
    } catch (e) { status.textContent = '搜索失败：' + e.message; }
    searching = false; go.disabled = false; go.textContent = '搜索';
  }
  go.addEventListener('click', search);
  kw.addEventListener('keydown', function (e) { if (e.key === 'Enter') search(); });
})();
