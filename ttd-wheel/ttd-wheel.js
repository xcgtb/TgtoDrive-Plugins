/* ttd-wheel v1 */
;(()=>{
'use strict';
const md=window.MediaDiscovery,id='ttd-wheel-section',title='随机选片';
if(!md||md.wheel||typeof md.mount!=='function')return;
const $=(s,p=document)=>p.querySelector(s);
const esc=x=>String(x??'').replace(/[&<>"]/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[k]));
const style=document.createElement('style');style.textContent=`
.tw-scope{position:relative;overflow:hidden;border-radius:24px;padding:22px 14px 30px;color:#fff;font-size:14px;line-height:1.5;
 background:radial-gradient(600px 300px at 15% 0%,#7c3aed88,transparent 60%),radial-gradient(600px 320px at 85% 10%,#ec489988,transparent 60%),radial-gradient(700px 420px at 50% 110%,#0ea5e988,transparent 60%),linear-gradient(160deg,#0b0620,#1b0f3b 45%,#0a1a3a);
 background-size:180% 180%;animation:tw-bg 9s ease-in-out infinite alternate}
@keyframes tw-bg{from{background-position:0% 0%}to{background-position:100% 100%}}
.tw-scope *{box-sizing:border-box}
.tw-head{text-align:center;position:relative;z-index:3}
.tw-head h2{margin:0;font-size:30px;letter-spacing:2px;background:linear-gradient(90deg,#f0abfc,#fbbf24,#22d3ee,#a3e635,#f0abfc);background-size:200%;-webkit-background-clip:text;background-clip:text;color:transparent;animation:tw-bg 4s linear infinite;filter:drop-shadow(0 0 12px #ec489966)}
.tw-head p{margin:6px 0 0;color:#c7d2fe;font-size:13px}
.tw-msg{text-align:center;min-height:30px;margin:12px 0 2px;font-size:17px;font-weight:800;color:#fde68a;text-shadow:0 0 14px #f59e0baa;position:relative;z-index:3}
.tw-wrap{position:relative;width:min(94vw,560px);aspect-ratio:1;margin:8px auto 4px}
.tw-pointer{position:absolute;left:50%;top:-6px;transform:translateX(-50%);z-index:6;width:0;height:0;border-left:16px solid transparent;border-right:16px solid transparent;border-top:30px solid #fbbf24;filter:drop-shadow(0 0 10px #f59e0b)}
.tw-ring{position:absolute;inset:0;border-radius:50%;border:3px solid #a855f7;box-shadow:0 0 24px #a855f7aa,0 0 70px #ec489966,inset 0 0 60px #7c3aed55;background:radial-gradient(circle,#ffffff14 0 34%,transparent 35%),conic-gradient(from 0deg,#ec489933,#f59e0b33,#22c55e33,#06b6d433,#8b5cf633,#ec489933)}
.tw-bulb{position:absolute;width:11px;height:11px;border-radius:50%;transform:translate(-50%,-50%);z-index:2;animation:tw-blink .7s steps(2) infinite}
@keyframes tw-blink{50%{opacity:.25;filter:none}}
.tw-wheel{position:absolute;inset:0;z-index:3;will-change:transform}
.tw-card{position:absolute;left:50%;top:50%;width:20%;border-radius:13px;overflow:hidden;background:#111827;border:2px solid #ffffff55;box-shadow:0 8px 22px #0009;transition:filter .4s,border-color .3s}
.tw-card .tw-pic{position:relative;aspect-ratio:2/3;background:linear-gradient(145deg,#6d28d9,#172642);color:#fff}
.tw-card .tw-pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .45s}
.tw-card .tw-pic img.tw-in{opacity:1}
.tw-card.skel .tw-pic{animation:tw-pulse 1.1s ease-in-out infinite alternate}
@keyframes tw-pulse{from{filter:brightness(.75)}to{filter:brightness(1.25)}}
.tw-card .tw-pic span{position:absolute;inset:12%;display:flex;align-items:center;justify-content:center;text-align:center;font-weight:800;font-size:12px}
.tw-card .tw-name{padding:4px 6px;font-size:11px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:#000a}
.tw-card.dim{filter:grayscale(.7) brightness(.55)}
.tw-card.win{border-color:#fbbf24;box-shadow:0 0 0 3px #f59e0b,0 0 34px #f59e0b,0 0 80px #ec4899;z-index:5}
.tw-hub{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);z-index:7;width:27%;aspect-ratio:1;border-radius:50%;border:3px solid #f0abfc;cursor:pointer;color:#fff;font-weight:900;font-size:clamp(17px,4.5vw,24px);letter-spacing:2px;
 background:radial-gradient(circle at 35% 30%,#f472b6,#9333ea 55%,#312e81);box-shadow:0 0 26px #d946efaa,0 10px 30px #000a,inset 0 2px 10px #fff8;transition:transform .15s}
.tw-hub:hover{transform:translate(-50%,-50%) scale(1.06)}
.tw-hub:disabled{opacity:.75;cursor:wait}
.tw-actions{text-align:center;position:relative;z-index:3;margin-top:10px}
.tw-btn{font-size:14px;font-weight:800;border:1px solid #f0abfc88;border-radius:999px;padding:9px 22px;background:#ffffff1c;color:#fff;cursor:pointer;backdrop-filter:blur(6px);box-shadow:0 0 16px #a855f766}
.tw-btn:disabled{opacity:.5;cursor:wait}
.tw-detail{margin:14px auto 0;max-width:560px;background:#ffffff14;border:1px solid #f0abfc55;border-radius:16px;padding:14px 16px;text-align:left;position:relative;z-index:3}
.tw-detail h3{margin:0 0 6px;font-size:18px}
.tw-detail .tw-meta{color:#fde68a;font-size:13px;font-weight:700;margin-bottom:6px}
.tw-detail p{margin:0;color:#e0e7ff;font-size:13px;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.tw-detail .tw-links{margin-top:10px;display:flex;gap:8px;flex-wrap:wrap}
.tw-hist{margin:14px auto 0;max-width:560px;text-align:left;position:relative;z-index:3}
.tw-hist h4{margin:0 0 6px;color:#c7d2fe;font-size:13px}
.tw-hist div{color:#e0e7ff;font-size:13px;padding:3px 0;border-bottom:1px solid #ffffff1a}
.tw-card{cursor:pointer}
.tw-empty{padding:60px 20px;text-align:center;color:#c7d2fe}
.tw-confetti{position:absolute;inset:0;pointer-events:none;overflow:hidden;z-index:9}
.tw-confetti i{position:absolute;top:-16px;width:9px;height:15px;border-radius:2px;animation:tw-fall linear forwards}
@keyframes tw-fall{to{transform:translateY(110vh) rotate(760deg);opacity:.9}}
.tw-fire{position:absolute;width:7px;height:7px;border-radius:50%;z-index:9;pointer-events:none;animation:tw-burst 1.1s ease-out forwards}
@keyframes tw-burst{to{transform:translate(var(--dx),var(--dy)) scale(.2);opacity:0}}`;
document.head.append(style);
let host,stage,picks=[],spinning=false,spun=false,rotation=0,loadSeq=0;
const posterCache=new Map(),loadedPosters=new Set();
let serverUrl='',soundOn=true,excludeSeen=true;
try{soundOn=localStorage.getItem('tw-sound')!=='0';excludeSeen=localStorage.getItem('tw-exclude')!=='0'}catch(e){}
const hist=()=>{try{return JSON.parse(localStorage.getItem('tw-history')||'[]')}catch(e){return[]}};
const saveHist=h=>{try{localStorage.setItem('tw-history',JSON.stringify(h.slice(0,30)))}catch(e){}};
let audioCtx=null,audioOut=null,noiseBuf=null,tickStep=0;
function unlockAudio(){
 // iOS Safari: AudioContext 必须在用户手势里同步创建并 resume，否则一直 suspended 没声音
 try{
  const AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return null;
  if(!audioCtx){
   audioCtx=new AC();
   // 主输出：低通柔化高频 + 压缩防叠加爆音，整体音量适中
   const filter=audioCtx.createBiquadFilter();
   filter.type='lowpass';filter.frequency.value=5200;filter.Q.value=.4;
   const comp=audioCtx.createDynamicsCompressor();
   comp.threshold.value=-20;comp.knee.value=18;comp.ratio.value=5;
   comp.attack.value=.004;comp.release.value=.18;
   const master=audioCtx.createGain();master.gain.value=.9;
   filter.connect(master);master.connect(comp);comp.connect(audioCtx.destination);
   audioOut=filter;
   // 木鱼敲击用的短噪声（只建一次复用）
   noiseBuf=audioCtx.createBuffer(1,audioCtx.sampleRate*.05,audioCtx.sampleRate);
   const ch=noiseBuf.getChannelData(0);
   for(let i=0;i<ch.length;i++)ch[i]=(Math.random()*2-1)*Math.pow(1-i/ch.length,2);
   // 播放一小段静音 buffer 完成 iOS 解锁
   const buf=audioCtx.createBuffer(1,1,22050),src=audioCtx.createBufferSource();
   src.buffer=buf;src.connect(audioCtx.destination);src.start(0);
  }
  if(audioCtx.state==='suspended')audioCtx.resume();
  return audioCtx;
 }catch(e){return null}
}
// 单个泛音：柔和起音 + 指数衰减，像敲击/拨弦，不用方波的刺耳感
function partial(freq,dur,type,vol,when,attack){
 const ctx=audioCtx;if(!ctx||!audioOut)return;
 const t=ctx.currentTime+(when||0),o=ctx.createOscillator(),g=ctx.createGain();
 o.type=type||'sine';o.frequency.value=freq;
 const a=attack==null?.006:attack;
 g.gain.setValueAtTime(.0001,t);
 g.gain.exponentialRampToValueAtTime(Math.max(vol,.0002),t+a);
 g.gain.exponentialRampToValueAtTime(.0001,t+dur);
 o.connect(g).connect(audioOut);o.start(t);o.stop(t+dur+.05);
}
// 木鱼敲击声：短噪声敲击 + 木质共鸣腔基频，带一点风铃泛音
function woodTick(freq,when){
 const ctx=audioCtx;if(!ctx||!audioOut)return;
 const t=ctx.currentTime+(when||0);
 try{
  const src=ctx.createBufferSource();src.buffer=noiseBuf;
  const bp=ctx.createBiquadFilter();bp.type='bandpass';
  bp.frequency.value=freq*2.6;bp.Q.value=1.1;
  const g=ctx.createGain();
  g.gain.setValueAtTime(.05,t);g.gain.exponentialRampToValueAtTime(.0001,t+.045);
  src.connect(bp);bp.connect(g);g.connect(audioOut);src.start(t);src.stop(t+.06);
 }catch(e){}
 partial(freq,.16,'sine',.11,when,.003);          // 木鱼腔体
 partial(freq*2.02,.09,'sine',.035,when,.003);    // 木质泛音
 partial(freq*3.9,.32,'sine',.014,when,.008);     // 一点风铃余韵
}
// 拨弦/风铃音：基频 + 八度 + 高泛音，长衰减
function pluck(freq,when,vol,dur){
 partial(freq,dur||.9,'sine',vol,when,.008);
 partial(freq*2,(dur||.9)*.65,'sine',vol*.32,when,.008);
 partial(freq*3.01,(dur||.9)*.4,'sine',vol*.1,when,.01);
}
function playSound(fn){
 if(!soundOn)return;
 try{
  const ctx=unlockAudio();if(!ctx)return;
  if(ctx.state==='running')fn();
  else ctx.resume().then(()=>{if(soundOn)fn()}).catch(()=>{});
 }catch(e){}
}
// 转动滴答：五声音阶木鱼声轮换，音高柔和不刺耳
const TICK_NOTES=[659.25,783.99,880,987.77,783.99,880]; // E5 G5 A5 B5
const tickSound=()=>playSound(()=>woodTick(TICK_NOTES[tickStep++%TICK_NOTES.length],0));
// 选中庆祝：上行琶音 C5-E5-G5-C6-E6 + 结尾和弦垫音
const winSound=()=>playSound(()=>{
 [523.25,659.25,783.99,1046.5,1318.5].forEach((f,i)=>pluck(f,i*.11,.1-i*.008,1));
 [523.25,659.25,783.99].forEach(f=>partial(f,1.4,'sine',.028,.58,.03));
 pluck(1567.98,.62,.035,1.1); // G6 风铃闪光收尾
});
async function detailOf(w){
 const type=(w.type==='tv'||w.media_type==='tv')?'tv':'movie';
 const tid=w.tmdb_id||w.tmdbId||String(w.key||'').split(':').pop();
 if(!tid||!/^\d+$/.test(String(tid)))return null;
 try{const d=await api('/api/media/details/tmdb/'+type+'/'+tid);return d.data||d}catch(e){return null}
}
function metaLine(w,d){
 const rating=d&&(d.vote_average??d.rating??d.score);
 const genres=(d&&d.genres)||w.genres||[];
 const g=genres.map(x=>typeof x==='string'?x:(x.name||'')).filter(Boolean).slice(0,3).join(' / ');
 return [w.year||(d&&(d.release_date||d.first_air_date||'').slice(0,4)),
  rating?'⭐ '+Number(rating).toFixed(1):'',g,
  (w.type==='tv'||w.media_type==='tv')?'剧集':'电影'].filter(Boolean).join(' · ');
}
async function showDetail(w){
 const box=$('#tw-detail',stage);if(!box)return;
 box.hidden=false;
 box.innerHTML='<h3>《'+esc(w.title||'')+'》</h3><div class="tw-meta">'+esc(metaLine(w,null))+'</div><p>简介加载中…</p>';
 const d=await detailOf(w);
 if(!document.body.contains(box))return;
 const overview=d&&(d.overview||d.summary||d.introduction)||'暂无简介';
 const tid=w.tmdb_id||String(w.key||'').split(':').pop();
 const type=(w.type==='tv'||w.media_type==='tv')?'tv':'movie';
 let links='';
 if(serverUrl&&w.image_id)links+='<a class="tw-btn" target="_blank" rel="noopener" href="'+esc(serverUrl.replace(/\/$/,''))+'/web/index.html#!/item?id='+esc(w.image_id)+'">▶ Emby 打开</a>';
 if(tid)links+='<a class="tw-btn" target="_blank" rel="noopener" href="https://www.themoviedb.org/'+type+'/'+esc(tid)+'">TMDB 详情</a>';
 box.innerHTML='<h3>《'+esc(w.title||'')+'》</h3><div class="tw-meta">'+esc(metaLine(w,d))+'</div><p>'+esc(overview)+'</p>'
  +(links?'<div class="tw-links">'+links+'</div>':'');
}
function renderHist(){
 const box=$('#tw-hist',stage);if(!box)return;
 const h=hist();
 box.innerHTML=h.length?'<h4>🕘 历史选中</h4>'+h.slice(0,8).map(x=>'<div>'+esc(x.date)+' 《'+esc(x.title)+'》</div>').join('')
  +'<div style="border:0"><button class="tw-btn" data-tw="clearhist" style="padding:4px 14px;font-size:12px">清空历史</button></div>':'';
}
async function api(path){
 const r=await fetch(path,{cache:'no-store',credentials:'same-origin'});
 const j=await r.json().catch(()=>null);
 if(!r.ok||!j||j.success===false)throw Error((j&&(j.error||j.message))||('HTTP '+r.status));
 return j.data??j;
}
const rows=x=>Array.isArray(x)?x:(x.items||x.works||x.results||x.list||[]);
const imgUrl=w=>'/api/media/inventory/servers/'+encodeURIComponent(w._sid)+'/images/'+encodeURIComponent(w.image_id);
function preload(w){
 const url=imgUrl(w);
 if(loadedPosters.has(url))return Promise.resolve(true);
 if(posterCache.has(url))return posterCache.get(url);
 const job=new Promise(resolve=>{
  let tries=0;
  const attempt=()=>{
   const img=new Image();let done=false;
   const finish=ok=>{if(done)return;done=true;
    if(ok)loadedPosters.add(url);else posterCache.delete(url);
    resolve(ok)};
   const timer=setTimeout(()=>{img.onload=img.onerror=null;img.src='';
    if(++tries<3)setTimeout(attempt,300*tries);else finish(false)},3000);
   img.onload=()=>{clearTimeout(timer);finish(img.naturalWidth>0)};
   img.onerror=()=>{clearTimeout(timer);
    if(++tries<3)setTimeout(attempt,300*tries);else finish(false)};
   img.src=url+(tries?'?retry='+tries:'');
  };attempt();
 });
 posterCache.set(url,job);return job;
}
function showPoster(i,w){
 const card=stage.querySelector('.tw-card[data-i="'+i+'"]');if(!card)return;
 const pic=card.querySelector('.tw-pic');if(!pic||pic.querySelector('img'))return;
 const img=document.createElement('img');
 img.loading='eager';img.decoding='async';img.alt='';
 img.onerror=()=>{loadedPosters.delete(imgUrl(w));img.remove()};
 img.src=imgUrl(w);pic.append(img);
 requestAnimationFrame(()=>img.classList.add('tw-in'));
}
function swapCard(i,w){
 const card=stage.querySelector('.tw-card[data-i="'+i+'"]');if(!card)return;
 card.querySelector('.tw-name').textContent=w.title||'未命名';
 const pic=card.querySelector('.tw-pic');
 pic.querySelector('span').textContent=w.title||'影视';
 const img=pic.querySelector('img');if(img)img.remove();
}
async function fillPosters(seq,queue){
 // 8 张并发异步填入，不阻塞转盘；失败且还没开转时从片池补一部
 await Promise.all(picks.map(async(w,i)=>{
  let cur=w;
  while(seq===loadSeq){
   const ok=await preload(cur);
   if(seq!==loadSeq)return;
   if(ok){showPoster(i,cur);return}
   if(spinning||spun||!queue.length)return;
   cur=queue.shift();picks[i]=cur;swapCard(i,cur);
  }
 }));
 if(seq!==loadSeq)return;
 // 后台预热下一批候选（限并发 3），换一批时海报多半已缓存
 const warm=queue.slice(0,16);let idx=0;
 await Promise.all(Array.from({length:3},async()=>{
  while(idx<warm.length&&seq===loadSeq)await preload(warm[idx++]);
 }));
}
async function load(){
 const seq=++loadSeq;
 picks=[];spun=false;rotation=0;
 render('🎡 正在抽片…',true);
 try{
  const servers=rows(await api('/api/media/inventory/servers'));
  if(!servers.length)throw Error('还没有配置媒体库服务器');
  const sid=servers[0].id;serverUrl=servers[0].server_url||servers[0].url||'';
  const data=await api('/api/media/inventory/servers/'+encodeURIComponent(sid)+'/works?view=all&sort=recent&page=1&page_size=50');
  if(seq!==loadSeq)return;
  let pool=rows(data).filter(w=>w.image_id&&!(w.played||w.is_played||w.user_data?.Played)).map(w=>({...w,_sid:sid}));
  if(excludeSeen){const seen=new Set(hist().map(x=>x.title));const fresh=pool.filter(w=>!seen.has(w.title));if(fresh.length>=8)pool=fresh}
  pool.sort(()=>Math.random()-.5);
  if(!pool.length)throw Error('最近入库没有带海报的片');
  picks=pool.slice(0,8);
  render('点中间「开转」，指针停在哪部看哪部');
  fillPosters(seq,pool.slice(8));
 }catch(e){if(seq===loadSeq)stage.innerHTML='<div class="tw-empty">加载失败：'+esc(e.message)+'<br><br><button class="tw-btn" data-tw="reload">重试</button></div>'}
}
function poster(w){
 const src=w.image_id?imgUrl(w):'';
 const img=src&&loadedPosters.has(src)?'<img class="tw-in" loading="eager" decoding="async" src="'+esc(src)+'" alt="">':'';
 return '<div class="tw-pic"><span>'+esc(w.title||'影视')+'</span>'+img+'</div>';
}
const COLORS=['#f472b6','#fbbf24','#22d3ee','#a3e635','#a78bfa','#fb7185','#38bdf8','#facc15'];
function render(msg,skeleton){
 const bulbs=Array.from({length:24},(_,i)=>{
  const a=i*15*Math.PI/180,x=50+49*Math.sin(a),y=50-49*Math.cos(a),c=COLORS[i%8];
  return '<i class="tw-bulb" style="left:'+x+'%;top:'+y+'%;background:'+c+';box-shadow:0 0 12px '+c+';animation-delay:'+(i%2*.35)+'s"></i>';
 }).join('');
 const list=skeleton?Array.from({length:8},()=>({title:'抽片中…'})):picks;
 const cards=list.map((w,i)=>{
  const a=i*45;
  // 风车式：海报顶部朝外、底部朝圆心，不做反向旋转，停下时八张统一径向朝外
  const tr='translate(-50%,-50%) rotate('+a+'deg) translateY(-95%)';
  return '<article class="tw-card'+(skeleton?' skel':'')+'" data-i="'+i+'" data-base="'+tr+'" style="transform:'+tr+'">'
   +poster(w)+'<div class="tw-name">'+esc(w.title||'未命名')+'</div></article>';
 }).join('');
 stage.innerHTML='<div class="tw-head"><h2>🎡 随机选片转盘</h2><p>最近入库 50 部抽 8 部 · 不知道看啥就转</p></div>'
  +'<div class="tw-msg" id="tw-msg">'+esc(msg)+'</div>'
  +'<div class="tw-wrap"><div class="tw-pointer"></div><div class="tw-ring"></div>'+bulbs
  +'<div class="tw-wheel" id="tw-wheel" style="transform:rotate('+rotation+'deg)">'+cards+'</div>'
  +'<button class="tw-hub" data-tw="spin"'+(skeleton?' disabled':'')+'>'+(skeleton?'抽片中':'开转')+'</button></div>'
  +'<div class="tw-actions"><button class="tw-btn" data-tw="reload">🎲 换一批</button> '
  +'<button class="tw-btn" data-tw="sound">'+(soundOn?'🔊 音效开':'🔇 音效关')+'</button> '
  +'<button class="tw-btn" data-tw="exclude">'+(excludeSeen?'🚫 排除选过':'👀 不排除')+'</button></div>'
  +'<div class="tw-detail" id="tw-detail" hidden></div><div class="tw-hist" id="tw-hist"></div>';
 renderHist();
 stage.querySelectorAll('img').forEach(img=>{img.onerror=()=>img.remove()});
}
function celebrate(){
 const box=document.createElement('div');box.className='tw-confetti';stage.append(box);
 for(let i=0;i<130;i++){
  const p=document.createElement('i');
  p.style.left=Math.random()*100+'%';p.style.background=COLORS[i%8];
  p.style.animationDuration=(1.8+Math.random()*1.6)+'s';p.style.animationDelay=(Math.random()*.5)+'s';
  p.style.transform='rotate('+(Math.random()*360)+'deg)';box.append(p);
 }
 const wrap=$('.tw-wrap',stage),wr=wrap.getBoundingClientRect(),sr=stage.getBoundingClientRect();
 for(let b=0;b<4;b++){
  const cx=wr.left-sr.left+wr.width*(.2+.2*b),cy=wr.top-sr.top+wr.height*(.25+.15*b);
  for(let i=0;i<26;i++){
   const s=document.createElement('i');s.className='tw-fire';
   const a=Math.random()*Math.PI*2,d=60+Math.random()*110;
   s.style.left=cx+'px';s.style.top=cy+'px';s.style.background=COLORS[(b+i)%8];
   s.style.boxShadow='0 0 12px '+COLORS[(b+i)%8];
   s.style.setProperty('--dx',Math.cos(a)*d+'px');s.style.setProperty('--dy',Math.sin(a)*d+'px');
   s.style.animationDelay=(b*.22)+'s';stage.append(s);setTimeout(()=>s.remove(),1800);
  }
 }
 setTimeout(()=>box.remove(),4200);
}
function spin(){
 unlockAudio(); // 必须在点击手势同步栈里解锁，定时器里建的 AudioContext 在 iOS 上没声音
 if(spinning||!picks.length)return;spinning=true;spun=true;
 tickStep=0;tickSound();
 const win=Math.floor(Math.random()*picks.length);
 const wheel=$('#tw-wheel',stage),hub=$('.tw-hub',stage),msg=$('#tw-msg',stage);
 stage.querySelectorAll('.tw-card').forEach(c=>{c.classList.remove('win','dim');if(c.dataset.base)c.style.transform=c.dataset.base});
 hub.disabled=true;hub.textContent='转动中';
 msg.textContent='🎡 转盘转动中…今晚看啥呢？';
 // 滴答间隔随转盘减速逐渐拉长（110ms→约450ms），和动画同步不抢拍
 const tickStart=Date.now();
 const tickLoop=()=>{
  if(!spinning)return;
  const elapsed=Date.now()-tickStart;
  if(elapsed>=5050)return;
  tickSound();
  const p=elapsed/5200;
  setTimeout(tickLoop,110+340*p*p);
 };
 setTimeout(tickLoop,120);
 const base=Math.ceil(rotation/360)*360;
 rotation=base+360*6-win*45;
 wheel.style.transition='transform 5.2s cubic-bezier(.1,.75,.08,1)';
 wheel.style.transform='rotate('+rotation+'deg)';
 setTimeout(()=>{
  spinning=false;hub.disabled=false;hub.textContent='再转';
  stage.querySelectorAll('.tw-card').forEach((c,i)=>{
   if(i===win){c.classList.add('win');
    c.style.transform=c.style.transform+' scale(1.38)';
   }else c.classList.add('dim');
  });
  msg.textContent='🎉 指针停在《'+(picks[win].title||'')+'》！今晚就看它';
  winSound();celebrate();showDetail(picks[win]);
  const h=hist();h.unshift({title:picks[win].title||'',date:new Date().toLocaleDateString('zh-CN')});saveHist(h);renderHist();
 },5350);
}
function mount(o){
 if(!o.navBody||!o.envSections||document.getElementById(id))return;
 const nav=document.createElement('div');
 nav.className='nav-item media-discovery-nav-item';nav.dataset.target=id;nav.dataset.title=title;
 nav.innerHTML='<span class="nav-icon-emoji">🎡</span><span class="nav-text">'+title+'</span>';
 nav.onclick=()=>{unlockAudio();o.onNavigate(nav)};
 const chase=$('[data-target="ttd-chase-section"]',o.navBody);
 const cal=$('[data-target="media-calendar-section"]',o.navBody);
 if(chase)chase.after(nav);else if(cal)cal.after(nav);else o.navBody.append(nav);
 host=document.createElement('div');host.id=id;host.className='config-group media-discovery-section';
 host.dataset.title=title;host.dataset.featurePage='media-discovery';
 stage=document.createElement('div');stage.className='tw-scope md-page';host.append(stage);o.envSections.append(host);
 stage.addEventListener('pointerdown',()=>unlockAudio(),{passive:true});
 stage.addEventListener('touchend',()=>unlockAudio(),{passive:true});
 stage.addEventListener('click',e=>{
  unlockAudio();
  const card=e.target.closest('.tw-card');
  if(card&&!spinning&&picks[+card.dataset.i]){showDetail(picks[+card.dataset.i]);return}
  const b=e.target.closest('[data-tw]');if(!b||b.disabled)return;
  if(b.dataset.tw==='spin')spin();
  else if(b.dataset.tw==='sound'){soundOn=!soundOn;try{localStorage.setItem('tw-sound',soundOn?'1':'0')}catch(err){}b.textContent=soundOn?'🔊 音效开':'🔇 音效关';if(soundOn)tickSound()}
  else if(b.dataset.tw==='exclude'){excludeSeen=!excludeSeen;try{localStorage.setItem('tw-exclude',excludeSeen?'1':'0')}catch(err){}if(!spinning)load()}
  else if(b.dataset.tw==='clearhist'){saveHist([]);renderHist()}
  else if(!spinning)load();
 });
}
const baseMount=md.mount,baseActivate=md.activate,basePage=md.isPage;
md.mount=function(o){const r=baseMount.call(this,o);try{mount(o)}catch(e){console.error('转盘初始化失败',e)}return r};
md.activate=function(t){
 if(t===id&&stage){try{md.deactivate?.();window.MediaInventory?.deactivate?.()}catch{} if(!picks.length)load();return}
 return baseActivate.call(this,t);
};
md.isPage=function(t){return t===id||basePage.call(this,t)};
md.wheel=true;
const ensure=()=>{try{
 if(document.getElementById(id))return true;
 const cal=document.querySelector('[data-target="media-calendar-section"]'),sec=document.getElementById('media-calendar-section');
 if(!cal||!sec)return false;
 mount({navBody:cal.parentElement,envSections:sec.parentElement,onNavigate(nav){
  document.querySelectorAll('.nav-item').forEach(d=>d.classList.remove('active'));nav.classList.add('active');
  document.querySelectorAll('.config-group').forEach(g=>g.classList.remove('active'));
  const t=document.getElementById(id);if(t)t.classList.add('active');md.activate(id)}});
 return !!document.getElementById(id)}catch(e){return false}};
let tries=0;const timer=setInterval(()=>{if(ensure()||++tries>60)clearInterval(timer)},500);
})();
