/* Run with node --test ttd-nightbar/tests/nightbar.test.cjs. No browser or network needed. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const vm=require('node:vm');
const source=readFileSync(join(__dirname,'..','page.js'),'utf8');

function table(){
 let time=0,raf=null,timeout=null;
 const node={addEventListener(){},style:{},classList:{toggle(){}},animate(){}};
 node.firstElementChild=node;
 node.querySelector=()=>node;
 node.querySelectorAll=()=>[node,node];
 node.isConnected=true;
 const ctx={
  TTD:{root:node},document:node,window:{matchMedia:()=>({matches:true})},
  performance:{now:()=>time},
  requestAnimationFrame(fn){raf=fn;return 1},
  cancelAnimationFrame(){raf=null},
  setTimeout(fn){timeout=fn;return 1},clearTimeout(){timeout=null},clearInterval(){}
 };
 // Inject the test interface into an isolated copy only. The shipped page exports no state.
 const probe=`Object.assign(globalThis,{setup,start,newGuess,rollFlight,render,sealNote,dealFlight,revealEncore,redraw,
   beginChase,lockChase,landing,finishFlight,
   curtain,home,fill,setRand:v=>Math.random=()=>v,state:()=>g});`;
 vm.runInNewContext(source.replace(/\}\)\(\);\s*$/,probe+'})();'),ctx);
 ctx.html=()=>node.innerHTML;
 ctx.step=ms=>{time+=ms;if(raf)raf()};
 ctx.flush=()=>{for(let i=0;i<20&&timeout;i++){const fn=timeout;timeout=null;fn()}};
 return ctx;
}
test('two-player partner selection and names containing substitution characters',()=>{
 const t=table();t.setup(1);t.setRand(0);const g=t.state();
 g.p=['<x>','$&'];t.start();t.newGuess();assert.equal(g.partner,1);
 g.target=1;assert.equal(t.fill('{me} + {x}'),'<x> + $&');
});
test('boost stalls, normal tailwind, bonus turn, victory and no stale move after exit',()=>{
 const t=table();t.setup(2);t.setRand(0);t.start();const g=t.state();
 t.rollFlight(true);t.flush();assert.equal(g.step,'stalled');assert.equal(g.fuel[0],1);
 g.step='ready';t.setRand(.55);t.rollFlight();t.flush();assert.equal(g.pos[0],6);
 g.step='ready';t.setRand(.95);t.rollFlight();t.flush();assert.equal(g.again,true);
 g.step='ready';g.pos[0]=35;t.rollFlight();t.flush();assert.equal(g.step,'won');
 assert.equal(g.pos[0],36);
 t.setup(2);t.start();t.rollFlight();t.home();t.flush();assert.equal(t.state().page,'home');
});

function flight(n=2){
 const t=table();t.setup(2);t.setRand(0);
 const g=t.state();g.p=Array.from({length:n},(_,i)=>'P'+i);t.start();
 return {t,g};
}
test('all 36 base missions and 24 encore cards are reachable, without repeats in a deck',()=>{
 const {t,g}=flight();
 for(let z=0;z<4;z++){
  g.pos[0]=9*z+2;t.landing();
  assert.equal(g.step,'choose');
  const normal=new Set(),extra=new Set();
  for(let j=0;j<9;j++){
   t.dealFlight('heart');normal.add(g.cell);
   assert.equal(Math.floor(g.cell/9),z);
  }
  assert.equal(normal.size,9);
  const last=g.cell;t.redraw();assert.notEqual(g.cell,last);
  t.dealFlight('flame');assert.equal(Math.floor(g.cell/9),Math.min(3,z+1));
  t.revealEncore();
  for(let j=0;j<6;j++){
   extra.add(g.card[0]);assert(g.remaining>0);t.redraw();
  }
  assert.equal(extra.size,6);
 }
});
test('invitations are not displayed during handoff, echoed as HTML, or reusable',()=>{
 const t=table();t.setup(2);t.setRand(0);const g=t.state();g.seal=true;t.start();
 assert.equal(g.step,'pass');
 g.step='write';g.draft='<b>{me}</b>';t.sealNote(true);t.render();
 assert.equal(g.draft,'');assert(!t.html().includes('{me}'));
 g.step='write';t.sealNote(false);assert.equal(g.step,'ready');
 g.turn=1;g.pos[1]=9;t.landing();t.render();assert(!t.html().includes('deal:seal'));
 g.pos[1]=10;t.landing();t.render();assert(t.html().includes('deal:seal'));
 assert(!t.html().includes('{me}'));t.dealFlight('seal');t.render();
 assert(t.html().includes('&lt;b&gt;{me}&lt;/b&gt;'));assert.equal(g.letters[1],'');
 t.redraw();t.render();assert(!t.html().includes('&lt;b&gt;'));
 t.home();assert.equal(t.state().letters,undefined);
});
test('chase requires a four-space deficit and one successful lock may overtake but never win',()=>{
 const {t,g}=flight();g.pos=[9,12];t.beginChase();assert.equal(g.step,'ready');
 g.pos[1]=13;t.beginChase();assert.equal(g.step,'aim');
 t.step(425);t.lockChase();t.lockChase();t.flush();
 assert.equal(g.pos[0],14);assert.equal(g.chase[0],false);assert.equal(g.again,false);
 assert.equal(g.stats[0].passes,1);
 g.step='ready';g.pos[1]=35;t.beginChase();assert.equal(g.step,'ready');
 g.turn=1;g.pos=[35,18];t.beginChase();t.step(425);t.lockChase();t.flush();
 assert.deepEqual([...g.pos],[33,35]);assert.equal(g.step,'choose');
});
test('hiding an aim cancels it, timeout moves only one even onto a wind lane',()=>{
 const {t,g}=flight();g.pos=[3,16];t.beginChase();t.curtain('hide');t.step(5500);t.flush();
 assert.equal(g.step,'ready');assert(g.chase[0]);assert.equal(g.pos[0],3);
 const {t:u,g:h}=flight();h.pos=[3,16];u.beginChase();u.step(5200);u.flush();
 assert.equal(h.pos[0],4);assert.equal(h.chase[0],false);assert.equal(h.step,'choose');
});
test('only one rival is pushed back, never below zero; moving through a square does not count',()=>{
 const {t,g}=flight(8);g.pos=[0,1,2,3,4,5,6,6];t.setRand(.55);
 t.rollFlight();t.flush();assert.equal(g.pos[0],6);assert.equal(g.pos[4],4);
 assert.equal(g.stats[0].hits,1);assert.equal(g.pos[g.target],4);
 assert.equal(g.pos.filter(n=>n===6).length,2);
 g.pos=[0,1,2,3,4,5,6,7];g.step='ready';t.setRand(0);t.rollFlight();t.flush();
 assert.equal(g.pos[1],0);
});
test('a skipped card keeps the bonus flight and classic mode retains its original board',()=>{
 const {t,g}=flight();t.setRand(.98);t.rollFlight();t.flush();t.finishFlight();
 assert.equal(g.turn,0);assert.equal(g.step,'ready');assert.equal(g.again,false);
 g.heart=false;g.pos=[0,6];t.rollFlight();t.flush();
 assert.equal(g.cell,5);assert.equal(g.pos[1],6);assert.equal(g.step,'task');
});
