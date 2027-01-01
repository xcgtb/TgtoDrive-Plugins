// 可选离线浏览器回归。安装 playwright-core 后设置 CHROME_PATH 并运行 node tests/multiselect.cjs。
const assert = require('node:assert/strict');
const {chromium} = require('playwright-core');
const fs = require('node:fs');
const path = require('node:path');
const asset = ext => fs.readFileSync(path.join(__dirname, '..', 'page.' + ext), 'utf8');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH});
  try {
    const p = await browser.newPage({viewport: {width: 390, height: 830}});
    p.setDefaultTimeout(3500);
    await p.route('**/*', route => route.abort());
    await p.setContent('<style>body{background:#111a29;--ttd-text:#eff4ff;--ttd-bg:#111a29;--ttd-sub:#b6c0d4;color-scheme:dark}' + asset('css') + '</style>' + asset('html'));
    await p.evaluate(icon => {
      const item = (title, type, id) => ({title, type, type_label: type,
        url: 'https://example.invalid/' + id, password: 'code' + id});
      window.requests = [];
      window.TTD = {root: document, asset: () => icon, notify: () => {}, call: async (action, payload) => {
        if (action === 'status') return {enabled_types: ['115','123','guangya','magnet','ed2k']};
        if (action === 'search') return {items: [item('山海之间 S01E01 · 2160p','115',1),
          item('山海之间 S01E02 · 2160p','115',2),item('山海之间 电影版','magnet',3),
          item('山海之间 剧场版','123',4), item('山海之间 特别篇','ed2k',5)]};
        if (action !== 'transfer') throw new Error(action);
        requests.push(payload);
        return new Promise(resolve => {window.finish = resolve;});
      }};
    }, 'data:image/svg+xml;base64,' + fs.readFileSync(path.join(__dirname,'..','icons','sidebar.svg')).toString('base64'));
    await p.addScriptTag({content:asset('js')});
    const click = sel => p.click(sel);
    const count = () => p.evaluate(() => requests.length);
    const finish = reply => p.evaluate(r => window.finish(r), reply);
    await p.fill('#ps-kw','山海之间');
    await click('#ps-go');
    await click('#ps-multi');
    await click('[data-k=tv]');
    await click('#ps-select-visible');
    assert.equal(await p.locator('.ps-pick:checked').count(), 2);
    await click('[data-k=movie]');
    await click('.ps-title');
    assert.match(await p.innerText('#ps-more'), /其他分类已选 2/);
    await click('#ps-submit');
    assert.equal(await count(), 0);
    assert.equal(await p.locator('#ps-preview li').count(), 3);
    assert.match(await p.innerText('#ps-preview'), /离线到 115/);
    await click('#ps-exit');
    await click('[data-k=all]');
    await p.waitForFunction(() => document.querySelector('[data-k=all]').getAttribute('aria-pressed') === 'true');
    for (const width of [320,390,1440]) {
      await p.setViewportSize({width,height:830});
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), width);
      assert.equal(await p.locator('.ps-pick:checked').count(),3);
    }
    await click('#ps-submit');
    await click('#ps-submit');
    assert.equal(await count(),1);
    assert.equal(await p.isDisabled('#ps-go'),true);
    await finish({ok:true});
    assert.equal(await count(),2);
    await finish({error:'明确失败'});
    assert.equal(await count(),3);
    await finish({error:'核对回执',uncertain:true});
    assert.match(await p.innerText('#ps-summary'), /已提交 1 条 · 失败 1 条 · 待核对 1 条/);
    assert.deepEqual(await p.evaluate(() => requests.map(r => r.password)),['code1','code2','code3']);
    await click('#ps-multi');
    await click('#ps-select-visible');
    assert.equal(await p.locator('.ps-pick:checked').count(),3);
    await click('#ps-submit');
    await click('#ps-submit');
    await click('#ps-exit');
    await finish({ok:true});
    assert.equal(await count(),4);
    assert.match(await p.innerText('#ps-summary'), /未提交 2 条/);
    await click('.ps-btns .primary:enabled');
    await click('[data-k=movie]');
    assert.equal(await p.locator('.ps-btns .primary:enabled').count(),0);
    await finish({ok:true});
    assert.equal(await count(),5);
    console.log('PanSou multi-select OK');
  } finally { await browser.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
