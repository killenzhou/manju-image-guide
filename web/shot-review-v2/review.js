/* 踏星审核页：按镜头分组，版本和草稿独立。 */
const $=id=>document.getElementById(id);
const allRows=window.CK_DATA||[];
const episode=window.CK_EPISODE||'PROJECT';
document.title='踏星｜'+episode+' 审核';
{const h=document.querySelector('h1');if(h)h.textContent='踏星 · '+episode}
const SHOTS=window.CK_SHOTS||{};
const key='TX-'+episode+'-shot-review-v3';
const dims={layout:'构图站位',content:'美术地标',light:'光源明暗',material:'材质色调',effect:'表演特效'};
const dimShort={layout:'构',content:'物',light:'光',material:'质',effect:'效'};
const layers=[['file','成图'],['layout','Layout'],['storyboard','分镜'],['art','美术']];
const repairNew=new Set(), repairMissing=new Set(), repairSubmitted=new Set();
const seenNewKey='TX-seen-new-v1';
const seenNew=(()=>{try{const arr=JSON.parse(localStorage.getItem(seenNewKey)||'[]');return new Set(Array.isArray(arr)?arr:[])}catch{return new Set()}})();
let pendingSeenOnLeave=null;
const statusCls=s=>s==='通过'?'ok':s==='待确认'?'todo':'bad';

