import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const base = new URL('./', import.meta.url);
const [input,version] = process.argv.slice(2);
assert(input && /^\d+\.\d+\.\d+$/.test(version),'node build.mjs playlist.m3u 1.3.2');
const text = readFileSync(input,'utf8');
const host = 'caonima.898757.xyz';
const order = ['香港频道','中国频道','台湾频道','体育频道','精选频道','电影频道','4K UHD','新闻直播'];
const priority = name => {
  const pos = order.findIndex(v=>name.endsWith(v));
  return pos>=0 ? pos : name==='测试源' ? 100 : 50;
};
const groups = new Map(), domains = new Set([host]), keys = new Set();
let info, total=0;
for (const raw of text.split(/\r?\n/)) {
  const line = raw.trim();
  if (line.startsWith('#EXTINF:')) {info=line;total++;continue;}
  if (!info || !line || line.startsWith('#')) continue;
  const fields = Object.fromEntries([...info.matchAll(/([\w-]+)="([^"]*)"/g)].map(m=>[m[1],m[2]]));
  const title = info.replace(/^(?:[^",]|"[^"]*")*,/,'').trim() || fields['tvg-name'];
  info = null;
  const key = (fields['tvg-id']||'').replace(/^stream-/,'').replaceAll('-','');
  const name = fields['group-title'] || '其他';
  const url = new URL(line);
  const route = /^\/l\/([a-zA-Z0-9_-]{64})\/(play|index\.m3u8)$/.exec(url.pathname);
  assert(title && /^[a-f0-9]{32}$/.test(key) && !keys.has(key),'频道 ID 或名称错误');
  assert(route && url.host===host && /^https?:$/.test(url.protocol) && !url.username && !url.password && !url.search && !url.hash,'播放地址格式变化');
  keys.add(key);
  let logo=fields['tvg-logo']||'';
  if (logo) {
    const img=new URL(logo);
    if (!/^https?:$/.test(img.protocol) || img.username || img.password ||
      [...img.searchParams.keys()].some(k=>/token|secret|password|auth|signature|api_key/i.test(k))) logo='';
    else domains.add(img.hostname);
  }
  if(!groups.has(name)) groups.set(name,[]);
  const play=Number(route[2]==='play');
  groups.get(name).push({key,title,logo,path:route[1],play,rank:(logo?0:2)+play});
}
assert(total && keys.size===total,'M3U 内容不完整');
const table={}, categories=[], sizes=[];
for(const name of [...groups.keys()].sort((a,b)=>priority(a)-priority(b))) {
  const rows=groups.get(name).sort((a,b)=>a.rank-b.rank);
  const idx=categories.length;
  categories.push({name,id:'g-'+encodeURIComponent(name)});
  sizes.push(rows.length);
  for(const r of rows) table[r.key]=[r.title,idx,r.logo,r.path,r.play];
}
const js=readFileSync(new URL('src/main.js',base),'utf8').replace(/\r\n/g,'\n')
  .replace('__CATEGORIES__',()=>JSON.stringify(categories))
  .replace('__SIZES__',()=>JSON.stringify(sizes))
  .replace('__CHANNELS__',()=>JSON.stringify(table));
const path='packages/aptv.idjplugin';
const descriptor={id:'local.aptv.tgtolive',name:'APTV 电视直播',version,type:'video',adult:false,
  description:categories.length+' 个分组，'+keys.size+' 个频道。本地频道表加播放时自动刷新令牌，支持搜索。'};
const manifest={schema:1,...descriptor,author:{name:'xcgtb'},minAppVersion:'1.0.0',entry:'main.js',
  permissions:{http:[host],media:[...domains].sort(),storage:false},
  capabilities:['home','category','search','detail','play'],
  integrity:{files:{'main.js':'sha256-'+createHash('sha256').update(js).digest('base64')}}};
const pkg=JSON.stringify({manifest,files:{'main.js':js}});
assert(Buffer.byteLength(pkg)<2000000);
const directory={name:'TGTO 电视直播',plugins:[{...descriptor,manifest:'https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/'+path}]};
mkdirSync(fileURLToPath(new URL('packages/',base)),{recursive:true});
writeFileSync(new URL(path,base),pkg+'\n');
writeFileSync(new URL('subscription.json',base),JSON.stringify(directory,null,2)+'\n');
console.log(version,descriptor.description,Buffer.byteLength(pkg)+1);
