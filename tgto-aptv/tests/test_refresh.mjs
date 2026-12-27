// APTV 刷新模拟测试：并发合并、失败冷却、超时、空订阅、部分缺失、上次成功优先。
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';

const src = readFileSync(new URL('../src/main.js', import.meta.url), 'utf8');
const K1 = 'a'.repeat(32), K2 = 'b'.repeat(32);
const path64 = 'x'.repeat(64);
const channels = {[K1]: ['频道一', 0, '', path64, 0], [K2]: ['频道二', 0, '', path64, 1]};
let seq = 0;

async function loadPlugin() {
  const js = src
    .replace('REFRESH_TIMEOUT_MS=8000', 'REFRESH_TIMEOUT_MS=60')
    .replace('__CATEGORIES__', () => JSON.stringify([{name: '分组', id: 'g-1'}]))
    .replace('__SIZES__', () => JSON.stringify([2]))
    .replace('__CHANNELS__', () => JSON.stringify(channels))
    + '\n// case ' + (++seq);
  assert.ok(!js.includes('__CATEGORIES__'));
  const {default: plugin} = await import(
    'data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
  return plugin;
}
const ep = k => 'ch-' + k.slice(0, 8) + '-' + k.slice(8, 12) + '-' + k.slice(12, 16)
  + '-' + k.slice(16, 20) + '-' + k.slice(20);
const playlist = (k, url) =>
  '#EXTM3U\n#EXTINF:-1 tvg-id="stream-' + k + '",频道\n' + url + '\n';
const okResp = text => ({ok: true, text: async () => text});
const bundled = 'https://caonima.898757.xyz/l/' + path64 + '/index.m3u8';
const realNow = Date.now;
let now = realNow();
Date.now = () => now;
const tick = () => new Promise(r => setTimeout(r, 10));

try {
  // 并发 5 次播放只刷新一次，全部用新地址
  {
    const plugin = await loadPlugin();
    let calls = 0;
    globalThis.fetch = async () => {
      calls++;
      await tick();
      return okResp(playlist(K1, 'https://example.test/fresh1.m3u8'));
    };
    const out = await Promise.all(Array.from({length: 5},
      () => plugin.play({episodeId: ep(K1)})));
    assert.equal(calls, 1);
    assert.ok(out.every(o => o.streams[0].url === 'https://example.test/fresh1.m3u8'));
    // TTL 内再播不刷新；部分缺失频道回退包内地址且不丢缓存
    const miss = await plugin.play({episodeId: ep(K2)});
    assert.equal(calls, 1);
    assert.ok(miss.streams[0].url.endsWith('/play'));
  }
  // 持续失败：5 次播放只刷新一次，冷却后恢复可再刷新
  {
    const plugin = await loadPlugin();
    let calls = 0, fail = true;
    globalThis.fetch = async () => {
      calls++;
      if (fail) throw Error('down');
      return okResp(playlist(K1, 'https://example.test/recovered.m3u8'));
    };
    for (let i = 0; i < 5; i++) {
      const out = await plugin.play({episodeId: ep(K1)});
      assert.equal(out.streams[0].url, bundled);
    }
    assert.equal(calls, 1);
    fail = false;
    const during = await plugin.play({episodeId: ep(K1)}); // 冷却内不重试
    assert.equal(calls, 1);
    assert.equal(during.streams[0].url, bundled);
    now += 61 * 1000; // 过冷却
    const after = await plugin.play({episodeId: ep(K1)});
    assert.equal(calls, 2);
    assert.equal(after.streams[0].url, 'https://example.test/recovered.m3u8');
  }
  // 空订阅算失败并冷却
  {
    const plugin = await loadPlugin();
    let calls = 0;
    globalThis.fetch = async () => { calls++; return okResp('#EXTM3U\n'); };
    await plugin.play({episodeId: ep(K1)});
    await plugin.play({episodeId: ep(K1)});
    assert.equal(calls, 1);
  }
  // 超时：无缓存时等超时后回退包内地址，且只请求一次
  {
    const plugin = await loadPlugin();
    let calls = 0;
    globalThis.fetch = () => { calls++; return new Promise(() => {}); };
    const out = await plugin.play({episodeId: ep(K1)});
    assert.equal(out.streams[0].url, bundled);
    await plugin.play({episodeId: ep(K1)});
    assert.equal(calls, 1);
  }
  // 有上次成功地址：过期后先用旧地址不阻塞，后台合并刷新，下次用新地址
  {
    const plugin = await loadPlugin();
    let calls = 0;
    globalThis.fetch = async () => {
      calls++;
      return okResp(playlist(K1, 'https://example.test/v' + calls + '.m3u8'));
    };
    const first = await plugin.play({episodeId: ep(K1)});
    assert.equal(first.streams[0].url, 'https://example.test/v1.m3u8');
    now += 31 * 60 * 1000; // 过 TTL
    globalThis.fetch = async () => {
      calls++;
      await tick();
      return okResp(playlist(K1, 'https://example.test/v2.m3u8'));
    };
    const stale = await Promise.all(Array.from({length: 3},
      () => plugin.play({episodeId: ep(K1)})));
    assert.ok(stale.every(o => o.streams[0].url === 'https://example.test/v1.m3u8'));
    await tick(); await tick();
    assert.equal(calls, 2); // 后台只刷一次
    const next = await plugin.play({episodeId: ep(K1)});
    assert.equal(next.streams[0].url, 'https://example.test/v2.m3u8');
  }
  // 包与订阅一致性：版本、完整性、占位符、刷新逻辑已进包
  {
    const sub = JSON.parse(readFileSync(new URL('../subscription.json', import.meta.url), 'utf8'));
    const pkg = JSON.parse(readFileSync(new URL('../packages/aptv.idjplugin', import.meta.url), 'utf8'));
    assert.equal(sub.plugins[0].version, pkg.manifest.version);
    assert.equal(sub.plugins[0].description, pkg.manifest.description);
    assert.ok(sub.plugins[0].manifest.includes('xcgtb/TgtoDrive-Plugins'));
    const js = pkg.files[pkg.manifest.entry];
    assert.equal(pkg.manifest.integrity.files[pkg.manifest.entry],
      'sha256-' + createHash('sha256').update(js).digest('base64'));
    assert.ok(!/__[A-Z][A-Z0-9_]+__/.test(js));
    for (const marker of ['REFRESH_COOLDOWN_MS', 'freshPromise', 'AbortController']) {
      assert.ok(js.includes(marker), marker + ' 未进包');
      assert.ok(src.includes(marker), marker + ' 不在源码');
    }
  }
  console.log('APTV refresh tests OK');
} finally {
  Date.now = realNow;
}