const groups=new Map();
const expanded=new Set();
const stamp=r=>r.created||'';
const byVersion=(a,b)=>Number(b.primary)-Number(a.primary)||Number(a.temporary)-Number(b.temporary)||b.order-a.order||stamp(b).localeCompare(stamp(a))||a.id.localeCompare(b.id);
for(const r of allRows){if(!groups.has(r.shot))groups.set(r.shot,[]);groups.get(r.shot).push(r)}
for(const list of groups.values())list.sort(byVersion);
const rows=[...groups.keys()].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})).flatMap(k=>groups.get(k));
const pathOf=r=>String(r.path||'').replaceAll(String.fromCharCode(92),'/');
const byPath=new Map(rows.map(r=>[pathOf(r),r]));
const isUnseenNew=r=>Boolean(r&&(r.repairOutput||repairNew.has(pathOf(r)))&&!seenNew.has(r.key));
function markNewSeen(r){
  if(!r||!(r.repairOutput||repairNew.has(pathOf(r)))||seenNew.has(r.key))return false;
  seenNew.add(r.key);
  try{localStorage.setItem(seenNewKey,JSON.stringify([...seenNew].slice(-600)))}catch{}
  return true;
}
const stateOf=r=>{
 const s=db[r.key]?.status||'待确认';
 if(s==='通过')return {text:s,cls:'ok'};
 if(s!=='待确认'||repairMissing.has(r.key))return {text:'待返修',cls:'bad'};
 return isUnseenNew(r)?{text:'新版待审',cls:'new'}:{text:s,cls:'todo'};
};
const primary=r=>groups.get(r.shot)?.[0]===r;
const isMarkedNew=r=>r?.group==='本轮新版';
const hasMarkedNew=r=>groups.get(r.shot)?.some(isMarkedNew);
function hop(step){
  if(!row()||window.txNavigationLocked?.())return;
  const main=rows.filter(primary);
  const j=main.findIndex(x=>x.shot===row().shot)+step;
  if(!main[j])return;
  const i=rows.indexOf(main[j]);
  ov.style.display!=='none'?setCurrent(i):goto(i,'file');
}
const shotOf=r=>({shot:(r.reviewShot||r.shot).replace(/^ep/i,'Ep'),name:r.note||''});
const compareTargets=new Map();
const compareOf=r=>compareTargets.get(r.key)||groups.get(r.shot).find(v=>v.file===r.previous&&v!==r)||groups.get(r.shot).find(v=>v!==r);
const esc=t=>String(t??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

const blank=()=>({basis:'',checks:{},feedback:'',evidence:'',marks:{},status:'待确认'});
const eligible=s=>['matched','none'].includes(s.basis)&&Boolean((s.evidence||'').trim())&&Object.keys(dims).every(k=>['ok','exception'].includes(s.checks[k]));
const record=(row,s)=>({...s,id:row.id,key:row.key,sessions:row.sessions||[],shot:shotOf(row).shot,version:row.version,sha256:row.sha256,source:row.source,t:row.t,file:row.file,artSource:row.artSource});
let db={};
try{db=JSON.parse(localStorage.getItem(key)||'{}')||{}}catch{}
// Carry existing per-scene drafts into the unified CK board.
const scopeDrafts=new Map();
for(const r of rows){
 const scope=r.legacyScope||r.scope;
 if(scope&&scope!==episode&&!r.archivedScope){
   try{
     if(!scopeDrafts.has(scope))scopeDrafts.set(scope,JSON.parse(localStorage.getItem('TX-'+scope+'-shot-review-v3')||'{}'));
     const old=scopeDrafts.get(scope);
     if(old?.[r.key]&&!db[r.key])db[r.key]=old[r.key];
   }catch{}
 }
}
// Preserve archived notes saved under the original scope, without moving the originals.
for(const r of rows){
  if(!r.archivedScope||db[r.key])continue;
  try{
    const old=JSON.parse(localStorage.getItem('TX-'+r.archivedScope+'-shot-review-v3')||'{}');
    if(old?.[r.key])db[r.key]=old[r.key];
  }catch{}
}
/* 预载已归档审批记录（版本+哈希校验，本地草稿优先） */
try{
  const arch=window.CK_ARCHIVED;
  const recs=Array.isArray(arch)?arch:(arch?.records||[]);
  for(const rec of recs){
    const cur=rows.find(v=>(rec.key?v.key===rec.key:v.id===rec.id)&&v.version===rec.version&&v.sha256===rec.sha256);
    if(!cur||cur.version!==rec.version||cur.sha256!==rec.sha256||db[cur.key])continue;
    const s={...blank(),...rec};if(s.status==='通过'&&!eligible(s)&&!s.approvalSource)s.status='待确认';
    db[cur.key]=s;
  }
}catch{}
for(const r of rows){
  if(r.decision&&(!db[r.key]?.at||r.decision.at>=db[r.key].at))
    db[r.key]={...blank(),...db[r.key],...r.decision};
}
let idx=0,layer='file',mode='pen',stroke=null;
let cmp=false,cmpSource='layout',cmpPct=50,z=1,tx=0,ty=0,pan=null,filter=new URLSearchParams(location.search).get('view')==='new'&&rows.some(isMarkedNew)?'markedNew':'all';

const row=()=>rows[idx];
const st=r=>db[r.key]??=blank();
const production=r=>r.qa?.version===r.version&&r.qa?.sha256===r.sha256&&eligible(r.qa)?r.qa:null;
const approved=r=>st(r).status==='通过'||Boolean(st(r).approvalSource);
const ready=(s,r)=>Boolean(r.file)&&!r.archived;
const certify=(s,r)=>{const q=production(r);if(!q||eligible(s))return s;return {...s,basis:q.basis,checks:{...q.checks},evidence:q.evidence}};
const save=()=>{try{
 localStorage.setItem(key,JSON.stringify(db));
 const scopes=new Map();
 for(const r of rows){
  if(!r.scope||r.scope===episode||r.archived||!db[r.key])continue;
  if(!scopes.has(r.scope))scopes.set(r.scope,JSON.parse(localStorage.getItem('TX-'+r.scope+'-shot-review-v3')||'{}'));
  scopes.get(r.scope)[r.key]=db[r.key];
 }
 for(const [scope,data] of scopes)localStorage.setItem('TX-'+scope+'-shot-review-v3',JSON.stringify(data));
}catch{}};
const marks=()=>st(row()).marks[layer]??=[];

/* ── 进度 + 胶片条 ── */
const thumbnail=url=>url?.startsWith('/media/')?'/thumb/'+url.slice(7):url;
const film=$('film');
const thumbs=[];
const hasDraftFeedback=r=>{
  const s=db[r.key];
  if(!s)return Boolean(r.sessions?.length);
  if((s.feedback||'').trim())return true;
  if(Object.values(s.marks||{}).some(v=>Array.isArray(v)&&v.length))return true;
  return Boolean(r.sessions?.length);
};
const isUnsentRepair=r=>!r.archived&&(db[r.key]?.status||'待确认')!=='通过'&&hasDraftFeedback(r)&&!r.repairSubmitted&&!repairSubmitted.has(r.key);
function buildFilmstrip(){
  thumbs.length=0;
  film.replaceChildren();
  rows.forEach((r,i)=>{
    const t=document.createElement('div');t.className='thumb';t.title=r.id+' · '+shotOf(r).name;
    t.innerHTML='<img loading="lazy" alt=""><span class="thumb-flag" hidden></span><div class="lab"><span></span><i class="dot todo"></i></div>';
    t.querySelector('img').src=thumbnail(r.file);t.querySelector('.lab span').textContent=shotOf(r).shot+' · '+r.version;
    t.onclick=()=>goto(i,'file');film.append(t);thumbs.push(t);
  });
}
buildFilmstrip();
function counts(){let ok=0,bad=0,todo=0;for(const r of rows.filter(primary)){const {cls}=stateOf(r);cls==='ok'?ok++:cls==='bad'?bad++:todo++}return{ok,bad,todo}}
function filmSync(){
  const c=counts();
  rows.forEach((r,i)=>{
    const el=thumbs[i];if(!el)return;
    const stInfo=stateOf(r), unsent=isUnsentRepair(r), isNew=!unsent&&stInfo.cls==='new';
    el.querySelector('.dot').className='dot '+stInfo.cls;
    el.classList.toggle('cur',i===idx);
    el.classList.toggle('thumb-new',isNew);
    el.classList.toggle('thumb-unsent',unsent);
    const flag=el.querySelector('.thumb-flag');
    if(flag){flag.hidden=!isNew&&!unsent;flag.textContent=unsent?'待发':isNew?'新图':''}
    el.hidden=!primary(r)&&i!==idx;
  });
  $('pg-ok').textContent=c.ok;$('pg-bad').textContent=c.bad;$('pg-todo').textContent=c.todo;
  const fc=$('ov-filter');if(fc)for(const[k,v]of[['all',groups.size],['todo',c.todo],['ok',c.ok],['bad',c.bad],['markedNew',rows.filter(isMarkedNew).length]]){const b=fc.querySelector('[data-f="'+k+'"] b');if(b)b.textContent=v}
  window.txLightboxSync?.();
  thumbs[idx]?.scrollIntoView({block:'nearest',inline:'nearest'});
}
window.txFilmSync=filmSync;

/* ── 图层页签 + 对比 ── */
const tabsEl=$('tabs');
const tabs=layers.map(([f,label])=>{
  const t=document.createElement('button');t.className='tab';
  t.innerHTML='<img alt=""><span>'+label+'</span>';
  t.dataset.f=f;t.onclick=()=>{if(cmp)return;layer=f;tabSync();img()};tabsEl.insertBefore(t,$('cmpBtn'));return t;
});
function tabSync(){
  const r=row();
  for(const t of tabs){const f=t.dataset.f,has=Boolean(r[f]);
    t.classList.toggle('active',!cmp&&f===layer);t.classList.toggle('no-img',!has);t.disabled=!has||cmp;
    if(has)t.querySelector('img').src=r[f];else t.querySelector('img').removeAttribute('src')}
  if(!row()[layer])layer='file';
}

/* ── 看图：缩放 / 平移 / 对比杆 / 批注 ── */
const viewer=$('viewer'),frame=$('frame'),cv=$('canvas'),pic=$('annotImage'),cmpImg=$('cmpImg'),cmpBar=$('cmpBar');
function applyView(){frame.style.transform='translate('+tx+'px,'+ty+'px) scale('+z+')';cv.classList.toggle('off',cmp||z>1);$('zoomhint').hidden=z===1||cmp}
function syncCmp(){cmpImg.hidden=!cmp;cmpBar.hidden=!cmp;$('cmpTagL').hidden=!cmp;$('cmpTagR').hidden=!cmp;
  if(cmp){cmpImg.src=(cmpSource==='previous'?compareOf(row())?.file:row().layout)||row().file;setCmp(cmpPct)}
  $('cmpTagL').textContent=cmpSource==='previous'?(compareOf(row())?.version||'历史版本'):'Layout';
  $('cmpTagR').textContent=row().group||'本版';applyView();tabSync();
  $('cmpBtn').classList.toggle('active',cmp&&cmpSource==='layout');$('prevCmpBtn').classList.toggle('active',cmp&&cmpSource==='previous')}
function setCmp(p){cmpPct=Math.max(2,Math.min(98,p));cmpImg.style.clipPath='inset(0 '+(100-cmpPct)+'% 0 0)';cmpBar.style.left=cmpPct+'%'}
function draw(){
  const box=cv.getBoundingClientRect();if(!box.width||!box.height)return;
  const scale=window.devicePixelRatio||1;
  cv.width=Math.round(box.width*scale);cv.height=Math.round(box.height*scale);
  const c=cv.getContext('2d'),w=cv.width,h=cv.height;
  for(const m of st(row()).marks[layer]||[]){
    c.strokeStyle=m.color;c.fillStyle=m.color;c.lineWidth=3*scale;c.lineJoin='round';c.lineCap='round';
    if(m.type==='pin'){c.beginPath();c.arc(m.x*w,m.y*h,12*scale,0,Math.PI*2);c.fill();c.fillStyle='#111';c.font='bold '+13*scale+'px system-ui';c.textAlign='center';c.textBaseline='middle';c.fillText(m.n,m.x*w,m.y*h)}
    else{c.beginPath();m.points.forEach(([x,y],i)=>i?c.lineTo(x*w,y*h):c.moveTo(x*w,y*h));c.stroke()}
  }
}
function img(){const r=row();pic.src=r[layer]||r.file;window.txGradeSync?.();if(cmp)cmpImg.src=(cmpSource==='previous'?compareOf(r)?.file:r.layout)||r.file}
pic.onload=draw;new ResizeObserver(draw).observe(pic);
pic.onclick=()=>{
  if(pendingSeenOnLeave){markNewSeen(pendingSeenOnLeave);pendingSeenOnLeave=null;refresh();applyFilter()}
  if(!cmp)window.open(pic.src,'_blank');
};
let navLock=0;
function wheelNav(d){const n=Date.now();if(n-navLock<180)return;navLock=n;
  const step=d>0?1:-1;
  hop(step)}
viewer.addEventListener('wheel',e=>{if(cmp||!rows.length||e.target.closest('button,textarea,select,input'))return;e.preventDefault();
  if(e.ctrlKey||e.altKey||e.metaKey||z>1){
    const nz=Math.max(1,Math.min(6,z*(e.deltaY<0?1.15:1/1.15)));
    if(nz===1){tx=ty=0}z=nz;applyView();draw()}
  else wheelNav(e.deltaY)},{passive:false});
film.addEventListener('wheel',e=>{if(!rows.length)return;e.preventDefault();wheelNav(e.deltaY)},{passive:false});
frame.addEventListener('pointerdown',e=>{
  if(!cmp&&z<=1)return;
  e.preventDefault();
  frame.setPointerCapture(e.pointerId);
  if(cmp)pan={cmp:true},moveCmp(e);
  else{pan={x:e.clientX-tx,y:e.clientY-ty};viewer.classList.add('panning')}
});
frame.addEventListener('dragstart',e=>e.preventDefault());
frame.addEventListener('pointermove',e=>{
  if(!pan)return;
  if(pan.cmp)moveCmp(e);
  else{tx=e.clientX-pan.x;ty=e.clientY-pan.y;applyView()}
});
frame.addEventListener('pointerup',frame.onpointercancel=()=>{pan=null;viewer.classList.remove('panning')});
function moveCmp(e){const b=frame.getBoundingClientRect();setCmp((e.clientX-b.left)/b.width*100)}
const toggleCompare=which=>{cmp=!cmp||cmpSource!==which;cmpSource=which;
 if(cmp){z=1;tx=ty=0;layer='file';img()}syncCmp()};
$('cmpBtn').onclick=()=>toggleCompare('layout');
$('prevCmpBtn').onclick=()=>toggleCompare('previous');
const pt=e=>{const b=cv.getBoundingClientRect();return[Math.max(0,Math.min(1,(e.clientX-b.left)/b.width)),Math.max(0,Math.min(1,(e.clientY-b.top)/b.height))]};
cv.onpointerdown=e=>{if(e.button!==0||cmp||z>1)return;const[x,y]=pt(e);cv.setPointerCapture(e.pointerId);
  if(mode==='pin'){marks().push({type:'pin',...window.txMarkTime?.(),x,y,n:1+marks().filter(m=>m.type==='pin').reduce((n,m)=>Math.max(n,m.n),0),color:$('color').value});changed(row())}
  else{stroke={type:'pen',...window.txMarkTime?.(),points:[[x,y],[x+.001,y]],color:$('color').value};marks().push(stroke)}draw()};
cv.onpointermove=e=>{if(stroke){stroke.points.push(pt(e));draw()}};
cv.onpointerup=cv.onpointercancel=()=>{if(stroke){const end=window.txMarkTime?.();if(end?.session===stroke.session&&end?.session)stroke.endMs=end.ms;stroke=null;changed(row())}};
$('undo').onclick=()=>{if(marks().length){marks().pop();changed(row());draw()}};
$('clear').onclick=()=>{if(marks().length&&confirm('清空当前图层批注？')){st(row()).marks[layer]=[];changed(row());draw()}};
for(const m of['pen','pin'])$(m).onclick=()=>{mode=m;$('pen').classList.toggle('active',m==='pen');$('pin').classList.toggle('active',m==='pin')};
$('pen').classList.add('active');

/* ── 行内审核控件（大图区与紧凑行共用） ── */
let ctlPaints=rows.map(()=>[]);
function mkCtl(r,i,big){
  const ctl=document.createElement('div');ctl.className='ov-ctl'+(big?' big':'');
  ctl.innerHTML='<div class="brow"><span class="st todo">待确认</span><span style="font-size:10px;color:var(--dim)">'+(r.hold?'有预审提示':'')+'</span></div>'
    +'<textarea class="fb" placeholder="修改意见…"></textarea>'
    +'<select class="bs"><option value="">设计：待核对</option><option value="matched">设计：已核适用</option><option value="none">设计：无适用</option></select>'
    +'<div class="dimrow"></div>'
    +'<input type="text" class="evi" placeholder="核对依据…">'
    +'<div class="btnrow"><button class="okbtn">通过</button><button class="revbtn">退回并返修</button><button class="queuebtn">加入待返修</button></div>';
  const dr=ctl.querySelector('.dimrow'),chips={};
  for(const k of Object.keys(dims)){
    const ch=document.createElement('button');ch.className='dimchip';ch.textContent=dimShort[k];ch.title=dims[k]+'（点击切换 待复核→符合→偏差→偏离）';
    ch.onclick=()=>{const s=st(r),seq=['','ok','fail','exception'];s.checks[k]=seq[(seq.indexOf(s.checks[k]||'')+1)%4];edit(r,i)};
    dr.append(ch);chips[k]=ch}
  const s=st(r);
  const fb=ctl.querySelector('.fb'),bs=ctl.querySelector('.bs'),evi=ctl.querySelector('.evi');
  fb.value=s.feedback||'';bs.value=s.basis||'';evi.value=s.evidence||'';
  fb.oninput=()=>{st(r).feedback=fb.value;edit(r,i)};
  bs.onchange=()=>{st(r).basis=bs.value;edit(r,i)};
  evi.oninput=()=>{st(r).evidence=evi.value;edit(r,i)};
  ctl.querySelector('.okbtn').onclick=()=>decide('通过',i);
  ctl.querySelector('.revbtn').onclick=()=>window.txRepair?.(r,false);
  const queueBtn=ctl.querySelector('.queuebtn');queueBtn.onclick=()=>window.txRepair?.(r,true);
  const stEl=ctl.querySelector('.st'),okB=ctl.querySelector('.okbtn'),revB=ctl.querySelector('.revbtn');
  ctlPaints[i].push(()=>{
    const s=st(r),cls=statusCls(s.status);
    stEl.textContent=s.status;stEl.className='st '+cls;
    okB.disabled=!ready(s,r);
    queueBtn.disabled=revB.disabled=Boolean(r.archived)||window.txRenderRouteReady?.()===false||!(s.feedback||'').trim()&&!Object.values(s.marks).some(v=>v.length)&&!r.sessions?.length&&!window.txHasSelectedQA?.(r);
    for(const k of Object.keys(dims))chips[k].className='dimchip '+(s.checks[k]||'');
    if(document.activeElement!==fb&&fb.value!==(s.feedback||''))fb.value=s.feedback||'';
  });
  return ctl;
}
function paintRow(i){for(const f of ctlPaints[i])f()}

/* ── 对照板：全部镜头等大同格式行 ── */
const ov=$('overview'),ovbtn=$('ovbtn');
const idDots=[];
function imgCell(r,i,f){
  const c=document.createElement('div');c.dataset.shot=i;c.dataset.layer=f;
  if(r[f]){
    c.className='ov-cell';
    c.innerHTML='<img loading="lazy" src="'+esc(thumbnail(r[f]))+'" data-original="'+esc(r[f])+'" alt=""><span class="tag">'+esc(shotOf(r).shot)+' · '+({'file':'成图',layout:'Layout',storyboard:'分镜',art:'美术'}[f])+'</span>';
    if(f==='file'&&isMarkedNew(r)){const tag=document.createElement('span');tag.className='tx-new-review-badge tx-new-image';tag.textContent='本轮新版';c.append(tag);}
    if(f==='art'&&Array.isArray(r.size)&&r.size[0]>0&&r.size[1]>0)c.style.aspectRatio=r.size[0]+' / '+r.size[1];
    c.onclick=()=>goto(i,f);
  }
  else{c.className='ov-cell empty';c.textContent=f==='art'?'无设计图':'待补'}
  return c;
}
function buildOv(){
  ov.innerHTML='';idDots.length=0;ctlPaints.forEach(a=>a.length=0);
  const fc=document.createElement('div');fc.className='ov-filter';fc.id='ov-filter';
  for(const[k,t]of[['all','全部'],...(rows.some(isMarkedNew)?[['markedNew','本轮新版']]:[]),['todo','待确认'],['ok','通过'],['bad','退回']]){
    const b=document.createElement('button');b.className='fchip'+(k===filter?' active':'');b.dataset.f=k;
    b.innerHTML=t+' <b>0</b>';b.onclick=()=>{filter=k;applyFilter()};
    fc.append(b)}
  ov.append(fc);
  const table=document.createElement('div');table.className='ov-table';
  table.insertAdjacentHTML('beforeend','<div class="ov-head">镜头号</div><div class="ov-head">成图</div><div class="ov-head">Layout</div><div class="ov-head">分镜</div><div class="ov-head">美术设计</div><div class="ov-head">审核</div>');
  const wraps=rows.map(()=>[]);
  rows.forEach((r,i)=>{
    const sh=shotOf(r);
    const idc=document.createElement('div');idc.className='ov-id';idc.dataset.shot=i;
    idc.innerHTML='<b>'+esc(sh.shot)+'</b><span class="sname">'+esc(sh.name)+'</span><span class="cand">'+esc(r.version+(r.temporary?' · 临时':!primary(r)?' · 历史':''))+'</span><i class="dot todo"></i>';
    if(primary(r)&&groups.get(r.shot).length>1){
      const more=document.createElement('button');more.className='version-toggle';
      more.textContent='展开 '+groups.get(r.shot).length+' 个版本';
      more.onclick=e=>{e.stopPropagation();if(expanded.delete(r.shot))more.textContent='展开 '+groups.get(r.shot).length+' 个版本';else {expanded.add(r.shot);more.textContent='收起历史'}applyFilter()};
      idc.append(more);
    }
    if(isMarkedNew(r)||(primary(r)&&hasMarkedNew(r))){const tag=document.createElement('span');tag.className='tx-new-review-badge';tag.textContent=isMarkedNew(r)?'本轮新版':'有新版';idc.append(tag);}
    if(!primary(r))idc.classList.add('history-row');
    idc.onclick=()=>goto(i,'file');table.append(idc);wraps[i].push(idc);
    idDots[i]=idc.querySelector('.dot');
    let fileImg=null,artCell=null;
    for(const[f]of layers){
      const c=imgCell(r,i,f);table.append(c);wraps[i].push(c);
      if(f==='file')fileImg=c.querySelector('img');
      if(f==='art'&&r.art)artCell=c;
    }
    if(fileImg&&artCell&&!artCell.style.aspectRatio){
      const syncAr=()=>{if(fileImg.naturalWidth>0&&fileImg.naturalHeight>0)artCell.style.aspectRatio=fileImg.naturalWidth+' / '+fileImg.naturalHeight};
      if(fileImg.complete)syncAr();
      else fileImg.addEventListener('load',syncAr,{once:true});
    }
    const ctl=mkCtl(r,i,false);ctl.dataset.shot=i;table.append(ctl);wraps[i].push(ctl);
    paintRow(i);
  });
  ov.append(table);
  ov._wraps=wraps;
  applyFilter();filmSync();
}
function setCurrent(i){
  idx=Math.max(0,Math.min(rows.length-1,i));
  filmSync();applyFilter();
  (ov._wraps?.[idx]?.[0])?.scrollIntoView({block:'center',behavior:'smooth'});
}
function applyFilter(){
  for(const b of ov.querySelectorAll('.fchip'))b.classList.toggle('active',b.dataset.f===filter);
  (ov._wraps||[]).forEach((wrap,i)=>{
    const r=rows[i], {cls}=stateOf(r);
    const vis=filter==='markedNew'?isMarkedNew(r):(primary(r)||expanded.has(r.shot))&&(filter==='all'||(filter==='todo'&&cls==='new')||filter===cls);
    if(idDots[i]){idDots[i].className='dot '+cls;idDots[i].title=stateOf(r).text}
    for(const c of wrap)c.classList.toggle('cellhide',!vis);
  });
}
function ovToggle(on){
  if(on&&window.txNavigationLocked?.())return;
  if(on&&pendingSeenOnLeave){markNewSeen(pendingSeenOnLeave);pendingSeenOnLeave=null}
  ov.style.display=on?'':'none';ovbtn.classList.toggle('active',on);
  ovbtn.textContent=on?'✕ 返回单图':'⊞ 全部对照';
  document.body.classList.toggle('board',on);
  if(on){if(!ov._wraps)buildOv();applyFilter();filmSync();window.txBoardOpened?.()}
}
function goto(i,f){if(window.txNavigationLocked?.()&&i!==idx)return;ovToggle(false);layer=rows[i][f]?f:'file';show(i)}
ovbtn.onclick=()=>ovToggle(ov.style.display==='none');

/* ── 细节面板 ── */
const dimBox=$('dimchecks');
for(const[k,label]of Object.entries(dims)){
  const l=document.createElement('label');l.textContent=label+'等一致性';
  const el=document.createElement('select');el.dataset.dim=k;
  for(const[v,t]of[['','待复核'],['ok','符合'],['fail','偏差待修'],['exception','已说明并接受偏离']])el.add(new Option(t,v));
  el.onchange=()=>{st(row()).checks[k]=el.value;edit(row(),idx)};l.append(el);dimBox.append(l);
}
const dimSel=k=>dimBox.querySelector('[data-dim="'+k+'"]');
for(const k of['basis','feedback','evidence'])$(k).oninput=()=>{st(row())[k]=$(k).value;edit(row(),idx)};
function changed(r){edit(r,rows.indexOf(r));window.txMarksChanged?.(r)}
const chipWords=['构图偏差','光源/明暗','材质/色调','特效阶段','多余元素','人物/姿态','地标不对','保留此项'];
for(const w of chipWords){const b=document.createElement('button');b.textContent=w;b.onclick=()=>{const t=$('feedback');t.value=(t.value?t.value+'；':'')+w;t.dispatchEvent(new Event('input'))};$('chips').append(b)}
function edit(r,i,reset=true){
  if(pendingSeenOnLeave&&r?.key===pendingSeenOnLeave.key){markNewSeen(pendingSeenOnLeave);pendingSeenOnLeave=null}
  const s=st(r);
  if(reset){s.status='待确认';delete s.at;delete s.approvalSource}
  save();paintRow(i);if(i===idx)refresh();filmSync();
}
function refresh(){
  const r=row();if(!r)return;const s=st(r);
  const {cls,text}=stateOf(r);
  const b=$('badge');b.textContent=text;b.className='badge '+cls;
  const g=$('gate');
  if(r.archived){g.hidden=false;g.textContent='归档版本，仅供查阅。';g.className='gate'}
  else if(r.hold){g.hidden=false;g.textContent='预审提示：'+r.hold;g.className='gate'}
  else{g.hidden=true;g.textContent=''}
  $('approve').disabled=!ready(s,r);
  $('queueRepair').disabled=$('revise').disabled=Boolean(r.archived)||!(s.feedback||'').trim()&&!Object.values(s.marks).some(v=>v.length)&&!r.sessions?.length&&!window.txHasSelectedQA?.(r);
  filmSync();
}
function show(i,opts={}){
  if(!rows.length)return;
  if(window.txNavigationLocked?.()&&i!==idx)return;
  if(ov.style.display!=='none')ovToggle(false);
  const nextIdx=Math.max(0,Math.min(rows.length-1,i));
  const r=rows[nextIdx];
  if(pendingSeenOnLeave&&pendingSeenOnLeave.key!==r.key){
    markNewSeen(pendingSeenOnLeave);pendingSeenOnLeave=null;
  }
  if(opts.autoSwitch){
    pendingSeenOnLeave=(r.repairOutput||repairNew.has(pathOf(r)))?r:null;
  }else if(!opts.silent){
    markNewSeen(r);
    if(pendingSeenOnLeave?.key===r.key)pendingSeenOnLeave=null;
  }
  idx=nextIdx;const s=certify(st(r),r),sh=shotOf(r);
  $('counter').textContent=sh.shot+' · '+(idx+1)+'/'+rows.length;
  $('sid').textContent=sh.shot+(sh.name?' · '+sh.name:'');
  $('meta').innerHTML='';
  if(isMarkedNew(r)){const tag=document.createElement('span');tag.className='tx-new-review-badge';tag.textContent='本轮新版';$('meta').append(tag);}
  const metaParts=[];
  if(r.version)metaParts.push(r.version);
  if(Array.isArray(r.size)&&r.size.length===2)metaParts.push(r.size[0]+'×'+r.size[1]);
  if(r.source)metaParts.push(r.source);
  if(typeof r.t==='number')metaParts.push(r.t+'s');
  else if(r.t)metaParts.push(String(r.t));
  for(const part of metaParts){const tag=document.createElement('span');tag.className='meta-pill';tag.textContent=part;$('meta').append(tag)}
  $('note').textContent=r.note||'';
  $('note').hidden=!r.note;
  $('holdbar').hidden=!r.hold;if(r.hold)$('holdbar').textContent='预审提示：'+r.hold;
  $('feedback').value=s.feedback||'';$('basis').value=s.basis||'';$('evidence').value=s.evidence||'';
  for(const k of Object.keys(dims))dimSel(k).value=s.checks[k]||'';
  $('prevCmpBtn').disabled=!compareOf(r);
  const hasArt=Boolean(r.art);
  $('art').hidden=!hasArt;if(hasArt)$('art').src=r.art;
  $('artSource').textContent=r.artSource||'暂无经核对的适用设计图';
  $('artNote').textContent=r.artNote||'';
  $('geninfo').innerHTML='<div style="color:var(--dim)">Prompt</div><div style="font-size:11px;color:var(--muted);max-height:120px;overflow:auto">'+esc(r.prompt||'—')+'</div>'
    +'<div style="color:var(--dim);margin-top:6px">Refs</div><div style="font-size:11px;color:var(--muted)">'+esc((r.refs||[]).join('；')||'—')+'</div>'
    +(r.selfCheck?'<div style="color:var(--dim);margin-top:6px">制作自检</div><div style="font-size:11px;color:var(--warn)">'+esc(r.selfCheck)+'</div>':'')
    +'<div style="color:var(--dim);margin-top:6px">候选号 / 校验</div><code>'+esc(r.id)+' · '+esc(r.sha256.slice(0,16))+'…</code>';
  z=1;tx=ty=0;if(cmp){cmp=false;syncCmp()}applyView();tabSync();img();draw();refresh();applyFilter();window.txVersionChanged?.(r);
}
function exportRows(records,name){
  const blob=new Blob([JSON.stringify({schema:1,episode,records},null,2)],{type:'application/json'});
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
}
const deciding=new Set();
async function decide(status,i){
  i=i??idx;const r=rows[i],s=st(r);
  if(window.txNavigationLocked?.()||(status==='通过'&&!ready(s,r)))return;
  if(status!=='通过'||deciding.has(r.key))return;
  deciding.add(r.key);
  try{
    const rsp=await fetch('/decision/'+r.key,{method:'POST',headers:{'X-TX-Token':window.TX_TOKEN},
      body:JSON.stringify(record(r,{...certify(s,r),status}))});
    const saved=await rsp.json();
    if(!rsp.ok)throw Error(saved.error||'保存失败');
    Object.assign(s,saved);save();
  }catch(e){alert('通过未记录：'+e.message);return}
  finally{deciding.delete(r.key)}

  if(pendingSeenOnLeave&&r?.key===pendingSeenOnLeave.key){markNewSeen(pendingSeenOnLeave);pendingSeenOnLeave=null}
  paintRow(i);if(i===idx)refresh();filmSync();applyFilter();
  if(i===idx){$('gate').hidden=false;$('gate').textContent='已记录通过';$('gate').className='gate free'}
  if(ov.style.display!=='none'){
    const n=rows.findIndex((x,j)=>j>i&&primary(x)&&(db[x.key]?.status||'待确认')==='待确认');
    if(n>=0)(ov._wraps[n]?.[0]||$('ov-hero')).scrollIntoView({block:'center',behavior:'smooth'});
  }
}
$('approve').onclick=()=>decide('通过');
$('revise').onclick=()=>window.txRepair?.(row(),false);
$('queueRepair').onclick=()=>window.txRepair?.(row(),true);
$('export').onclick=()=>exportRows(rows.filter(r=>db[r.key]).map(r=>record(r,db[r.key])),episode+'-CK-review.json');
$('nextTodo').onclick=()=>{
  const n=rows.findIndex((r,j)=>j>idx&&primary(r)&&(db[r.key]?.status||'待确认')==='待确认');
  const m=n>=0?n:rows.findIndex(r=>primary(r)&&(db[r.key]?.status||'待确认')==='待确认');
  if(m<0)return;
  if(ov.style.display!=='none'){setCurrent(m);(ov._wraps[m]?.[0]).scrollIntoView({block:'center',behavior:'smooth'})}
  else show(m);
};
$('import').onchange=async e=>{try{
  const f=e.target.files[0];if(!f)return;const x=JSON.parse(await f.text());
  if(x.schema!==1||!Array.isArray(x.records))throw Error('记录格式不匹配');
  let count=0;for(const rec of x.records){
    const cur=rows.find(v=>(rec.key?v.key===rec.key:v.id===rec.id)&&v.version===rec.version&&v.sha256===rec.sha256);if(!cur||cur.version!==rec.version||cur.sha256!==rec.sha256)continue;
    const s={...blank(),...rec};if(s.status==='通过'&&!eligible(s)&&!s.approvalSource)s.status='待确认';db[cur.key]=s;count++}
  if(!count)throw Error('没有匹配当前版本和成图哈希的记录（旧版本候选已不在本页）');
  save();buildOv();show(idx);
}catch(err){alert(err.message)}finally{e.target.value=''}};

/* 键盘 */
addEventListener('keydown',e=>{
  if(!rows.length||document.getElementById('shotLightbox')?.open)return;
  if(e.target.tagName==='TEXTAREA'||e.target.tagName==='INPUT'||e.target.tagName==='SELECT')return;
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();if(ov.style.display==='none'&&marks().length){marks().pop();changed(row());draw()}return}
  if(e.key==='Escape'){
    if(ov.style.display!=='none')return;
    if(cmp){cmp=false;syncCmp();return}
    if(z>1){z=1;tx=ty=0;applyView();draw();return}
    return ovToggle(true);
  }
  const inBoard=ov.style.display!=='none';
  if(e.key==='ArrowLeft')hop(-1);
  else if(e.key==='ArrowRight')hop(1);
  else if(e.key==='g'||e.key==='G'){inBoard?show(idx):ovToggle(true)}
  else if(e.key==='c'||e.key==='C'){if(!inBoard)$('cmpBtn').click()}
  else if(e.key==='n'||e.key==='N')$('nextTodo').click();
  else if(e.key>='1'&&e.key<='4'&&!inBoard&&!cmp){layer=layers[+e.key-1][0];tabSync();img()}
});

