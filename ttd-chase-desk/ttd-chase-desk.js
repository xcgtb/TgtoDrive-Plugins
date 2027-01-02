/* ttd-chase-desk v1 */
/* 追更订阅 详情页按钮：只在影视发现作品详情的
   #media-work-detail-section .md-work-detail-actions 里、频道监控按钮旁
   加一个「追更订阅」按钮；资源卡 .md-resource-card 里有发布者
   .md-resource-publisher 时，在 .md-resource-actions 加「追更绑分享者」，
   带分享者+来源。原生订阅是本体频道监控，不改。结构对不上不注入。
   点击后把片名/年份/类型经插件页面动作
   pending_add 交给追更订阅侧栏页，并跳到该页自动搜索添加。
   订阅管理本体仍是声明式侧栏页，本脚本不挂载自己的页面、不劫持
   MediaDiscovery。由 plugin.py 注入 templates/index.html + static/，
   本体升级冲掉后靠定时心跳/打开追更页自动重新注入。 */
;(() => {
'use strict';
if (window.__ttdChaseDetail) return;
window.__ttdChaseDetail = true;

const PLUGIN_ID = 'ttd-chase-desk';
const PAGE_ID = 'main';
const NAV_TARGET = 'plugin-page-' + PLUGIN_ID.length + '-' + PLUGIN_ID + '-' + PAGE_ID;
const BELL = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 1 0-12 0c0 6-3 6-3 9h18c0-3-3-3-3-9M10 21h4"/></svg>';

const style = document.createElement('style');
style.textContent = '.cd-detail-btn{display:inline-flex;align-items:center;gap:6px}'
  + '.cd-detail-toast{position:fixed;bottom:12vh;left:50%;transform:translateX(-50%);z-index:2147483000;'
  + 'background:#122443;color:#fff;font-size:14px;padding:12px 20px;border-radius:14px;'
  + 'max-width:min(90vw,580px);width:max-content;box-shadow:0 12px 40px rgba(0,0,0,.2);pointer-events:none}';
document.head.append(style);

function toast(text) {
  const el = document.createElement('div');
  el.className = 'cd-detail-toast';
  el.setAttribute('role', 'status');
  el.textContent = text;
  document.body.append(el);
  setTimeout(() => el.remove(), 4200);
}

function detailInfo(section, monitor) {
  const h1 = section.querySelector('.md-work-detail-copy h1');
  const clone = h1 ? h1.cloneNode(true) : null;
  const yearText = clone ? (clone.querySelector('small')?.textContent || '') : '';
  clone?.querySelector('small')?.remove();
  const eyebrow = section.querySelector('.md-work-detail-eyebrow')?.textContent || '';
  return {
    title: (clone?.textContent || '').trim(),
    year: (yearText.match(/\d{4}/) || [''])[0],
    media_type: /电影/.test(eyebrow) ? 'movie' : 'tv',
    entity_key: monitor?.dataset?.itemKey || '',
  };
}

async function recordPending(info) {
  const sidebar = await fetch('/api/toolbox/plugins/sidebar',
    { credentials: 'same-origin', cache: 'no-store', headers: { 'X-Toolbox-Request': '1' } }).then((r) => r.json());
  const pages = sidebar.pages || sidebar.data?.pages || [];
  const entry = pages.find((p) => p.plugin_id === PLUGIN_ID && p.id === PAGE_ID);
  if (!entry || !entry.revision) throw new Error('追更订阅页面未启用');
  const res = await fetch(
    '/api/toolbox/plugins/' + PLUGIN_ID + '/pages/' + PAGE_ID + '/actions', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Toolbox-Request': '1' },
      body: JSON.stringify({ revision: entry.revision, action: 'pending_add', payload: info }),
    });
  if (!res.ok) throw new Error('pending_add HTTP ' + res.status);
}

async function onClick(section, monitor, btn, extra) {
  const info = { ...detailInfo(section, monitor), ...(extra || {}) };
  if (!info.title) { toast('没读到片名，请到追更订阅页手动搜索添加'); return; }
  const label = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = '打开追更订阅…';
  let recorded = false;
  try {
    await recordPending(info);
    recorded = true;
  } catch (e) {
    console.warn('追更订阅：片名传递失败，改走手动搜索', e);
  }
  const nav = document.querySelector('[data-target="' + NAV_TARGET + '"]');
  btn.disabled = false;
  btn.innerHTML = label;
  if (nav) {
    nav.click();
    if (!recorded) toast('已打开追更订阅，请点「添加订阅」搜索《' + info.title + '》');
  } else {
    toast('追更订阅页面暂不可用，请先在「我的插件」启用追更订阅后刷新');
  }
}

function insert(section) {
  const row = section.querySelector('.md-work-detail-actions');
  if (!row) return;
  const existing = row.querySelector('.cd-detail-btn');
  if (existing && existing.__cdBound) return;
  if (existing) existing.remove(); // 被序列化/克隆出来的死按钮，换新的
  const monitor = row.querySelector('[data-md-action="monitor"]');
  if (!monitor) return; // 演员详情只有「查看作品」，不加追更按钮
  const btn = document.createElement('button');
  btn.__cdBound = true; // JS 属性不随 innerHTML 序列化，死按钮能被识别换掉
  btn.type = 'button';
  btn.className = 'md-btn is-soft cd-detail-btn';
  btn.innerHTML = BELL + '<span>追更订阅</span>';
  btn.title = '把这部作品加入追更订阅';
  btn.addEventListener('click', (e) => {
    e.preventDefault();
    e.stopPropagation();
    void onClick(section, monitor, btn);
  });
  monitor.after(btn);
}

function cardInfo(card) {
  const pub = card.querySelector('.md-resource-publisher strong');
  const sharer = (pub?.textContent || '').trim();
  if (!sharer) return null;
  const badge = card.querySelector(
    '.md-resource-meta--identity .md-resource-brand-badge.is-accent');
  const spans = badge ? badge.querySelectorAll('span') : [];
  const source = (spans.length
    ? spans[spans.length - 1].textContent : '').trim();
  return { sharer, source };
}

function insertCards(section) {
  const monitor = section.querySelector(
    '.md-work-detail-actions [data-md-action="monitor"]');
  if (!monitor) return;
  section.querySelectorAll('.md-resource-card').forEach((card) => {
    const actions = card.querySelector('.md-resource-actions');
    const info = cardInfo(card);
    if (!actions || !info) return; // 无发布者/结构对不上不注入
    const existing = actions.querySelector('.cd-card-btn');
    if (existing && existing.__cdBound) return;
    if (existing) existing.remove();
    const btn = document.createElement('button');
    btn.__cdBound = true;
    btn.type = 'button';
    btn.className = 'md-btn cd-card-btn';
    btn.innerHTML = BELL + '<span>追更绑分享者</span>';
    btn.title = '追更并绑定分享者「' + info.sharer + '」';
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      void onClick(section, monitor, btn, cardInfo(card) || info);
    });
    actions.append(btn);
  });
}

function watch(section) {
  const run = () => { insert(section); insertCards(section); };
  run();
  new MutationObserver(run)
    .observe(section, { childList: true, subtree: true });
}

const existing = document.getElementById('media-work-detail-section');
if (existing) {
  watch(existing);
} else {
  const boot = new MutationObserver(() => {
    const section = document.getElementById('media-work-detail-section');
    if (section) {
      boot.disconnect();
      watch(section);
    }
  });
  boot.observe(document.documentElement, { childList: true, subtree: true });
}
})();
