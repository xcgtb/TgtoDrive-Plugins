(function(){

'use strict';
const root=TTD.root.querySelector('#nb-root'), $=s=>root.querySelector(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const range=n=>Array.from({length:n},(_,i)=>i), rand=n=>Math.floor(Math.random()*n);
function shuffle(a){a=a.slice();for(let i=a.length-1;i>0;i--){let j=rand(i+1);[a[i],a[j]]=[a[j],a[i]]}return a}
const btn=(act,label,cls='',disabled=false)=>`<button type="button" class="${cls}" data-act="${act}" ${disabled?'disabled':''}>${label}</button>`;
const titles=['幸运转盘','真心话大冒险','成人飞行棋'];
const subtitle=['转一下，看看今晚谁先举杯','说个秘密，还是来点挑战？','盲抽心跳任务，抓准时机反超'];
const english=['LUCKY SPIN','TRUTH OR DARE','NIGHT FLIGHT'];
const colors=['#f5b34c','#80c6b3','#b7a4e4'];
const ink='#201e20',paper='#fff0d1',red='#ef5c40',yellow='#ffbc44',mint='#83d3bc';
const svg=(html,box='0 0 200 180')=>`<svg viewBox="${box}" fill="none" stroke="${ink}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${html}</svg>`;
const star=(x,y,s=1)=>`<path transform="translate(${x} ${y}) scale(${s})" fill="${paper}" stroke-width="3" d="M0-16Q2-2 12 0Q2 2 0 16Q-2 2-12 0Q-2-2 0-16Z"/>`;
const logo=svg(`<path fill="${yellow}" d="M4 12H44L24 33Z"/><path d="M24 33V44M15 44H33M17 7L29 19" stroke="${paper}" stroke-width="3"/><circle cx="34" cy="10" r="6" fill="${red}" stroke-width="2"/>`,'0 0 48 48');
function art(i){
 const wheel=`<g transform="rotate(-14 103 91)">
 <path d="M82 133L66 164H146L130 134" fill="${ink}"/><circle cx="107" cy="95" r="68" fill="${ink}"/><circle cx="103" cy="88" r="68" fill="${paper}"/>
 <circle cx="103" cy="88" r="57" fill="${mint}"/>${range(12).map(j=>`<g transform="rotate(${j*30} 103 88)"><path d="M103 88V31A57 57 0 0 1 131.5 38.64Z" fill="${[red,paper,ink,yellow][j%4]}" stroke-width="2"/><circle cx="103" cy="25.5" r="1.8" fill="${ink}" stroke="none"/></g>`).join('')}
 <circle cx="103" cy="88" r="19" fill="${yellow}"/><path d="M103 78L106 85L114 86L108 92L109 99L103 95L96 99L98 92L92 86L100 85Z" fill="${ink}" stroke="none"/><path d="M91 15H115L103 44Z" fill="${red}"/></g>`;
 const truth=`<g transform="rotate(-10 100 90)"><path d="M24 80Q23 21 95 22Q163 23 160 80Q157 128 83 130L44 149L49 119Q24 106 24 80Z" fill="${ink}" transform="translate(4 6)"/><path d="M24 80Q23 21 95 22Q163 23 160 80Q157 128 83 130L44 149L49 119Q24 106 24 80Z" fill="${paper}"/>
 <path fill="${red}" d="M91 108C79 96 44 74 63 57Q79 45 91 63C119 31 146 72 91 108Z"/></g>
 <path d="M131 66L163 81L138 106L167 112L106 164L124 124L98 120Z" fill="${yellow}"/>`;
 const plane=`<path stroke-dasharray="6 8" d="M3 155Q110 169 78 125C53 99 26 158 94 133Q117 124 117 98" stroke-width="3"/>
 <g transform="rotate(12 98 87)"><path fill="${ink}" d="M18 92L173 15L144 153L85 117L61 143L56 107Z" transform="translate(3 6)"/><path d="M18 92L173 15L144 153L85 117L61 143L56 107Z" fill="${paper}"/><path d="M56 107L173 15L85 117L61 143Z" fill="${red}"/><path d="M61 143L74 110L85 117Z" fill="${yellow}"/><path d="M74 110L173 15" stroke-width="2"/></g>`;

 return svg(star(24,38,.82)+star(178,126,.76)+star(166,38,.56)+[wheel,truth,plane][i]);
}
const icons={
 sound:'<path d="M3 9h4l5-4v14l-5-4H3zM16 8q4 4 0 8M19 5q7 7 0 14"/>',
 mute:'<path d="M3 9h4l5-4v14l-5-4H3zM17 10l5 5m0-5-5 5"/>',
 back:'<path d="M20 12H4m7-7-7 7 7 7"/>',
 next:'<path d="M4 12h16m-7-7 7 7-7 7"/>',
 help:'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4 3q-1 0-1 2m0 3h.01"/>',
 hide:'<path d="M3 3l18 18M10 5Q17 4 22 12l-3 4m-3 2Q8 21 2 12l4-5m4 3q-2 5 4 4"/>'
};
const icon=k=>`<svg width="21" height="21" viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[k]}</svg>`;
let edition='adult', players=['小麦','可乐'], audio, sound=false, flow=0, timer, delay, g={}, overlay='';
let customWheelText='', customTruth=[], customDare=[], drag=null, bombTimer;
const names=['小麦','可乐','青柠','乌龙','气泡','椰子','白桃','葡萄','西柚','海盐','芒果','薄荷'];
function tone(win=false){
 if(!sound)return;
 try{
  audio??=new (window.AudioContext||window.webkitAudioContext)();
  audio.resume().catch(()=>{});
  (win?[440,660,880]:[520]).forEach((hz,i)=>{
   const osc=audio.createOscillator(), gain=audio.createGain(),t=audio.currentTime+i*.09;
   osc.frequency.value=hz; gain.gain.setValueAtTime(.048,t);gain.gain.exponentialRampToValueAtTime(.001,t+.22);
   osc.connect(gain).connect(audio.destination);osc.start(t);osc.stop(t+.24);
  });
 }catch{}
}
const person=i=>esc(g.p[i]), actions=(...a)=>`<div class="nb-actions">${a.join('')}</div>`;
const primary=(act,label,off=false)=>btn(act,label,'primary',off);
function screen(html){
 root.innerHTML=`<div class="nb-wrap ${g.page==='home'?'':'inside mode'+g.mode}" style="--accent:${colors[g.mode]||colors[0]}">${html}</div>`;
}
function header(){
 return `<header>${g.page==='home'?`<div class="nb-brand">${logo}夜航酒馆</div>`:btn('home',icon('back')+' 大厅','quiet')}
 <div>${g.page!=='home'?btn('hide',icon('hide')+' 遮屏','quiet'):''}${btn('sound',icon(sound?'sound':'mute')+(sound?' 音效开':' 音效关'),'quiet')}${btn('help',icon('help')+'<span class="sr">玩法说明</span>','round')}</div></header>`;
}
function home(){
 cancelAim();drag=null;stopClock();clearTimeout(delay);clearInterval(bombTimer);bombTimer=undefined;flow++;g={page:'home'};overlay='';render();
}
function lobby(){
 return `<div class="nb-intro"><div><small>AFTER HOURS &nbsp; ✦ &nbsp; 18+</small><h1>今晚玩什么？</h1></div><span>同屏聚会 &nbsp; / &nbsp; 2–12 人</span></div>
 <div class="nb-grid">${titles.map((t,i)=>btn('setup:'+i,`<div class="nb-copy"><small>0${i+1}　${english[i]}</small><h2>${t}</h2><p>${subtitle[i]}</p><b>${['2–12','2–12','2–8'][i]} 人 ${icon('next')}</b></div><div class="nb-art">${art(i)}</div>`,'poster p'+i)).join('')}</div>
 <footer>✦　饮品随意，清水也能碰杯。任何一轮都可以跳过。　✦</footer>`;
}
/* ===== 共用玩家和回合 ===== */
const other=()=> (g.turn+1+rand(g.p.length-1))%g.p.length;
const fill=s=>s.replace(/\{(x|me)\}/g,(_,key)=>g.p[key==='x'?g.target:g.turn]);
function draw(key,bank){if(!g.pile[key]?.length)g.pile[key]=shuffle(bank);return g.pile[key].pop()}
function topbar(){
 return `<div class="nb-top"><div><small>${english[g.mode]}</small><h2>${titles[g.mode]}</h2></div>
 <span class="nb-badge ${g.edition}">${g.mode===2&&g.page==='play'?(g.heart?'18+ 心跳局':'18+ 经典局'):g.edition==='adult'?'18+ 成人版':'常规版'}</span></div>
 <div class="nb-strip">${g.p.map((n,i)=>`<span class="${i===g.turn&&g.page==='play'?'on':''}">${g.pos?`<b style="color:${planes[i]}">✈︎</b> `:''}${esc(n)}${g.pos?` · ${g.pos[i]}`:''}${g.cups?.[i]?` · ${g.cups[i]}杯`:''}</span>`).join('')}</div>`;
}
function setup(i){
 g={mode:i,edition:i===2?'adult':edition,page:'setup',p:players.slice(0,i===2?2:players.length),heart:i===2,seal:false};
 render();
}
function setupUI(){
 const i=g.mode,min=2,max=12;
 if(i===2)return flightSetup();
 return `<section class="nb-panel">${topbar()}
 <div class="nb-seg">${btn('edition:regular','常规版',g.edition==='regular'?'on':'')}${btn('edition:adult','18+ 成人版',g.edition==='adult'?'on':'')}</div>
 <div class="nb-row"><strong>玩家 ${g.p.length} 人</strong><span>${btn('minus','−','round',g.p.length<=min)} ${btn('plus','＋','round',g.p.length>=max)}</span></div>
 <div class="nb-names">${g.p.map((n,j)=>`<label>${j+1}<input data-name="${j}" maxlength="8" value="${esc(n)}"></label>`).join('')}</div>
 <p class="nb-hint">${['拖拽滑动或点中间转；可自定义选项，也可玩接龙炸弹。','轮到谁谁选真心话或大冒险，可自加题目、抽搭档，也能轮流盲猜对方的选择。'][i]}</p>
 <p class="nb-error"></p>${primary('start','开始')}
 </section>`;
}
function start(){
 const p=g.p.map(n=>n.trim());
 if(p.includes('')||new Set(p).size<p.length){$('.nb-error').textContent='昵称不能空、不能重复。';return}
 g.p=p;players=p.slice();
 Object.assign(g,{page:'play',round:1,turn:rand(p.length),pile:{},cups:p.map(()=>0),busy:false,task:'',target:0});
 if(g.mode===0)Object.assign(g,{angle:0,predict:null,winner:-1,wheelTab:'task',customItems:parseWheel(customWheelText),wheelDraft:customWheelText,bombStep:'ready',bombTheme:'',bombThemeDraft:'',bombHolder:g.turn,bombPasses:0,bombDeadline:0,bombRemain:0,bombPaused:false});
 if(g.mode===1)Object.assign(g,{kind:'',hits:p.map(()=>0),attempts:p.map(()=>0),partner:-1,qMsg:'',stage:0,done:0,act:'?',part:'?',card:null,scene:null});
 if(g.mode===2)initFlight();
 render();
}
function nextTurn(){
 stopClock();clearInterval(bombTimer);bombTimer=undefined;
 g.turn=((g.spinOwner??g.turn)+1)%g.p.length;
 g.spinOwner=null;g.round++;g.task='';g.partner=-1;
 if(g.mode===0){g.winner=-1;g.predict=null;g.bombHolder=g.turn;g.bombStep='ready';g.bombPasses=0;g.bombPaused=false}
 if(g.mode===1){g.kind='';g.act='?';g.part='?';g.card=null;g.scene=null}
 if(g.mode===2){g.step='ready';g.dice=0;g.event='';g.again=false;g.card=null}
}
function refuse(n){g.cups[g.turn]+=n;nextTurn()}


/* ---- 转盘：任务 / 自定义选项 / 接龙炸弹，可拖拽滑动 ---- */
const wheelAdult=['舌吻30秒','脱一件','坐腿30秒','种草莓','嘴对嘴喂酒','隔衣摸30秒','壁咚深吻','贴身慢舞','蒙眼猜吻','按摩大腿','跨坐舌吻','脱到内衣'];
const wheelReg=['喝一杯','指定一人喝','全场一起喝','左边喝','右边喝','唱一句歌','讲个笑话','做十个深蹲','夸人三句','即兴跳15秒','猜拳定输赢','免喝一次'];
const wheelDetail={
 '舌吻30秒':'和{x}舌吻30秒，捧住脸，中途分开重来。','脱一件':'脱掉一件扔到桌子中间，看着{x}脱。','坐腿30秒':'坐到{x}腿上，抱住脖子面对面30秒。','种草莓':'在{x}脖子上种一颗草莓，留印为止。','嘴对嘴喂酒':'含一口酒，嘴对嘴渡给{x}。','隔衣摸30秒':'隔衣摸{x}的胸或腹肌30秒，手掌贴紧慢慢走。','壁咚深吻':'把{x}按在墙上舌吻1分钟。','贴身慢舞':'贴着{x}跳30秒慢舞，腰贴腰。','蒙眼猜吻':'蒙眼，{x}在你身上亲一处，猜错再亲。','按摩大腿':'给{x}按摩大腿1分钟，手慢慢往上。','跨坐舌吻':'跨坐{x}身上，抱紧舌吻30秒。','脱到内衣':'脱到只剩内衣裤，站中间转一圈。'};
function parseWheel(text){return String(text||'').split(/\n+/).map(v=>v.trim()).filter(Boolean).slice(0,16)}
const wheelItems=()=>g.wheelTab==='custom'&&g.customItems.length>=2?g.customItems:(g.edition==='adult'?wheelAdult:wheelReg);
const bombTopicsReg=['水果','城市','动物','颜色','饮料','电影','歌曲','职业','交通工具','零食','运动','乐器','蔬菜','家电','国家','花','球类','调料','文具','节日'];
const bombTopicsHot=['身体部位','亲密动作','内衣颜色','接吻地点','情趣用品','姿势','挑逗方式','敏感部位','约会地点','暧昧称呼'];
function bombUI(){
 if(g.bombStep==='run')return `<div class="nb-bomb">💣</div>
  <h3>${person(g.bombHolder)} 拿着炸弹</h3>
  <div class="result">主题：<strong>${esc(g.bombTheme)}</strong> · 已传 ${g.bombPasses} 次<br>说出一个词，马上把手机传给下一位。倒计时藏着，炸了喝 1 杯。</div>
  ${actions(primary('bombPass','说完了，传给下一位'),btn('done','结束接龙'))}`;
 if(g.bombStep==='boom')return `<div class="nb-bomb">💥</div>
  <h3>${person(g.bombHolder)} 炸了！</h3>
  <div class="result">主题「${esc(g.bombTheme)}」传了 ${g.bombPasses} 次，${person(g.bombHolder)} 喝 1 杯（已记杯）。</div>
  ${actions(primary('bombAgain','再来一局'),btn('done','下一位'))}`;
 return `<div class="nb-bomb">💣</div>
  <div class="result">${g.bombTheme?`主题：<strong>${esc(g.bombTheme)}</strong>`:'先抽一个主题词，或自己写一个'}</div>
  <input class="nb-input" data-bomb-theme maxlength="20" placeholder="自拟主题（可选，如：火锅食材）" value="${esc(g.bombThemeDraft||'')}">
  <p class="nb-hint">${person(g.bombHolder)} 先说，隐藏倒计时 20–60 秒，轮流接龙传递，炸在谁手里谁喝 1 杯。</p>
  ${actions(btn('bombTheme',g.bombTheme?'换主题':'抽主题'),primary('bombStart','开始接龙',!g.bombTheme&&!(g.bombThemeDraft||'').trim()))}`;
}
function startBombTimer(){
 clearInterval(bombTimer);
 bombTimer=setInterval(()=>{
  if(Date.now()<g.bombDeadline)return;
  clearInterval(bombTimer);bombTimer=undefined;g.bombStep='boom';g.turn=g.bombHolder;g.cups[g.bombHolder]++;tone(true);render();
 },200);
}
function spinUI(){
 const seg=`<div class="nb-seg">${[['task','任务转盘'],['custom','自定义'],['bomb','💣 接龙炸弹']].map(([k,v])=>btn('wheelTab:'+k,v,g.wheelTab===k?'on':'',g.busy||g.bombStep==='run')).join('')}</div>`;
 if(g.wheelTab==='bomb')return `<section class="nb-panel center">${topbar()}${seg}${bombUI()}</section>`;
 const items=wheelItems(),a=360/items.length;
 const cols=['#ffb74f','#82c7d8','#f48768','#ac9ce0'];
 const fs=items.length<=8?17:items.length<=12?15:12;
 const shortLabel=v=>Array.from(v).length>6?Array.from(v).slice(0,5).join('')+'…':v;
 const slices=items.map((v,i)=>`<g data-slice="${i}" transform="rotate(${a*i} 160 160)" opacity="${g.winner>=0&&!g.busy&&i!==g.winner ? .45 : 1}"><path d="M160 160L${160-146*Math.sin(a*Math.PI/360)} ${160-146*Math.cos(a*Math.PI/360)} A146 146 0 0 1 ${160+146*Math.sin(a*Math.PI/360)} ${160-146*Math.cos(a*Math.PI/360)}Z" fill="${cols[i%4]}" stroke="${g.winner===i&&!g.busy?'#fb523e':'#201e20'}" stroke-width="${g.winner===i&&!g.busy?5:2}"/><text x="160" y="62" transform="rotate(-90 160 62)" font-size="${Math.min(fs,Math.floor(82/Math.max(1,Array.from(shortLabel(v)).length)))}" font-weight="900" fill="#201e20" text-anchor="middle">${esc(shortLabel(v))}</text></g>`).join('');
 const done=g.winner>=0&&!g.busy;
 const editor=g.wheelTab==='custom'?`<textarea class="nb-input" data-custom-wheel rows="5" placeholder="每行一个选项，2–16 个&#10;如：喝一杯&#10;和{x}舌吻30秒&#10;全场一起喝">${esc(g.wheelDraft||'')}</textarea>
 <p class="nb-hint">写 {x} 会随机点名一位，{me} 是转的人。当前 ${g.customItems.length} 个选项。</p>
 ${btn('applyWheel','应用选项','ghost',g.busy)}`:'';
 return `<section class="nb-panel center">${topbar()}${seg}${editor}
 <div class="nb-wheel"><div class="nb-rotor" style="transform:rotate(${g.angle}deg)"><svg viewBox="0 0 320 320"><circle cx="160" cy="160" r="158" stroke="#211d21" stroke-width="4" fill="#31242b"/>${range(36).map(i=>`<circle cx="160" cy="9" r="3.2" fill="${i%2?paper:yellow}" transform="rotate(${10*i} 160 160)"/>`).join('')}${slices}</svg></div><i></i>${btn('spin','GO','hub',g.busy||done||(g.wheelTab==='custom'&&g.customItems.length<2))}</div>
 ${!done&&!g.busy&&g.wheelTab==='task'?`<div class="odds"><span>${person(g.turn)} 猜色</span>${['红 / 黄','蓝 / 紫'].map((c,j)=>btn('predict:'+j,c,'bid bid'+j+(g.predict===j?' on':''))).join('')}</div><p class="nb-hint">猜中由下一位接招，猜错自己来。也可以直接转。</p>`:''}
 ${done?`<div class="result">${g.predict===null?'':g.predict===g.winner%2?'猜中了！换人接招 · ':'猜错了 · '}转到「<strong>${esc(items[g.winner])}</strong>」<br><strong>${person(g.turn)}</strong> ${esc(fill(g.task))}</div>
 ${actions(primary('done','做完了，下一位'),btn('done','跳过'),btn('refuse:1','记 1 杯'))}`
 :`<p class="nb-hint">${g.busy?'转动中…':'轮到 '+person(g.turn)+'，拖拽滑动转盘甩一下，或点中间开转'}</p>`}
 </section>`;
}
function spin(dir=1,power=1){
 if(g.busy||g.winner>=0||g.wheelTab==='bomb')return;
 const items=wheelItems(),n=items.length;
 if(g.wheelTab==='custom'&&g.customItems.length<2)return;
 const i=rand(n),custom=g.wheelTab==='custom';
 g.busy=true;g.winner=-1;g.target=other();render();
 const el=$('.nb-rotor');if(!el){g.busy=false;return}
 void el.getBoundingClientRect();
 const dur=window.matchMedia('(prefers-reduced-motion: reduce)').matches?80:Math.round(2050+Math.min(power,2)*950),turns=4+Math.round(Math.min(power,2)); // 整圈数，非整圈会让落格偏半圈
 const target=(360-i*360/n)%360,cur=((g.angle%360)+360)%360;
 const delta=dir>0?(target-cur+360)%360:-((cur-target+360)%360);
 g.angle+=dir*360*turns+delta;
 const finalAngle=g.angle;
 el.style.transition='none';el.style.transform=`rotate(${finalAngle-dir*360*turns-delta}deg)`;
 void el.getBoundingClientRect();
 requestAnimationFrame(()=>requestAnimationFrame(()=>{el.style.transition=`transform ${dur}ms cubic-bezier(.12,.8,.08,1)`;el.style.transform=`rotate(${finalAngle}deg)`}));
 const id=++flow;clearTimeout(delay);
 delay=setTimeout(()=>{if(id!==flow)return;g.busy=false;
  // 以指针（正上方）实际落格为准反推结果，保证显示与指针一致
  const norm=((finalAngle%360)+360)%360;
  g.winner=((Math.round((360-norm)/(360/n))%n)+n)%n;
  g.angle=(360-g.winner*360/n)%360;
  const w=g.winner;
  if(!custom&&g.predict===w%2){g.spinOwner=g.turn;g.turn=(g.turn+1)%g.p.length;g.target=other()}
  g.task=custom?items[w]:(g.edition==='adult'?wheelDetail[items[w]]:items[w]+'，对象是{x}。');tone(true);render()},dur+120);
}

/* ---- 真心话大冒险 ---- */
const truthReg=['最近一次心动是为谁？','上一次吃醋因为什么？','收过最离谱的礼物？','最想撤回哪条消息？','讲一件没被发现的糗事。','装醉过吗？为了什么？','最怕被在场谁看穿？','说过最大的谎是什么？','删过最舍不得的聊天是谁？','谁的电话永远不拒接？','做过最冲动的消费？','最容易被哪句夸奖打动？','偷偷关注谁最久？','最丢脸的一次表白？','如果重来最想改哪段关系？','钱包里最舍不得扔什么？','约会最尴尬的场面？','有过把朋友当恋人吗？','装懂过最久的事？','愿意为谁坐一夜火车？','手机相册里最舍不得删哪张？','最近一次被夸到脸红是什么？','最想和在场谁交换一天人生？'];
const dareReg=['用新闻腔念一段菜单。','向椅子单膝跪地表白。','用最酷走姿绕桌一圈。','模仿三种交通工具。','给桌上物品拍15秒广告。','唱一句歌全换成喵。','土味情话逗笑全场。','和左边演电梯偶遇。','用方言读下一位昵称。','闭眼画一只猫。','摆杂志封面姿势10秒。','学喝醉走路绕桌。','模仿在场一位的笑。','即兴跳15秒。','给{x}起专属昵称。','闭眼摸物猜是什么。','用最性感姿势喝一口。','向{x}演一次求婚。','绕口令一句，说错喝。','给{x}按摩肩膀1分钟。','用播音腔介绍{x}出场。','和{x}演一次久别重逢。','闭眼让{x}喂一口吃的，猜是什么。'];
const truthHot=['最难抵抗哪种调情？说具体动作。','幻想过和朋友接吻吗？什么场景？','最喜欢被亲哪里？','身体最敏感的部位？','最想和在场谁舌吻？点名。','试过情趣道具吗？哪种最上头？','更喜欢上面还是下面？为什么？','最放纵的一次经历？','被绑过或绑过别人吗？','最想被怎么对待？说画面。','第一次在哪里？','同时对两人心动过吗？','最难忘的一次高潮？','愿意尝试三个人吗？和谁？','脱衣服先脱哪件？','最喜欢对方穿什么勾引你？','公共场合做过亲密事吗？在哪？','今晚只能带走一人，选谁？','叫床会说什么？学一句。','能接受最刺激的场合？','对方哪个小动作最让你心跳漏拍？','最想被对方在哪儿突然亲住？','洗澡时幻想过对方吗？想的画面是什么？','对方身上哪处味道最上头？','最想和对方解锁的新地点？','被对方看多久会脸红？现在试试。'];
const dareHot=['和{x}舌吻30秒。','贴{x}跳15秒性感慢舞。','贴{x}耳边说理想约会。','脱一件扔给{x}。','坐{x}腿上面对面30秒。','在{x}脖子种草莓。','隔衣摸{x}胸或腹肌30秒。','嘴对嘴喂{x}喝一口。','壁咚{x}，脸凑到1厘米停10秒。','蒙眼让{x}亲一下猜位置。','给{x}按摩大腿1分钟。','舌尖舔{x}的手指。','跨坐{x}舌吻30秒。','脱到内衣转一圈。','在{x}耳边喘三声。','含酒嘴对嘴渡给{x}。','手伸进{x}衣服摸30秒。','和{x}演主人与仆人1分钟。','解开{x}一颗扣子慢慢解。','表演30秒脱衣舞。','把{x}拉进怀里，额头贴额头30秒不许笑。','用嘴叼着零食喂{x}。','给{x}系鞋带，抬头和他对视10秒。','从{x}指尖亲到肩膀，每处停2秒。','抱{x}转一圈，放下时深吻。','贴{x}背后环抱，手贴小腹30秒。'];

const questions=[
 ['凌晨两点收到「睡了吗」，我会？','立刻回','明早再说'],
 ['旅行最后一晚还剩一笔钱，我更想？','住一次好酒店','吃一顿大餐'],
 ['有一扇门只能开一次，我去？','十年前','十年后'],
 ['我最想把哪种尴尬从世界上删掉？','发错群','当面叫错名字'],
 ['突然有三天假，我会？','买最近一班机票','谁也别来找我'],
 ['如果今晚唱歌必须二选一，我唱？','走音也要飙高音','全程说唱'],
 ['朋友说「有件事要告诉你」，我更怕？','关于我的八卦','找我借钱'],
 ['迷路了，我会？','拦路问人','假装认识继续走'],
 ['电影结尾我更受不了？','烂尾','被剧透'],
 ['如果笑一次就暴露身份，我更怕？','对方认真模仿我','对方突然讲冷笑话'],
 ['拥有一种超能力，我选？','听见心声','让时间暂停'],
 ['我会花最后 1% 的电量做什么？','发个定位','扫码买充电宝']
];
const dateQuestions=[
 ['第一次约会快结束了，我更希望？','被问能不能牵手','直接约好下一次'],
 ['我更容易被哪句话撩到？','想见你','我在楼下'],
 ['吵架后的第一步，我想要？','先抱一会儿','先冷静十分钟'],
 ['长途重逢，我更喜欢？','人群里冲过来抱我','悄悄接过行李牵住我'],
 ['哪一种约会让我更心动？','屋顶看日出','雨夜开车兜风'],
 ['我最难招架的暧昧信号？','对视时突然笑了','人群里只在意我'],
 ['纪念日我想收到？','手写信','计划好的周末旅行'],
 ['如果只剩一张合照，我会留？','第一次约会','最狼狈也最开心的一次']
];
function newGuess(){
 g.kind='guess';g.partner=other();g.answer=null;g.guess=null;
 g.prompt=draw('guess',g.edition==='adult'?questions.concat(dateQuestions):questions);
}
function guessUI(){
 const choosing=g.answer===null,reveal=g.guess!==null;
 const [q,...choices]=g.prompt,correct=g.answer===g.guess;
 const who=choosing?g.turn:g.partner;
 return `<section class="nb-panel center">${topbar()}
 <div class="nb-q quiz"><small>${reveal?'答案揭晓':person(who)+(choosing?' · 选你的答案':' · 猜对方的选择')}</small>
 <h3>${esc(q)}</h3>
 ${reveal?`<div class="guesses">${[g.turn,g.partner].map((i,j)=>`<div>${person(i)}<strong>${choices[j?g.guess:g.answer]}</strong></div>`).join('')}</div>
 <h3>${correct?'猜中了！':'这次没猜中'}</h3>`:
 choices.map((v,i)=>btn('guess:'+i,`${i?'B':'A'}　${v}`,'guess-option')).join('')}
 </div>
 ${reveal?`<p>${person(g.partner)} 猜中 ${g.hits[g.partner]} / ${g.attempts[g.partner]} 次</p>`+actions(primary('moreGuess','换人出题'),btn('done','返回牌堆')):
 `<p>${choosing?'让搭档移开视线，选好后再传手机。':'猜猜 '+person(g.turn)+' 选了什么。'}</p>`+btn('done','跳过','ghost')}
 </section>`;
}
const cardArt=truth=>svg(truth?`<path d="M100 157C49 122 5 74 30 38Q64 0 100 49Q146 0 173 40C196 89 134 135 100 157Z" fill="${red}" stroke-width="7"/><path d="M48 84Q100 31 152 84Q100 134 48 84Z" fill="${paper}"/><circle cx="100" cy="83" r="22" fill="${ink}"/><circle cx="109" cy="75" r="6" fill="${paper}" stroke="none"/>${star(32,129)}${star(159,18)}`:`<circle cx="99" cy="87" r="65" fill="${red}" stroke-width="6"/><path d="M105 10L47 107L89 100L74 168L159 64L113 72L145 10Z" fill="${yellow}" stroke-width="7"/>${star(38,31)}${star(166,135)}`);

function truthUI(){
 if(g.kind==='guess')return guessUI();
 const editor=`<details class="nb-custom" ${g.editOpen?'open':''}><summary>自定义题库 · ${customTruth.length+customDare.length}</summary><div class="nb-editor"><input class="nb-input" data-custom-q maxlength="60" placeholder="自加题目（可选，{x} 随机点名）" value="${esc(g.customQDraft||'')}">
 <div class="nb-actions">${btn('addQ:truth','加到真心话')}${btn('addQ:dare','加到大冒险')}</div>
 <p class="nb-hint">已自加：真心话 ${customTruth.length} 题 · 大冒险 ${customDare.length} 题${g.qMsg?' · '+esc(g.qMsg):''}${customTruth.length+customDare.length?' '+btn('clearQ','清空自加','quiet'):''}</p></div></details>`;
 if(!g.kind)return `<section class="nb-panel center">${topbar()}
  <p class="nb-hint">轮到 ${person(g.turn)}，选一个</p>
  <div class="nb-pick">${btn('truth',`<small>TRUTH</small>${cardArt(true)}真心话`)}${btn('dare',`<small>DARE</small>${cardArt(false)}大冒险`)}</div>
  ${actions(primary('quiz','默契盲猜'),btn('random','随机一张','ghost'))}
  ${g.edition==='adult'?`<p class="nb-hint">18+ 情趣玩法（挑逗→难耐→高潮递进）</p>
  <div class="nb-seg">${btn('kind:dice','🎲 情趣骰子')}${btn('kind:card','🃏 体位卡')}${btn('kind:scene','🎭 场景')}</div>`:''}
  ${editor}</section>`;
 if(g.kind==='dice'||g.kind==='card'||g.kind==='scene')return coupleUI();
 const t=g.kind==='truth';
 return `<section class="nb-panel center">${topbar()}
 <div class="nb-q"><small>${t?'♥ 真心话':'ϟ 大冒险'} · ${person(g.turn)}${g.partner>=0?' × 搭档 '+person(g.partner):''}</small><h3>${esc(fill(g.task))}</h3></div>
 ${g.partner>=0?`<div class="result">搭档配对：<strong>${person(g.turn)}</strong> × <strong>${person(g.partner)}</strong></div>`:''}
 ${actions(btn('partner',g.partner>=0?'重抽搭档':'🎲 抽搭档'),btn('change','换一题'),btn(t?'dare':'truth',t?'改大冒险':'改真心话'))}
 ${actions(primary('done','做完了，下一位'),btn('done','跳过'),btn('refuse:2','记 2 杯'))}
 ${editor}</section>`;
}
function question(k){g.kind=k;g.partner=-1;g.target=other();const bank=(g.edition==='adult'?(k==='truth'?truthHot:dareHot):(k==='truth'?truthReg:dareReg)).concat(k==='truth'?customTruth:customDare);g.task=draw(k,bank)}

/* ---- 成人飞行棋：蛇形 36 格 ---- */
const boardAdult=[['对视','和{x}鼻尖贴鼻尖对视30秒，先笑的人亲对方一下。'],['耳语','贴{x}耳边说今晚最想对他做的事，说完轻咬耳垂。'],['喂酒','喂{x}喝一口，手托下巴，擦掉他嘴角的酒。'],['十指相扣','和{x}十指相扣，把他拉近到呼吸都听得见，30秒。'],['脸颊吻','亲{x}左脸停3秒，再亲右脸停3秒。'],['抱腰','双手抱{x}的腰贴紧，额头贴额头晃30秒。'],['脖子吻','沿{x}脖子亲到锁骨，每处停2秒。'],['唇吻','捧住{x}的脸，嘴对嘴亲10秒不许躲。'],['舌吻','和{x}舌吻30秒，中途分开就重来。'],['脱一件','脱一件递给{x}，看着他接过去。'],['贴身慢舞','贴着{x}跳30秒慢舞，腰贴腰手不许松。'],['坐腿','坐{x}腿上抱住脖子，脸贴近到差一点亲上，30秒。'],['蒙眼猜吻','蒙眼，{x}在你身上亲一处，猜错他再亲一处。'],['按摩','给{x}按摩肩背1分钟，手慢慢探到腰。'],['种草莓','在{x}脖子种一颗草莓，留印给他看。'],['隔衣摸','隔衣摸{x}的胸或腹肌30秒，手掌贴紧慢慢走。'],['壁咚深吻','把{x}按在墙上舌吻60秒，手扶腰。'],['手伸进去','手伸进{x}衣服里摸30秒，看着他的眼睛摸。'],['脱到内衣','脱到只剩内衣裤，站{x}面前转一圈不许遮。'],['脱衣舞','对{x}跳30秒脱衣舞，脱一件甩给他。'],['跨坐舌吻','跨坐{x}身上贴紧，舌吻60秒。'],['舔到耳后','从{x}锁骨舔到耳后，在耳边喘一口气。'],['蒙眼摸人','蒙眼摸{x}从脸摸到腰，边摸边说摸到了哪。'],['隔裤抚摸','隔内裤抚摸{x}私处30秒，节奏由他喊快慢。'],['脱光站好','脱光只用手遮，站{x}面前30秒看着他。'],['裸体相拥','和{x}都脱光抱60秒，皮肤贴皮肤不许说话。'],['互脱','和{x}互相脱掉最后一件，脱完深吻。'],['手活','给{x}用手弄60秒，眼睛看着他。'],['口活','给{x}口60秒，中途抬头看着他。'],['道具','拿道具用在{x}身上60秒，档位由他定。'],['摆姿势','{x}选一个姿势，你们摆出来保持30秒。'],['主人仆人','和{x}演主人与仆人60秒，仆人跪下亲手背。'],['说最想做','和{x}各说一个今晚最想做的，挑共同的现在开始。'],['蒙眼三吻','蒙眼，{x}亲你三处，最后一处舌吻收尾。'],['私密菜单','和{x}各报三道今晚的菜，点一道立刻上。'],['最后一邀','挑一个愿望，现在就拉{x}去做。']];
const flightStages=['挑逗','升温','脱衣','尽兴'];

/* 心跳局的私密信封由两人各自填写，内容只保留到开封或退出。 */
function flightSetup(){
 const count=g.p.length;
 const modes=['经典局','心跳局'];
 return `<section class="nb-panel flight-setup">
 <div class="nb-top"><div><small>NIGHT FLIGHT</small><h2>成人飞行棋</h2></div><span class="nb-badge adult">18+</span></div>
 <div class="nb-seg">${modes.map((name,i)=>btn('flightMode:'+i,name,+g.heart===i?'on':'')).join('')}</div>
 <div class="fn-intro"><div>${art(2)}</div><strong>${g.heart?'暗牌 · 加码 · 绝地反超':'36 格 · 四区递进'}</strong>
 <p>${g.heart?'落地后选本区牌，或提前进入下一档，揭开隐藏的第二幕。':'固定格子对应固定任务。普通掷 6 可以连飞，每人还有两次冲刺。'}</p></div>
 <div class="nb-row"><strong>登机名单 · ${count} 人</strong><span>${btn('minus','−','round',count<=2)} ${btn('plus','＋','round',count>=8)}</span></div>
 <div class="nb-names">${g.p.map((n,i)=>`<label><b style="color:${planes[i]}">✈︎</b><input aria-label="玩家 ${i+1}" data-name="${i}" maxlength="8" value="${esc(n)}"></label>`).join('')}</div>
 ${g.heart&&count===2?`<label class="fn-seal"><input type="checkbox" data-seal ${g.seal?'checked':''}><span>互写秘密邀请<small>各藏一张，飞到第 10 格后可拆</small></span></label>`:''}
 <p class="nb-hint">清醒、自愿的成年人参与。亲密任务先征得对方同意，跳过不扣进度。</p>
 <p class="nb-error" role="alert"></p>${primary('start','准备起飞　'+icon('next'))}</section>`;
}
function initFlight(){
 const people=g.p;
 const writing=g.heart&&people.length===2&&g.seal;
 Object.assign(g,{
  pos:people.map(()=>0),fuel:people.map(()=>2),chase:people.map(()=>true),
  step:writing?'pass':'ready',dice:0,cell:-1,seconds:0,remaining:0,
  writer:0,letters:[],lastCard:{},stats:people.map(()=>({hits:0,passes:0})),event:''
 });
}
function invitation(){
 const i=g.writer;
 return `<section class="nb-panel center flight-setup">
 <small>私人信封　/　0${i+1} OF 02</small>
 ${g.step==='pass'?`<div class="fn-envelope">${flightIllustration('seal')}</div><h2>请交给 ${person(i)}</h2>
 <p>另一位先移开视线。写完就封好，稍后在棋盘上拆开。</p>
 ${primary('writeNote','我是 '+person(i))}`:
 `<h2>给 ${person(1-i)} 的秘密邀请</h2>
 <textarea class="nb-input" data-letter rows="4" maxlength="120" aria-label="秘密邀请" autocomplete="off" placeholder="写一件今晚想和对方尝试的事，也可以留空。" spellcheck="false">${esc(g.draft||'')}</textarea>
 <p class="nb-hint">只有本局可用，封好后不能回看。</p>
 ${actions(primary('sealNote','封好'),btn('omitNote','不写了'))}`}
 </section>`;
}
function sealNote(save){
 if(g.step!=='write')return;
 g.letters[1-g.writer]=save?(g.draft||'').trim():'';
 g.draft='';
 g.step=++g.writer===2?'ready':'pass';
}


const lanes=[4,11,20,29];
const planes=['#ff7456','#5dd4bd','#ffd24d','#ca94ff','#7dc1fb','#ff94bc','#c1e95d','#f6d2a4'];
function routeMap(){
 const route='M45 307H335a27 27 0 0 0 0-54H45a27 27 0 0 1 0-54H335a27 27 0 0 0 0-54H45a27 27 0 0 1 0-54H335a27 27 0 0 0 0-54H45';
 const stars=range(40).map(i=>`<circle cx="${i*151%380}" cy="${i*79%345}" r="${i%3?1.2:2}" fill="#fff3cf" opacity=".6"/>`).join('');
 const dots=range(36).map(k=>{
  const n=k+1,row=Math.floor(k/6),x=45+58*(row%2?5-k%6:k%6),y=307-row*54;
  const present=range(g.p.length).filter(i=>g.pos[i]===n);
  const hot=lanes.includes(n),end=n===36;
  const pieces=present.map((p,j)=>{
   const size=present.length>4 ? .44 : present.length>2 ? .55 : present.length===2 ? .77 : 1;
   const dx=(j%4-(Math.min(4,present.length)-1)/2)*size*24;
   const dy=present.length>4?(j<4?-7:7):0;
   return `<g transform="translate(${dx} ${dy}) scale(${size}) rotate(${row%2?-42:42})"><path d="M0-21Q5-20 5-6L17 2V8L4 5L3 12L8 17V19L0 17L-8 19V17L-3 12L-4 5L-17 8V2L-5-6Q-5-20 0-21Z" fill="${planes[p]}" stroke="#181828" stroke-width="2.8" stroke-linejoin="round"/><path d="M0-11V-5" stroke="white" stroke-width="3"/></g>`;
  }).join('');
  return `<g transform="translate(${x} ${y})"><circle r="20" cy="3" fill="#141224"/><circle r="20" fill="${end?'#ffcd51':present.length?'#fff1d6':['#9adda8','#8cd8ea','#c3a0f6','#ff9278'][Math.floor(k/9)]}" stroke="#18152b" stroke-width="2.5"/>
  ${present.length?pieces:`<text text-anchor="middle" font-size="15" font-weight="900" fill="#19182c" y="5">${end?'⚑':n}</text>`}
  ${hot?'<path d="M7-10L16-24L16-18H23L12-5L13-11Z" fill="#ffdd42" stroke="#18152b" stroke-width="1.7"/>':''}</g>`;
 }).join('');
 return `<svg class="route" viewBox="0 0 380 344" aria-label="蛇形航线，左下角起飞，左上角终点">${stars}
 <path d="${route}" fill="none" stroke="#201b32" stroke-width="18"/><path d="${route}" fill="none" stroke="#8f79b4" stroke-width="13"/><path d="${route}" fill="none" stroke="${paper}" stroke-width="2" stroke-dasharray="4 5"/>
 ${range(5).map(j=>`<path d="M-5 3L0-4L5 3" fill="none" stroke="#281c3a" stroke-width="3" transform="translate(${j%2?18:362} ${280-j*54})"/>`).join('')}${dots}</svg>`;
}
function diceFace(n){
 const spots=[[],[4],[0,8],[0,4,8],[0,2,6,8],[0,2,4,6,8],[0,2,3,5,6,8]][n];
 return svg(`<rect x="7" y="9" width="67" height="67" rx="14" fill="#dea492"/><rect x="4" y="3" width="67" height="67" rx="14" fill="${paper}"/>${spots.map(i=>`<circle cx="${20+i%3*18}" cy="${19+Math.floor(i/3)*18}" r="${n===1?9:5.5}" fill="${n===1||n===4?red:ink}" stroke="none"/>`).join('')}`,'0 0 80 80');
}

/* 每区六张第二幕。只在点开时抽，换题不会提前消耗暗牌。 */
const encores=[
 [
  ['差一点','和 {x} 慢慢靠近，停在快要吻到的位置。倒数十秒，谁先笑谁来邀请下一吻。',10],
  ['耳语接力','贴近 {x} 的耳边，说一句只敢在深夜发出的消息。让对方用同样的音量回你。',15],
  ['午夜电台','假装你只剩最后 20 秒通话时间。用一句话让 {x} 舍不得挂断电话。',20],
  ['猜吻','和 {x} 约定三个愿意被吻的位置。闭眼猜对方会选哪一个，再睁眼揭晓。',15],
  ['慢镜头','回到你们第一次心动的瞬间。请 {x} 按下慢放键，把那一刻重新演一遍。',20],
  ['心跳暗号','牵住 {x} 的手。轻捏一下代表拥抱，两下代表亲吻。两人同时给出暗号，看看是否一致。',10]
 ],[
  ['禁吻倒数','和 {x} 贴近跳一段慢舞。倒数结束前，只能靠眼神发出邀请。',30],
  ['换你领舞','把音乐交给 {x}。前半段由你领舞，听到对方说「换」就交换位置和节奏。',45],
  ['背后告白','问过 {x} 后从背后轻轻拥抱，说出刚才最想多停留几秒的瞬间。',20],
  ['危险台词','让 {x} 说一句再普通不过的话。用三种越来越暧昧的语气重复它，直到对方笑场。',25],
  ['黑暗里的约会','坐好闭眼。请 {x} 用声音描述一场只属于今晚的约会，最后一句由你接。',30],
  ['定格','和 {x} 选一个拥抱的姿势。定格 15 秒，倒数结束后交换谁先靠近。',15]
 ],[
  ['私人秀场','请 {x} 当导演，给你选一段音乐。表演一小段脱衣舞，自己决定停在哪一步。',30],
  ['借穿一晚','邀请 {x} 把外套或衬衫借给你。穿着它，重新演一次刚才的初遇。',40],
  ['三次心跳','请 {x} 给出三个短指令，例如「靠近」「转身」「停」。挑出你最想试的两个，按你选的顺序来。',30],
  ['角色互换','把刚才的一幕倒过来演。换 {x} 主动开口，你负责决定这一幕怎样收尾。',30],
  ['丝巾的秘密','把丝巾当成舞会请柬递给 {x}。接下代表一起跳舞，递回来代表想看你独舞。',35],
  ['想象中的镜头','假装面前有台相机，和 {x} 摆出三张愈发亲密的双人封面。只摆姿势，不拍照。',20]
 ],[
  ['导演剪辑版','让 {x} 说出今晚最想重温的一个片段。你们各改一个细节，再演一次。',60],
  ['交换主导','一人负责气氛，一人负责节奏。先和 {x} 说好范围，半分钟后交换。',60],
  ['零点愿望','两人分别在对方耳边许下一个私密愿望。挑出都愿意尝试的部分，给它一分钟。',60],
  ['最后一道门','想象在酒店走廊告别。和 {x} 各说一句让对方留下的话，再一起决定这场戏的结尾。',45],
  ['双人盲选','你和 {x} 各自在掌心写下一个暗号，代表长吻、相拥或慢舞。一起摊开手，相同就兑现，不同就重选。',30],
  ['暂停世界','把手机放在触手可及的地方。邀请 {x} 一起即兴跳一分钟慢舞，最后一个动作由对方决定。',60]
 ]
];
function flightIllustration(type){
 const art={
  seal:`<rect x="25" y="42" width="150" height="102" rx="10" fill="${paper}"/><path d="M27 139L83 87M173 139L117 87M27 49L100 103L173 49"/><circle cx="100" cy="98" r="22" fill="${red}"/><path fill="${paper}" stroke="none" d="M100 111Q77 92 93 89Q97 88 100 93Q105 86 112 90Q123 96 100 111"/>`,
  heart:`<path d="M100 152Q-22 56 52 29Q79 19 100 55Q129 14 155 32Q217 67 100 152Z" fill="#f17686" stroke-width="7"/>
  <path d="M13 95H65L79 76L93 114L113 54L126 95H185" stroke-width="13"/><path d="M13 95H65L79 76L93 114L113 54L126 95H185" stroke="${paper}" stroke-width="6"/>`,
  flame:`<path d="M98 14Q112 49 70 64Q59 58 56 43Q15 97 57 139Q101 178 148 137Q181 103 146 53Q147 86 128 92Q145 47 98 14Z" fill="#f54a43" stroke-width="7"/>
  <path d="M102 83Q41 141 100 154Q150 148 126 111L111 125Z" fill="#ffcf57" stroke-width="5"/>`
 };
 return svg(star(19,40,.7)+star(176,119,.85)+art[type]);
}
const zone=position=>Math.min(3,Math.floor((Math.max(1,position)-1)/9));
function flightDeck(key,choices){
 const stack=g.pile[key];
 if(!stack?.length){
  const next=shuffle(choices);
  if(next.length>1&&next[next.length-1]===g.lastCard[key])next.unshift(next.pop());
  g.pile[key]=next;
 }
 return g.lastCard[key]=g.pile[key].pop();
}
function dealFlight(kind){
 if(!g.heart||!['choose','task'].includes(g.step))return;
 stopClock();
 const band=zone(g.pos[g.turn]);
 const letter=kind==='seal'&&g.pos[g.turn]>=10&&g.letters[g.turn];
 if(kind==='seal'&&!letter)return;
 g.cardKind=kind;g.encore=false;
 if(letter){
  g.letters[g.turn]='';
  g.card=['秘密邀请',letter];g.cell=-1;
 }else{
  const deck=Math.min(3,band+(kind==='flame'?1:0));
  g.cell=flightDeck('zone'+deck,range(9).map(k=>k+deck*9));
  g.card=boardAdult[g.cell];
 }
 showFlightCard();
}
function revealEncore(){
 if(g.step!=='task'||g.cardKind!=='flame'||g.encore)return;
 stopClock();g.encore=true;
 const band=zone(g.pos[g.turn]);
 g.card=flightDeck('encore'+band,encores[band]);
 showFlightCard();
}
function showFlightCard(){
 const [,task,seconds]=g.card;
 const m=task.match(/(\d+)\s*秒|(\d+)\s*分钟/);
 g.seconds=g.cardKind==='seal'?0:seconds??(m?Number(m[1]||m[2]*60):0);
 g.remaining=g.seconds;g.step='task';tone(true);
}
function redraw(){
 if(g.step!=='task')return;
 stopClock();
 if(g.heart){
  if(g.encore){g.encore=false;return revealEncore()}
  return dealFlight(g.cardKind==='seal'?'heart':g.cardKind);
 }
 const band=Math.floor(g.cell/9);
 setCell(band*9+(g.cell%9+1+rand(8))%9);
}
function flightChoice(){
 const t=g.turn,band=zone(g.pos[t]),higher=Math.min(3,band+1);
 const card=(kind,title,hint)=>btn('deal:'+kind,`${flightIllustration(kind)}<b>${title}</b><span>${hint}</span>`,'fn-card '+kind);
 return `<div class="fn-caption">${person(t)} × ${person(g.target)}　·　第 ${g.pos[t]} 格</div>
 <div class="fn-deal">${card('heart','本区牌',flightStages[band]+' · 一幕')}${card('flame','加码牌',flightStages[higher]+' · 双幕')}</div>
 ${g.pos[t]>=10&&g.letters[t]?btn('deal:seal',flightIllustration('seal')+' 拆开对方的秘密邀请','fn-letter'):''}
 <div class="nb-hint">两人一起选，翻开后仍可换题或跳过。</div>${btn('flightDone','跳过本轮','quiet')}`;
}
function flightTask(){
 const t=g.turn,[title,task]=g.card;
 const sealed=g.cardKind==='seal',second=g.cardKind==='flame'&&!g.encore;
 const label=sealed?'仅此一封':g.encore?'第二幕':flightStages[Math.floor(g.cell/9)]+'区'+(second?' · 第一幕':'');
 const clockBtn=g.seconds?btn('clock',`<span class="nb-time">${g.remaining} 秒</span>${!g.remaining?'计时结束':timer?'暂停':'开始计时'}`,'fn-watch',!g.remaining):'';
 return `<article class="fn-task ${g.cardKind}">
 <small>${label}　/　第 ${g.pos[t]} 格</small>
 <h3>${esc(title)}</h3><p>${esc(sealed?task:fill(task))}</p>
 <footer>${person(t)} × ${person(g.target)}</footer></article>
 ${clockBtn}
 ${second?primary('encore','揭开第二幕　'+icon('next')):''}
 ${actions(...(second?[]:[primary('flightDone',g.again?'再飞一次':'完成')]),btn('swap','换题'),btn('flightDone','跳过','ghost'),btn('refuse:3','记 3 杯'))}`;
}


/* 每位玩家仅有一次追击。瞄准时不消耗机会，实际锁定或超时才结算。 */
let aimFrame=0;
function cancelAim(){
 cancelAnimationFrame(aimFrame);aimFrame=0;
 if(g.step==='aim')g.step='ready';
}
function canChase(){
 return g.heart&&g.chase[g.turn]&&Math.max(...g.pos)-g.pos[g.turn]>=4;
}
function beginChase(){
 if(g.step!=='ready'||!canChase())return;
 g.step='aim';g.aimStart=performance.now();g.needle=0;
 render();paintAim();
}
function paintAim(){
 if(g.step!=='aim'||overlay||!root.isConnected)return;
 const elapsed=performance.now()-g.aimStart;
 if(elapsed>=5000)return lockChase();
 g.needle=100*(1-Math.abs((elapsed%1700)/850-1));
 const pointer=$('.fn-track i'),count=$('.fn-counter');
 if(pointer)pointer.style.left=g.needle+'%';
 if(count)count.textContent=((5000-elapsed)/1000).toFixed(1)+' s';
 aimFrame=requestAnimationFrame(paintAim);
}
function lockChase(){
 if(g.step!=='aim'||overlay)return;
 const hit=performance.now()-g.aimStart<5000&&Math.abs(g.needle-50)<=10;
 cancelAim();g.chase[g.turn]=false;g.again=false;g.dice=0;
 const target=Math.min(35,Math.max(...g.pos)+1);
 g.event=hit?'追击命中，飞到第 '+target+' 格':'追击落空，只飞 1 格';
 if(hit)g.stats[g.turn].passes++;
 fly(hit?target-g.pos[g.turn]:1,false);
}
function landing(){
 const t=g.turn,n=g.pos[t];
 if(n===36){
  g.step='won';g.letters=[];tone(true);return;
 }
 if(!g.heart){setCell(n-1);return}
 const rivals=range(g.p.length).filter(i=>i!==t&&g.pos[i]===n);
 g.target=rivals.length?rivals[rand(rivals.length)]:other();
 if(rivals.length){
  g.pos[g.target]=Math.max(0,n-2);
  g.stats[t].hits++;
  g.event+=(g.event?' · ':'')+'截击 '+g.p[g.target]+'，退回'+(n<=2?'起点':'第 '+(n-2)+' 格');
 }
 g.step='choose';tone(true);
}
function flightReady(){
 const t=g.turn,moving=g.step==='moving';
 const gap=Math.max(...g.pos)-g.pos[t];
 return `<div class="fn-caption">轮到 ${person(t)}　·　${gap?'落后 '+gap+' 格':'还差 '+(36-g.pos[t])+' 格'}</div>
 ${g.dice||!moving?`<div class="nb-die ${moving?'moving':''}">${diceFace(g.dice||5)}</div>`:''}
 ${actions(primary('roll',moving?'飞行中…':'普通起飞',moving),btn('boost',`冲刺 × ${g.fuel[t]}`,'boost',moving||!g.fuel[t]))}
 ${!moving&&canChase()?btn('aim','瞄准追击　·　仅一次','fn-chase'):''}
 <p class="nb-hint">${!moving&&canChase()?'5 秒内锁定金色区。命中飞到领跑者前一格，最远到 35，失手只飞一格。':'冲刺掷 1–2 停飞，3–6 多飞两格，不连飞。'}</p>`;
}
function flightUI(){
 if(g.step==='pass'||g.step==='write')return invitation();
 const t=g.turn,won=g.step==='won';
 const track=`<div class="fn-map">${routeMap()}<div class="route-info"><span>⚡ 顺风 +2</span><span>${g.heart?'同格截击 −2':'⚑ 终点 36'}</span><span>普通掷 6 连飞</span></div></div>`;
 let ui='';
 if(won)ui=`<div class="fn-envelope">${art(2)}</div><h2>${person(t)} 抵达终点</h2>
 <p>第 ${g.round} 回合${g.heart?'　·　截击 '+g.stats[t].hits+' 次　·　追击命中 '+g.stats[t].passes+' 次':''}</p>
 ${actions(primary('again','再飞一局'),btn('end','回大厅'))}`;
 else if(g.step==='aim')ui=`<small>追击　/　${person(t)}</small><h2 class="fn-counter">5.0 s</h2>
 <div class="fn-track"><b></b><i></i></div><p>指针进入金色区时按下</p>${primary('lock','锁定目标')}`;
 else if(g.step==='stalled')ui=`<h2>逆风停飞</h2><p>冲刺掷出 ${g.dice} 点，这一回合停在原地。</p>${primary('done','换下一位')}`;
 else if(g.step==='choose')ui=flightChoice();
 else if(g.step==='task')ui=flightTask();
 else ui=flightReady();
 const meta=[g.dice?'掷出 '+g.dice+' 点':'',g.event,g.again?'连飞已就绪':''].filter(Boolean).join(' · ');
 return `<section class="nb-panel flight ${g.heart?'pulse':''}">${topbar()}
 <div class="flight-layout ${g.step==='task'||g.step==='choose'?'dealing':''}">${track}
 <div class="center nb-under">${!won&&meta?`<div class="fn-event" role="status">${esc(meta)}</div>`:''}${ui}</div></div></section>`;
}
function setCell(i){
 g.cell=i;g.target=other();g.card=boardAdult[i];g.cardKind='heart';g.encore=false;
 showFlightCard();
}
function rollFlight(boost=false){
 if(g.step!=='ready'||(boost&&!g.fuel[g.turn]))return;
 if(boost)g.fuel[g.turn]--;
 g.dice=1+rand(6);g.again=!boost&&g.dice===6;g.event=boost?'冲刺':'';
 fly(boost?(g.dice<3?0:g.dice+2):g.dice,true);
}
function fly(steps,useLanes){
 g.step='moving';render();
 const id=++flow;
 let wind=false;
 const stride=Math.min(155,Math.floor(1100/Math.max(1,steps)));
 const tick=()=>{
  if(id!==flow)return;
  if(!steps&&useLanes&&!wind&&lanes.includes(g.pos[g.turn])){
   wind=true;steps=2;g.event+=(g.event?' · ':'')+'顺风 +2';tone(true);
  }
  if(steps>0&&g.pos[g.turn]<36){
   steps--;g.pos[g.turn]++;tone();
   const map=$('.route');if(map)map.outerHTML=routeMap();
   delay=setTimeout(tick,stride);
  }else{landing();render()}
 };
 if(!steps){
  delay=setTimeout(()=>{if(id===flow){g.step='stalled';render()}},450);
 }else delay=setTimeout(tick,450);
}
function finishFlight(){
 if(g.step!=='task'&&g.step!=='choose')return;
 stopClock();g.card=null;
 if(g.again){g.step='ready';g.dice=0;g.event='';g.again=false}
 else nextTurn();
}

/* ---- 18+ 情趣玩法（并入真心话大冒险，不再单独成场） ---- */
const stages=[['挑逗','眼神和指尖先热起来'],['难耐','衣服和距离一起消失'],['高潮','今晚做到尽兴为止']];
const diceActs=[['轻吻','舔','抚摸','按摩','轻咬','吹气'],['舌吻','吸吮','揉捏','脱掉','磨蹭','含住'],['深吻','口活','手活','骑乘','冲刺','道具伺候']];
const diceParts=[['耳垂','脖子','锁骨','手背','腰侧','大腿内侧'],['嘴唇','胸口','乳头','小腹','臀部','私处外侧'],['舌尖','私处','全身','最敏感处','对方指定处','你最想碰处']];
const poseCards=[
 [['面对面坐抱','跨坐腿上抱紧，额头贴额头慢慢晃。'],['背后环抱','从背后抱住，手贴小腹，嘴唇贴耳后。'],['壁咚贴近','按墙上，一条腿挤进对方双腿间深吻。'],['沙发依偎','并排躺下腿缠一起，手在衣服里游走。'],['膝上慢舞','坐腿上扭腰，手扶腰不许躲。'],['蒙眼寻吻','蒙眼坐好，对方亲三处猜中换人。']],
 [['面对面贴紧','贴紧慢慢磨，舌吻不停十指相扣。'],['背后环抱律动','从背后贴紧，节奏由前面喊快慢。'],['跨坐慢摇','跨坐自己掌控节奏，扶胸口慢慢摇。'],['侧躺缠绵','侧躺腿缠腿，贴耳喘，慢而深。'],['抱抬抵墙','抱起来抵墙，双腿缠腰亲脖子。'],['互吻取悦','头脚相对互相取悦，先到请喝一杯。']],
 [['骑乘冲刺','跨坐加速，抓紧手腕喊名字。'],['跪姿深顶','扶腰深顶，每一下停一秒。'],['站立律动','站着抱紧律动，舌吻不停。'],['道具加持','道具中档伺候最敏感处，配合手活。'],['主导命令','一人下令一人照做，姿势速度听命令。'],['全力冲刺','选最舒服姿势冲刺，到了抱紧别松。']]];
const sceneCards=[
 [['酒吧初遇','假装刚看对眼，三句话撩到愿意跟你走。'],['深夜按摩','一人躺好，另一人从肩按到大腿越按越里。'],['试衣间','挤狭小空间换衣服，拉链拉一半停住对视。'],['雨夜借宿','湿透借宿，擦干时手停在腰上。']],
 [['主人与仆人','主人下令脱一件、跪下、亲手背，照做有奖励。'],['医生检查','假装检查，听诊一路往下。'],['老师与学生','答错脱一件，答对亲一下，看谁先光。'],['陌生来电','打错电话聊成深夜邀约，边说边脱。']],
 [['新婚之夜','一件件慢慢脱，不许急。'],['偷情刺激','假装随时有人回来，压低声音贴紧快速做。'],['女王与奴隶','女王发号施令，奴隶用嘴和手伺候。'],['最后一夜','假装明天分开，今晚想做的全做一遍。']]];
function coupleUI(){
 const st=g.stage;
 const seg=`<div class="nb-seg">${stages.map((v,i)=>btn('stage:'+i,`${i+1} ${v[0]}`,i===st?'on':'' )).join('')}</div>
 <div class="nb-progress"><i style="width:${(st*3+Math.min(g.done,3))/9*100}%"></i></div>
 <p class="nb-hint">${stages[st][1]} · 本阶段 ${Math.min(g.done,3)}/3${st<2?'，满3次升温':''}</p>
 <div class="nb-seg">${[['dice','🎲 情趣骰子'],['card','🃏 体位卡'],['scene','🎭 场景']].map(([k,v])=>btn('kind:'+k,v,g.kind===k?'on':'' )).join('')}</div>`;
 let body='',has=false;
 if(g.kind==='dice'){has=g.act!=='?';
  body=`<div class="nb-dice"><div><small>动作</small><strong>${esc(g.act)}</strong></div><b>×</b><div><small>部位</small><strong>${esc(g.part)}</strong></div></div>
  ${has?`<div class="result"><strong>${person(g.turn)}</strong> 对 ${person(g.target)}：${esc(g.act)}${esc(g.part)}，${[30,60,120][st]}秒。</div>`:''}
  ${primary('rollDice',g.busy?'滚动中…':has?'再掷一次':'掷骰子',g.busy)}`;
 }else if(g.kind==='card'){has=!!g.card;
  body=`<div class="nb-posecard">${has?`<small>${stages[st][0]} · 体位卡</small><h3>${esc(g.card[0])}</h3><p>${esc(g.card[1])}</p><p>${person(g.turn)} × ${person(g.target)}</p>`:'<strong>🃏</strong><p>抽一张，照着做。</p>'}</div>${primary('drawCard',has?'换一张':'抽体位卡')}`;
 }else{has=!!g.scene;
  body=`<div class="nb-posecard">${has?`<small>${stages[st][0]} · 场景</small><h3>${esc(g.scene[0])}</h3><p>${esc(g.scene[1])}</p><p>${person(g.turn)} × ${person(g.target)} · 演满 ${[1,2,3][st]} 分钟</p>`:'<strong>🎭</strong><p>抽一个场景，入戏演。</p>'}</div>${primary('drawScene',has?'换一个':'抽场景')}`;
 }
 return `<section class="nb-panel center">${topbar()}${seg}${body}
 ${has?actions(primary('doneCouple','做完了，下一位'),btn('done','跳过'),btn('pick','换玩法')):btn('pick','换玩法','ghost')}</section>`;
}
function coupleDone(){g.done++;if(g.done>=3&&g.stage<2){g.stage++;g.done=0;tone(true)}nextTurn()}

/* ---- 计时 / 渲染 / 事件 ---- */
function stopClock(){clearInterval(timer);timer=undefined}
function clock(){
 if(timer){stopClock();render();return}
 timer=setInterval(()=>{if(g.remaining>0)g.remaining--;
  const v=$('.nb-time');if(v)v.textContent=g.remaining+' 秒';
  if(!g.remaining){stopClock();tone(true);render()}},1000);
 render();
}
const rules=['拖拽滑动或点中间转盘，可先猜色，猜中换下一位接招，双方仍按座次轮流转。可自定义选项（每行一个），也可玩接龙炸弹：按主题接龙传递，隐藏倒计时炸了喝一杯。','轮到谁谁选真心话或大冒险，可自加题目、抽搭档配对，也能玩默契盲猜；18+版另有情趣骰子、体位卡、场景，挑逗→难耐→高潮递进。','36 格分四区。普通掷 6 可连飞，冲刺掷 1–2 停飞，3–6 多飞两格。落在闪电格再进两格。心跳局可抽本区牌，或升一档翻加码牌并揭开第二幕。最终落点同格会截击一人，令对方后退两格。落后至少四格可瞄准追击，每人一次，5 秒内锁定金色区即可领先一格，最远到 35，失手只进一格。追击不触发顺风或连飞。两人局可互写邀请，到第 10 格后可拆。跳过不扣进度。'];
function render(){
 if(overlay){
  if(overlay==='handoff'){
   screen(`<section class="nb-panel center"><small>答案已锁定</small><h2>请交给 ${person(g.partner)}</h2>${primary('resume','轮到我猜')}</section>`);return
  }
  const help=overlay==='help';
  screen(`<section class="nb-panel ${help?'':'center'}"><small>AFTER HOURS</small><h2>${help?'玩法说明':overlay==='hide'?'已遮屏':'离开本局？'}</h2>
  ${help?rules.map((v,i)=>g.mode===undefined||i===g.mode?`<h3>${titles[i]}</h3><p>${v}</p>`:'').join('')+'<p>转盘、真心话大冒险开局可切常规版 / 18+ 成人版；成人飞行棋只有18+版。右上角可遮屏（点任意处继续）和开关音效。饮品自选，任何人都能叫停。</p>':overlay==='exit'?'<p>退出会清除本局进度。</p>':''}
  ${overlay==='hide'?'<p class="nb-hint">点任意处继续</p>':''}${actions(primary('resume',help?'知道了':'继续'),help?'':btn('end','结束本局'))}</section>`);return;
 }
 const body=g.page==='home'?lobby():g.page==='setup'?setupUI():[spinUI,truthUI,flightUI][g.mode]();
 screen(header()+body);
}
root.addEventListener('input',e=>{const d=e.target.dataset;if(d.seal!==undefined)g.seal=e.target.checked;if(d.letter!==undefined)g.draft=e.target.value;if(d.name!==undefined)g.p[+d.name]=e.target.value;if(d.customWheel!==undefined)g.wheelDraft=e.target.value;if(d.customQ!==undefined)g.customQDraft=e.target.value;if(d.bombTheme!==undefined)g.bombThemeDraft=e.target.value});
function curtain(type){cancelAim();drag=null;stopClock();overlay=type;if(g.bombStep==='run'&&bombTimer){g.bombRemain=Math.max(0,g.bombDeadline-Date.now());clearInterval(bombTimer);bombTimer=undefined;g.bombPaused=true}render()}
function resumeBomb(){if(g.bombPaused&&g.bombStep==='run'){g.bombPaused=false;g.bombDeadline=Date.now()+g.bombRemain;startBombTimer()}}
root.addEventListener('pointerdown',e=>{
 if(g.step==='aim'&&e.button===0&&e.target.closest('[data-act="lock"]')){
  e.preventDefault();tone();lockChase();return
 }
 const w=e.target.closest('.nb-wheel');
 if(!w||(g.wheelTab==='custom'&&g.customItems.length<2)||e.target.closest('button')||g.mode!==0||g.page!=='play'||g.busy||g.winner>=0||g.wheelTab==='bomb')return;
 const r=w.getBoundingClientRect(),cx=r.left+r.width/2,cy=r.top+r.height/2;
 drag={angle:g.angle,id:e.pointerId,cx,cy,last:Math.atan2(e.clientY-cy,e.clientX-cx)*180/Math.PI,total:0,vel:0,t:Date.now()};
 try{w.setPointerCapture(e.pointerId)}catch{}
});
root.addEventListener('pointermove',e=>{
 if(!drag||e.pointerId!==drag.id)return;
 const a=Math.atan2(e.clientY-drag.cy,e.clientX-drag.cx)*180/Math.PI;
 let d=a-drag.last;if(d>180)d-=360;if(d<-180)d+=360;
 const now=Date.now(),dt=Math.max(now-drag.t,1);
 drag.vel=d/dt*16;drag.t=now;drag.last=a;drag.total+=d;g.angle+=d;
 const el=$('.nb-rotor');if(el){el.style.transition='none';el.style.transform=`rotate(${g.angle}deg)`}
 e.preventDefault();
});
const endDrag=e=>{
 if(!drag||e.pointerId!==drag.id)return;
 const {total,vel,angle}=drag;drag=null;
 if(Math.abs(total)>12||Math.abs(vel)>0.6)spin((vel||total)<0?-1:1,Math.min(Math.abs(vel)/6+Math.abs(total)/360,.4)+.6);
 else {g.angle=angle;render()}
};
root.addEventListener('pointerup',endDrag);
root.addEventListener('pointercancel',endDrag);
root.addEventListener('click',e=>{
 if(overlay==='hide'&&!e.target.closest('[data-act="end"]')){overlay='';resumeBomb();render();return}
 const b=e.target.closest('button[data-act]');if(!b||b.disabled||!root.contains(b))return;
 const parts=b.dataset.act.split(':'),act=parts[0],arg=parts[1],i=+arg;
 if(act!=='sound')tone();
 switch(act){
  case 'setup':return setup(i);
  case 'flightMode':g.heart=i===1;break;
  case 'writeNote':g.step='write';break;
  case 'sealNote':case 'omitNote':sealNote(act==='sealNote');break;
  case 'edition':edition=arg;g.edition=arg;break;
  case 'start':return start();
  case 'sound':sound=!sound;tone(true);b.innerHTML=icon(sound?'sound':'mute')+(sound?' 音效开':' 音效关');return;
  case 'help':case 'hide':return curtain(act);
  case 'resume':overlay='';resumeBomb();break;
  case 'home':if(g.page==='play')return curtain('exit');return home();
  case 'end':return home();
  case 'plus':g.p.push(names.find(n=>!g.p.includes(n))||'玩家'+(g.p.length+1));break;
  case 'minus':g.p.pop();break;
  case 'wheelTab':if(g.spinOwner!=null){g.turn=g.spinOwner;g.spinOwner=null}g.wheelTab=arg;g.winner=-1;g.predict=null;g.angle=0;break;
  case 'predict':g.predict=g.predict===i?null:i;break;
  case 'applyWheel':customWheelText=g.wheelDraft||'';g.customItems=parseWheel(customWheelText);g.winner=-1;g.angle=0;g.predict=null;break;
  case 'bombTheme':g.bombTheme=(g.edition==='adult'?bombTopicsReg.concat(bombTopicsHot):bombTopicsReg)[rand(g.edition==='adult'?bombTopicsReg.length+bombTopicsHot.length:bombTopicsReg.length)];g.bombThemeDraft='';break;
  case 'bombStart':if((g.bombThemeDraft||'').trim())g.bombTheme=g.bombThemeDraft.trim();if(!g.bombTheme)break;g.bombStep='run';g.bombHolder=g.turn;g.bombPasses=0;g.bombPaused=false;g.bombDeadline=Date.now()+(20+rand(41))*1000;startBombTimer();break;
  case 'bombPass':g.bombPasses++;g.bombHolder=(g.bombHolder+1)%g.p.length;break;
  case 'bombAgain':g.bombStep='ready';g.bombTheme='';g.bombThemeDraft='';g.bombHolder=(g.bombHolder+1)%g.p.length;g.turn=g.bombHolder;break;
  case 'addQ':{g.editOpen=true;const v=(g.customQDraft||'').trim();if(v){(arg==='truth'?customTruth:customDare).push(v);g.customQDraft='';g.qMsg='已加入'+(arg==='truth'?'真心话':'大冒险');g.pile[arg]=[]}break}
  case 'clearQ':g.editOpen=true;customTruth=[];customDare=[];g.pile.truth=[];g.pile.dare=[];g.qMsg='自加题目已清空';break;
  case 'partner':{const candidates=range(g.p.length).filter(j=>j!==g.turn&&(g.p.length===2||j!==g.partner));const t=candidates[rand(candidates.length)];g.partner=t;g.target=t;tone(true);break}
  case 'spin':return spin();
  case 'done':nextTurn();break;
  case 'refuse':refuse(i);break;
  case 'truth':case 'dare':question(act);break;
  case 'quiz':newGuess();break;
  case 'guess':{
   if(g.answer===null){g.answer=i;return curtain('handoff')}
   if(g.guess===null){
    g.guess=i;g.attempts[g.partner]++;
    if(g.answer===i){g.hits[g.partner]++;tone(true)}
   }
   break
  }
  case 'moreGuess':{
   const last=g.partner;nextTurn();g.turn=last;newGuess();break
  }
  case 'change':question(g.kind);break;
  case 'random':question(rand(2)?'truth':'dare');break;
  case 'aim':return beginChase();
  case 'lock':return lockChase();
  case 'deal':dealFlight(arg);break;
  case 'encore':revealEncore();break;
  case 'boost':return rollFlight(true);
  case 'roll':return rollFlight();
  case 'swap':redraw();break;
  case 'flightDone':finishFlight();break;
  case 'clock':return clock();
  case 'again':return setup(2);
  case 'kind':if(g.busy)break;g.kind=arg;g.act='?';g.part='?';g.card=null;g.scene=null;g.target=other();break;
  case 'pick':if(g.busy)break;g.kind='';g.act='?';g.part='?';g.card=null;g.scene=null;break;
  case 'stage':if(g.busy)break;g.stage=i;g.done=0;g.act='?';g.part='?';g.card=null;g.scene=null;break;
  case 'rollDice':{
   if(g.busy)return;g.busy=true;g.target=other();render();
   let n=0;const owner=g,iv=setInterval(()=>{if(g!==owner||g.kind!=='dice'){owner.busy=false;clearInterval(iv);return}g.act=diceActs[g.stage][rand(6)];g.part=diceParts[g.stage][rand(6)];
    const el=root.querySelectorAll('.nb-dice strong');if(el[0])el[0].textContent=g.act;if(el[1])el[1].textContent=g.part;
    if(++n>=9){clearInterval(iv);g.busy=false;tone(true);render()}},90);
   return}
  case 'drawCard':g.target=other();g.card=poseCards[g.stage][rand(6)];tone(true);break;
  case 'drawScene':g.target=other();g.scene=sceneCards[g.stage][rand(4)];tone(true);break;
  case 'doneCouple':coupleDone();break;
 }
 render();
});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&root.isConnected&&g.page==='play')curtain('hide')});
home();

})();