window.txSyncCatalog=(freshRows,freshArchived,newlyArrivedFiles)=>{
  if(window.txNavigationLocked?.()||stroke)return false;
  const curRow=row(), curKey=curRow?.key, curShot=curRow?.shot;
  const inBoard=ov.style.display!=='none';
  const isTyping=Boolean(document.activeElement&&['feedback','evidence'].includes(document.activeElement.id));
  const ovScrollTop=ov.scrollTop;

  allRows.splice(0,allRows.length,...(Array.isArray(freshRows)?freshRows:[]));
  if(Array.isArray(freshArchived))window.CK_ARCHIVED=freshArchived;
  groups.clear();
  for(const r of allRows){if(!groups.has(r.shot))groups.set(r.shot,[]);groups.get(r.shot).push(r)}
  for(const list of groups.values())list.sort(byVersion);
  const sorted=[...groups.keys()].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})).flatMap(k=>groups.get(k));
  rows.splice(0,rows.length,...sorted);
  byPath.clear();
  for(const r of rows)byPath.set(pathOf(r),r);
  ctlPaints=rows.map(()=>[]);
  for(const r of rows){
    if(r.decision&&(!db[r.key]?.at||r.decision.at>=db[r.key].at))
      db[r.key]={...blank(),...db[r.key],...r.decision};
  }
  buildFilmstrip();
  if(ov._wraps){buildOv();if(inBoard)ov.scrollTop=ovScrollTop}
  const arrivedRows=newlyArrivedFiles?.size?rows.filter(r=>newlyArrivedFiles.has(pathOf(r))):[];
  if(!rows.length){
    idx=0;filmSync();window.txCatalogUpdated?.(arrivedRows);return true;
  }
  const hit=!inBoard&&!isTyping&&curShot?arrivedRows.find(r=>r.shot===curShot):null;
  if(hit){
    show(rows.indexOf(hit),{autoSwitch:true});
  }else{
    let nextIdx=curKey?rows.findIndex(r=>r.key===curKey):-1;
    if(nextIdx<0&&curShot)nextIdx=rows.findIndex(r=>r.shot===curShot);
    if(nextIdx<0)nextIdx=Math.max(0,Math.min(rows.length-1,idx));
    idx=nextIdx;
    if(!inBoard){
      const r=row();
      if(r){$('prevCmpBtn').disabled=!compareOf(r);refresh();window.txVersionChanged?.(r)}
    }else{
      applyFilter();filmSync();
    }
  }
  window.txCatalogUpdated?.(arrivedRows);
  return true;
};

if(rows.length){const p=new URLSearchParams(location.search);const target=window.TX_SELECTED||p.get('version');const selected=rows.findIndex(r=>r.key===target);if(selected>=0)goto(selected,'file');else{show(0,{silent:true});ovToggle(true)}}
else{ov.textContent='尚无可归档的镜头版本。出图后刷新，或切换集数。';document.body.classList.add('board');$('nextTodo').disabled=true}

