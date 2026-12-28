(function(){

'use strict';
const root=TTD.root.querySelector('#nb-root'), $=s=>root.querySelector(s);
const board=[["对视三十秒", "和随机一位玩家鼻尖贴鼻尖对视30秒，谁先笑谁喝一杯，笑完不许躲，继续盯满。", ["基础"], false], ["耳语", "贴到随机一位玩家耳边，用气声说一句今晚最想对他做的事，说完轻咬一下耳垂。", ["基础"], true], ["十指相扣", "牵住随机一位玩家的手十指相扣，手心贴手心，30秒内谁先松手谁喝。", ["触碰"], false], ["喂酒", "端起酒杯喂随机一位玩家喝一口，另一只手托住他的下巴，喂完用拇指擦掉他嘴角的酒。", ["触碰"], false], ["脸颊吻", "在随机一位玩家脸颊上亲一下，嘴唇停留3秒，再换另一边亲一下。", ["亲吻"], false], ["紧紧抱", "和随机一位玩家胸贴胸紧紧抱30秒，手放在对方腰上，不许拍背敷衍。", ["触碰"], false], ["耳边吹气", "对着随机一位玩家的耳朵慢慢吹气，再含住耳垂轻咬一下，看他躲不躲。", ["亲吻"], true], ["脖子吻", "沿着随机一位玩家的脖子一路亲到锁骨，每处停留2秒，最后在锁骨窝亲一下。", ["亲吻"], false], ["嘴唇吻", "和随机一位玩家嘴对嘴亲10秒，手捧住对方的脸，亲完不许笑场。", ["亲吻"], false], ["舌吻三十秒", "和随机一位玩家舌吻30秒，越投入越好，中途分开就重来计时。", ["亲吻"], false], ["脱一件", "自己脱掉一件衣服扔到桌子中间，只许脱不能穿回，脱的时候看着随机一位玩家。", ["脱衣"], false], ["贴身慢舞", "贴着随机一位玩家跳30秒慢舞，腰贴腰，手搭在对方腰上跟着音乐晃。", ["触碰"], false], ["蒙眼猜吻", "蒙上眼睛，随机一位玩家在你身上任意位置亲一下，你猜是哪，猜错再亲一次。", ["蒙眼", "亲吻"], true], ["坐腿", "坐到随机一位玩家腿上，面对面抱住他的脖子30秒，脸凑到能感受到呼吸的距离。", ["触碰"], false], ["脱衣舞", "对着随机一位玩家表演30秒脱衣舞，边跳边脱一件，最后一件甩到他身上。", ["脱衣"], false], ["按摩往下", "给随机一位玩家按摩肩背1分钟，手从肩膀一路往下探到腰，力度由他喊停。", ["触碰"], false], ["种草莓", "在随机一位玩家脖子上种一颗草莓，吸到留下印子为止，种完展示给大家看。", ["亲吻"], false], ["隔衣摸", "隔着衣服摸随机一位玩家的胸或腹肌30秒，手掌贴紧慢慢游走。", ["触碰"], true], ["壁咚深吻", "把随机一位玩家按在墙上舌吻1分钟，一只手撑墙一只手扶腰。", ["亲吻"], false], ["脱到内衣", "脱到只剩内衣裤站在中间转一圈，全场看着，不许遮。", ["脱衣"], false], ["手伸进去", "把手伸进随机一位玩家衣服里摸30秒，从腰摸到胸，摸到哪由你决定。", ["触碰"], false], ["舔到耳后", "从随机一位玩家锁骨一路舔到耳后，舌尖慢慢走，最后在他耳边喘一口气。", ["亲吻"], false], ["说幻想", "说出你最想和在场谁做、怎么做、什么姿势，说具体，不许含糊带过。", ["幻想"], true], ["跨坐舌吻", "跨坐到随机一位玩家身上，抱住他脖子舌吻1分钟，身体贴紧不许留缝。", ["亲吻"], false], ["蒙眼摸人", "蒙眼摸随机一位玩家的身体，从脸摸到腰，猜自己摸到哪，猜错喝一杯。", ["蒙眼", "触碰"], false], ["脱光站好", "脱光衣服只许用手遮，站在中间30秒，看着随机一位玩家不许躲闪。", ["裸体", "脱衣"], false], ["抚摸私处", "隔着内裤抚摸随机一位玩家私处30秒，节奏由他点头示意快慢。", ["触碰"], false], ["手活一分钟", "给随机一位玩家用手弄1分钟，当着大家的面，弄到他脸红为止。", ["触碰"], true], ["口活一分钟", "给随机一位玩家口1分钟，抬头看着他做，做完舔一下嘴唇。", ["亲吻"], false], ["道具上身", "拿一件情趣道具用在随机一位玩家身上1分钟，档位由他自己调。", ["道具"], false], ["裸体相拥", "和随机一位玩家都脱光抱在一起1分钟，皮肤贴皮肤，谁先松手谁喝。", ["裸体", "触碰"], false], ["私密愿望", "说一个你最想试的姿势，点名想和在场谁试，并说清你想在上面还是下面。", ["幻想"], false], ["秘密抽屉", "挑一件情趣用品，当场用在随机一位玩家身上给大家看，至少1分钟。", ["道具"], true], ["主人与仆人", "和随机一位玩家演主人与仆人1分钟，主人下令仆人照做，包括跪下亲手背。", ["角色", "主导"], false], ["灯下剪影", "脱光站在灯光下摆三个姿势，让大家看你的剪影，每姿势停10秒。", ["裸体", "脱衣"], false], ["摆姿势", "随机一位玩家选一个性交姿势，你们穿着衣服摆出来保持30秒，越像越好。", ["主导", "幻想"], false], ["蒙眼三吻", "蒙眼坐好，随机一位玩家在你身上亲三处，最后一处必须亲在嘴唇上舌吻收尾。", ["蒙眼", "亲吻"], false], ["私密菜单", "各说一个今晚最想做的和一个不想做的，挑共同想做的当场开始做。", ["基础"], true], ["最后一邀", "从今晚聊过的愿望挑一个，现在就和随机一位玩家去做，做到大家满意为止。", ["幻想"], false]];
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const range=n=>Array.from({length:n},(_,i)=>i), rand=n=>Math.floor(Math.random()*n);
function shuffle(a){a=a.slice();for(let i=a.length-1;i>0;i--){let j=rand(i+1);[a[i],a[j]]=[a[j],a[i]]}return a}
const btn=(act,label,cls='',disabled=false)=>`<button type="button" class="${cls}" data-act="${act}" ${disabled?'disabled':''}>${label}</button>`;
const titles=['幸运转盘','国王牌','真心话大冒险','成人飞行棋','情趣专场'];
const subtitle=['转一下，看看今晚谁先举杯','暗抽身份，由国王发号施令','说个秘密，还是来点挑战？','2–8 人轮流掷骰，飞过 36 格','情趣骰子 · 体位卡 · 强度递进'];
const english=['LUCKY SPIN','THE KING','TRUTH OR DARE','NIGHT FLIGHT','COUPLE PLAY'];
const colors=['#f5b34c','#ea7963','#80c6b3','#b7a4e4','#e75480'];
const ink='#201e20',paper='#fff0d1',red='#ef5c40',yellow='#ffbc44',mint='#83d3bc';
const svg=(html,box='0 0 200 180')=>`<svg viewBox="${box}" fill="none" stroke="${ink}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${html}</svg>`;
const star=(x,y,s=1)=>`<path transform="translate(${x} ${y}) scale(${s})" fill="${paper}" stroke-width="3" d="M0-16Q2-2 12 0Q2 2 0 16Q-2 2-12 0Q-2-2 0-16Z"/>`;
const logo=svg(`<path fill="${yellow}" d="M4 12H44L24 33Z"/><path d="M24 33V44M15 44H33M17 7L29 19" stroke="${paper}" stroke-width="3"/><circle cx="34" cy="10" r="6" fill="${red}" stroke-width="2"/>`,'0 0 48 48');
function art(i){
 const wheel=`<g transform="rotate(-14 103 91)">
 <path d="M82 133L66 164H146L130 134" fill="${ink}"/><circle cx="107" cy="95" r="68" fill="${ink}"/><circle cx="103" cy="88" r="68" fill="${paper}"/>
 <circle cx="103" cy="88" r="57" fill="${mint}"/>${range(12).map(j=>`<g transform="rotate(${j*30} 103 88)"><path d="M103 88V31A57 57 0 0 1 131.5 38.64Z" fill="${[red,paper,ink,yellow][j%4]}" stroke-width="2"/><circle cx="103" cy="25.5" r="1.8" fill="${ink}" stroke="none"/></g>`).join('')}
 <circle cx="103" cy="88" r="19" fill="${yellow}"/><path d="M103 78L106 85L114 86L108 92L109 99L103 95L96 99L98 92L92 86L100 85Z" fill="${ink}" stroke="none"/><path d="M91 15H115L103 44Z" fill="${red}"/></g>`;
 const king=`<g transform="rotate(-13 92 90)"><rect x="37" y="34" width="93" height="128" rx="10" fill="${mint}"/><rect x="45" y="42" width="77" height="112" rx="6" stroke-width="2"/></g>
 <g transform="rotate(13 112 90)"><rect x="74" y="24" width="92" height="132" rx="10" fill="${ink}"/><rect x="68" y="18" width="92" height="132" rx="10" fill="${paper}"/>
 <path d="M80 30V45M90 30L80 38L90 45M148 138V123M138 138L148 130L138 123"/><path fill="${red}" stroke="none" d="M85 63Q70 49 85 52Q100 49 85 63ZM143 105Q128 119 143 116Q158 119 143 105Z"/>
 <path d="M84 69L100 79L114 57L128 79L144 69L135 100H93Z" fill="${yellow}"/><path d="M95 107H133"/><circle cx="114" cy="86" r="6" fill="${red}" stroke-width="2"/></g>`;
 const truth=`<g transform="rotate(-10 100 90)"><path d="M24 80Q23 21 95 22Q163 23 160 80Q157 128 83 130L44 149L49 119Q24 106 24 80Z" fill="${ink}" transform="translate(4 6)"/><path d="M24 80Q23 21 95 22Q163 23 160 80Q157 128 83 130L44 149L49 119Q24 106 24 80Z" fill="${paper}"/>
 <path fill="${red}" d="M91 108C79 96 44 74 63 57Q79 45 91 63C119 31 146 72 91 108Z"/></g>
 <path d="M131 66L163 81L138 106L167 112L106 164L124 124L98 120Z" fill="${yellow}"/>`;
 const plane=`<path stroke-dasharray="6 8" d="M3 155Q110 169 78 125C53 99 26 158 94 133Q117 124 117 98" stroke-width="3"/>
 <g transform="rotate(12 98 87)"><path fill="${ink}" d="M18 92L173 15L144 153L85 117L61 143L56 107Z" transform="translate(3 6)"/><path d="M18 92L173 15L144 153L85 117L61 143L56 107Z" fill="${paper}"/><path d="M56 107L173 15L85 117L61 143Z" fill="${red}"/><path d="M61 143L74 110L85 117Z" fill="${yellow}"/><path d="M74 110L173 15" stroke-width="2"/></g>`;
 return svg(star(24,38,.82)+star(178,126,.76)+star(166,38,.56)+[wheel,king,truth,plane][i]);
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
let edition='adult', players=['小麦','可乐','青柠','乌龙'], audio, sound=false, flow=0, timer, delay, g={}, overlay='';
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
 root.innerHTML=`<div class="nb-wrap" style="--accent:${colors[g.mode]||colors[0]}">${html}</div>`;
}
function header(){
 return `<header>${g.page==='home'?`<div class="nb-brand">${logo}夜航酒馆</div>`:btn('home',icon('back')+' 大厅','quiet')}
 <div>${g.page==='play'?btn('hide',icon('hide')+' 遮屏','quiet'):''}${btn('sound',icon(sound?'sound':'mute')+`<span class="sr">${sound?'静音':'开启音效'}</span>`,'round')}${btn('help',icon('help')+'<span class="sr">玩法说明</span>','round')}</div></header>`;
}
function home(){
 stopClock();clearTimeout(delay);flow++;g={page:'home'};overlay='';render();
}
function lobby(){
 return `<div class="nb-intro"><div><small>AFTER HOURS &nbsp; ✦ &nbsp; 18+</small><h1>今晚玩什么？</h1></div><span>同屏聚会 &nbsp; / &nbsp; 2–12 人</span></div>
 <div class="nb-grid">${titles.slice(0,4).map((t,i)=>btn('setup:'+i,`<div class="nb-copy"><small>0${i+1}　${english[i]}</small><h2>${t}</h2><p>${subtitle[i]}</p><b>${['2–12','3–12','2–12','2–8'][i]} 人 ${icon('next')}</b></div><div class="nb-art">${art(i)}</div>`,'poster p'+i)).join('')}</div>
 <footer>✦　饮品随意，清水也能碰杯。任何一轮都可以跳过。　✦</footer>`;
}
function setup(i){
 g={mode:i,edition:i===4?'adult':edition,page:'setup',p:players.slice(0,i>=3?2:12),hot:true,custom:'',extra:'',agree:true,drinks:true,bar:true};
 if(i===1&&g.p.length<3)g.p.push(names[2]);
 render();
}
const check=(key,label,on)=>`<label class="nb-check"><input type="checkbox" data-key="${key}" ${on?'checked':''}>${label}</label>`;
const textArea=(key,placeholder)=>`<textarea data-key="${key}" maxlength="1600" rows="3" placeholder="${placeholder}">${esc(g[key])}</textarea>`;
function setupUI(){
 let i=g.mode;
 return `<section class="nb-panel"><small>${english[i]}　/　开局设置</small><h2>${titles[i]}</h2>
 <div class="nb-row"><strong>版本</strong>${actions(btn('edition:regular','常规版',g.edition==='regular'?'selected':''),btn('edition:adult','18+ 成人版',g.edition==='adult'?'selected':''))}</div>
 <p>${i===4?'情趣骰子（动作骰×部位骰）、体位卡、强度递进场景：挑逗→难耐→高潮。默认 2 人，可加人轮流。':g.edition==='adult'?'18+ 成人版：刺激任务。':'常规版：正常酒桌任务，朋友局也能玩。'}</p>
 ${i!==4&&g.edition==='adult'?actions(btn('couple','🔞 情趣专场 · 情趣骰子/体位卡')):''}
 <div class="nb-row"><strong>在座玩家 · ${g.p.length} 人</strong>${actions(btn('minus','−','round',g.p.length<=(i===1?3:2)),btn('plus','＋','round',g.p.length>=(i>=3?8:12)))}</div>
 <div class="nb-names">${g.p.map((n,j)=>`<label>${j+1}<input data-name="${j}" aria-label="玩家 ${j+1}" maxlength="10" value="${esc(n)}"></label>`).join('')}</div>
 ${i>=3?'<p>默认 2 人，可加到 8 人。任务对象随机抽其他玩家。</p>':check('drinks','加入碰杯任务 · 饮品任选，跳过免罚',g.drinks)}
 ${i===0?`<details ${g.custom?'open':''}><summary>自定义转盘 · 默认抽玩家</summary><p>填写 2 至 12 个选项，每行一个。自定义转盘只抽选项。</p>${textArea('custom','谁来点歌\\n讲个笑话\\n休息一轮')}</details>`:''}
 ${i===2||i===1?`<details ${g.custom||g.extra?'open':''}><summary>添加自己的${i===1?'国王指令':'题目'}</summary><p>每行一条，优先抽取。${i===1?'用 A 和 B 代替两个号码。':''}</p>${i===1?'指令':'真心话'}${textArea('custom',i===1?'A 给 B 起一个外号':'最近一次心动是什么时候？')}${i===2?'大冒险'+textArea('extra','用三个词夸一下右边的人'):''}</details>`:''}
 ${i===0&&g.edition==='adult'?check('bar','酒桌专场 · 抽玩家玩逢七、接龙等小游戏',g.bar):''}
 <p class="nb-error" role="alert"></p>${primary('start','开始游戏')}</section>`;
}
const lines=s=>s.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
function start(){
 const err=msg=>$('.nb-error').textContent=msg;
 if(!g.agree)return;
 const p=g.p.map(n=>n.trim());
 if(p.includes('')||new Set(p).size<p.length)return err('请填写不同的玩家昵称。');
 const items=lines(g.custom);
 if(g.mode===0&&items.length&&(items.length<2||items.length>12||items.some(x=>Array.from(x).length>24)))return err('请填写 2–12 个选项，每项最多 24 字。');
 g.p=p;players=p.slice();
 Object.assign(g,{round:1,page:'play',turn:rand(p.length),pile:{},busy:false});
 if(g.mode===0){g.items=items.length?items:p;g.angle=0;g.customSpin=!!items.length}
 if(g.mode===1)deal();
 if(g.mode===4){Object.assign(g,{stage:0,sub:'dice',done:0,act:'?',part:'?',card:null,scene:'',busy:false})}
 if(g.mode===3){g.level=4;g.tags=tags.slice();Object.assign(g,{pos:p.map(()=>0),hands:p.map(()=>[]),deck:[],recent:[],noKiss:0,step:'ready',dice:0})}
 render();
}

const toasts=["举杯敬今晚最性感的人，点名说出来再喝。", "和随机一位玩家交杯喝一口，手臂缠紧看着对方眼睛。", "为最近一次心跳加速碰杯，说出是为谁。", "选一个人嘴对嘴喂酒，不许用手扶杯子。", "敬今晚的暧昧，全桌一起喝，喝完和左边的人对视5秒。", "给今晚的饮品起个骚气的名字，再一起举杯。", "和同月出生的人碰杯，没有就和最想亲的人碰。", "邀请右边的人一起喝，喝完在他耳边说句悄悄话。", "敬脱掉的那件衣服，全场陪一杯。", "选一位玩家，用他的杯子喝一口，再还给他。", "为今晚还没发生的事碰杯，说出你期待什么。", "全桌举杯，谁最后放下杯子谁再喝一杯。"];
const spinTasks=["和随机一位玩家舌吻30秒","脱掉一件衣服扔中间","坐到随机一位玩家腿上30秒","在随机一位玩家脖子上种草莓","喂随机一位玩家喝一口，嘴对嘴","隔衣摸随机一位玩家胸或腹肌30秒","把随机一位玩家壁咚深吻1分钟","跳30秒贴身慢舞，贴着随机一位玩家","蒙眼让随机一位玩家亲一下，猜亲在哪","说出最想和在场谁做、什么姿势","给随机一位玩家按摩大腿1分钟","跨坐随机一位玩家舌吻30秒","脱到只剩内衣裤转一圈","在随机一位玩家耳边喘三声","含口酒嘴对嘴渡给随机一位玩家","手伸进随机一位玩家衣服摸30秒"];
const orders=["A 和 B 舌吻30秒","A 坐到 B 腿上面对面30秒","A 在 B 脖子上种草莓","A 喂 B 喝一口，嘴对嘴","A 隔衣摸 B 的胸或腹肌30秒","A 把 B 壁咚深吻1分钟","A 和 B 交杯喝，看着眼睛喝完","A 给 B 按摩肩背1分钟，手往下探","A 脱一件衣服扔给 B","A 蒙眼，B 亲 A 一下猜位置","A 跨坐 B 舌吻30秒","A 在 B 耳边说最想对他做的事","A 和 B 十指相扣额头贴额头30秒","A 解开 B 一颗扣子，慢慢解","A 用舌尖舔 B 的手指","A 和 B 演主人与仆人1分钟","A 贴 B 跳30秒慢舞","A 亲 B 脖子一路到锁骨","A 说想和 B 试的姿势，B 点头或喝","A 和 B 嘴对嘴喂酒","A 给 B 按摩大腿1分钟","A 脱到内衣，B 看着不许躲","A 蒙眼摸 B 从脸到腰","A 和 B 裸体相拥的邀请，愿意就抱1分钟","A 用道具在 B 身上用1分钟","A 和 B 深吻1分钟，中途分开重来"];
const truth=["你最近一次说「快到了」的时候人在哪里？", "哪一首歌一响，你就会想起某个人？", "你上一次为谁吃醋？", "你偷偷练过什么看起来毫不费力的事？", "你收过最离谱的礼物是什么？", "谁最有可能突然辞职去旅行？", "如果明天不上班，今晚想去哪儿？", "你约会时遇过最尴尬的场面是什么？", "人生中哪条消息最想撤回？", "你有过把朋友当成恋人的瞬间吗？", "讲一件至今还没被发现的糗事。", "朋友们对你最大的误解是什么？", "你装懂过最久的一件事是什么？", "你愿意为了谁坐一夜的火车？", "谁最适合替你安排相亲？", "你最容易被哪句夸奖打动？", "如果有一天隐身时间，你想去哪里？", "你做过最冲动的一次消费是什么？", "在座哪位最适合和你一起创业？", "哪一种敷衍的借口你用得最顺手？", "你删过最舍不得删的聊天记录是谁的？", "你装醉过吗？那次是为了什么？", "你最想删掉手机里的哪张照片？", "谁的电话你永远不会拒接？", "你说过最大的谎是什么？", "你最怕被在场谁看穿心事？", "你偷偷关注了谁的社交账号最久？", "你做过最丢脸的一次表白是什么样？", "如果能重来，你最想改掉哪段关系？", "你钱包里最舍不得扔的东西是什么？"];
const dare=["把上一条聊天内容编成歌，内容可以虚构。", "请用新闻联播的语气念一段菜单。", "用肢体语言表演手机只剩 1% 电量。", "用三种情绪说「你终于来了」。", "向一张椅子深情表白，单膝跪地。", "用最酷的走姿走一圈，走到随机一位玩家面前停下。", "用嘴模仿三种交通工具。", "让大家指定三个词，马上编个故事。", "给身边一件物品拍一条 15 秒口播广告。", "模仿一个表情包，让大家猜。", "全程不露齿地笑十秒。", "唱一句歌，把歌词全部换成「喵」。", "用一句土味情话逗笑大家，逗不笑喝一杯。", "和左边的人演一次电梯偶遇，演到要微信为止。", "当 20 秒导游，介绍眼前这张桌子。", "用方言读出下一轮玩家的昵称。", "闭眼画一只猫，让大家打分。", "用一只手比出三种不同的心。", "摆一个夸张的杂志封面姿势，保持10秒。", "演一段被老板发现摸鱼的独角戏。", "学你喝醉后走路的样子绕桌一圈。", "用气声对随机一位玩家说一句晚安。", "模仿在场一位玩家笑的样子，本人认领才算过。", "即兴跳一段15秒的舞，音乐大家哼。", "用三个动作演出「暗恋一个人」。", "给随机一位玩家起一个专属昵称，今晚就这么叫。", "闭眼摸一样桌上的东西，猜是什么。", "用最性感的姿势喝一口酒。", "演一次求婚，对象是随机一位玩家。", "说一句绕口令，说错喝一杯。"];
const hotTruth=["你最难抵抗哪种调情方式？说具体动作。", "你有没有幻想过和某个朋友接吻？不用说名字，但要说场景。", "你更享受主动靠近，还是等对方先开口？", "第一次舌吻和想象中差多远？", "你在亲密关系里最看重哪种默契？", "你觉得哪种穿搭最性感？穿在谁身上？", "哪句暧昧的话让你想了一整夜？原话说出来。", "你最想尝试哪种成人角色扮演？你演哪个角色？", "你会怎么暗示对方今晚想更亲密一点？", "有什么私密愿望你愿意分享？说一个最想试的姿势。", "你最喜欢被亲哪里？", "你能接受的最刺激的场合是哪里？", "你有没有一夜情的经历？讲讲那晚怎么开始的。", "你最长的一次接吻持续了多久？和谁？", "你身体最敏感的部位是哪里？", "你最想和在场谁舌吻？直接点名。", "你试过情趣道具吗？哪一种最上头？", "你更喜欢在上面还是下面？为什么？", "你叫床的时候会说什么？学一句。", "你最放纵的一次经历是什么？", "你有没有被绑过或绑过别人？", "你最想被怎么对待？说一个具体画面。", "你的第一次是在什么地方？", "你同时对两个人心动过吗？后来选了谁？", "你最难忘的一次高潮是什么时候？", "你愿意尝试三个人吗？和谁？", "你脱衣服的时候最先脱哪件？", "你最喜欢对方穿什么来勾引你？", "你有没有在公共场合做过亲密的事？在哪？", "今晚如果只能选一个人带走，你选谁？"];
const hotDare=["用最撩人的语气说一句「要不要再坐一会儿」，看着随机一位玩家说。", "和随机一位玩家舌吻30秒，越投入越好。", "选一首歌，贴着随机一位玩家跳15秒性感慢舞。", "假装在深夜电台，读一段即兴情书，收件人是随机一位玩家。", "演示你的约会必杀眼神，对着随机一位玩家放电10秒。", "邀请一位愿意参与的玩家，演一段酒吧初遇，演到交换联系方式。", "用三个动作演出一见钟情，最后一幕停在要亲上去。", "贴到随机一位玩家耳边，用耳语说出你的理想约会。", "给在场一位自愿参加的人写一句暧昧的电影台词，当场对他念。", "演一次分别前舍不得说再见的场景，抱住随机一位玩家不松手。", "脱掉一件衣服，扔给随机一位玩家。", "坐到随机一位玩家腿上，面对面30秒。", "在随机一位玩家脖子上种一颗草莓。", "隔着衣服摸随机一位玩家的胸或腹肌30秒。", "喂随机一位玩家喝一口酒，嘴对嘴喂。", "把随机一位玩家壁咚在墙上，脸凑到1厘米停住10秒。", "蒙眼，让随机一位玩家亲你一下，猜亲在哪。", "给随机一位玩家按摩大腿1分钟，手往上走。", "用舌尖舔随机一位玩家的手指，一根一根来。", "跨坐到随机一位玩家身上，抱住他舌吻30秒。", "脱到只剩内衣裤，转一圈给大家看。", "在随机一位玩家耳边喘三声，越像越好。", "含一口酒，嘴对嘴渡给随机一位玩家。", "把手伸进随机一位玩家衣服里，摸30秒。", "和随机一位玩家演主人与仆人1分钟，仆人跪下亲手背。", "用最骚的姿势摆一个造型，保持15秒拍照留念。", "贴着随机一位玩家耳朵说一句最想对他做的事。", "解开随机一位玩家一颗扣子，慢慢解，看着他眼睛。", "和随机一位玩家十指相扣，额头贴额头30秒。", "表演30秒脱衣舞，最后脱一件甩出去。"];

const regToasts=["举杯敬今晚最靠谱的人，点名说出来再喝。","和随机一位玩家交杯喝一口，看着对方眼睛。","为最近一次开心事碰杯，说出来。","全桌一起喝，喝完和左边的人击掌。","给今晚的饮品起个名字，再一起举杯。","和同月出生的人碰杯，没有就和右边的人碰。","邀请右边的人一起喝，喝完夸他一句。","敬今晚的聚会，全场陪一杯。","选一位玩家，用他的杯子喝一口再还给他。","为还没发生的好事碰杯，说出期待。","全桌举杯，谁最后放下杯子谁再喝一杯。","敬迟到的人，全桌陪他喝一杯。"];
const regSpin=["喝一杯","指定一人喝一杯","全场一起喝","左边的人喝一杯","右边的人喝一杯","唱一句歌，唱不出来喝一杯","讲个笑话，逗不笑全场喝一杯","模仿一位玩家，猜不出喝一杯","做十个深蹲","用方言说一句话","猜拳输了喝一杯，赢了指定一人喝","夸随机一位玩家三句","表演一个表情包","说出最近一次糗事","和随机一位玩家击掌碰杯","即兴跳15秒","用三个词形容今晚","给随机一位玩家起外号","绕口令一句，说错喝一杯","免喝，指定两人各喝一杯"];
const regOrders=["A 和 B 交杯喝，看着眼睛喝完","A 夸 B 三句，夸到 B 笑","A 给 B 起一个外号，今晚就这么叫","A 和 B 猜拳，输家喝一杯","A 模仿 B，B 猜像不像","A 给 B 按摩肩膀1分钟","A 和 B 合唱一句歌","A 说 B 一个优点，B 说 A 一个","A 和 B 击掌十下，节奏越来越快","A 用方言对 B 说一句话","A 和 B 演一次电梯偶遇","A 给 B 倒一杯，B 一口喝完","A 和 B 比赛谁先笑，输家喝","A 讲一个 B 的糗事，B 补充","A 和 B 跳15秒即兴舞","A 用三个词形容 B","A 和 B 互换座位","A 给 B 表演一个表情包","A 和 B 一起做十个深蹲","A 指定 B 喝一杯或唱一句歌"];
const boardReg=[["对视挑战","和随机一位玩家对视30秒，谁先笑谁喝一杯。",["基础"],false],["耳语传话","贴到随机一位玩家耳边说一句话，他要原样复述，说错喝一杯。",["基础"],true],["击掌十下","和随机一位玩家击掌十下，节奏越来越快，错拍喝一杯。",["基础"],false],["喂零食","喂随机一位玩家吃一口零食，不许用手扶。",["基础"],false],["夸夸局","夸随机一位玩家三句，夸到他笑为止。",["基础"],false],["拥抱一下","和随机一位玩家拥抱10秒，拍拍背。",["基础"],false],["猜拳三局","和随机一位玩家猜拳三局，输家喝一杯。",["基础"],true],["方言秀","用方言对随机一位玩家说一句话，他猜意思。",["基础"],false],["合唱一句","和随机一位玩家合唱一句歌，跑调一起喝。",["基础"],false],["讲笑话","讲个笑话，逗笑随机一位玩家，逗不笑自己喝。",["基础"],false],["喝一杯","自己喝一杯，再指定随机一位玩家陪一杯。",["基础"],false],["即兴舞","即兴跳15秒，随机一位玩家给你打拍子。",["基础"],false],["蒙眼猜物","蒙眼摸一样桌上的东西，猜是什么，猜错喝一杯。",["基础"],true],["起外号","给随机一位玩家起一个外号，今晚就这么叫。",["基础"],false],["模仿秀","模仿随机一位玩家说话的样子，本人认领才算过。",["基础"],false],["按摩肩膀","给随机一位玩家按摩肩膀1分钟，力度他说了算。",["基础"],false],["绕口令","说一句绕口令，说错喝一杯，随机一位玩家出题。",["基础"],false],["表情包","表演一个表情包，随机一位玩家猜是哪个。",["基础"],true],["深蹲十个","做十个深蹲，随机一位玩家计数，偷懒加五个。",["基础"],false],["换座位","和随机一位玩家互换座位，带着杯子一起换。",["基础"],false],["真心话","回答随机一位玩家一个问题，不答喝两杯。",["基础"],false],["才艺展示","展示一个小才艺，随机一位玩家打分，低于六分喝一杯。",["基础"],false],["说糗事","说一件自己的糗事，随机一位玩家追问一个细节。",["基础"],true],["敬酒词","给随机一位玩家说一段敬酒词，说完一起喝。",["基础"],false],["猜数字","心里想一个1到20的数，随机一位玩家猜三次，猜中你喝。",["基础"],false],["猜拳连赢","和随机一位玩家猜拳，连赢两次过关，输了喝一杯。",["基础"],true],["学动物叫","学三种动物叫，随机一位玩家猜对两种算过。",["基础"],false],["倒酒服务","给随机一位玩家倒一杯，他喝多少你陪多少。",["基础"],false],["合影姿势","和随机一位玩家摆一个夸张合影姿势保持10秒。",["基础"],false],["接龙城市","和随机一位玩家城市接龙，接不上的人喝一杯。",["基础"],false],["夸夸接力","轮流夸对方，谁先词穷谁喝一杯。",["基础"],false],["愿望清单","说一个今年的愿望，随机一位玩家帮你想办法实现。",["基础"],false],["表演广告","给桌上一样东西拍15秒口播广告，随机一位玩家当观众。",["基础"],true],["谁最有可能","出题谁最有可能迟到，大家同时指人，被指最多喝一杯。",["基础"],false],["免喝牌局","获得免喝机会，下次罚酒可免，指定随机一位玩家喝一杯。",["基础"],false],["全场碰杯","全场一起碰杯喝一口，随机一位玩家喊口号。",["基础"],false],["终极挑战","随机一位玩家出一个挑战，你做完或喝三杯。",["基础"],false],["大合唱","全场合唱一句歌，随机一位玩家领唱。",["基础"],true],["胜利宣言","发表胜利宣言，指定随机一位玩家喝一杯庆祝。",["基础"],false]];
const boardCur=()=>g.edition==='adult'?board:boardReg;
const cardsReg=['喝酒卡','休息卡','二选一卡','猜拳卡','表演卡','翻倍卡','交换卡','真心话卡','免喝卡','自由卡'];
const cardTipsReg=['换成喝一杯','休息一轮换手','两张任务挑一张','换成猜拳任务','换成表演任务','计时翻倍，做满','交换角色，你来主导','换成真心话','本轮免罚','自己挑一格任务'];
const cardSet=()=>g.edition==='adult'?cards:cardsReg;
const tipSet=()=>g.edition==='adult'?cardTips:cardTipsReg;
function draw(key,bank,custom=[]){
 if(!g.pile[key]?.length)g.pile[key]=shuffle(bank).concat(shuffle(custom));
 return g.pile[key].pop();
}
function panel(info,body){return `<section class="nb-panel center"><small>${g.edition==='adult'?'18+ 成人版':'常规版'}　/　${english[g.mode]}　/　第 ${g.round} 轮</small><h2>${info}</h2>${g.edition==='adult'&&g.mode!==4?actions(btn('couple','🔞 情趣专场','chip')):''}${body}</section>`}
const barGames=["逢七拍手。你从1开始顺时针报数，遇到7的倍数或带7的数就拍手。说错的人喝一杯。", "猜拳接力。你和左边的人猜拳，赢家继续挑战下一位，连赢三次的人指定一人喝。", "我没做过。每人伸三根手指，你先说一件没做过的事，做过的人放下一根。最先收完的人讲个趣事并喝一杯。", "开火车。你说一座城市，下一位用末字接另一座城市，谐音也算。卡住的人喝一杯当车长。", "数三十。你先报数，每人连报1至3个数。轮到说30的人喝一杯并点歌。", "禁用词。你选一个常用词，全桌聊天一分钟，最先说出这个词的人唱一句歌并喝。", "动作复读机。你做一个动作，下家重复并加一个，看谁最先忘记顺序，忘的人喝。", "十五二十。你和右边的人同时出双手，握拳算0、张开算5。轮流猜总和，先猜中两次的人赢，输家喝。", "类别接龙。你定一个类别，大家轮流举例，重复或卡住三秒的人模仿一种动物并喝。", "谁是卧底歌手？你哼一段旋律，其他人抢答。猜中的人接着哼，猜不中你喝。", "碰杯暗号。你指定一个手势，所有人模仿。最后完成的人给聚会起个名字并喝一杯。", "别说是或否。右边的人20秒内连续提问，你不能说「是」或「否」，说了就喝。", "真心话接龙。你问右边一个问题，他答完再问下一位，拒绝回答的人喝两杯。", "暧昧大冒险。你指定一位玩家做一个小挑战，不敢做就喝一杯。", "数字炸弹。心里想一个1到50的数，大家轮流猜，猜中的人喝一杯。", "谁最有可能。你出题「谁最有可能今晚带人走」，大家同时指人，被指最多的人喝。", "接吻猜拳。你和随机一位玩家猜拳，输家亲赢家脸颊一下。", "脱衣接龙。轮流说一件自己身上穿的东西，说重复的人脱一件或喝一杯。", "情话接龙。轮流说一句情话，说不出来的人喝一杯。", "眼神杀。你和对面的人对视，先笑的人喝一杯并亲对方手背。"];
function spinUI(){
 const n=g.items.length,a=360/n, swatches=['#ffb74c','#ed7965','#8acdbb','#bbaaee','#ffda92','#83b3dd'];
 const slices=g.items.map((v,i)=>`<g transform="rotate(${a*i} 160 160)"><path d="M160 160L${160-148*Math.sin(a*Math.PI/360)} ${160-148*Math.cos(a*Math.PI/360)} A148 148 0 0 1 ${160+148*Math.sin(a*Math.PI/360)} ${160-148*Math.cos(a*Math.PI/360)}Z" fill="${swatches[i%6]}" stroke="${ink}" stroke-width="2"/><text x="160" y="65" transform="rotate(-90 160 65)" font-weight="900" font-size="16" fill="${ink}" stroke="none" text-anchor="middle">${esc(Array.from(v).slice(0,5).join('')+(Array.from(v).length>5?'…':''))}</text></g>`).join('');
 return panel(g.customSpin?'转出一个选项':'今晚轮到谁？',`<div class="nb-wheel"><div class="nb-rotor" style="transform:rotate(${g.angle}deg)">${svg(`<circle cx="160" cy="160" r="157" fill="${paper}"/>${slices}`,'0 0 320 320')}</div><i></i>${btn('spin','转','hub',g.busy)}</div>
 <div class="result" aria-live="polite">${g.busy?'转动中…':g.winner===undefined?'点中心或下方按钮开转':`<strong>${esc(g.items[g.winner])}</strong> ${esc(g.task)}`}</div>
 ${actions(primary('spin',g.winner===undefined?'开始转动':'再转一次',g.busy),g.winner!==undefined?btn('skip','跳过'):'')}`);
}
function after(ms,fn){
 const id=++flow;clearTimeout(delay);delay=setTimeout(()=>{if(id===flow)fn()},ms);
}
function spin(){
 if(g.busy)return;
 if(g.winner!==undefined)g.round++;
 const n=g.items.length,i=rand(n),a=g.angle;
 g.busy=true;g.winner=undefined;render();
 const el=$('.nb-rotor');el.getBoundingClientRect();
 g.angle=a+2160+((360-i*360/n-a%360+360)%360);
 el.style.transform=`rotate(${g.angle}deg)`;
 after(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?80:4650,()=>{
  g.busy=false;g.angle%=360;g.winner=i;
  g.task=g.customSpin?'':draw('spin',g.edition==='adult'?spinTasks.concat(toasts):regSpin.concat(regToasts));
  tone(true);render();
 });
}
function deal(){
 g.cards=shuffle(range(g.p.length));g.idx=0;g.seen=false;g.step='pass';g.pair=[1,2];g.order='';g.spoken='';
}
function kingUI(){
 if(g.step==='pass'){
  const v=g.cards[g.idx];
  return panel('请交给 '+person(g.idx),`<p>第 ${g.idx+1} / ${g.p.length} 张 · 其他人请移开视线</p><div class="nb-card ${g.seen?'face':''}">${g.seen?v?`<strong>${v}</strong>号牌`:'<strong>♛</strong>国王':art(1)}</div>
  ${primary(g.seen?'cover':'show',g.seen?(g.idx===g.p.length-1?'盖牌，开始下令':'盖牌，传给下一位'):'只看我的牌')}`);
 }
 const king=person(g.cards.indexOf(0));
 const select=k=>`<select data-pair="${k}" aria-label="目标 ${k+1}">${range(g.p.length-1).map(j=>`<option ${g.pair[k]===j+1?'selected':''} value="${j+1}">${j+1} 号</option>`).join('')}</select>`;
 if(g.step==='order')return panel('♛　国王是 '+king,`<p>选两个号码，先宣布指令，再揭晓身份。</p>
 <div class="nb-target">${select(0)} × ${select(1)}</div><div class="result">${esc(g.order).replace(/[AB]/g,l=>g.pair[l==='A'?0:1]+' 号')}</div>
 ${actions(btn('order','换条指令'),btn('speak','自己下令'))}
 ${g.speak?textArea('spoken','输入指令，或直接口头宣布'):''}
 ${actions(primary('reveal','揭晓身份'),btn('next','跳过本轮'))}`);
 return panel('执行者揭晓',`<div class="nb-target">${g.pair.map(v=>`<div>${v} 号<strong>${person(g.cards.indexOf(v))}</strong></div>`).join(' × ')}</div><div class="result">${g.speak?esc(g.spoken.trim()||'按国王刚才的口头指令，自愿参与。'):esc(g.order).replace(/[AB]/g,l=>g.pair[l==='A'?0:1]+' 号')}</div>
 <p>国王 · ${king}　/　不愿参与可直接换局</p>${actions(primary('next','重新发牌'),btn('next','跳过'))}`);
}
function order(){
 g.speak=false;g.spoken='';g.order=draw('orders',(g.edition==='adult'?orders:regOrders).concat(g.drinks?['A 和 B 互送一句祝酒词，自愿碰杯。','A 为 B 的饮品起个名字，一起举杯。']:[]),lines(g.custom));
}
function question(which){
 const isTruth=which==='truth';
 g.kind=which;g.task=draw(which,g.edition==='adult'?(isTruth?hotTruth:hotDare):(isTruth?truth:dare),lines(isTruth?g.custom:g.extra));
}
function truthUI(){
 const t=g.kind==='truth';
 return panel('轮到 '+person(g.turn),g.kind?`<div class="nb-q"><small>${t?'♥　真心话':'ϟ　大冒险'}</small><h3>${esc(g.task)}</h3></div>
 ${actions(btn('change','换一题'),btn(t?'dare':'truth',t?'改选大冒险':'改选真心话'))}${actions(primary('next','完成，下一位'),btn('next','跳过'))}`:
 `<p>${g.edition==='adult'?'18+ 成人版':'常规版'} · 下一位是 ${person((g.turn+1)%g.p.length)}</p>
 <div class="nb-pick">${btn('truth','<strong>♥</strong>真心话')}${btn('dare','<strong>ϟ</strong>大冒险')}</div>
 ${actions(btn('random','随机选一张'),btn('next','跳过'))}`);
}

const tags=['亲吻','触碰','脱衣','蒙眼','角色','主导','幻想','道具','裸体'],levels=['微辣','中辣','重辣','特辣'];
const cards=['脱衣卡','穿衣卡','主导卡','蒙眼卡','道具卡','翻倍卡','反转卡','欲望卡','禁吻卡','自由卡'];
const cardTips=['换成脱一件','穿回衣物，休息一轮','两张任务挑一张','蒙眼听声音引导','挑一件道具用起来','计时翻倍，做满','交换角色，你来主导','说出你的幻想','两轮不亲吻，改摸','自己挑一格任务'];
function prefs(){
 return `<section class="nb-panel"><small>私密设置　/　${g.pref+1} · 2</small><h2>请交给 ${person(g.pref)}</h2>
 ${g.open?`<p>只有双方同时选择的主题才会出现。请独自设置。</p><h3>最高尺度</h3>
 ${actions(...levels.map((s,i)=>btn('level:'+(i+1),s,g.level===i+1?'selected':'')))}
 <p>${['问答、靠近与亲吻','增加贴身舞、脱衣和感官互动','增加角色扮演、主导和幻想','增加裸体邀请与私密愿望'][g.level-1]}</p>
 <h3>可接受的主题</h3><div class="nb-tags">${tags.map(t=>btn('tag:'+t,(g.tags.includes(t)?'✓ ':'')+t,g.tags.includes(t)?'selected':'')).join('')}</div>
 <p>不选主题也可玩基础问答。可以随时跳过或结束。</p>${primary('confirm',g.pref?'确认并起飞':'确认并遮住选择')}`:`<p>请另一位暂时移开视线。</p>${primary('open','我已拿到手机')}`}</section>`;
}
function approve(){
 g.choices.push({tags:g.tags,level:g.level});g.tags=[];g.open=false;g.level=1;
 if(!g.pref){g.pref++;return}
 const [a,b]=g.choices;
 g.choices=[];g.level=Math.min(a.level,b.level);g.tags=a.tags.filter(t=>b.tags.includes(t));
 Object.assign(g,{page:'play',pos:[0,0],hands:[[],[]],deck:[],recent:[],noKiss:0,step:'ready',dice:0});
}
function eligible(i){
 if(g.edition!=='adult')return i>=0&&i<35;
 return i>=0&&i<Math.min(35,g.level*10)&&boardCur()[i][2].every(t=>t==='基础'||(g.tags.includes(t)&&!(g.noKiss&&t==='亲吻')));
}
function options(){
 return range(35).filter(eligible);
}
function setTask(i){
 const pool=options().filter(k=>!g.recent.includes(k));
 if(!eligible(i))i=pool[rand(pool.length)];
 g.target=(g.turn+1+rand(g.p.length-1))%g.p.length;g.index=i;g.recent=[i,...g.recent].slice(0,3);g.step='ask';g.yes=g.p.map(()=>false);
 const m=boardCur()[i][1].match(/(\d+) 秒|一分钟/);
 g.seconds=m?Number(m[1]||60):0;g.remaining=g.seconds;g.reverse=false;g.choose=null;
}
function drawable(k){
 if(g.edition!=='adult')return true;
 return [eligible(10),g.level>=2&&g.tags.includes('脱衣'),g.level>=3&&g.tags.includes('主导'),eligible(25),eligible(32),true,true,eligible(22),g.tags.includes('亲吻'),true][k];
}
function land(){
 const pos=g.pos[g.turn];
 if(pos>=36){g.step='won';tone(true);return}
 g.used=false;g.notice='';setTask(pos-1);
 if(boardCur()[pos-1][3]){
  const held=g.hands.flat();
  if(!g.deck.length)g.deck=shuffle(range(10).filter(k=>drawable(k)&&!held.includes(k)));
  if(g.deck.length){
   const k=g.deck.pop(),hand=g.hands[g.turn];
   hand.push(k);g.notice='抽到「'+cardSet()[k]+'」';
   if(hand.length>2)g.step='discard';
  }
 }
}
function roll(){
 if(g.step!=='ready')return;
 g.step='moving';g.dice=1+rand(6);render();
 let n=g.dice;
 function tick(){
  if(n-->0&&g.pos[g.turn]<36){g.pos[g.turn]++;tone();render();after(165,tick)}
  else{land();render()}
 }
 after(420,tick);
}
function useCard(k){
 const hand=g.hands[g.turn];if(!hand.includes(k)||g.used||g.step!=='ask')return;
 if(k===5&&!g.seconds)return;
 g.used=true;hand.splice(hand.indexOf(k),1);g.notice='已用「'+cardSet()[k]+'」';g.yes=g.p.map(()=>false);
 if(k===1){next();return}
 if([0,3,4,7].includes(k))setTask(({0:10,3:25,4:32,7:22})[k]);
 if(k===2||k===9)g.choose=k===2?shuffle(options()).slice(0,2):options();
 if(k===5)g.remaining=g.seconds=Math.min(g.seconds*2,120);
 if(k===6)g.reverse=true;
 if(k===8){g.noKiss=2;if(!eligible(g.index))setTask(-1)}
}
function flight(){
 const t=g.turn,pos=g.pos[t],won=g.step==='won',ask=g.step==='ask';
 const cells=range(36).map(j=>{
  const row=5-Math.floor(j/6),num=row*6+(row%2?6-j%6:j%6+1);
  const label=num===36?'终点':boardCur()[num-1][0];
  return `<div class="sq l${Math.floor((num-1)/9)} ${pos===num?'here':''}"><small>${num===36?'FINISH':num+(boardCur()[num-1][3]?' ◆':'')}</small><em>${label}</em><span>${g.pos.map((v,i)=>v===num?`<b class="pawn c${i}">${'ABCDEFGH'[i]}</b>`:'').join('')}</span></div>`;
 }).join('');
 const hand=g.hands[t];
 const handUI=hand.map(k=>btn((g.step==='discard'?'discard:':'use:')+k,`${cardSet()[k]} · ${tipSet()[k]}`,'chip',g.step!=='discard'&&(!ask||g.used||!!g.choose||k===5&&!g.seconds))).join('');
 let ui='';
 if(won)ui=`<h2>${person(t)} 先到了！</h2><p>聊聊最喜欢的一格${g.tags.includes('触碰')?'，或者拥抱一下':''}。</p>${actions(primary('again','再飞一局'),btn('end','结束游戏'))}`;
 else if(['ready','moving'].includes(g.step))ui=`<div class="nb-die ${g.step==='moving'?'moving':''}">${g.dice?'⚀⚁⚂⚃⚄⚅'[g.dice-1]:'✈︎'}</div><p>◆ 抽卡点　·　先到 36 格获胜</p>${primary('roll',g.step==='moving'?`飞行中 · ${g.dice} 点`:'掷骰子',g.step==='moving')}<div>${handUI}</div>`;
 else if(g.step==='discard')ui=`<h3>手牌已满，请弃一张</h3>${handUI}`;
 else if(g.choose)ui=`<h3>选择本轮任务</h3><div class="nb-options">${g.choose.map(k=>btn('choose:'+k,boardCur()[k][0],'chip')).join('')}</div>${btn('next','跳过')}`;
 else{
  const [title,task]=boardCur()[g.index];
  ui=`<small>骰子 ${g.dice} 点　/　第 ${pos} 格${g.reverse?'　·　交换角色':''}</small>
  <h2>${title}</h2><p class="task">${g.reverse?'请另一位代替掷骰者。':''}${task.replaceAll('随机一位玩家',person(g.target??(g.turn+1)%g.p.length))}</p>
  ${g.seconds?`<div class="nb-time">${g.remaining} 秒</div>${g.remaining?btn('clock',timer?'暂停计时':'开始计时'):''}`:''}
  ${actions(primary('next','完成，换手'),btn('swap','换一个'),btn('next','跳过'))}<div>${handUI}</div>`;
 }
 return `<div class="nb-flight"><div><div class="nb-players">${g.p.map((v,i)=>`<span><b class="pawn c${i}">${'ABCDEFGH'[i]}</b> ${person(i)} · ${g.pos[i]}</span>`).join('')}</div><div class="nb-board">${cells}</div></div>
 <section class="nb-panel center"><small>${g.edition==='adult'?levels[g.level-1]+' · 18+ 成人版':'常规版'}　/　第 ${g.round} 轮${g.noKiss?'　·　禁吻':''}</small>${won?'':`<h3>轮到 ${person(t)}</h3>`}${g.notice&&!won?`<p class="nb-note">${g.notice}</p>`:''}${ui}</section></div>`;
}
function stopClock(){clearInterval(timer);timer=undefined}
function clock(){
 if(timer){stopClock();return}
 timer=setInterval(()=>{
  if(g.remaining>0)g.remaining--;
  const view=$('.nb-time');if(view)view.textContent=g.remaining+' 秒';
  if(!g.remaining){stopClock();tone(true);render()}
 },1000);
}
function next(){
 stopClock();g.round++;g.turn=(g.turn+1)%g.p.length;
 if(g.mode===0){g.winner=undefined;g.task=''}
 if(g.mode===1)deal();
 if(g.mode===2)g.kind='';
 if(g.mode===4){g.act='?';g.part='?';g.card=null;g.scene=''}
 if(g.mode===3){g.step='ready';g.noKiss=Math.max(0,g.noKiss-1);g.notice='';g.choose=null}
}

const stages=[['挑逗','眼神和指尖先热起来'],['难耐','衣服和距离一起消失'],['高潮','今晚做到尽兴为止']];
const diceActs=[['轻吻','舔','抚摸','按摩','轻咬','吹气'],['舌吻','吸吮','揉捏','脱掉','磨蹭','含住'],['深吻','口活','手活','骑乘','冲刺','道具伺候']];
const diceParts=[['耳垂','脖子','锁骨','手背','腰侧','大腿内侧'],['嘴唇','胸口','乳头','小腹','臀部','私处外侧'],['舌尖','私处','全身','最敏感处','对方指定处','你最想碰处']];
const poseCards=[
 [['面对面坐抱','跨坐腿上抱紧，额头贴额头慢慢晃，亲到呼吸乱掉。'],['背后环抱','从背后抱住，手掌贴小腹，嘴唇贴耳后说话。'],['壁咚贴近','按在墙上，一条腿挤进对方双腿间，深吻一分钟。'],['沙发依偎','并排躺下，腿缠在一起，手在衣服里慢慢游走。'],['膝上慢舞','坐腿上跟着音乐扭腰，手扶腰不许躲。'],['蒙眼寻吻','蒙眼坐好，对方在身上亲三处，猜中换人。']],
 [['传教士贴紧','面对面贴紧慢慢磨，舌吻不停，手扣十指压在枕边。'],['后入环抱','从背后贴紧环抱，节奏由前面的人喊快慢。'],['女上位慢摇','跨坐上去自己掌控节奏，扶着胸口慢慢摇。'],['侧躺缠绵','侧躺腿缠腿，贴着耳朵喘，动作慢而深。'],['站立抱抬','抱起来抵墙，双腿缠腰，亲着脖子慢慢动。'],['69 互吻','头脚相对互相取悦，先到的人请喝一杯。']],
 [['骑乘冲刺','跨坐加速冲刺，抓紧手腕，喊出对方名字。'],['后入深顶','跪姿扶腰深顶，每一下停一秒再继续。'],['站立深吻律动','站着抱紧律动，舌吻不停，腿软就靠墙。'],['道具加持','道具开中档伺候最敏感处，配合手活一起上。'],['主导命令','一人下令一人照做，姿势和速度全听命令。'],['高潮冲刺','选最舒服的姿势全力冲刺，到了抱紧别松开。']]];
const sceneCards=[
 ['酒吧初遇','假装刚在酒吧看对眼，三句话把对方撩到愿意跟你走。','深夜按摩店','一人躺好，另一人从肩按到大腿，越按越往里。','试衣间','挤在狭小空间里换衣服，拉链拉到一半停住对视。','雨夜借宿','浑身湿透借宿一晚，帮忙擦干时手停在腰上。'],
 ['主人与仆人','主人下令仆人脱一件、跪下、亲手背，照做才有奖励。','医生检查','假装检查身体，听诊器一路往下，检查到私处。','老师与学生','答错一题脱一件，答对亲一下，看谁先光。','陌生来电','打错电话聊成深夜邀约，边说边脱给对方听。'],
 ['新婚之夜','掀开想象中的头纱，一件件脱，慢慢来不许急。','偷情刺激','假装随时有人回来，压低声音贴紧快速做。','女王与奴隶','女王坐好发号施令，奴隶用嘴和手伺候到满意。','最后一夜','假装明天就分开，今晚把想做的全做一遍。']];
function coupleTarget(){return (g.turn+1+rand(g.p.length-1))%g.p.length}
function coupleUI(){
 const st=g.stage;
 const tabs=actions(...[['dice','🎲 情趣骰子'],['card','🃏 体位卡'],['scene','🎭 强度场景']].map(([k,v])=>btn('sub:'+k,v,g.sub===k?'selected':'')));
 const stageBar=`<div class="nb-stage">${stages.map((v,i)=>btn('stage:'+i,`${i+1} ${v[0]}`,i===st?'selected':i<st?'done':'' )).join('<span>→</span>')}</div>
 <div class="nb-progress"><i style="width:${(st*3+Math.min(g.done,3))/9*100}%"></i></div>
 <p>${stages[st][1]} · 本阶段完成 ${Math.min(g.done,3)}/3${st<2?'，满 3 次自动升温':''}</p>`;
 let body='';
 if(g.sub==='dice'){
  body=`<div class="nb-dice"><div class="${g.busy?'rolling':''}"><small>动作骰</small><strong>${esc(g.act)}</strong></div><b>×</b><div class="${g.busy?'rolling':''}"><small>部位骰</small><strong>${esc(g.part)}</strong></div></div>
  ${g.act==='?'?'<p>掷两颗骰子，抽到什么做什么。</p>':`<div class="result"><strong>${person(g.turn)}</strong> 对 ${person(g.target)}：${esc(g.act)}${esc(g.part)}，持续 ${[30,60,120][st]} 秒。</div>`}
  ${actions(primary('rollDice',g.busy?'滚动中…':g.act==='?'?'掷情趣骰子':'再掷一次',g.busy))}`;
 }else if(g.sub==='card'){
  body=g.card?`<div class="nb-posecard"><small>${stages[st][0]} · 体位卡</small><h3>${esc(g.card[0])}</h3><p>${esc(g.card[1])}</p><p>${person(g.turn)} × ${person(g.target)}</p></div>`
   :'<div class="nb-posecard back"><strong>🃏</strong><p>抽一张体位卡，照着做。</p></div>';
  body+=actions(primary('drawCard',g.card?'换一张':'抽体位卡'));
 }else{
  body=g.scene?`<div class="nb-posecard"><small>${stages[st][0]} · 场景</small><h3>${esc(g.scene[0])}</h3><p>${esc(g.scene[1])}</p><p>${person(g.turn)} × ${person(g.target)} · 演满 ${[1,2,3][st]} 分钟</p></div>`
   :'<div class="nb-posecard back"><strong>🎭</strong><p>抽一个场景，入戏演下去。</p></div>';
  body+=actions(primary('drawScene',g.scene?'换一个场景':'抽场景'));
 }
 const has=g.sub==='dice'?g.act!=='?':g.sub==='card'?!!g.card:!!g.scene;
 return panel('轮到 '+person(g.turn),stageBar+tabs+body+(has?actions(primary('doneCouple','做完了，下一位'),btn('next','跳过')):''));
}
function coupleDone(){
 g.done++;
 if(g.done>=3&&g.stage<2){g.stage++;g.done=0;g.act='?';g.part='?';g.card=null;g.scene='';tone(true)}
 next();
}

const rules=[
 '开局可切常规版 / 18+ 成人版，四个玩法都分版本。转盘等概率抽一位玩家带大家玩酒桌小游戏。关闭酒桌专场可改抽个人任务。也可以在开局设置中逐行填写自己的选项。长选项在盘面缩写，结果会显示全文。',
 '依次传手机看暗牌，一张国王，其余是号码。国王先选两个号码并宣布指令，再揭晓玩家。可以换指令或自己下令。',
 '随机决定先手，按名单顺序轮流选真心话或大冒险。可以换题、改选或跳过。自定义题目优先出现。',
 '2–8 人轮流掷骰，默认 2 人可加人。按蛇形路线前进，落在 ◆ 抽卡，最多持两张。任务对象随机抽其他玩家，落格直接做，可计时、换一个或跳过。先到或越过 36 格获胜。',
 '18+ 情趣专场：情趣骰子动作骰×部位骰、体位卡、强度场景，挑逗→难耐→高潮递进，每阶段做满 3 次自动升温，也可手动切换阶段。入口在任意玩法开局设置或游戏内的「情趣专场」。'
];
function render(){
 if(overlay){
  const help=overlay==='help';
  screen(`<section class="nb-panel ${help?'':'center'}"><small>AFTER HOURS</small><h2>${help?'玩法说明':overlay==='hide'?'已遮屏':'离开本局？'}</h2>
  ${help?rules.map((v,i)=>g.mode===undefined||i===g.mode?`<h3>${titles[i]}</h3><p>${v}</p>`:'').join('')+'<p>仅限成年人。饮品自选，无需罚酒。任何人都能叫停，离开本局即清除局内记录。</p>':overlay==='exit'?'<p>退出会清除本局进度。</p>':''}
  ${actions(primary('resume',help?'知道了':'继续'),help?'':btn('end','结束本局'))}</section>`);return
 }
 const body=g.page==='home'?lobby():g.page==='setup'?setupUI():g.page==='pref'?prefs():[spinUI,kingUI,truthUI,flight,coupleUI][g.mode]();
 screen(header()+body);
}
root.addEventListener('input',e=>{
 const el=e.target,d=el.dataset;
 if(d.name!==undefined)g.p[+d.name]=el.value;
 if(d.key){
  g[d.key]=el.type==='checkbox'?el.checked:el.value;
  if(d.key==='agree')$('[data-act="start"]').disabled=!el.checked;
 }
});
root.addEventListener('change',e=>{
 const k=e.target.dataset.pair;
 if(k===undefined)return;
 const v=+e.target.value;if(g.pair[1-k]===v)g.pair[1-k]=g.pair[k];
 g.pair[k]=v;render();
});
function curtain(type){
 stopClock();overlay=type;
 if(g.mode===1&&g.step==='pass'&&type==='hide')g.seen=false;
 render();
}
root.addEventListener('click',e=>{
 const b=e.target.closest('button[data-act]');if(!b||b.disabled||!root.contains(b))return;
 const [act,arg]=b.dataset.act.split(':'),i=+arg;
 if(act!=='sound')tone();
 switch(act){
  case 'setup':return setup(i);
  case 'edition':edition=arg;g.edition=arg;break;
  case 'start':return start();
  case 'sound':sound=!sound;tone(true);b.innerHTML=icon(sound?'sound':'mute')+`<span class="sr">${sound?'静音':'开启音效'}</span>`;return;
  case 'help':case 'hide':return curtain(act);
  case 'resume':overlay='';break;
  case 'home':if(g.page==='play'||g.page==='pref')return curtain('exit');return home();
  case 'end':return home();
  case 'plus':g.p.push(names.find(n=>!g.p.includes(n))||'玩家'+(g.p.length+1));break;
  case 'minus':g.p.pop();break;
  case 'spin':return spin();
  case 'skip':case 'next':next();break;
  case 'show':g.seen=true;break;
  case 'cover':g.seen=false;if(++g.idx===g.p.length){g.step='order';order()}break;
  case 'order':order();break;
  case 'speak':g.speak=true;g.order='请国王宣布自己的指令。';break;
  case 'reveal':g.step='result';tone(true);break;
  case 'truth':case 'dare':question(act);break;
  case 'change':question(g.kind);break;
  case 'random':question(rand(2)?'truth':'dare');break;
  case 'open':g.open=true;break;
  case 'level':g.level=i;break;
  case 'tag':g.tags=g.tags.includes(arg)?g.tags.filter(t=>t!==arg):g.tags.concat(arg);break;
  case 'confirm':approve();break;
  case 'roll':return roll();
  case 'swap':stopClock();setTask(-1);break;
  case 'discard':g.hands[g.turn]=g.hands[g.turn].filter(k=>k!==i);g.step='ask';g.notice='';break;
  case 'use':useCard(i);break;
  case 'choose':stopClock();setTask(i);break;
  case 'clock':clock();break;
  case 'again':return setup(3);
  case 'couple':players=g.p?g.p.slice():players;return setup(4);
  case 'sub':g.sub=arg;break;
  case 'stage':g.stage=i;g.done=0;g.act='?';g.part='?';g.card=null;g.scene='';break;
  case 'rollDice':{
   if(g.busy)return;g.busy=true;g.target=coupleTarget();render();
   let n=0;const iv=setInterval(()=>{g.act=diceActs[g.stage][rand(6)];g.part=diceParts[g.stage][rand(6)];const el=root.querySelectorAll('.nb-dice strong');if(el[0])el[0].textContent=g.act;if(el[1])el[1].textContent=g.part;if(++n>=9){clearInterval(iv);g.busy=false;tone(true);render()}},90);
   return}
  case 'drawCard':g.target=coupleTarget();g.card=poseCards[g.stage][rand(6)];tone(true);break;
  case 'drawScene':{g.target=coupleTarget();const a=sceneCards[g.stage],k=rand(4)*2;g.scene=[a[k],a[k+1]];tone(true);break}
  case 'doneCouple':coupleDone();break;
 }
 render();
});
document.addEventListener('visibilitychange',()=>{
 if(document.hidden&&root.isConnected&&['pref','play'].includes(g.page))curtain('hide');
});
home();

})();

