// Preordered channel directory. Playback refreshes stream tokens from the public subscription.
const SUB_URL='https://caonima.898757.xyz/sub/BDe6Mmqkwotc/playlist.m3u?profile=aptv';
const FRESH_TTL_MS=30*60*1000, REFRESH_TIMEOUT_MS=8000, REFRESH_COOLDOWN_MS=60*1000;
let freshCache=null, freshAt=0, freshPromise=null, failUntil=0;
async function fetchFresh() {
  const ctrl=typeof AbortController!=='undefined'?new AbortController():null;
  let timer=null;
  const timeout=new Promise((_,reject)=>{
    timer=setTimeout(()=>{ if(ctrl) ctrl.abort(); reject(Error('订阅刷新超时')); },REFRESH_TIMEOUT_MS);
  });
  try {
    const text=await Promise.race([(async()=>{
      const res=await fetch(SUB_URL,ctrl?{signal:ctrl.signal}:undefined);
      if(!res.ok) throw Error('订阅拉取失败');
      return res.text();
    })(),timeout]);
    const map={};
    let key=null;
    for(const raw of text.split(/\r?\n/)) {
      const line=raw.trim();
      if(line.startsWith('#EXTINF:')) {
        const m=/tvg-id="stream-([a-f0-9-]+)"/.exec(line);
        key=m?m[1].replace(/-/g,''):null;
      } else if(key && /^https?:\/\//.test(line)) {
        map[key]=line.replace(/^http:/,'https:');
        key=null;
      }
    }
    if(!Object.keys(map).length) throw Error('订阅为空');
    return map;
  } finally {
    if(timer) clearTimeout(timer);
  }
}
function refreshFresh() {
  // 并发播放合并为一次刷新；失败后冷却期内不重试，播放直接用旧地址/包内地址。
  if(freshPromise) return freshPromise;
  if(Date.now()<failUntil) return Promise.resolve(null);
  freshPromise=(async()=>{
    try {
      const map=await fetchFresh();
      freshCache=map; freshAt=Date.now(); failUntil=0;
      return map;
    } catch(e) {
      failUntil=Date.now()+REFRESH_COOLDOWN_MS;
      return null;
    } finally {
      freshPromise=null;
    }
  })();
  return freshPromise;
}
async function freshUrls() {
  if(freshCache && Date.now()-freshAt<FRESH_TTL_MS) return freshCache;
  if(freshCache) { refreshFresh(); return freshCache; } // 有上次成功地址先用，不阻塞播放，后台刷新
  return refreshFresh();
}
const categories=__CATEGORIES__;
const sizes=__SIZES__;
const channels=__CHANNELS__;
let keys;
function keyOf(id) {
  const key=String(id||'').replace(/^ch-/,'').replace(/-/g,'');
  if(!/^[a-f0-9]{32}$/.test(key)||!channels[key]) throw Error('频道不在当前列表');
  return key;
}
function card(key) {
  const row=channels[key];
  const group=categories[row[1]].name;
  const id='ch-'+key.slice(0,8)+'-'+key.slice(8,12)+'-'+key.slice(12,16)+'-'+key.slice(16,20)+'-'+key.slice(20);
  const c={id,title:row[0],remarks:group,tags:[group]};
  if(row[2]) c.cover=row[2];
  return c;
}
function pageOf(ids,p) {
  const page=Math.max(1,Math.floor(Number(p)||1));
  return {page,items:ids.slice((page-1)*48,page*48).map(card),hasMore:page*48<ids.length};
}
function list() {
  if(!keys) keys=Object.keys(channels);
  return keys;
}
function norm(str) {
  return String(str||'').toLowerCase().replace(/[\s._\-·]+/g,'');
}
export default {
  async home() {
    return {categories,items:list().slice(0,Math.min(12,sizes[0])).map(card)};
  },
  async category({id,page}) {
    const i=categories.findIndex(group=>group.id===id);
    if(i<0) return pageOf([],page);
    let offset=0;
    for(let g=0;g<i;g++) offset+=sizes[g];
    return pageOf(list().slice(offset,offset+sizes[i]),page);
  },
  async search({keyword,page}) {
    const q=norm(keyword);
    const exact=[],other=[];
    if(q) for(const key of list()) {
      const row=channels[key],title=norm(row[0]);
      if(title===q) exact.push(key);
      else if(title.includes(q)||norm(categories[row[1]].name).includes(q)) other.push(key);
    }
    return pageOf(exact.concat(other),page);
  },
  async detail({id}) {
    const c=card(keyOf(id));
    c.desc=c.remarks+' · 电视直播';
    c.lines=[{name:'直播',episodes:[{id:c.id,name:c.title}]}];
    return c;
  },
  async play({id,episodeId}) {
    const ep=String(episodeId||'').replace(/^ua-/,'');
    const key=keyOf(ep.startsWith('ch-')?ep:id);
    const row=channels[key];
    let url='https://caonima.898757.xyz/l/'+row[3]+(row[4]?'/play':'/index.m3u8');
    try {
      const fresh=await freshUrls().catch(()=>null);
      if(fresh && fresh[key]) url=fresh[key];
    } catch(e) {}
    return {streams:[{name:'直播',url,format:'hls'}]};
  }
};
