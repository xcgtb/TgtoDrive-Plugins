// Preordered channel directory. No host API calls.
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
    const row=channels[keyOf(ep.startsWith('ch-')?ep:id)];
    const url='https://caonima.898757.xyz/l/'+row[3]+(row[4]?'/play':'/index.m3u8');
    return {streams:[{name:'直播',url,format:'hls'}]};
  }
};
