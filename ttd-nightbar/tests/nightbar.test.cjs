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
 const probe=`Object.assign(globalThis,{setup,start,duelPress,prepareRound,newGuess,rollFlight,
   curtain,home,fill,setRand:v=>Math.random=()=>v,state:()=>g});`;
 vm.runInNewContext(source.replace(/\}\)\(\);\s*$/,probe+'})();'),ctx);
 ctx.step=ms=>{time+=ms;if(raf)raf()};
 ctx.flush=()=>{for(let i=0;i<20&&timeout;i++){const fn=timeout;timeout=null;fn()}};
 ctx.ready=()=>{ctx.duelPress(0);ctx.duelPress(1);ctx.step(1350)};
 return ctx;
}
test('five rounds, timeout tie, false start, alternating winners, match point',()=>{
 const t=table();t.setup(3);t.start();t.setRand(.5);
 const g=t.state();
 t.ready();t.step(6600);assert.equal(g.duel.winner,-1);
 t.prepareRound(true);assert.equal(g.duel.game,0);
 t.ready();t.duelPress(1);assert.equal(g.duel.winner,0);
 t.prepareRound(true);t.ready();t.duelPress(1);t.duelPress(1);t.duelPress(0);
 t.step(4001);assert.equal(g.duel.winner,1);
 t.prepareRound(true);t.ready();t.step(4000);t.duelPress(0);t.step(71);t.duelPress(1);
 assert.equal(g.duel.winner,0);
 t.prepareRound(true);t.ready();t.step(3030);t.duelPress(1);assert.equal(g.duel.winner,1);
 t.prepareRound(true);t.ready();t.step(450);t.duelPress(0);t.step(350);t.duelPress(1);
 assert.equal(g.duel.winner,0);assert.deepEqual([...g.scores],[3,2]);
 t.duelPress(1);assert.equal(g.history.length,5);
});
test('privacy cancels a live round without erasing match score',()=>{
 const t=table();t.setup(3);t.start();t.ready();t.duelPress(0);t.prepareRound(true);t.ready();
 t.curtain('hide');t.step(8000);t.duelPress(0);
 assert.deepEqual([...t.state().scores],[0,1]);assert.equal(t.state().duel.phase,'ready');
});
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
