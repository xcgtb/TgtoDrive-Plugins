/* ttd-drink-game v0.2.0：纯前端聚会小游戏 */
'use strict';
const stage=TTD.root.querySelector('#dg-stage');
const esc=x=>String(x==null?'':x).replace(/[&<>"]/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[k]));
const rnd=n=>Math.floor(Math.random()*n);
const pick=a=>a[rnd(a.length)];
let tab='wheel',soundOn=true,cups=0,namesText='';
const save=()=>{try{TTD.setState({sound:soundOn,cups:cups,names:namesText}).catch(()=>{})}catch(e){}};

/* 音效：WebAudio 现合成，不加载外部文件 */
let actx=null;
function tone(f,dur,delay,vol,type){
 if(!soundOn)return;
 try{
  const AC=window.AudioContext||window.webkitAudioContext;if(!AC)return;
  if(!actx)actx=new AC();
  if(actx.state==='suspended')actx.resume();
  const t=actx.currentTime+(delay||0),o=actx.createOscillator(),g=actx.createGain();
  o.type=type||'sine';o.frequency.value=f;
  g.gain.setValueAtTime(.0001,t);
  g.gain.exponentialRampToValueAtTime(vol||.09,t+.012);
  g.gain.exponentialRampToValueAtTime(.0001,t+dur);
  o.connect(g).connect(actx.destination);o.start(t);o.stop(t+dur+.05);
 }catch(e){}
}
const tick=()=>tone(760+rnd(320),.07,0,.045,'triangle');
const win=()=>[523,659,784,1047,1319].forEach((f,i)=>tone(f,.5,i*.1,.09));
const lose=()=>[392,330,262].forEach((f,i)=>tone(f,.4,i*.14,.08,'triangle'));
function confetti(){
 const colors=['#f472b6','#fbbf24','#22d3ee','#a3e635','#a78bfa','#fb7185'];
 for(let i=0;i<36;i++){
  const d=document.createElement('div');d.className='dg-confetti';
  d.style.left=(Math.random()*100)+'%';
  d.style.background=pick(colors);
  d.style.animationDuration=(1.6+Math.random()*1.6)+'s';
  d.style.animationDelay=(Math.random()*.35)+'s';
  stage.appendChild(d);setTimeout(()=>d.remove(),3800);
 }
}

/* ---------- 数据 ---------- */
const SEGMENTS=[
 {t:'喝一杯 🍺',c:'#ec4899'},{t:'指定一人喝 👉',c:'#f59e0b'},
 {t:'免喝 😎',c:'#22c55e'},{t:'喝半杯 🍻',c:'#06b6d4'},
 {t:'全场一起喝 🎉',c:'#8b5cf6'},{t:'喝两杯 🍺🍺',c:'#ef4444'},
 {t:'左边干杯 🤝',c:'#14b8a6'},{t:'真心话 💬',c:'#f97316'}];
const KING_TASKS={
 A:'A · 逛三园：说不出或重复的人喝一杯',
 '2':'2 · 小姐牌：随时可挡酒一次，用完作废',
 '3':'3 · 逛三园进阶：动物园/植物园/水果园轮着来',
 '4':'4 · 照相机：喊「咔嚓」全场定格，动的人喝',
 '5':'5 · 摸鼻子：最后摸到鼻子的人喝一杯',
 '6':'6 · 柳树扭扭：跟着喊口令扭，错的人喝',
 '7':'7 · 逢七过：报数带 7 或 7 的倍数要喊「过」',
 '8':'8 · 厕所牌：拿到才能去厕所，不然喝一杯',
 '9':'9 · 自己喝：没得商量，喝一杯',
 '10':'10 · 神经病牌：谁跟你说话谁喝',
 J:'J · 左边的人喝一杯',
 Q:'Q · 右边的人喝一杯',
 K:'K · 国王牌！指定任意两人做一件事，或各喝一杯'};
const SUITS=['♠','♥','♦','♣'];
const QA={truth:[
 '你和谁舌吻过？当着大家说出名字','你最想和在场谁上床？当面说出来','你第一次性交是什么时候？和谁？','你最喜欢什么体位？详细说','你试过口交吗？给人做还是被人做？','你最长一次做爱多久？','你有没有一夜情过？讲讲那晚','你在床上最疯狂的一次是什么样？','你最想尝试还没试过的性玩法是什么？','你自慰频率多少？用什么幻想？','你和几个人发生过关系？','你最敏感的部位在哪？被人碰会怎样？','你有没有在公共场合做过？在哪？','你对在场谁有过性幻想？幻想了什么？','你叫床吗？学给大家听听','你最受不了对方在床上做什么？'],
 dare:[
 '和指定异性舌吻 30 秒，不许浅尝辄止','和指定异性舌吻一分钟，手放对方腰上','坐到异性腿上，舌吻 30 秒','给异性喂酒，嘴对嘴喂','脱到只剩内衣裤，跳一段贴身热舞','让异性摸你的胸/腹肌 15 秒','咬异性的耳垂，在耳边说一句最骚的话','和异性进房间单独待 3 分钟，出来汇报干了啥','用嘴给异性喂一颗葡萄/一口吃的','舔异性的脖子，从耳后舔到锁骨','跨坐到异性腿上，贴身扭 30 秒','让异性解开你一颗扣子/拉链，停在那 10 秒','和异性舌吻，输的人脱一件','隔着衣服摸异性大腿内侧 10 秒','在异性锁骨上种一个草莓','把手伸进异性衣服里摸腰 15 秒','和指定两人轮流舌吻','说出你最想对在场某人做的性事，当面说','模仿叫床声 10 秒，越像越好','让异性用嘴含冰块，再嘴对嘴传给你']};

/* ---------- 框架 ---------- */
const TABS=[['wheel','🎡 转盘'],['king','👑 国王牌'],['qa','💬 真心话大冒险'],['dice','🎲 骰子猜大小'],['board','♟️ 成人走步棋']];
function names(){
 return namesText.split(/[\s,，、]+/).map(s=>s.trim()).filter(Boolean).slice(0,20);
}
function render(){
 stage.innerHTML=
  '<button class="dg-btn dg-sound" data-act="sound">'+(soundOn?'🔊 音效开':'🔇 音效关')+'</button>'
  +'<div class="dg-head"><h2>🍻 喝酒小游戏</h2><p>聚会开整，输了就喝，愿赌服输！</p></div>'
  +'<div class="dg-tabs">'+TABS.map(t=>'<button class="dg-tab'+(tab===t[0]?' on':'')+'" data-tab="'+t[0]+'">'+t[1]+'</button>').join('')+'</div>'
  +'<div class="dg-panel" id="dg-panel"></div>'
  +'<div class="dg-foot"><h3>🍺 记杯数 · 🎯 随机点名</h3>'
  +'<div class="dg-cups"><button class="dg-btn" data-act="cup-">－</button> '+cups+' <small>杯</small> <button class="dg-btn hot" data-act="cup+">＋ 喝一杯</button> <button class="dg-btn" data-act="cup0">清零</button></div>'
  +'<div style="margin-top:12px"><input class="dg-names" id="dg-names" placeholder="输入玩家名字，空格或逗号分隔，如：小明 小红 阿强" value="'+esc(namesText)+'"></div>'
  +'<div class="dg-chips" id="dg-chips"></div>'
  +'<button class="dg-btn hot" data-act="call">🎯 随机点名</button><div class="dg-msg" id="dg-callmsg"></div></div>';
 drawChips(-1);
 ({wheel:renderWheel,king:renderKing,qa:renderQA,dice:renderDice,board:renderBoard})[tab]();
}
function drawChips(hit){
 const box=stage.querySelector('#dg-chips');if(!box)return;
 box.innerHTML=names().map((n,i)=>'<span class="dg-chip'+(i===hit?' hit':'')+'">'+esc(n)+'</span>').join('');
}

/* ---------- 转盘 ---------- */
let rotation=0,spinning=false;
function renderWheel(){
 spinning=false;clearTimeout(spinTimer);clearTimeout(tickTimer);
 const p=stage.querySelector('#dg-panel');
 const step=360/SEGMENTS.length;
 const grad='conic-gradient(from -'+(step/2)+'deg,'+SEGMENTS.map((s,i)=>s.c+' '+(i*step)+'deg '+((i+1)*step)+'deg').join(',')+')';
 let labels='',bulbs='';
 SEGMENTS.forEach((s,i)=>{
  labels+='<div class="dg-seg-label" style="transform:rotate('+(i*step-90)+'deg) translateX(18%)">'+esc(s.t)+'</div>';
 });
 for(let i=0;i<24;i++){
  const a=i/24*Math.PI*2;
  bulbs+='<span class="dg-bulb" style="left:'+(50+49*Math.cos(a))+'%;top:'+(50+49*Math.sin(a))+'%;background:'+pick(['#fbbf24','#f472b6','#22d3ee'])+';animation-delay:'+(i%2*.35)+'s"></span>';
 }
 p.innerHTML='<div class="dg-msg" id="dg-wmsg">点中间「开转」，停在哪喝哪！</div>'
  +'<div class="dg-wheel-wrap" data-act="spin" role="button" aria-label="开转"><div class="dg-pointer"></div>'+bulbs
  +'<div class="dg-wheel" id="dg-wheel" style="background:'+grad+';transform:rotate('+rotation+'deg)">'+labels+'</div>'
  +'<button class="dg-hub" data-act="spin">开转</button></div>';
}
let spinTimer=null,tickTimer=null;
function spin(){
 if(spinning)return;
 const wheel=stage.querySelector('#dg-wheel'),msg=stage.querySelector('#dg-wmsg'),hub=stage.querySelector('.dg-hub');
 if(!wheel)return;
 spinning=true;
 if(hub){hub.disabled=true;hub.textContent='转…';}
 if(msg)msg.textContent='🎡 转起来了…';
 const step=360/SEGMENTS.length,idx=rnd(SEGMENTS.length);
 const target=rotation+360*(5+rnd(3))+((360-idx*step)-(rotation%360)+360)%360;
 rotation=target;
 wheel.style.transition='transform 3.6s cubic-bezier(.12,.8,.08,1)';
 wheel.style.transform='rotate('+target+'deg)';
 // 音效节流：间隔逐渐拉长，最多约 22 声，不每帧建音频节点
 let delay=60;
 const tickLoop=()=>{tick();delay=Math.min(320,delay*1.16);tickTimer=setTimeout(tickLoop,delay);};
 tickTimer=setTimeout(tickLoop,60);
 clearTimeout(spinTimer);
 spinTimer=setTimeout(()=>{
  clearTimeout(tickTimer);spinning=false;rotation=rotation%360;
  const w=stage.querySelector('#dg-wheel'),m=stage.querySelector('#dg-wmsg'),h=stage.querySelector('.dg-hub');
  if(w){w.style.transition='none';w.style.transform='rotate('+rotation+'deg)';}
  if(m)m.textContent='🎉 停在：'+SEGMENTS[idx].t;
  if(h){h.disabled=false;h.textContent='开转';}
  win();confetti();
 },3700);
}

/* ---------- 国王牌 ---------- */
let cardFlipped=false;
function renderKing(){
 const p=stage.querySelector('#dg-panel');
 p.innerHTML='<div class="dg-msg" id="dg-kmsg">点牌抽一张，抽到啥做啥！</div>'
  +'<div class="dg-card3d" id="dg-card"><div class="dg-card-inner">'
  +'<div class="dg-face dg-back">👑<small>国 王 牌</small></div>'
  +'<div class="dg-face dg-front" id="dg-cardfront"></div>'
  +'</div></div>'
  +'<button class="dg-btn hot" data-act="draw">🃏 抽一张</button>';
 cardFlipped=false;
 stage.querySelector('#dg-card').addEventListener('click',drawCard);
}
function drawCard(){
 const card=stage.querySelector('#dg-card'),front=stage.querySelector('#dg-cardfront'),msg=stage.querySelector('#dg-kmsg');
 if(!card||cardFlipped&&card.classList.contains('flip')&&card.dataset.busy)return;
 const ranks=Object.keys(KING_TASKS),rank=pick(ranks),suit=pick(SUITS);
 const red=suit==='♥'||suit==='♦';
 card.classList.remove('flip');card.dataset.busy='1';
 setTimeout(()=>{
  front.className='dg-face dg-front'+(red?' red':'');
  front.innerHTML='<div class="rank">'+rank+'</div><div class="suit">'+suit+'</div><div class="task">'+esc(KING_TASKS[rank])+'</div>';
  card.classList.add('flip');cardFlipped=true;delete card.dataset.busy;
  if(msg)msg.textContent=rank==='K'?'👑 国王诞生！全场听令！':'抽到 '+rank+' '+suit;
  if(rank==='K'){win();confetti();}else tone(880,.3,0,.09);
 },cardFlipped?380:30);
}

/* ---------- 真心话大冒险 ---------- */
function renderQA(){
 const p=stage.querySelector('#dg-panel');
 p.innerHTML='<div class="dg-qcard"><div class="kind" id="dg-qkind">🔞 成人版 · 真心话大冒险</div><div class="q" id="dg-q">点下面抽一题，全是成人刺激题</div><div class="tip">答不上来 / 做不到，喝三杯 🍺🍺🍺</div></div>'
  +'<div class="dg-row"><button class="dg-btn hot" data-act="truth">💬 真心话</button>'
  +'<button class="dg-btn hot" data-act="dare">🔥 大冒险</button>'
  +'<button class="dg-btn" data-act="either">🎲 随机</button></div>';
}
function drawQ(kind){
 if(kind==='either')kind=Math.random()<.5?'truth':'dare';
 const q=stage.querySelector('#dg-q'),k=stage.querySelector('#dg-qkind');
 if(!q)return;
 let n=0;
 const iv=setInterval(()=>{q.textContent=pick(QA[kind]);tick();if(++n>9){clearInterval(iv);
  q.textContent=pick(QA[kind]);
  if(k)k.textContent='🔞 成人版 · '+(kind==='truth'?'💬 真心话':'🔥 大冒险');
  tone(1047,.35,0,.09);
 }},70);
}

/* ---------- 骰子猜大小 ---------- */
const PIPS={1:[4],2:[0,8],3:[0,4,8],4:[0,2,6,8],5:[0,2,4,6,8],6:[0,2,3,5,6,8]};
let diceBusy=false;
function dieHTML(v){
 let s='<div class="dg-die">';
 for(let i=0;i<9;i++)s+='<span class="dg-pip'+(PIPS[v].includes(i)?'':' off')+'"></span>';
 return s+'</div>';
}
function renderDice(){
 const p=stage.querySelector('#dg-panel');
 p.innerHTML='<div class="dg-msg" id="dg-dmsg">两颗骰子，猜大还是猜小？7 点算庄家通吃！</div>'
  +'<div class="dg-dice" id="dg-dice">'+dieHTML(3)+dieHTML(4)+'</div>'
  +'<div class="dg-row"><button class="dg-btn hot" data-act="big">⬆ 猜大（8-12）</button>'
  +'<button class="dg-btn hot" data-act="small">⬇ 猜小（2-6）</button></div>';
}
function rollDice(guess){
 if(diceBusy)return;diceBusy=true;
 const box=stage.querySelector('#dg-dice'),msg=stage.querySelector('#dg-dmsg');
 if(msg)msg.textContent='🎲 摇起来…猜'+(guess==='big'?'大':'小')+'！';
 let n=0;
 const iv=setInterval(()=>{
  if(box)box.innerHTML=dieHTML(1+rnd(6)).replace('dg-die','dg-die rolling')+dieHTML(1+rnd(6)).replace('dg-die','dg-die rolling');
  tick();
  if(++n>11){
   clearInterval(iv);
   const a=1+rnd(6),b=1+rnd(6),sum=a+b;
   if(box)box.innerHTML=dieHTML(a)+dieHTML(b);
   const winGuess=sum===7?false:(guess==='big'?sum>7:sum<7);
   if(msg)msg.textContent=sum===7?'🎲 '+a+' + '+b+' = 7，庄家通吃，喝一杯！🍺'
    :'🎲 '+a+' + '+b+' = '+sum+'，'+(winGuess?'猜对了！指定一个人喝 👉':'猜错了，喝一杯！🍺');
   if(winGuess){win();confetti();}else lose();
   diceBusy=false;
  }
 },90);
}


/* ---------- 成人走步棋 ---------- */
const BOARD=[
 {icon:'🏁',task:'起点：全场先干一杯热身 🍻'},
 {icon:'💋',task:'和右边异性舌吻 30 秒，不做喝四杯'},
 {icon:'🍺🍺',task:'连喝两杯，不许养鱼'},
 {icon:'👅',task:'舔异性的脖子到锁骨，再种一个草莓；不做喝四杯'},
 {icon:'🥂',task:'嘴对嘴喂异性喝一杯酒'},
 {icon:'🪑',task:'跨坐异性腿上贴身扭 30 秒，再舌吻 15 秒'},
 {icon:'💬',task:'坦白：你最想和在场谁上床？当面说并敬他一杯'},
 {icon:'🍺🍺🍺',task:'连喝三杯，全场数着喝'},
 {icon:'👕',task:'脱到只剩内衣裤，跳贴身热舞 30 秒；不脱喝五杯'},
 {icon:'🔥',task:'咬异性耳垂，在耳边说最骚的一句话，说到对方脸红'},
 {icon:'💋',task:'和指定异性舌吻一分钟，手不许闲着'},
 {icon:'⏩',task:'运气爆棚，前进 2 格',move:2},
 {icon:'🖐️',task:'让异性把手伸进你衣服里摸 15 秒；不让喝四杯'},
 {icon:'🍷',task:'让异性用嘴含冰块，嘴对嘴传给你'},
 {icon:'💘',task:'选一个异性，详细说你想怎么和他做爱'},
 {icon:'🛏️',task:'和指定异性进房间单独待 3 分钟，出来汇报干了啥'},
 {icon:'👅',task:'用嘴给异性喂吃的，喂完舌吻 15 秒'},
 {icon:'⏪',task:'酒意上头，后退 2 格',move:-2},
 {icon:'💬',task:'坦白：你试过口交吗？给谁做过/被谁做过？'},
 {icon:'🍺🍺🍺',task:'连喝三杯，或坐异性腿上让他喂你喝完'},
 {icon:'💋',task:'和左右两个异性轮流舌吻各 20 秒'},
 {icon:'🔥',task:'隔着衣服摸异性大腿内侧 10 秒，再亲他脖子'},
 {icon:'👑',task:'国王格：指定任意两人舌吻一分钟，拒绝各喝五杯'},
 {icon:'🏆',task:'终点！指定一个异性舌吻庆祝，全场为你干杯 🎉'}];
let boardPos=0,boardBusy=false;
function boardOrder(){
 // 蛇形排布：偶数行正序、奇数行逆序
 const order=[];
 for(let r=0;r<4;r++){const row=[0,1,2,3,4,5].map(c=>r*6+c);if(r%2)row.reverse();order.push(...row);}
 return order;
}
function renderBoard(){
 const p=stage.querySelector('#dg-panel');if(!p)return;
 const cells=boardOrder().map(i=>{
  const c=BOARD[i];
  const cls='dg-cell'+(i===0?' start':i===BOARD.length-1?' finish':(i%5===3?' hot-cell':''))+(i===boardPos?' here':'');
  return '<div class="'+cls+'"><small>'+(i+1)+'</small>'+esc(c.icon)+(i===boardPos?'<span class="dg-token">♟️</span>':'')+'</div>';
 }).join('');
 p.innerHTML='<div class="dg-msg" id="dg-bmsg">'+(boardPos===0?'♟️ 成人走步棋：掷骰子前进，踩到啥做啥，做不到就喝！':'第 '+(boardPos+1)+' 格：'+esc(BOARD[boardPos].task))+'</div>'
  +'<div class="dg-board">'+cells+'</div>'
  +'<div class="dg-row"><button class="dg-btn hot" data-act="boardroll">🎲 掷骰子走步</button>'
  +'<button class="dg-btn" data-act="boardreset">↺ 回到起点</button></div>'
  +'<div style="color:#c7d2fe;font-size:12px">轮流掷骰子共用一颗棋子，或一人一局比谁先到终点；成人任务自愿量力，不想做喝三杯代替。</div>';
}
function rollBoard(){
 if(boardBusy)return;boardBusy=true;
 const msg=stage.querySelector('#dg-bmsg');
 let n=0;
 const iv=setInterval(()=>{if(msg)msg.textContent='🎲 '+(1+rnd(6))+' …';tick();
  if(++n>8){
   clearInterval(iv);
   const step=1+rnd(6);
   boardPos=Math.min(BOARD.length-1,boardPos+step);
   let extra='';
   const mv=BOARD[boardPos].move;
   if(mv){boardPos=Math.max(0,Math.min(BOARD.length-1,boardPos+mv));extra='（'+(mv>0?'前进':'后退')+' '+Math.abs(mv)+' 格）';}
   renderBoard();
   const m2=stage.querySelector('#dg-bmsg');
   if(m2)m2.textContent='🎲 掷出 '+step+' 点'+extra+' → 第 '+(boardPos+1)+' 格：'+BOARD[boardPos].task;
   if(boardPos===BOARD.length-1){win();confetti();}
   else tone(880,.3,0,.09);
   boardBusy=false;
  }},80);
}

/* ---------- 点名 / 事件 ---------- */
let calling=false;
function callName(){
 const list=names(),msg=stage.querySelector('#dg-callmsg');
 if(!list.length){if(msg)msg.textContent='先在上面输入玩家名字再点名';return;}
 if(calling)return;calling=true;
 let n=0;const total=14+rnd(8);
 const iv=setInterval(()=>{
  const i=rnd(list.length);drawChips(i);tick();
  if(++n>=total){
   clearInterval(iv);calling=false;
   if(msg)msg.textContent='🎯 点到：'+list[i]+'！喝一杯 🍺';
   win();confetti();
  }
 },110);
}
stage.addEventListener('click',e=>{
 const t=e.target.closest('[data-tab],[data-act]');if(!t)return;
 if(t.dataset.tab){tab=t.dataset.tab;render();return;}
 const act=t.dataset.act;
 if(act==='sound'){soundOn=!soundOn;save();render();}
 else if(act==='spin')spin();
 else if(act==='draw')drawCard();
 else if(act==='truth'||act==='dare'||act==='either')drawQ(act);
 else if(act==='big'||act==='small')rollDice(act);
 else if(act==='boardroll')rollBoard();
 else if(act==='boardreset'){boardPos=0;renderBoard();}
 else if(act==='call')callName();
 else if(act==='cup+'||act==='cup-'||act==='cup0'){
  cups=act==='cup0'?0:Math.max(0,cups+(act==='cup+'?1:-1));
  if(act==='cup+')tone(659,.25,0,.08);
  save();render();
 }
});
stage.addEventListener('input',e=>{
 if(e.target.id==='dg-names'){namesText=e.target.value;drawChips(-1);save();}
});
(async()=>{
 try{
  const s=await TTD.getState();
  if(s){soundOn=s.sound!==false;cups=s.cups|0;namesText=s.names||'';}
 }catch(e){}
 render();
})();
