/* ttd-chase-desk v1 */
;(()=>{
'use strict';
const md=window.MediaDiscovery, id='ttd-chase-section', title='追更订阅';
if(!md || md.chaseDesk || typeof md.mount!=='function') return;
const $=(s,p=document)=>p.querySelector(s);
const esc=x=>String(x??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));

const sid=x=>{if(!/^[1-9]\d*$/.test(String(x)))throw Error('记录编号无效，请刷新。');return String(x)};
const paths={bell:'M18 8a6 6 0 1 0-12 0c0 6-3 6-3 9h18c0-3-3-3-3-9M10 21h4',plus:'M12 5v14M5 12h14',search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0M16 16l5 5',sync:'M20 10a8 8 0 1 0-2 8M20 4v6h-6',close:'M6 6l12 12M6 18L18 6',pause:'M8 5v14M16 5v14',play:'M6 4l13 8-13 8z',clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2',back:'M14 6l-6 6 6 6',film:'M3 6h18v14H3zM8 3l4 3 4-3M9 11l5 2-5 2z',check:'M4 12l5 5L20 6',archive:'M4 9h16v12H4zM3 4h18v5H3zM10 13h4'};
const ico=k=>`<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`;
const btn=(a,t,cls='',i='',v='')=>`<button type="button" class="cd-btn ${cls}" data-do="${a}" data-v="${esc(v)}" title="${esc(t)}" aria-label="${esc(t)}">${i?ico(i):''}${cls.includes('only')?'':esc(t)}</button>`;
const root='/api/media/subscriptions';
const types={tv:'剧集',movie:'电影',person:'演员'}, disks={'115':'115 网盘',guangya:'光鸭云盘','123':'123 云盘'};
const statuses={running:'检查中',success:'已完成',pending:'待检查',failed:'失败',skipped:'已跳过',partial:'部分完成',no_update:'暂无更新',transferred:'已转存',transferring:'转存中',awaiting_confirmation:'待确认',blocked:'待处理',upgrade_available:'可升级'};
const kind=x=>x.entity_type||x.media_type||'tv',tmdb=x=>x.tmdb_id||x.external_id,paused=x=>x.enabled===false||x.enabled===0;
const date=v=>{if(!v)return '未安排';const d=new Date(typeof v==='number'&&v<1e12?v*1000:v);return Number.isNaN(+d)?String(v):d.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})};
const info=x=>[types[kind(x)]||'影视',x.metadata?.season?'第 '+x.metadata.season+' 季':'',x.year||String(x.release_date||'').slice(0,4)].filter(Boolean).join(' · ');
const providers=x=>{const r=[...new Set((x.rules||[]).filter(r=>r.enabled!==false).map(r=>r.target_provider).filter(Boolean))];return r.length?r:[x.target_provider||'115']};
const provider=x=>providers(x)[0];
const diskNames=x=>providers(x).map(k=>disks[k]||k).join(' + ');
const style=document.createElement('style');style.textContent=".cd-scope{--line:var(--border,#e2e8f0);--ink:var(--text-main,#14213b);--dim:var(--text-muted,#64748b);--fill:var(--bg-card,#fff);--blue:var(--primary,#2563eb);color:var(--ink);font-family:inherit;line-height:1.55;font-size:14px;min-width:0;text-align:left}\n.cd-scope *{box-sizing:border-box}\n.cd-scope button,.cd-scope input{font:inherit;color:inherit;border:0;background:none;box-shadow:none;outline-offset:3px;margin:0;font-size:14px}\n.cd-scope button{cursor:pointer;padding:0;transition:background .15s,color .15s,box-shadow .15s}\n.cd-scope button:disabled{opacity:.55;cursor:wait}\n.cd-scope button svg{flex:none}\n.cd-scope .cd-btn{display:inline-flex;gap:6px;align-items:center;justify-content:center;font-size:13px;line-height:1.4;font-weight:600;border:1px solid var(--line);border-radius:11px;min-height:38px;padding:8px 14px;background:var(--fill);white-space:nowrap;color:var(--ink)}\n.cd-scope .cd-btn:hover,.cd-scope .cd-btn.on{background:var(--primary-light);color:var(--blue);border-color:var(--border-hover)}\n.cd-scope .cd-btn.primary{background:var(--blue);color:white;border-color:transparent}\n.cd-scope .cd-btn.primary:hover{background:var(--primary-hover)}\n.cd-scope .cd-btn.plain,.cd-scope .cd-btn.under,.cd-scope .cd-btn.chip{border-color:transparent;background:none;color:var(--dim)}\n.cd-scope .cd-btn.chip{border:1px solid var(--line);padding:6px 13px;min-height:32px;border-radius:99px}\n.cd-scope .cd-btn.chip.on,.cd-scope .cd-btn.chip:hover{background:var(--primary-light);color:var(--blue);border-color:var(--border-hover)}\n.cd-scope .cd-btn.danger,.cd-scope .cd-status.bad{color:#e34e54}\n.cd-scope .cd-btn.small{font-size:12px;padding:5px 8px;min-height:30px;border-radius:8px;gap:4px}\n.cd-scope .cd-btn.small svg{width:15px;height:15px}\n.cd-scope .cd-btn.only{padding:6px;width:34px;min-height:34px}\n.cd-row,.cd-controls,.cd-query,.cd-banner,.cd-actions,.cd-tabs,.cd-summary,.cd-logs article,.cd-dialog>header,.cd-dialog>footer{display:flex;align-items:center;gap:10px}\n.cd-row{flex-wrap:wrap;gap:8px}\n.cd-banner{isolation:isolate;position:relative;overflow:hidden;justify-content:space-between;padding:26px 32px;border-radius:21px;min-height:148px;background:linear-gradient(110deg,#141832,#343775 55%,#285c83);color:#fff}\n.cd-banner:before,.cd-banner:after{position:absolute;content:\"\";inset:0;pointer-events:none;z-index:-1}\n.cd-banner:before{background:radial-gradient(circle at 54% 49%,#fefce8 0 19px,#fcf8ff32 20px,transparent 90px),radial-gradient(ellipse at 53% 103%,#ffbe9180,transparent 53%),radial-gradient(1px 1px at 15% 38%,#fffb,transparent),radial-gradient(1.3px 1.3px at 65% 19%,white,transparent);background-size:auto,auto,71px 53px,127px 71px}\n.cd-banner:after{background:linear-gradient(150deg,#121630bb,#10183788 56%,#182340b3);clip-path:polygon(0 81%,15% 87%,24% 67%,34% 85%,44% 52%,53% 78%,59% 50%,64% 65%,69% 45%,84% 86%,94% 68%,100% 78%,100% 100%,0 100%)}\n.cd-banner strong{font-size:26px;letter-spacing:.03em;line-height:1.4}\n.cd-banner p{color:#e0e7ff;font-size:13px;margin:8px 0 0}.cd-banner p span{padding:0 6px}\n.cd-scope .cd-btn.glass{background:#18223c55;border-color:#ffffff50;color:white;backdrop-filter:blur(12px)}\n.cd-scope .cd-btn.light{background:#fff;color:#283662;border-color:white}\n.cd-scope .cd-btn.glass:hover,.cd-scope .cd-btn.light:hover{box-shadow:0 0 0 3px #ffffff38}\n.cd-tabs{border-bottom:1px solid var(--line);gap:24px;margin:12px 0 18px}\n.cd-scope .cd-tabs .cd-btn{padding:13px 0;position:relative;font-size:14px}\n.cd-scope .cd-tabs .cd-btn.under,.cd-scope .cd-tabs .cd-btn:hover{color:var(--blue)}\n.cd-tabs .under:after{content:\"\";background:currentColor;position:absolute;height:3px;bottom:-2px;left:0;right:0;border-radius:4px}\n.cd-tabs .edge{margin-left:auto}\n.cd-controls{justify-content:space-between;flex-wrap:wrap;margin-bottom:18px}\n.cd-input{display:flex;gap:8px;align-items:center;border-radius:12px;background:var(--fill);padding:0 12px;border:1px solid var(--line);color:var(--dim);min-width:0}\n.cd-input:focus-within{border-color:var(--blue);box-shadow:0 0 0 3px var(--primary-light)}\n.cd-scope .cd-input input{outline:none;width:100%;padding:8px 0;min-width:0;color:var(--ink);font-weight:400;line-height:20px;background:none;box-shadow:none;border:0}\n.cd-input svg{flex:none}\n.cd-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:18px;padding:0 1px 36px}\n.cd-card{border:1px solid var(--line);background:var(--fill);border-radius:17px;box-shadow:var(--shadow-card);overflow:hidden;min-width:0;transition:box-shadow .2s}\n.cd-card:hover{box-shadow:var(--shadow-card-hover)}\n.cd-scope .cd-cover{display:block;position:relative;width:100%;border-radius:0;overflow:hidden}\n.cd-pic{position:relative;aspect-ratio:2/3;width:100%;overflow:hidden;background:linear-gradient(145deg,#425879,#172642);color:white}\n.cd-pic>div{position:absolute;inset:16%;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:10px;text-align:center;font-size:15px;overflow:hidden}\n.cd-pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transition:transform .35s}\n.cd-cover:hover img,.cd-results button:hover img{transform:scale(1.04)}\n.cd-overlay{position:absolute;bottom:0;left:0;right:0;padding:36px 13px 10px;background:linear-gradient(transparent,#050b1dcf);font-size:12px;text-align:left;font-weight:500;color:white}\n.cd-state{position:absolute;top:11px;left:11px;display:flex;align-items:center;gap:6px;font-size:11px;background:#091325aa;color:white;border:1px solid #ffffff33;border-radius:100px;padding:4px 9px;backdrop-filter:blur(10px)}\n.cd-state i{height:6px;width:6px;border-radius:50%;background:#5be0ad}.cd-state.off i{background:#cbd5e1}.cd-state.warn i{background:#ffae68}\n.cd-body{padding:12px}\n.cd-scope .cd-name,.cd-sub,.cd-results b{display:block;text-align:left;white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis}\n.cd-scope .cd-name{font-size:15px;font-weight:700;line-height:22px}\n.cd-scope .cd-name:hover{color:var(--blue)}\n.cd-sub,.cd-scope small,.cd-logs p,.cd-summary p,.cd-help{font-size:12px;color:var(--dim);margin:4px 0 0}\n.cd-actions{margin-top:12px;gap:7px}\n.cd-actions .cd-btn{flex:1}\n.cd-empty,.cd-loading{display:flex;flex-direction:column;gap:10px;align-items:center;text-align:center;justify-content:center;padding:54px 20px;color:var(--dim);font-size:13px}\n.cd-empty strong{font-size:17px;color:var(--ink)}\n.cd-empty>svg{width:42px;height:42px;color:var(--blue);stroke-width:1.25}\n.cd-empty .cd-btn{margin-top:6px}\n.cd-loading i{width:23px;height:23px;border:2px solid var(--line);border-top-color:var(--blue);border-radius:100%;animation:cd-spin .8s linear infinite}\n@keyframes cd-spin{to{transform:rotate(360deg)}}\ndialog.cd-dialog{width:min(620px,94vw);margin:auto;max-height:90vh;max-height:90dvh;padding:0;border:1px solid var(--line);border-radius:21px;box-shadow:0 24px 90px #02061733;background:var(--bg-body,#fff);overflow:hidden;color:var(--ink)}\ndialog.cd-dialog[open]{display:flex;flex-direction:column}\ndialog.cd-dialog::backdrop{background:#0f172a63;backdrop-filter:blur(5px)}\n.cd-dialog>header,.cd-dialog>footer{padding:15px 20px;flex-shrink:0;background:var(--fill)}\n.cd-dialog>header{justify-content:space-between;border-bottom:1px solid var(--line);font-size:17px}\n.cd-dialog>footer{justify-content:flex-end;border-top:1px solid var(--line)}\n.cd-content{padding:20px;overflow:auto;overscroll-behavior:contain;min-height:0}\n.cd-query{margin:14px 0 18px}.cd-query .cd-input{flex:1}\n.cd-results{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}\n.cd-scope .cd-results button{text-align:left;min-width:0}\n.cd-results .cd-pic,.cd-summary .cd-pic{border-radius:11px;margin-bottom:6px}\n.cd-summary .cd-pic{width:72px;flex:none;margin:0}\n.cd-summary{gap:16px;margin-bottom:18px}.cd-summary strong{font-size:20px;overflow-wrap:anywhere}\n.cd-choose{margin:16px 0 8px}.cd-choose>b{display:block;margin-bottom:9px}\n.cd-help,.cd-info{line-height:1.8;margin:10px 0}\n.cd-details{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:20px 0}\n.cd-details b{display:block;font-weight:600}\n.cd-logs article{border-bottom:1px solid var(--line);padding:14px 0;gap:16px}\n.cd-logs article>div{flex:1;overflow-wrap:anywhere;min-width:0}.cd-status{background:var(--primary-light);color:var(--blue);font-size:12px;padding:4px 9px;border-radius:9px}\n.cd-note{position:fixed;bottom:12vh;left:50%;transform:translateX(-50%);z-index:2147483000;background:#122443;color:white;font-size:14px;padding:12px 20px;border-radius:14px;max-width:min(90vw,580px);width:max-content;box-shadow:0 12px 40px #0003;pointer-events:none}\n.cd-bad{background:#9f3041}\n@media(max-width:760px){.cd-banner{padding:19px;min-height:155px;align-items:flex-start;flex-direction:column}.cd-banner:before{background-position:20vw 0}.cd-banner strong{font-size:21px}.cd-grid{grid-template-columns:repeat(auto-fill,minmax(145px,1fr));gap:12px}.cd-body{padding:10px}.cd-tabs{gap:17px}.cd-controls .cd-input{width:100%}.cd-results{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.cd-content{padding:14px}.cd-scope .cd-input input{font-size:16px}.cd-actions{gap:5px}.cd-scope .cd-actions .small{padding:5px 4px}.cd-scope .cd-btn.chip{padding:6px 10px}.cd-scope .cd-controls .cd-row{gap:5px}.cd-logs article{gap:7px}}\n@media(max-width:380px){.cd-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.cd-scope .cd-actions .small svg{display:none}.cd-scope .cd-tabs .cd-btn{font-size:13px}.cd-scope .cd-btn.chip{padding:5px 8px}}\n@media(prefers-reduced-motion:reduce){.cd-scope *{transition:none!important}}\nhtml[data-theme=dark] .cd-scope button:is(.cd-cover,.cd-name,.plain,.under),html[data-theme=dark] .cd-scope .cd-results button,html[data-theme=dark] .cd-scope .cd-input input{border:0!important;background:none!important;box-shadow:none!important;backdrop-filter:none!important}\nhtml[data-theme=dark] .cd-scope button.cd-btn.chip.on,html[data-theme=dark] .cd-scope button.cd-btn.primary{background:#315cbe!important;color:white!important;border-color:#80baff!important;box-shadow:0 0 0 1px #315cbe33!important}\nhtml[data-theme=dark] .cd-scope button.cd-btn.under,html[data-theme=dark] .cd-scope button.cd-btn.plain:hover{color:#9dc5ff!important}\nhtml[data-theme=dark] .cd-scope button.cd-btn.light{background:#eef4ff!important;color:#172a52!important}\nhtml[data-theme=dark] .cd-scope button.cd-btn.danger{color:#ff9b9b!important}\n.cd-scope .cd-btn.chip.on{font-weight:700}\n.cd-tabs .cd-btn{box-shadow:none!important}\n.cd-scope .cd-btn.cd-working{opacity:.6}\n.cd-scope .cd-btn.cd-working:before{content:\"\";width:12px;height:12px;border:2px solid currentColor;border-top-color:transparent;border-radius:50%;animation:cd-spin .8s linear infinite}\n.cd-dialog .cd-note{position:absolute;bottom:80px;max-width:90%}\n@media(max-width:760px){.cd-grid{padding-bottom:96px}.cd-scope .cd-controls .cd-row{flex-wrap:wrap}}\n";document.head.append(style);
let host,ctx,stage,dlg,notice,tab='mine',filter='all',term='',subs=[],list=[],results=[],draft,targets={},working=false,viewSeq=0,modalSeq=0,searchType='tv',searchTerm='',toastTimer,selected;
const err=e=>e.message||'请求失败，请检查 TTD 连接。';
function say(s,bad=false){clearTimeout(toastTimer);notice.textContent=s;notice.className='cd-note'+(bad?' cd-bad':'');(dlg.open?dlg:document.body).append(notice);toastTimer=setTimeout(()=>notice.remove(),4200)}
async function api(path,method='GET',data){
 const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),method==='GET'?30000:150000);
 try{
 const r=await fetch(path,{method,cache:'no-store',credentials:'same-origin',redirect:'error',signal:ctrl.signal,...(data?{headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})});
 const j=await r.json().catch(()=>null);
 if(!r.ok||!j||j.success===false){
 const hint=r.status===401?'请重新登录 TTD。':r.status===403?'当前账号没有使用此接口的权限。':(r.status===404||r.status===405)?'当前 TTD 未提供此接口。请检查版本及功能开放情况。':!j?'TTD 未返回可识别的数据。':'';
 throw Error(`${hint||String(j.error||j.message||'请求失败').slice(0,220)} (HTTP ${r.status})`);
 }
 return j;
 }catch(e){if(e.name==='AbortError'||e instanceof TypeError)throw Error(method==='GET'?'请求超时或登录已失效，请刷新。':'未确认提交结果，请先刷新查看记录，避免重复提交。');throw e}finally{clearTimeout(timer)}
}
function rows(res,key){
 for(const x of [res.data,res]){if(Array.isArray(x))return x;for(const k of ['items',key,'results','records','list'])if(Array.isArray(x?.[k]))return x[k]}
 throw Error('当前 TTD 的返回结构不兼容，无法识别列表。');
}
function poster(x){
 let src='';
 try{const url=new URL(x.poster_url||x.poster||'',location.href);if((x.poster_url||x.poster)&&['http:','https:'].includes(url.protocol)&&!url.username&&!url.password)src=url.href}catch{}
 return `<div class="cd-pic"><div>${ico('film')}<b>${esc(x.title||'影视')}</b></div>${src?`<img loading="lazy" referrerpolicy="no-referrer" src="${esc(src)}" alt="">`:''}</div>`;
}
function empty(i,h,t,b=''){return `<div class="cd-empty">${ico(i)}<strong>${esc(h)}</strong><span>${esc(t)}</span>${b}</div>`}
const spin='<div class="cd-loading" role="status"><i></i>正在加载…</div>';
function header(){
 let active=subs.filter(x=>!paused(x)).length;
 return `<header class="cd-banner"><div><strong>我的追更</strong><p>${active} 部追更中 <span>·</span> ${subs.length-active} 部已暂停 · 按每部剧间隔自动检查</p></div><div class="cd-row">${btn('due','检查到期','glass','sync')}${btn('new','添加订阅','light','plus')}</div></header>
 <div class="cd-tabs">${Object.entries({mine:'我的订阅',candidates:'候选资源',history:'运行记录'}).map(([a,t])=>btn('tab',t,tab===a?'under':'plain','',a)).join('')}${btn('reload','刷新','only plain edge','sync')}</div>`
}
function render(){
 stage.innerHTML=header()+(tab==='mine'?`<div class="cd-controls"><div class="cd-row">${Object.entries({all:'全部',tv:'剧集',movie:'电影',paused:'已暂停'}).map(([v,t])=>btn('filter',t,filter===v?'chip on':'chip','',v)).join('')}</div><label class="cd-input">${ico('search')}<input type="search" aria-label="筛选订阅" placeholder="查找已订阅作品" value="${esc(term)}" data-local></label></div><div data-cards></div>`:logList(list,tab));
 if(tab==='mine')cards();
}
function cards(){
 const content=subs.map((x,i)=>{
 if(filter==='paused'?!paused(x):filter!=='all'&&kind(x)!==filter)return '';
 if(!String(x.title||'').toLowerCase().includes(term.trim().toLowerCase()))return '';
 const off=paused(x),warn=x.status==='failed';
 return `<article class="cd-card"><button type="button" class="cd-cover" data-do="open" data-v="${i}" aria-label="管理 ${esc(x.title)}">${poster(x)}
 <span class="cd-state ${off?'off':warn?'warn':''}"><i></i>${off?'已暂停':warn?'检查失败':'追更中'}</span>
 <span class="cd-overlay">${esc(info(x))}</span></button>
 <div class="cd-body"><button type="button" class="cd-name" data-do="open" data-v="${i}">${esc(x.title||'未命名')}</button>
 <div class="cd-sub">${esc(diskNames(x))} · ${off?'已暂停':x.next_check_at?'下次 '+esc(date(x.next_check_at)):esc(statuses[x.status]||'等待检查')}</div>
 <div class="cd-actions">${btn('check','检查','small','sync',i)}${btn('toggle',off?'继续':'暂停','small',off?'play':'pause',i)}</div></div></article>`
 }).join('');
 $('[data-cards]',stage).innerHTML=content?`<div class="cd-grid">${content}</div>`:subs.length?empty('search','没有匹配的订阅','试试其他片名或分类。',btn('reset','清空筛选')):empty('bell','还没有订阅','搜索剧名或电影，选择想追的作品。',btn('new','添加订阅','primary','plus'));
}
function logList(items,key){
 const hist=key==='history';
 if(!items.length)return empty(hist?'clock':'archive',hist?'还没有运行记录':'暂时没有候选资源',hist?'检查订阅后，可在这里查看执行结果。':'TTD 检查到可供选择的资源后会显示在这里。');
 return `<div class="cd-logs">${items.map((x,i)=>{
 const status=x.status||'',r=x.candidate||x.resource||x.resource_data||{};
 const name=hist?x.subscription_title||x.title:r.title||x.resource_title||x.title||x.subscription_title;
 const details=hist?[x.trigger_type==='scheduled'?'定时':'手动',date(x.started_at), '候选 '+(x.selected_count??0),'转存 '+(x.transferred_count??0)]:[r.remark||r.message_body,'识别方式 追更识别','目标网盘 '+(disks[r.target_provider||r.provider||'115']||r.target_provider||r.provider||'115'),'保存目录 '+(targets[r.target_provider||r.provider||'115']?.folder_name||targets[r.target_provider||r.provider||'115']?.path||'影视发现配置目录'),(r.sharer||r.raw?.user?.nickname)?'分享者 '+(r.sharer||r.raw.user.nickname):'',r.unlock_points!=null?(r.unlock_points>0?'解锁 '+r.unlock_points+' 积分':'免费/已解锁'):'',r.resolution,r.size,r.source,r.published_at||''];
 const rawMsg=x.candidate?._subscription?.message||x.message||x.reason||'';
 const epOf=s=>{const m=[...String(s||'').matchAll(/(?:更新至|更|1\s*[-—~]\s*|第\s*)(\d{1,3})\s*集|[Ss]\d{1,2}[Ee]\d{1,3}\s*[-—~]\s*[Ee]?(\d{1,3})/g)];return m.length?Math.max(...m.map(a=>+(a[1]||a[2]))):0};
 const myEp=epOf(r.remark||r.message_body);
 const myTarget=r.target_provider||r.provider||'';const bestEp=Math.max(0,...items.filter(y=>(y.subscription_id||'')===(x.subscription_id||'')&&(((y.candidate||{}).target_provider||(y.candidate||{}).provider||'')===myTarget)).map(y=>epOf((y.candidate||{}).remark)));
 let note=rawMsg;
 if(/未能可靠识别/.test(rawMsg))note=status==='transferred'?'追更识别 · 已转存':(myEp&&bestEp>myEp?`更新至 ${myEp} 集，已有 ${bestEp} 集资源，未转存` :'追更识别 · 等待下次检查');
 else if(status==='transferred'&&/跳过/.test(rawMsg))note='追更识别 · 已转存';
 return `<article ${hist?`data-do="hist-detail" data-v="${i}" style="cursor:pointer"`:''}><div><b>${esc(name||'到期检查')}</b><p>${esc(details.filter(Boolean).join(' · '))}</p>${note?`<small>${esc(note)}</small>`:''}</div><span class="cd-status ${status==='failed'?'bad':''}">${esc(statuses[status]||status||'待处理')}</span>${!hist&&(x.id||x.item_id)&&!['success','transferred','transferring','skipped'].includes(status)?btn('transfer','转存','small','',i):''}</article>`
 }).join('')}</div>`;
}
async function load(){
 const seq=++viewSeq;
 stage.innerHTML=header()+spin;
 try{
 const a=await api(root); if(seq!==viewSeq)return;
 subs=rows(a,'subscriptions');
 if(tab!=='mine'){const target=tab;const b=await api(root+'/'+target+'?limit=100');if(seq!==viewSeq)return;list=rows(b,target)}
 render();
 }catch(e){if(seq===viewSeq)stage.innerHTML=`<div class="cd-tabs">${btn('tab','我的订阅','plain','', 'mine')}</div>`+empty('sync','加载失败',err(e),btn('reload','重新加载'))}
}
function popup(name,body,footer=''){
 dlg.innerHTML=`<header><b>${esc(name)}</b>${btn('close','关闭','only plain','close')}</header><div class="cd-content">${body}</div>${footer?`<footer>${footer}</footer>`:''}`;
 if(!dlg.open)dlg.showModal();
}
function search(){
 ++modalSeq;results=[];
 popup('添加订阅',`<div class="cd-row">${['tv','movie'].map(v=>btn('type',types[v],searchType===v?'chip on':'chip','',v)).join('')}</div><div class="cd-query"><label class="cd-input">${ico('search')}<input type="search" data-search placeholder="输入${types[searchType]}名称" aria-label="搜索片名" value="${esc(searchTerm)}" maxlength="120"></label>${btn('search','搜索','primary')}</div><div data-results>${empty('search','搜索影视作品','从 TTD 影视探索查找作品，点击海报即可选择。')}</div>`);
 $('[data-search]',dlg).focus();if(searchTerm)void lookup();
}
const same=(x,y)=>kind(x)===kind(y)&&String(tmdb(x))===String(tmdb(y));
async function lookup(){
 const box=$('[data-results]',dlg),seq=++modalSeq;
 searchTerm=$('[data-search]',dlg).value.trim();
 if(!searchTerm){box.innerHTML=empty('search','请输入片名','');return}
 box.innerHTML=spin;
 try{
 const res=await api('/api/media/search?'+new URLSearchParams({q:searchTerm,media_type:searchType,page:'1'}));
 if(seq!==modalSeq)return;
 results=rows(res,'items').filter(x=>/^\d+$/.test(String(x.tmdb_id||(x.source==='tmdb'&&x.external_id)))&&x.entity_type!=='person').map(x=>({...x,entity_type:x.entity_type||x.media_type||searchType}));
 box.innerHTML=results.length?`<div class="cd-results">${results.map((x,i)=>`<button type="button" data-do="pick" data-v="${i}">${poster(x)}<b>${esc(x.title)}</b><small>${subs.some(t=>same(t,x))?'已订阅':esc(info(x))}</small></button>`).join('')}</div>`:empty('search','没有找到作品','换个关键词，或检查 TTD 的 TMDB 配置。');
 }catch(e){if(seq===modalSeq)box.innerHTML=empty('search','搜索失败',err(e))}
}
const choices=(key,label,options)=>`<section class="cd-choose"><b>${label}</b><div class="cd-row">${options.map(([k,v])=>btn('choice',v,String(draft[key])===String(k)?'chip on':'chip','',key+':'+k)).join('')}</div></section>`;
async function configure(item,editing=false){
 const seq=++modalSeq;
 popup(editing?'管理订阅':'确认订阅',spin);
 try{
 const tv=kind(item)==='tv';
 const [catalog,detail]=await Promise.all([api('/api/media/providers'),tv?api('/api/media/details/tmdb/tv/'+sid(tmdb(item))).catch(()=>null):null]);
 if(seq!==modalSeq)return;
 targets=catalog.data?.transfer?.targets||catalog.transfer?.targets||{};
 const seasons=(detail?.data?.seasons||[]).map(x=>Number(x.season_number)).filter(n=>n>0);
 const rule=item.rules?.[0],pref=rule?.preferences||item.preferences||{};
 const diskList=editing?providers(item):[Object.keys(disks).find(k=>targets[k]?.configured)||'115'];
 draft={item,editing,tv,seasons,disks:diskList,disk:diskList[0],season:Number(item.metadata?.season||0),interval:item.interval_minutes||360,quality:editing?'keep':'2160p',points:editing?Number(rule?.max_points??item.preferences?.max_points??0):10,pref};
 if(tv&&!seasons.length)draft.noSeasons=true;
 if(draft.season&&!draft.seasons.includes(draft.season))draft.seasons.push(draft.season);
 drawDraft();
 }catch(e){if(seq===modalSeq)popup('无法打开订阅',empty('sync','读取配置失败',err(e)))}
}
function drawDraft(){
 const d=draft,x=d.item;
 const opts=[30,60,180,360,720,1440];
 if(!opts.includes(+d.interval))opts.push(+d.interval);
 const points=[0,2,4,8,10,20];if(!points.includes(+d.points))points.push(+d.points);
 const label=d.disks.map(k=>{const t=targets[k];return (disks[k]||k)+'：'+(t?.configured===false?'目录未配置，请先到影视发现的基础配置设置。':t?.path||t?.folder_name||t?.directory_name||(t?.configured?'沿用 TTD 已配置的保存目录。':'请确认 TTD 已配置对应的保存目录。'))}).join('；');
 const body=`<div class="cd-summary">${poster(x)}<div><strong>${esc(x.title)}</strong><p>${esc(info(x))}</p><small>${d.editing?'修改后下次检查生效':'开启后，TTD 会按订阅规则自动转存'}</small></div></div>
 ${d.tv?choices('season',d.noSeasons?'追更范围（未读到季列表）':'追更范围',[[0,'全部季'],...d.seasons.map(n=>[n,'第 '+n+' 季'])]):''}
 <section class="cd-choose"><b>转存到（可多选，115 / 光鸭 / 123 可同时追）</b><div class="cd-row">${Object.entries(disks).map(([k,v])=>btn('choice',v,d.disks.includes(k)?'chip on':'chip','','disk:'+k)).join('')}</div></section><small class="cd-hint">${esc(label)}</small>
 ${choices('quality','画质偏好',[...(d.editing?[['keep','保留原设置']]:[]),['2160p','4K 优先'],['1080p','1080P 优先']])}
 ${choices('interval','检查间隔',opts.map(v=>[v,v%60?v+' 分钟':v/60+' 小时']))}
 <label class="cd-input">分享者<input data-draft="sharer" placeholder="留空不限制，默认追最新" value="${esc(d.pref?.sharer||'')}"></label>
 <label class="cd-input">必含关键词<input data-draft="keywords" placeholder="例如：中字|REMUX，逗号分隔" value="${esc((d.pref?.must_contain||[]).join(','))}"></label>
 ${choices('points','每次自动解锁积分上限（每个网盘单独算）',points.map(p=>[p,p?p+' 分':'0 分']))}
 <p class="cd-help">选几个网盘就生成几条规则分别转存，集数按网盘分别去重；积分上限每个网盘单独算。保存前请核对各网盘目录与积分设置。</p>`;
 const top=$('.cd-content',dlg)?.scrollTop||0;
 popup(d.editing?'编辑订阅':'确认订阅',body,btn(d.editing?'back-item':'back-search','返回','plain','back')+btn('save',d.editing?'保存修改':'开启自动追更','primary','check'));
 $('.cd-content',dlg).scrollTop=top;
 if(!d.disks.length||d.disks.some(k=>targets[k]?.configured===false))$('[data-do="save"]',dlg).disabled=true;
}
function build(){
 const d=draft,x=d.item,metadata={...(x.metadata||{})};
 if(d.tv){metadata.season=Number(d.season)||null;if(!d.editing||+d.season!==Number(x.metadata?.season||0))metadata.episode=null}
 const payload={metadata,interval_minutes:Number(d.interval)};
 const preferences={...d.pref};
 if(d.quality!=='keep')preferences.resolutions=d.quality==='2160p'?['2160p','1080p']:['1080p','2160p'];
 const rules=d.disks.map(k=>{const old=(x.rules||[]).find(r=>r.target_provider===k)||{};return {name:'自动追更 '+(disks[k]||k),enabled:true,message_keywords:[],must_contain:[],must_not_contain:[],...old,target_provider:k,max_points:Number(d.points),preferences}});
 Object.assign(payload,{target_provider:d.disks[0],preferences:{...x.preferences,...preferences,max_points:Number(d.points)},rules});
 if(!d.editing){
 const type=kind(x),key=sid(tmdb(x));
 Object.assign(payload,{source:'tmdb',entity_type:type,media_type:type,external_id:key,tmdb_id:Number(key),title:x.title,original_title:x.original_title||'',poster_url:x.poster_url||'',year:x.year||'',enabled:true,transfer_mode:'manual'});
 if(x.id!=null)payload.id=x.id;
 if(x.entity_key)payload.entity_key=x.entity_key;
 }
 return payload
}
function view(x){
 selected=x;
 const opts=`<div class="cd-summary">${poster(x)}<div><strong>${esc(x.title)}</strong><p>${esc(info(x))}</p><small>${paused(x)?'已暂停':esc(statuses[x.status]||'追更中')}</small></div></div>
 <div class="cd-details">${[['转存目标',diskNames(x)],['下次检查',paused(x)?'已暂停':date(x.next_check_at)],['检查间隔',x.interval_minutes?x.interval_minutes+' 分钟':'默认'],['解锁上限',(x.rules?.[0]?.max_points??x.preferences?.max_points??'未知')+' 分'+(providers(x).length>1?'/网盘':'')]].map(([a,b])=>`<div><small>${a}</small><b>${esc(b)}</b></div>`).join('')}</div>
 <div class="cd-row">${kind(x)==='person'?'':btn('edit','编辑规则')}${btn('log','查看记录','','clock')}${btn('delete','取消订阅','danger')}</div>`;
 popup('管理订阅',opts,btn('toggle',paused(x)?'继续追更':'暂停追更','',paused(x)?'play':'pause')+btn('check','立即检查','primary','sync'))
}
let confirmAction=null;
function ask(name,detail,go,danger=false){
 confirmAction=go;
 popup(name,`<p class="cd-info">${esc(detail)}</p>`,btn('close','取消')+btn('confirm','确认'+name,danger?'danger':'primary'))
}
async function change(path,method,payload,msg){
 const r=await api(path,method,payload);
 if(r.data?.status==='failed')throw Error(r.data.message||'执行失败，请查看运行记录。');
 dlg.close();
 await load();
 say(r.target_warning||r.data?.message||r.message||msg,!!r.target_warning)
}
async function action(a,v){
 const x=v!==''?subs[Number(v)]:selected;
 switch(a){
 case 'close':dlg.close();break;
 case 'reload':return load();
 case 'tab':tab=v;return load();
 case 'filter':filter=v;render();break;
 case 'reset':term='';filter='all';render();break;
 case 'new':searchTerm='';searchType='tv';search();break;
 case 'type':searchType=v;searchTerm=$('[data-search]',dlg).value.trim();search();break;
 case 'search':return lookup();
 case 'pick':{const r=results[Number(v)],old=subs.find(t=>same(t,r));return old?view(old):configure(r)}
 case 'open':view(x);break;
 case 'back-item':view(selected);break;
 case 'edit':return configure(selected,true);
 case 'back-search':search();break;
 case 'choice':{const [key,value]=v.split(':');if(key==='disk'){if(draft.disks.includes(value)){if(draft.disks.length>1)draft.disks=draft.disks.filter(k=>k!==value)}else draft.disks.push(value);draft.disk=draft.disks[0];drawDraft()}else if(['season','quality','points','interval'].includes(key)){draft[key]=value;drawDraft()}break}
 case 'save':{
 const data=build(),edit=draft.editing;
 if(!edit){
 const fresh=rows(await api(root),'subscriptions');
 if(fresh.some(t=>same(t,draft.item)))throw Error('此作品已订阅，请刷新后查看。');
 tab='mine';filter='all';term=''
 }
 return change(edit?root+'/'+sid(draft.item.id):root,edit?'PATCH':'POST',data,edit?'已更新规则':'已加入追更')
 }
 case 'toggle':{
 const resume=paused(x),toggle=()=>change(root+'/'+sid(x.id),'PATCH',{enabled:resume},resume?'已恢复追更':'已暂停追更');
 if(resume&&x.rules?.some(r=>r.enabled!==false&&Number(r.max_points??r.preferences?.max_points)>0))return ask('恢复追更','此订阅允许消耗积分，恢复后会按原规则执行。',toggle);
 return toggle()
 }
 case 'check':return ask('立即检查',`检查《${x.title}》。TTD 会按现有规则自动转存，可能消耗积分。`,()=>change(root+'/'+sid(x.id)+'/run','POST',{},'已提交检查'));
 case 'due':return ask('检查到期','将检查全站所有到期订阅，按各自规则自动转存，可能消耗积分。',()=>change(root+'/run-due','POST',{},'已提交到期检查'));
 case 'delete':return ask('取消订阅',`将移除《${x.title}》和关联候选记录，已转存的网盘文件会保留。`,()=>change(root+'/'+sid(x.id),'DELETE',null,'已取消订阅'),true);
 case 'transfer':{
 const r=list[Number(v)];
 return ask('转存',`把《${r.title||r.resource_title||r.subscription_title||'候选资源'}》转存到此订阅的目标网盘。可能消耗积分，请先核对。`,()=>change(root+'/candidates/'+sid(r.id||r.item_id)+'/transfer','POST',{},'已提交转存'))
 }
 case 'confirm':{const cb=confirmAction;confirmAction=null;if(cb){try{await cb()}catch(e){dlg.close();await load();throw e}}break}
 case 'hist-detail':{const x=list[Number(v)]||{};let candHtml='';try{const cr=await api(root+'/candidates?limit=100');const cs=rows(cr,'candidates').filter(c=>String(c.run_id)===String(x.id));candHtml='<div data-hist-cands>'+(cs.length?logList(cs,'candidates'):'<p>暂无候选明细</p>')+'</div>'}catch(e){candHtml='<p>'+esc(err(e))+'</p>'}const rules=x.detail?.rules||[];popup('运行详情',`<div class="cd-logs"><article><div><b>${esc(x.subscription_title||'到期检查')}</b><p>${esc([x.trigger_type==='scheduled'?'定时':'手动',date(x.started_at),'候选 '+(x.selected_count??0),'转存 '+(x.transferred_count??0)].join(' · '))}</p>${x.message?`<small>${esc(x.message)}</small>`:''}</div><span class="cd-status">${esc(statuses[x.status]||x.status||'')}</span></article>${rules.map(r=>`<article><div><b>${esc(r.rule_name||'规则')}</b><p>候选 ${r.resource_count??0} · 选中 ${r.selected_count??0} · 跳过 ${r.skipped_count??0} · 转存 ${r.transferred_count??0}</p>${r.message?`<small>${esc(r.message)}</small>`:''}</div><span class="cd-status">${esc(statuses[r.status]||r.status||'')}</span></article>`).join('')}</div>`+candHtml);break}
 case 'log':{
 const seq=++modalSeq;popup('运行记录',spin);
 const r=await api(root+'/history?limit=100');
 if(seq===modalSeq)list=rows(r,'history').filter(h=>String(h.subscription_id)===String(selected.id));popup('运行记录',logList(list,'history'),btn('back-item','返回','plain','back'));break
 }
 }
}
async function click(e){
 const b=e.target.closest('[data-do]');
 if(!b||!e.currentTarget.contains(b))return;
 e.preventDefault();e.stopPropagation();
 if(working)return;
 const name=b.dataset.do,lock=['confirm','save','toggle','log'].includes(name);
 if(lock){working=true;b.disabled=true;b.classList.add('cd-working')}
 try{await action(name,b.dataset.v||'')}catch(error){if(name==='log')view(selected);say(err(error),true)}
 finally{if(lock){working=false;b.disabled=false;b.classList.remove('cd-working')}}
}
function detailAction(){
 const section=$('#media-work-detail-section');
 if(!section)return;
 const insert=()=>{
 const row=$('.md-work-detail-actions',section);
 if(!row||!$('[data-md-action="monitor"]',row)||$('.cd-direct',row))return;
 const b=document.createElement('button');b.type='button';b.className='md-btn cd-direct';b.innerHTML=ico('bell')+' 追更订阅';
 b.onclick=async e=>{
 e.preventDefault();e.stopPropagation();
 const h=$('.md-work-detail-copy h1',section)?.cloneNode(true);
 h?.querySelector('small')?.remove();
 searchTerm=h?.textContent.trim()||'';
 const k=$('[data-md-action="monitor"]',row)?.dataset.itemKey||'';
 searchType=/movie/i.test(k)||/电影/.test($('.md-work-detail-eyebrow',section)?.textContent||'')?'movie':'tv';
 search();
 };
 row.append(b)
 };
 new MutationObserver(insert).observe(section,{childList:true,subtree:true});insert()
}
function mount(o){
 if(!o.navBody||!o.envSections||document.getElementById(id))return;
 ctx=o;
 const nav=document.createElement('div');
 nav.className='nav-item media-discovery-nav-item';nav.dataset.target=id;nav.dataset.title=title;
 nav.innerHTML=`<span class="nav-icon-emoji">${ico('bell')}</span><span class="nav-text">${title}</span>`;
 nav.onclick=()=>o.onNavigate(nav);
 const calendar=$('[data-target="media-calendar-section"]',o.navBody);
 if(calendar)calendar.after(nav);else o.navBody.append(nav);
 host=document.createElement('div');host.id=id;host.className='config-group media-discovery-section';
 host.dataset.title=title;host.dataset.featurePage='media-discovery';
 stage=document.createElement('div');stage.className='cd-scope md-page';host.append(stage);o.envSections.append(host);
 dlg=document.createElement('dialog');dlg.className='cd-scope cd-dialog';dlg.setAttribute('aria-label',title);document.body.append(dlg);
 notice=document.createElement('div');notice.setAttribute('role','status');
 dlg.addEventListener('cancel',e=>{if(working)e.preventDefault()});
 dlg.addEventListener('close',()=>{modalSeq++;confirmAction=null;dlg.replaceChildren()});
 dlg.addEventListener('click',e=>{if(!working&&e.target===dlg){const r=dlg.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dlg.close()}});
 for(const node of [stage,dlg]){
 node.addEventListener('click',click);
 node.addEventListener('error',e=>{if(e.target.tagName==='IMG')e.target.remove()},true);
 node.addEventListener('input',e=>{e.stopPropagation();if(e.target.hasAttribute('data-local')){term=e.target.value;cards()}if(e.target.dataset.draft&&draft){draft.pref=draft.pref||{};if(e.target.dataset.draft==='sharer')draft.pref.sharer=e.target.value.trim();if(e.target.dataset.draft==='keywords')draft.pref.must_contain=e.target.value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)}});
 node.addEventListener('keydown',e=>{e.stopPropagation();if(e.key==='Enter'&&!e.isComposing&&e.target.tagName==='INPUT'){e.preventDefault();if(e.target.hasAttribute('data-search'))void lookup()}})
 }
 detailAction()
}
const baseMount=md.mount,baseActivate=md.activate,basePage=md.isPage;
md.mount=function(o){const result=baseMount.call(this,o);try{mount(o)}catch(e){console.error('追更订阅初始化失败',e)}return result};
md.activate=function(target){
 if(target===id&&stage){
 try{md.deactivate?.();window.MediaInventory?.deactivate?.()}catch{}
 return load()
 }
 ++viewSeq;if(dlg?.open)dlg.close();
 return baseActivate.call(this,target)
};
md.isPage=function(target){return target===id||basePage.call(this,target)};
md.chaseDesk=true;
const ensure=()=>{try{
 if(document.getElementById(id)){const n=document.querySelector('[data-target="'+id+'"]');if(n){n.style.display='';delete n.dataset.userHidden;delete n.dataset.frontendHidden}return true}
 const cal=document.querySelector('[data-target="media-calendar-section"]'),sec=document.getElementById('media-calendar-section');
 if(!cal||!sec||!cal.parentElement||!sec.parentElement)return false;
 mount({navBody:cal.parentElement,envSections:sec.parentElement,onNavigate(nav){document.querySelectorAll('.nav-item').forEach(d=>d.classList.remove('active'));nav.classList.add('active');document.querySelectorAll('.config-group').forEach(g=>g.classList.remove('active'));const t=document.getElementById(id);if(t)t.classList.add('active');md.activate(id)}});
 return !!document.getElementById(id)}catch(e){console.error('chase ensure fail',e);return false}};
let tries=0;const timer=setInterval(()=>{if(ensure()||++tries>60)clearInterval(timer)},500);

})();
