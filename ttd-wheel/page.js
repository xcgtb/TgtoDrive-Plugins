/* ttd-wheel v0.7.10：数据走 TTD.call('pool')，只读、无需令牌 */
'use strict';
const stage=TTD.root.querySelector('#tw-stage');
const esc=x=>String(x??'').replace(/[&<>"]/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[k]));
let picks=[],spinning=false,spun=false,rotation=0,loadSeq=0;
let soundOn=true,excludeSeen=true,history=[],histOpen=true;
let poolSize=null,sourceLabel='最近入库';
const saveState=()=>{TTD.setState({sound:soundOn,exclude:excludeSeen,histOpen:histOpen,history:history.slice(0,30)}).catch(()=>{})};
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
function metaLine(w){
 const g=(w.genres||[]).slice(0,3).join(' / ');
 return [w.year,w.score?'⭐ '+Number(w.score).toFixed(1):'',g,w.type,
  w.created_at?'入库 '+w.created_at:''].filter(Boolean).join(' · ');
}
async function copyText(text){
 try{await navigator.clipboard.writeText(text);return}catch(e){/* 沙箱 iframe 可能拦剪贴板，走兜底 */}
 const ta=document.createElement('textarea');
 ta.value=text;ta.readOnly=true;ta.style.position='fixed';ta.style.opacity='0';
 stage.appendChild(ta);ta.select();ta.setSelectionRange(0,text.length);
 let ok=false;try{ok=document.execCommand('copy')}catch(e){ok=false}
 ta.remove();if(!ok)throw Error('copy failed');
}
async function openTmdb(url,btn){
 // 宿主页面 sandbox="allow-scripts"，无 allow-popups：target=_blank 链接点了没反应。
 // 先用本体外链接口（若有），再试 window.open，被拦就复制链接让用户粘贴打开，不装死。
 try{if(typeof TTD.openUrl==='function'){TTD.openUrl(url);return}}catch(e){}
 let opened=null;
 try{opened=window.open(url,'_blank','noopener')}catch(e){opened=null}
 if(opened)return;
 try{
  await copyText(url);
  if(btn){const old=btn.textContent;btn.textContent='已复制链接 ✓';setTimeout(()=>{btn.textContent=old},1800)}
  if(typeof TTD.notify==='function')TTD.notify('TMDB 链接已复制，粘贴到浏览器打开','success');
 }catch(e){
  if(typeof TTD.notify==='function')TTD.notify('打开失败，链接：'+url,'error');
 }
}
function showDetail(w){
 const box=stage.querySelector('#tw-detail');if(!box)return;
 box.hidden=false;
 let links='';
 if(w.tmdb_id)links='<div class="tw-links"><button class="tw-btn tw-tmdb" data-tw="tmdb" data-url="https://www.themoviedb.org/'
  +(w.media_type==='tv'?'tv':'movie')+'/'+esc(w.tmdb_id)+'">TMDB 详情 ↗</button></div>';
 box.innerHTML='<h3>《'+esc(w.title||'')+'》</h3><div class="tw-meta">'+esc(metaLine(w))+'</div><p>'
  +esc(w.overview||'暂无简介')+'</p>'+links;
}
function renderHist(){
 const box=stage.querySelector('#tw-hist');if(!box)return;
 if(!history.length){box.innerHTML='';return}
 // 展开/收起状态随 saveState 持久化，刷新后按上次状态渲染，不先闪展开再折叠
 const head='<h4>🕘 历史选中（'+history.length+'） <button class="tw-btn tw-mini" data-tw="histtoggle">'
  +(histOpen?'收起':'展开')+'</button></h4>';
 box.innerHTML=histOpen?head+history.slice(0,8).map(x=>'<div>'+esc(x.date)+' 《'+esc(x.title)+'》</div>').join('')
  +'<div style="border:0"><button class="tw-btn tw-mini" data-tw="clearhist">清空历史</button></div>':head;
}
async function load(){
 const seq=++loadSeq;
 picks=[];spun=false;rotation=0;
 render('🎡 抽片中…',true);
 try{
  const data=await TTD.call('pool',{exclude:excludeSeen?history.map(x=>x.key?{key:x.key}:x.tmdb_id?{key:(x.media_type||'movie')+':'+x.tmdb_id}:{title:x.title}):[]});
  if(seq!==loadSeq)return;
  picks=(data&&data.picks)||[];
  // 来源文案按后端实际返回动态显示，拿不到就不报具体部数，不写死片池上限
  poolSize=data&&typeof data.pool_size==='number'?data.pool_size:null;
  if(data&&data.source_label)sourceLabel=String(data.source_label);
  if(!picks.length)throw Error('暂无带海报的新片，先入库几部');
  render('点「开转」，停在哪部看哪部');
 }catch(e){
  if(seq===loadSeq)stage.innerHTML='<div class="tw-empty">加载失败：'+esc(e.message)+'<br><br><button class="tw-btn" data-tw="reload">重试</button></div>';
 }
}
const COLORS=['#f472b6','#fbbf24','#22d3ee','#a3e635','#a78bfa','#fb7185','#38bdf8','#facc15'];
function render(msg,skeleton){
 const bulbs=Array.from({length:24},(_,i)=>{
  const a=i*15*Math.PI/180,x=50+48.5*Math.sin(a),y=50-48.5*Math.cos(a),c=COLORS[i%8];
  return '<i class="tw-bulb" style="left:'+x+'%;top:'+y+'%;background:'+c+';box-shadow:0 0 12px '+c+';animation-delay:'+(i%2*.35)+'s"></i>';
 }).join('');
 const list=skeleton?Array.from({length:8},()=>({title:'抽片中…'})):picks;
 const step=list.length?360/list.length:45;
 const cards=list.map((w,i)=>{
  const a=i*step;
  // 风车式：海报顶部朝外、底部朝圆心，停下时八张统一径向朝外
  const tr='translate(-50%,-50%) rotate('+a+'deg) translateY(-118%)';
  const img=w.poster?'<img class="tw-in" decoding="async" src="'+esc(w.poster)+'" alt="">':'';
  return '<article class="tw-card'+(skeleton?' skel':'')+'" data-i="'+i+'" data-base="'+tr+'" style="transform:'+tr+'">'
   +'<div class="tw-pic"><span>'+esc(w.title||'影视')+'</span>'+img+'</div>'
   +'<div class="tw-name">'+esc(w.title||'未命名')+'</div></article>';
 }).join('');
 const sub=skeleton?(poolSize==null?esc(sourceLabel)+'抽片中…':esc(sourceLabel)+' '+poolSize+' 部抽片中…')
  :esc(sourceLabel)+(poolSize==null?'':' '+poolSize+' 部')+'抽 '+picks.length+' 部';
 stage.innerHTML='<div class="tw-head"><h2>🎡 随机选片转盘</h2><p>'+sub+'</p></div>'
  +'<div class="tw-msg" id="tw-msg">'+esc(msg)+'</div>'
  +'<div class="tw-wrap"><div class="tw-pointer"></div><div class="tw-ring"></div>'+bulbs
  +'<div class="tw-wheel" id="tw-wheel" style="transform:rotate('+rotation+'deg)">'+cards+'</div>'
  +'<button class="tw-hub" data-tw="spin"'+(skeleton?' disabled':'')+'>'+(skeleton?'抽片中':'开转')+'</button></div>'
  +'<div class="tw-actions"><button class="tw-btn" data-tw="reload">🎲 换一批</button></div>'
  +'<div class="tw-detail" id="tw-detail" hidden></div><div class="tw-hist" id="tw-hist"></div>'
  // 音效/排除是一次设置好就不常动的偏好，放页面最下面，不占转盘下方主操作区
  +'<div class="tw-settings"><button class="tw-btn" data-tw="sound">'+(soundOn?'🔊 音效开':'🔇 音效关')+'</button> '
  +'<button class="tw-btn" data-tw="exclude">'+(excludeSeen?'🚫 排除选过':'👀 不排除')+'</button></div>';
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
 const wrap=stage.querySelector('.tw-wrap'),wr=wrap.getBoundingClientRect(),sr=stage.getBoundingClientRect();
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
 unlockAudio(); // 必须在点击手势同步栈里解锁，iOS 上才有声音
 if(spinning||!picks.length)return;spinning=true;spun=true;
 tickStep=0;tickSound();
 const win=Math.floor(Math.random()*picks.length);
 const wheel=stage.querySelector('#tw-wheel'),hub=stage.querySelector('.tw-hub'),msg=stage.querySelector('#tw-msg');
 stage.querySelectorAll('.tw-card').forEach(c=>{c.classList.remove('win','dim');if(c.dataset.base)c.style.transform=c.dataset.base});
 hub.disabled=true;hub.textContent='转动中';
 msg.textContent='🎡 转动中…';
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
 rotation=base+360*6-win*(picks.length?360/picks.length:45);
 wheel.style.transition='transform 5.2s cubic-bezier(.1,.75,.08,1)';
 wheel.style.transform='rotate('+rotation+'deg)';
 setTimeout(()=>{
  spinning=false;hub.disabled=false;hub.textContent='再转';
  stage.querySelectorAll('.tw-card').forEach((c,i)=>{
   if(i===win){c.classList.add('win');c.style.transform=c.style.transform+' scale(1.14)'}
   else c.classList.add('dim');
  });
  msg.textContent='🎉 《'+(picks[win].title||'')+'》今晚就看它';
  winSound();celebrate();showDetail(picks[win]);
  history.unshift({title:picks[win].title||'',key:picks[win].key||'',media_type:picks[win].media_type||'',tmdb_id:picks[win].tmdb_id||'',year:picks[win].year||'',date:new Date().toLocaleDateString('zh-CN')});
  history=history.slice(0,30);saveState();renderHist();
 },5350);
}
stage.addEventListener('pointerdown',()=>unlockAudio(),{passive:true});
stage.addEventListener('click',e=>{
 unlockAudio();
 const card=e.target.closest('.tw-card');
 if(card&&!spinning&&picks[+card.dataset.i]){showDetail(picks[+card.dataset.i]);return}
 const b=e.target.closest('[data-tw]');if(!b||b.disabled)return;
 if(b.dataset.tw==='tmdb')openTmdb(b.dataset.url,b);
 else if(b.dataset.tw==='spin')spin();
 else if(b.dataset.tw==='sound'){soundOn=!soundOn;saveState();b.textContent=soundOn?'🔊 音效开':'🔇 音效关';if(soundOn)tickSound()}
 else if(b.dataset.tw==='exclude'){excludeSeen=!excludeSeen;saveState();b.textContent=excludeSeen?'🚫 排除选过':'👀 不排除';if(!spinning)load()}
 else if(b.dataset.tw==='histtoggle'){histOpen=!histOpen;saveState();renderHist()}
 else if(b.dataset.tw==='clearhist'){history=[];saveState();renderHist()}
 else if(!spinning)load();
});
(async()=>{
 try{
  const s=await TTD.getState();
  // 先恢复偏好与历史展开状态再首次渲染，刷新不闪错误开关/折叠状态
  if(s){soundOn=s.sound!==false;excludeSeen=s.exclude!==false;histOpen=s.histOpen!==false;history=Array.isArray(s.history)?s.history:[]}
 }catch(e){}
 load();
})();
