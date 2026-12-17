/* Version controls and local voice feedback; audio never leaves this PC. */
const scopeEl=$('scope');
for(const name of window.TX_SCOPES||[])scopeEl.add(new Option(name,name));
scopeEl.value=episode;
scopeEl.onchange=()=>location.href='/?scope='+encodeURIComponent(scopeEl.value);
$('reload').onclick=()=>{const u=new URL(location);u.searchParams.set('refresh','1');location.href=u};
const api=async(path,data)=>{
  const res=await fetch(path,{method:'POST',headers:{'X-TX-Token':window.TX_TOKEN},body:data});
  const obj=await res.json();
  if(!res.ok)throw Error(obj.error||'操作失败');
  return obj;
};
let fillingEvidence=false;
const evidenceActivity=document.createElement('span');
evidenceActivity.id='evidenceActivity';evidenceActivity.hidden=true;
evidenceActivity.innerHTML='<progress aria-label="Layout 与分镜补全进度"></progress><small role="status"></small>';
$('fillEvidence').after(evidenceActivity);
const evidenceBar=evidenceActivity.querySelector('progress'),evidenceLabel=evidenceActivity.querySelector('small');
function paintEvidenceProgress(done,total,text){
 if(total>0){evidenceBar.max=total;evidenceBar.value=done}
 else{evidenceBar.removeAttribute('value')}
 evidenceLabel.textContent=text;
}
async function fillEvidence(automatic=false){
 const btn=$('fillEvidence');if(fillingEvidence)return;
 fillingEvidence=true;btn.disabled=true;btn.textContent='正在补全本集…';
 evidenceActivity.hidden=false;paintEvidenceProgress(0,0,'正在检查本集资料…');
 let polling=false;
 const timer=setInterval(async()=>{
    if(polling||!fillingEvidence)return;
    polling=true;
    try{
      const r=await fetch('/fill-evidence-progress?scope='+encodeURIComponent(episode));
      const p=await r.json();
      if(fillingEvidence&&p.state==='running'&&Number.isInteger(p.total))
        paintEvidenceProgress(p.done,p.total,'已检查 '+p.done+'/'+p.total+' 项 · 补全 '+p.filled+' · 待补 '+p.missing);
    }catch{}finally{polling=false}
 },300);
 try{
   const result=await api('/fill-evidence',JSON.stringify({scope:episode}));
   for(const r of rows)if(result.updated?.[r.key])Object.assign(r,result.updated[r.key]);
   if(row()&&result.filled){
      if(ov.style.display!=='none')buildOv();
      tabSync();img();
   }
   paintEvidenceProgress(1,1,'已完成 · 补全 '+result.filled+' · 待补 '+result.missing);
   btn.title='本集：补全 '+result.filled+' 项，仍缺 '+result.missing+' 项'+(result.examples.length?' · '+result.examples.join('、'):'');
   if(!automatic)alert(btn.title+'。暂无可核实来源的镜头不会用邻镜替代。');
 }catch(e){btn.title='补全失败：'+e.message;paintEvidenceProgress(1,1,btn.title);if(!automatic)alert(btn.title)}
 finally{clearInterval(timer);fillingEvidence=false;btn.disabled=Boolean(window.txNavigationLocked?.());btn.textContent='补全证据'}
}
$('fillEvidence').onclick=()=>void fillEvidence();
const day=new Intl.DateTimeFormat('zh-CN',{dateStyle:'short',timeStyle:'short',timeZone:'Asia/Shanghai'});
let clip=null,working=false,deleting=false,phoneReady=false;
const hint=text=>{const el=$('voiceHint');el.textContent=text||'';el.hidden=!text};
const voiceBtn=$('voiceStart');
window.txNavigationLocked=()=>Boolean(clip)||working||deleting;
window.txMarkTime=()=>clip?{session:clip.id,ms:Math.max(0,Math.round(performance.now()-clip.start))}:{};
function lock(){
  const on=window.txNavigationLocked();
  for(const id of ['scope','reload','deleteVersion','voiceImport','import','nextTodo','export','exportPur'])$(id).disabled=on;
  $('fillEvidence').disabled=on||fillingEvidence;
  const archived=Boolean(row()?.archived);
  voiceBtn.disabled=archived||working||deleting||clip?.wireless;
  $('phoneRecord').disabled=archived||working||deleting||Boolean(clip&&!clip.wireless)||!phoneReady&&!clip;
  $('promote').disabled=$('prune').disabled=on||archived;
  if(archived)$('deleteVersion').disabled=$('voiceImport').disabled=true;
}
function versionDetails(r){
  const list=$('versionList');list.replaceChildren();
  const groupList=groups.get(r.shot);
  $('promote').hidden=primary(r);
  $('prune').hidden=groupList.length<2;
  for(const other of groupList){
    const line=document.createElement('div');line.className='ver-line';
    const b=document.createElement('button');b.className=other===r?'active':'';
    b.textContent=other.version+' · '+(primary(other)?'主版本':'备用')+(other.temporary?' · 临时':'')+' · '+(db[other.key]?.status||'待确认');
    b.title=day.format(new Date(other.created))+' · '+other.path;
    b.onclick=()=>goto(rows.indexOf(other),'file');line.append(b);
    if(r!==other){
      const c=document.createElement('button');c.textContent='对比';
      c.onclick=()=>{compareTargets.set(r.key,other);if(cmp&&cmpSource==='previous')syncCmp();else $('prevCmpBtn').click()};line.append(c);
    }
    list.append(line);
  }
}
window.txVersionChanged=r=>{
  versionDetails(r);voiceDetails(r);qualityDetails(r);lock();
  const u=new URL(location);u.searchParams.set('scope',episode);u.searchParams.set('version',r.key);
  if(document.body.classList.contains('board'))u.searchParams.delete('version');
  history.replaceState(null,'',u);
};
window.txMarksChanged=r=>{if(!clip)voiceDetails(r)};
window.txBoardOpened=()=>{const u=new URL(location);u.searchParams.delete('version');u.searchParams.delete('newfile');history.replaceState(null,'',u)};
$('deleteVersion').onclick=async()=>{
  const r=row();
  if(!r||window.txNavigationLocked()||!confirm('永久删除此版本的本地成图？此操作无法撤销。\n\n'+r.path+'\n\nLayout、分镜、美术依据和独立的返修记录保留。'))return;
  deleting=true;lock();
  try{
    const result=await api('/delete/'+r.key);
    if(result.warning)alert(result.warning);
    delete db[r.key];save();location.reload();
  }catch(e){alert(e.message)}
  finally{deleting=false;lock()}
};

function qualityOptions(r){
 const items=(r.qualityIssues||[]).map(x=>typeof x==='string'?{text:x,evidence:''}:x);
 if(r.hold&&!items.some(x=>x.text===r.hold))items.unshift({text:r.hold,evidence:r.selfCheck||''});
 return items;
}
function qualityDetails(r){
 const panel=$('qualityPanel'),list=$('qualityList');list.replaceChildren();
 const options=qualityOptions(r);
 panel.hidden=!options.length;
 if(!options.length)return;
 for(const item of options){
  const line=document.createElement('div');line.className='quality-item';
  const title=document.createElement('span');title.textContent=item.text;
  const add=document.createElement('button');add.type='button';add.textContent='+ 加入意见';add.disabled=Boolean(r.archived);
  add.onclick=()=>{
   const field=$('feedback');
   const text='预审参考（以手写返修意见为准）：'+item.text;
   if(!field.value.split('\n').includes(text)){
     field.value=[field.value.trimEnd(),text].filter(Boolean).join('\n');
     field.dispatchEvent(new Event('input',{bubbles:true}));
   }
   field.focus();field.setSelectionRange(field.value.length,field.value.length);
  };
  line.append(title,add);list.append(line);
 }
}
function clockLabel(ms){
  const s=Math.max(0,ms)/1000;
  return Math.floor(s/60)+':'+(s%60).toFixed(1).padStart(4,'0');
}
function playFrom(audio,ms){
  const jump=()=>{audio.currentTime=Math.max(0,ms)/1000;void audio.play().catch(()=>{})};
  if(audio.readyState)jump();else{audio.addEventListener('loadedmetadata',jump,{once:true});audio.load()}
}
function voiceDetails(r){
  const list=$('voiceList');list.replaceChildren();
  for(const session of [...(r.sessions||[])].reverse()){
    const label=document.createElement('label');
    label.textContent=day.format(new Date(session.at))+' · '+(session.kind==='wireless'?'iPhone 录音':session.kind==='record'?'同步录音':'导入录音');
    const audio=document.createElement('audio');audio.controls=true;audio.preload='metadata';audio.src=session.url;
    list.append(label,audio);
    const details=document.createElement('details');details.className='voice-transcript';
    const summary=document.createElement('summary');
    summary.className='sum';summary.textContent='转写与修改意见';
    details.open=Boolean(session.transcript&&session.transcript.status!=='idle');
    const status=document.createElement('div');status.className='hint transcript-status';
    const segments=document.createElement('div');segments.className='transcript-segments';
    const text=document.createElement('textarea');
    text.placeholder='自动转写可在这里修正，也可直接填写修改意见';
    const draft=st(r);draft.voiceNotes??={};
    text.value=draft.voiceNotes[session.id]??session.transcript?.text??'';
    text.oninput=()=>{draft.voiceNotes[session.id]=text.value;save()};
    const retry=document.createElement('button');
    const apply=document.createElement('button');apply.textContent='确认并加入修改意见';
    apply.onclick=()=>{
      const cleaned=text.value.split(/\\r?\\n/).map(x=>x.trim()).filter(Boolean);
      if(!cleaned.length)return;
      const target=$('feedback'), existing=new Set(target.value.split('\\n'));
      const add=cleaned.map(x=>'• '+x).filter(x=>!existing.has(x));
      if(add.length){target.value=[target.value,...add].filter(Boolean).join('\\n');target.dispatchEvent(new Event('input'))}
      status.textContent='已加入当前镜头的修改意见。';
    };
    details.append(summary,status,segments,text,retry,apply);list.append(details);
    const endpoint='/transcript/'+r.key+'/'+session.id;
    function showTranscript(info){
      session.transcript=info;
      if(!details.isConnected)return;
      segments.replaceChildren();
      retry.hidden=['pending','done'].includes(info.status);
      retry.textContent=info.status==='error'?'重试转写':'转写这段录音';
      status.textContent={idle:'这段录音尚未转写。',pending:'FunASR 正在本机转写…',done:'本机转写完成。确认有无听错，再加入修改意见。',
                          error:'转写失败：'+(info.message||'请重试或手填修改意见。')}[info.status]||'';
      if(info.status==='done'&&draft.voiceNotes[session.id]===undefined)text.value=info.text;
      for(const seg of info.segments||[]){
        const b=document.createElement('button');
        b.className='mark-time';b.textContent=clockLabel(seg.start_ms)+' · '+seg.text;
        b.onclick=()=>playFrom(audio,seg.start_ms);segments.append(b);
      }
    }
    async function poll(){
      if(!details.isConnected)return;
      try{
        const r=await fetch(endpoint);if(!r.ok)throw Error('读取转写状态失败');
        const data=await r.json();showTranscript(data);
        if(data.status==='pending')setTimeout(poll,1500);
      }catch(e){
        showTranscript({status:'error',message:e.message});
      }
    }
    retry.onclick=async()=>{
      retry.disabled=true;
      try{const data=await api(endpoint);showTranscript(data);if(data.status==='pending')setTimeout(poll,750)}
      catch(e){showTranscript({status:'error',message:e.message})}
      finally{retry.disabled=false}
    };
    showTranscript(session.transcript||{status:'idle'});
    if(session.transcript?.status==='pending')setTimeout(poll,750);
    const timeline=[];
    for(const [key,title] of layers){
      const marks=st(r).marks[key]||[];
      marks.forEach((m,i)=>{if(m.session===session.id)timeline.push({m,title,key,i})});
    }
    timeline.sort((a,b)=>a.m.ms-b.m.ms).forEach(({m,title,key,i},n)=>{
      const btn=document.createElement('button');btn.className='mark-time';
      btn.textContent=clockLabel(m.ms)+(m.endMs>m.ms?'–'+clockLabel(m.endMs):'')+' · '+title+'圈画 '+(n+1);
      btn.onclick=()=>{
        if(!clip&&!cmp){layer=key;tabSync();img();draw()}
        playFrom(audio,m.ms-(session.lead||0));
      };
      list.append(btn);
    });
  }
}

async function attach(r,blob,ext,id,kind){
  const rec=await api('/audio/'+r.key+'?ext='+encodeURIComponent(ext)+'&id='+id+'&kind='+kind,blob);
  (r.sessions??=[]).push(rec);
  edit(r,rows.indexOf(r));
  voiceDetails(r);
  hint('录音已保存，FunASR 正在自动转写。');
}
const clipID=()=>crypto.randomUUID().replaceAll('-','');
$('voiceImport').onchange=async e=>{
  const f=e.target.files[0];if(!f||window.txNavigationLocked())return;
  working=true;lock();
  try{await attach(row(),f,'.'+f.name.split('.').pop(),clipID(),'import')}
  catch(err){hint('导入失败：'+err.message)}
  finally{working=false;e.target.value='';lock()}
};
voiceBtn.onclick=async()=>{
  if(clip){if(!clip.rec)return;clip.rec.stop();voiceBtn.disabled=true;return}
  if(working)return;
  working=true;lock();
  let stream;
  try{
    if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw Error('当前浏览器未启用录音，请导入协同审阅平台录音');
    stream=await navigator.mediaDevices.getUserMedia({audio:true});
    const rec=new MediaRecorder(stream);
    const session={rec,id:clipID(),start:performance.now(),row:row(),chunks:[]};
    clip=session;
    rec.ondataavailable=e=>{if(e.data.size)session.chunks.push(e.data)};
    rec.onerror=e=>{hint('收音中断：'+(e.error?.message||'设备不可用'))};
    rec.onstop=async()=>{
      stream.getTracks().forEach(track=>track.stop());
      clip=null;working=true;lock();
      voiceBtn.textContent='电脑录音';
      try{
        const mime=rec.mimeType||'audio/webm';
        const ext=mime.includes('mp4')?'.mp4':mime.includes('ogg')?'.ogg':'.webm';
        await attach(session.row,new Blob(session.chunks,{type:mime}),ext,session.id,'record');
      }catch(err){hint('保存录音失败：'+err.message)}
      finally{working=false;lock()}
    };
    rec.start();
    voiceBtn.textContent='结束并保存';
    hint('正在收音 · 保持在当前版本，直接在画面上圈画。');
  }catch(err){clip=null;stream?.getTracks().forEach(track=>track.stop());hint('麦克风未连接：'+err.message)}
  finally{working=false;lock()}
};
addEventListener('beforeunload',e=>{
  if(clip||working){e.preventDefault();e.returnValue=''}
});
if(rows.length){versionDetails(row());voiceDetails(row());qualityDetails(row())}

$('promote').onclick=async()=>{
  const r=row();if(!r||window.txNavigationLocked())return;
  try{await api('/promote/'+r.key);location.reload()}catch(e){alert(e.message)}
};
$('prune').onclick=async()=>{
  const r=row();if(!r||window.txNavigationLocked())return;
  const head=groups.get(r.shot)[0];
  const rest=groups.get(r.shot).filter(x=>x!==head);
  if(!rest.length||!confirm('保留主版本 '+head.version+'，永久删除本镜 '+rest.length+' 个备用版？\n\n'+rest.map(x=>x.path).join('\n')))return;
  deleting=true;lock();
  try{
    const res=await api('/prune/'+head.key,JSON.stringify(rest.map(x=>x.key)));
    for(const k of res.deleted)delete db[k];
    save();if(res.warning)alert('部分文件未删除：'+res.warning);
    const u=new URL(location);u.searchParams.set('version',head.key);location.href=u;
  }catch(e){alert(e.message)}finally{deleting=false;lock()}
};

const readLocal=(name,fallback)=>{
  try{return JSON.parse(localStorage.getItem(key+name))||fallback}catch{return fallback}
};
const putLocal=(name,data)=>{try{localStorage.setItem(key+name,JSON.stringify(data))}catch{}};
let pending=readLocal('-queued',{}), jobs=readLocal('-jobs',[]);
let sending=false;
const batch=$('batchRepair');
const notice=t=>{const el=$('repairNotice');el.textContent=t||'';el.hidden=!t};
const pendingRows=()=>Object.values(pending).map(k=>rows.find(r=>r.key===k)).filter(Boolean);
function paintQueue(){
  const n=pendingRows().length;
  batch.textContent='批量返修 · '+n;batch.disabled=!n||sending||!renderRouteReady();
}
const setReturned=r=>{
  const s=st(r);s.status='退回修改';s.at=new Date().toISOString();delete s.approvalSource;save();
  paintRow(rows.indexOf(r));filmSync();applyFilter();if(r===row())refresh();
};
const renderPlatform=$('renderPlatform'),renderModel=$('renderModel'),renderHint=$('renderRouteHint');
const renderRoutes=window.TX_RENDER_ROUTES||{},modelLabels=window.TX_RENDER_LABELS||{};
for(const [id,route] of Object.entries(renderRoutes))
 renderPlatform.add(new Option(route.label+(route.enabled?'':' · 待接入'),id));
const plannerOptions=window.TX_PLANNER||{},plannerBackend=$('plannerBackend'),plannerModel=$('plannerModel'),plannerEffort=$('plannerEffort');
const plannerBackends=plannerOptions.backends||{proxy:'Antigravity Proxy (API)',codex:'Codex CLI (本机备用)'};
for(const [value,label] of Object.entries(plannerBackends))plannerBackend.add(new Option(label,value));
for(const [value,label] of Object.entries(plannerOptions.efforts||{}))plannerEffort.add(new Option(label,value));
plannerBackend.value=plannerOptions.default?.backend||'proxy';
plannerEffort.value=plannerOptions.default?.effort||'';

let proxyConfig=Object.assign({base_url:'http://127.0.0.1:8045',has_api_key:false,api_key_preview:'',planner_model:'',image_model:'',image_size:'2K',models_cache:[],image_models:[],defaults:{}},window.TX_PROXY_CONFIG||{});
let proxyClearKeyFlag=false;
const proxyConfigBtn=$('proxyConfigBtn'), proxySummaryCard=$('proxySummaryCard');

const proxyDialog=document.createElement('dialog');
proxyDialog.id='proxyDialog';proxyDialog.setAttribute('aria-labelledby','proxyDialogTitle');
proxyDialog.innerHTML=`<div class="proxy-head"><div><strong id="proxyDialogTitle">Antigravity Tools API 代理设置</strong><small>配置 API Proxy 监听地址、鉴权 Key，并从 /v1/models 拉取可用模型</small></div><button type="button" id="proxyCloseBtn">关闭 · Esc</button></div>
<div class="proxy-body">
  <label><span>代理地址 (API Proxy URL)</span><input id="proxyBaseUrl" type="text" placeholder="http://127.0.0.1:8045"></label>
  <label><span>API Key (Header 鉴权)</span><div class="proxy-key-row"><input id="proxyApiKey" type="password" placeholder="输入新的 API Key，留空则保留已保存密钥"><button type="button" id="proxyClearKeyBtn">清空密钥</button></div><small id="proxyKeyState" class="proxy-note"></small></label>
  <div class="proxy-fetch-row"><button type="button" id="proxyFetchBtn">测试连接并拉取 /v1/models</button><small id="proxyFetchStatus" class="proxy-note"></small></div>
  <label><span>默认整理模型（看图写提示词）</span><select id="proxyPlannerSelect"></select><input id="proxyPlannerManual" type="text" placeholder="可直接手动输入模型名，例如 gemini-2.5-pro / claude-sonnet-4-5"></label>
  <label><span>默认代理出图模型（Antigravity Proxy 路线）</span><select id="proxyImageSelect"></select><input id="proxyImageManual" type="text" placeholder="可直接手动输入图像模型名，例如 gemini-3-pro-image"></label>
  <label><span>代理出图请求分辨率（Gemini imageSize）</span><select id="proxyImageSize"><option value="2K">2K（默认推荐 · 兼顾画质与配额，交付仍等比输出 3840px PNG）</option><option value="4K">4K（原生高精请求 · 耗时和算力配额消耗更高）</option><option value="1K">1K（快速预览）</option><option value="auto">auto（不指定，由代理/模型默认决定）</option></select></label>
  <div class="proxy-quota-note">配额提示：Antigravity 代理按添加的 Google 账号池自动调度，图像生成与文本对话共享算力配额（Pro/Ultra 每 5 小时滚动刷新，免费版按周刷新），没有固定的“每天多少张”上限；多加账号可扩容。</div>
</div>
<div class="proxy-foot"><small id="proxySaveStatus" class="proxy-note"></small><button type="button" id="proxySaveBtn" class="repair-main-action">保存配置</button></div>`;
document.body.append(proxyDialog);

function proxyAllModels(extra=[]){
  const out=[], seen=new Set();
  for(const m of [...(proxyConfig.models_cache||[]),...(extra||[])]){
    const s=String(m||'').trim();
    if(s&&!seen.has(s)){seen.add(s);out.push(s)}
  }
  return out;
}
function proxySortedImageModels(extra=[]){
  const imgSet=new Set(proxyConfig.image_models||[]);
  const imgs=[], others=[];
  for(const m of proxyAllModels(extra)){
    if(imgSet.has(m)||/(?:image|imagen|flux|seedream|dall[-_]?e|banana|gpt-image)/i.test(m))imgs.push(m);
    else others.push(m);
  }
  return {imgs,others};
}
function fillProxyDialogSelects(modelsOverride){
  const list=modelsOverride?proxyAllModels(modelsOverride):proxyAllModels([proxyConfig.planner_model,proxyConfig.image_model]);
  const pSel=$('proxyPlannerSelect'), iSel=$('proxyImageSelect');
  pSel.replaceChildren(new Option(list.length?'— 从模型列表选择 —':'— 请先点击上方拉取 /v1/models —',''));
  for(const m of list)pSel.add(new Option(m,m));
  const curP=$('proxyPlannerManual').value.trim()||proxyConfig.planner_model||'';
  pSel.value=list.includes(curP)?curP:'';

  const imgSet=new Set(proxyConfig.image_models||[]);
  const imgs=[], others=[];
  for(const m of list){
    if(imgSet.has(m)||/(?:image|imagen|flux|seedream|dall[-_]?e|banana|gpt-image)/i.test(m))imgs.push(m);
    else others.push(m);
  }
  iSel.replaceChildren(new Option(list.length?'— 从模型列表选择 —':'— 请先点击上方拉取 /v1/models —',''));
  for(const m of imgs)iSel.add(new Option('[图像] '+m,m));
  for(const m of others)iSel.add(new Option(m,m));
  const curI=$('proxyImageManual').value.trim()||proxyConfig.image_model||'';
  iSel.value=list.includes(curI)?curI:'';
}
$('proxyPlannerSelect').onchange=()=>{if($('proxyPlannerSelect').value)$('proxyPlannerManual').value=$('proxyPlannerSelect').value};
$('proxyImageSelect').onchange=()=>{if($('proxyImageSelect').value)$('proxyImageManual').value=$('proxyImageSelect').value};
$('proxyClearKeyBtn').onclick=()=>{
  proxyClearKeyFlag=true;$('proxyApiKey').value='';
  $('proxyKeyState').textContent='已标记清空密钥，点击「保存配置」或「测试连接」后生效。';
};
$('proxyApiKey').oninput=()=>{if($('proxyApiKey').value.trim())proxyClearKeyFlag=false};
function syncProxyButtonBadge(){
  const needProxy=(plannerBackend.value==='proxy'&&renderPlatform.value!=='codex')||renderPlatform.value==='antigravity';
  const missing=(plannerBackend.value==='proxy'&&renderPlatform.value!=='codex'&&!plannerModel.value?.trim())
    ||(renderPlatform.value==='antigravity'&&!renderModel.value?.trim());
  proxyConfigBtn.classList.toggle('proxy-warn',Boolean(needProxy&&missing));
  proxyConfigBtn.textContent=proxyConfig.models_cache?.length?'代理 · '+proxyConfig.models_cache.length:'代理';
}
function openProxyDialog(){
  proxyClearKeyFlag=false;
  $('proxyBaseUrl').value=proxyConfig.base_url||'http://127.0.0.1:8045';
  $('proxyApiKey').value='';
  $('proxyKeyState').textContent=proxyConfig.has_api_key?'当前已保存密钥：'+(proxyConfig.api_key_preview||'已配置')+'（留空则沿用）':'当前未设置密钥（若代理未开启鉴权可留空）';
  $('proxyPlannerManual').value=proxyConfig.planner_model||'';
  $('proxyImageManual').value=proxyConfig.image_model||'';
  $('proxyImageSize').value=proxyConfig.image_size||'2K';
  $('proxyFetchStatus').textContent=proxyConfig.models_cache?.length?'已缓存 '+proxyConfig.models_cache.length+' 个模型':'尚未拉取模型列表';
  $('proxySaveStatus').textContent='';
  fillProxyDialogSelects();
  proxyDialog.showModal();
}
proxyConfigBtn.onclick=openProxyDialog;
$('proxyCloseBtn').onclick=()=>proxyDialog.close();

function syncPlannerModels(){
  const prev=plannerModel.value;
  if(plannerBackend.value==='codex'){
    plannerModel.replaceChildren(...Object.entries(plannerOptions.models||{}).map(([v,l])=>new Option(l,v)));
    plannerModel.value=(prev&&plannerOptions.models?.[prev])?prev:(plannerOptions.default?.model||'gpt-6.2-sol');
    plannerModel.disabled=false;
  }else{
    const list=proxyAllModels([proxyConfig.planner_model]);
    if(list.length){
      plannerModel.replaceChildren(...list.map(m=>new Option(m,m)));
      plannerModel.value=list.includes(prev)?prev:(list.includes(proxyConfig.planner_model)?proxyConfig.planner_model:list[0]);
      plannerModel.disabled=false;
    }else{
      plannerModel.replaceChildren(new Option('请先点「API 代理设置」拉取 /v1/models',''));
      plannerModel.value='';
      plannerModel.disabled=true;
    }
  }
}
function syncRenderModels(){
  const prev=renderModel.value;
  const r=renderRoutes[renderPlatform.value];
  if(renderPlatform.value==='antigravity'){
    const {imgs,others}=proxySortedImageModels([proxyConfig.image_model]);
    const opts=[];
    for(const m of imgs)opts.push(new Option('[图像] '+m,m));
    for(const m of others)opts.push(new Option(m,m));
    if(opts.length){
      renderModel.replaceChildren(...opts);
      const all=[...imgs,...others];
      renderModel.value=all.includes(prev)?prev:(all.includes(proxyConfig.image_model)?proxyConfig.image_model:all[0]);
      renderModel.disabled=false;
    }else{
      renderModel.replaceChildren(new Option('请先点「API 代理设置」拉取 /v1/models',''));
      renderModel.value='';
      renderModel.disabled=true;
    }
  }else{
    renderModel.replaceChildren(...(r?.models||[]).map(id=>new Option(modelLabels[id]||id,id)));
    if(prev&&r?.models?.includes(prev))renderModel.value=prev;
    renderModel.disabled=(r?.models.length||0)<=1;
  }
}

$('proxyFetchBtn').onclick=async()=>{
  const btn=$('proxyFetchBtn'),stEl=$('proxyFetchStatus');
  btn.disabled=true;stEl.textContent='正在连接代理并查询 /v1/models…';
  try{
    const res=await api('/proxy-models',JSON.stringify({
      base_url:$('proxyBaseUrl').value.trim(),
      api_key:$('proxyApiKey').value.trim(),
      clear_api_key:proxyClearKeyFlag,
      use_saved_key:!proxyClearKeyFlag,
      planner_model:$('proxyPlannerManual').value.trim(),
      image_model:$('proxyImageManual').value.trim(),
      save:true,
    }));
    if(res.config)proxyConfig=res.config;
    else proxyConfig=Object.assign({},proxyConfig,{base_url:res.base_url,models_cache:res.models,image_models:res.image_models});
    proxyClearKeyFlag=false;
    if($('proxyApiKey').value.trim()){
      $('proxyApiKey').value='';
      $('proxyKeyState').textContent='当前已保存密钥：'+(proxyConfig.api_key_preview||'已配置')+'（留空则沿用）';
    }
    fillProxyDialogSelects(res.models);
    if(!$('proxyPlannerManual').value.trim()&&res.models.length)$('proxyPlannerManual').value=res.models[0];
    if(!$('proxyImageManual').value.trim()&&res.image_models?.length)$('proxyImageManual').value=res.image_models[0];
    stEl.textContent='连接成功：获取 '+res.count+' 个模型（图像类 '+res.image_models.length+' 个）';
    syncPlannerModels();syncRenderModels();renderRouteSync();
  }catch(e){stEl.textContent='失败：'+e.message}
  finally{btn.disabled=false}
};
$('proxySaveBtn').onclick=async()=>{
  const btn=$('proxySaveBtn'),stEl=$('proxySaveStatus');
  btn.disabled=true;stEl.textContent='正在保存…';
  try{
    const plannerVal=$('proxyPlannerManual').value.trim()||$('proxyPlannerSelect').value.trim();
    const imageVal=$('proxyImageManual').value.trim()||$('proxyImageSelect').value.trim();
    const cfg=await api('/proxy-config',JSON.stringify({
      base_url:$('proxyBaseUrl').value.trim(),
      api_key:$('proxyApiKey').value.trim(),
      clear_api_key:proxyClearKeyFlag,
      planner_model:plannerVal,
      image_model:imageVal,
      image_size:$('proxyImageSize').value,
    }));
    proxyConfig=cfg;proxyClearKeyFlag=false;
    syncPlannerModels();
    if(plannerBackend.value==='proxy'&&plannerVal)plannerModel.value=plannerVal;
    syncRenderModels();
    if(renderPlatform.value==='antigravity'&&imageVal)renderModel.value=imageVal;
    renderRouteSync();
    proxyDialog.close();
  }catch(e){stEl.textContent='保存失败：'+e.message}
  finally{btn.disabled=false}
};

function selectedPlanner(){return {backend:plannerBackend.value,model:plannerModel.value,effort:plannerEffort.value}}
function selectedRoute(){return {platform:renderPlatform.value,model:renderModel.value}}
function renderRouteReady(){
  const r=renderRoutes[renderPlatform.value];
  if(!r?.enabled)return false;
  if(renderPlatform.value==='antigravity')return Boolean(renderModel.value?.trim());
  return r.models.includes(renderModel.value);
}
window.txRenderRouteReady=renderRouteReady;

function renderProxySummary(){
  if(!proxySummaryCard)return;
  proxySummaryCard.hidden=false;
  const route=renderRoutes[renderPlatform.value];
  const routeName=renderPlatform.value==='antigravity'?'反重力代理':(route?.label||renderPlatform.value);
  const modelName=renderPlatform.value==='antigravity'
    ?(renderModel.value||'未选择出图模型')
    :(modelLabels[renderModel.value]||renderModel.value||'');
  const head=document.createElement('div');head.className='proxy-summary-head';
  const primaryLine=document.createElement('strong');
  primaryLine.textContent=routeName+(modelName?' · '+modelName:'')+(renderPlatform.value==='antigravity'?' · '+(proxyConfig.image_size||'2K'):'');
  if(renderPlatform.value==='antigravity'&&!renderModel.value)primaryLine.className='warn';
  const editBtn=document.createElement('button');editBtn.type='button';editBtn.textContent='设置';editBtn.onclick=openProxyDialog;
  head.append(primaryLine,editBtn);

  const sub=document.createElement('div');sub.className='proxy-summary-sub';
  if(renderPlatform.value==='codex'){
    sub.textContent='整理：'+(plannerOptions.models?.[plannerModel.value]||plannerModel.value||'Codex')+' · '+(plannerOptions.efforts?.[plannerEffort.value]||plannerEffort.value);
  }else if(plannerBackend.value==='proxy'){
    const pText=plannerModel.value||'未选整理模型（点击设置）';
    sub.textContent='整理：'+pText+' · '+(proxyConfig.base_url||'http://127.0.0.1:8045');
    if(!plannerModel.value)sub.classList.add('warn');
  }else{
    sub.textContent='整理：Codex · '+(plannerOptions.models?.[plannerModel.value]||plannerModel.value);
  }
  proxySummaryCard.replaceChildren(head,sub);
}

function renderRouteSync(){
 const r=renderRoutes[renderPlatform.value];
 const isCodexNative=renderPlatform.value==='codex';
 plannerBackend.disabled=isCodexNative;
 if(isCodexNative&&plannerBackend.value!=='codex'){plannerBackend.value='codex';syncPlannerModels()}
 let warnMsg='';
 if(!r?.enabled)warnMsg='该平台接口待接入，不会发送素材。';
 else if(renderPlatform.value==='antigravity'&&!renderModel.value)warnMsg='请点右上角「代理」拉取 /v1/models 并选择出图模型。';
 else if(renderPlatform.value!=='codex'&&plannerBackend.value==='proxy'&&!plannerModel.value)warnMsg='尚未选择代理整理模型，请先在「代理设置」拉取。';
 renderHint.textContent=warnMsg;
 renderHint.hidden=!warnMsg;
 renderProxySummary();
 syncProxyButtonBadge();
 if(row())refresh();paintQueue();
}
plannerBackend.onchange=()=>{syncPlannerModels();renderRouteSync()};
renderPlatform.onchange=()=>{syncRenderModels();renderRouteSync()};
renderModel.onchange=plannerModel.onchange=plannerEffort.onchange=renderRouteSync;
async function sendRepairs(list){
 if(!renderRouteReady()){
   notice('请先在「API 代理设置」选择可用出图模型，返修未发送。');
   if(renderPlatform.value==='antigravity')openProxyDialog();
   return;
 }
  if(sending||window.txNavigationLocked()||!list.length)return;
  const planner=selectedPlanner(), route=selectedRoute();
  if(route.platform!=='codex'&&planner.backend==='proxy'&&!planner.model){
    notice('请先在「API 代理设置」选择整理模型。');
    openProxyDialog();
    return;
  }
  sending=true;paintQueue();
  try{
    await flushColorGrades();
    const autoCap=(renderRoutes[route.platform]?.external&&Number.isInteger(window.TX_PAID_CAP)&&window.TX_PAID_CAP>0)?window.TX_PAID_CAP:null;
    const payload=list.map(r=>({key:r.key,feedback:st(r).feedback,marks:st(r).marks,render_route:route,planner,paid_cap:autoCap}));
    const resp=await api('/repair',JSON.stringify(payload));
    for(const r of list){repairSubmitted.add(r.key);setReturned(r);if(pending[r.shot]===r.key)delete pending[r.shot]}
    putLocal('-queued',pending);
    jobs=[resp.id,...jobs].slice(0,16);
    putLocal('-jobs',jobs);
    window.txFilmSync?.();
    notice('已提交返修 · '+list.length+' 镜');
    void pollRepairs();
  }catch(e){notice('返修未发送：'+e.message)}
  finally{sending=false;paintQueue()}
}
window.txRepair=(r,queue)=>{
  if(!r||window.txNavigationLocked())return;
  const s=st(r);
  if(!(s.feedback||'').trim()&&!0&&!Object.values(s.marks).some(x=>x.length)&&!r.sessions?.length)return;
  if(r.sessions?.length&&!(s.feedback||'').trim()&&!0){
    notice('先确认转写并加入修改意见，再提交返修。');
    if(r!==row()||document.body.classList.contains('board'))goto(rows.indexOf(r),'file');
    $('voiceList').querySelector('details')?.setAttribute('open','');
    return;
  }
  if(!queue)return sendRepairs([r]);
  pending[r.shot]=r.key;setReturned(r);putLocal('-queued',pending);paintQueue();
  notice('已加入待返修：'+shotOf(r).shot);
};
batch.onclick=()=>{
  const list=pendingRows();
  if(list.length)void sendRepairs(list);
};
const repairDrawerToggle=$('repairDrawerToggle');
const repairDrawerBackdrop=document.createElement('div');
repairDrawerBackdrop.id='repairDrawerBackdrop';repairDrawerBackdrop.hidden=true;
const repairDrawer=document.createElement('aside');
repairDrawer.id='repairDrawer';repairDrawer.className='repair-drawer';repairDrawer.hidden=true;
repairDrawer.setAttribute('aria-label','返修进度');
repairDrawer.innerHTML=`<div class="repair-drawer-head">
  <div class="repair-drawer-title"><strong>返修进度</strong><span id="repairCounts">暂无任务</span></div>
  <button type="button" id="repairDrawerClose" aria-label="收起返修进度">×</button>
</div>
<progress id="repairOverall" value="0" max="1"></progress>
<div class="repair-toolbar">
  <div class="repair-tabs" id="repairFilterTabs" role="tablist" aria-label="返修状态筛选">
    <button type="button" class="repair-tab active" data-filter="all">全部 <b id="rfAll">0</b></button>
    <button type="button" class="repair-tab" data-filter="active">进行中 <b id="rfActive">0</b></button>
    <button type="button" class="repair-tab" data-filter="done">已出图 <b id="rfDone">0</b></button>
    <button type="button" class="repair-tab" data-filter="attention">待处理 <b id="rfAttn">0</b></button>
  </div>
  <details class="repair-tools">
    <summary>清理</summary>
    <div class="repair-tools-menu">
      <label>保留范围 <select id="repairAge" aria-label="清理时间范围"><option value="3">3 天前</option><option value="7">7 天前</option><option value="14">14 天前</option><option value="all">全部已结束</option></select></label>
      <button type="button" id="repairCleanup">清理已结束任务</button>
      <button type="button" id="repairClearFailed">清理失败返修</button>
    </div>
  </details>
</div>
<div id="repairTasks"></div>`;
document.body.append(repairDrawerBackdrop,repairDrawer);

let repairFilter='all';
function setRepairDrawerOpen(open){
  repairDrawer.hidden=!open;
  repairDrawerBackdrop.hidden=!open;
  if(repairDrawerToggle)repairDrawerToggle.setAttribute('aria-expanded',String(open));
  try{localStorage.setItem('TX-repair-drawer-open',open?'1':'0')}catch{}
}
if(repairDrawerToggle)repairDrawerToggle.onclick=()=>setRepairDrawerOpen(repairDrawer.hidden);
$('repairDrawerClose').onclick=()=>setRepairDrawerOpen(false);
repairDrawerBackdrop.onclick=()=>setRepairDrawerOpen(false);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!repairDrawer.hidden)setRepairDrawerOpen(false)});
try{if(localStorage.getItem('TX-repair-drawer-open')==='1')setRepairDrawerOpen(true)}catch{}

let pollingRepairs=false;
function knownJobs(){
 const map=new Map();
 for(let i=0;i<localStorage.length;i++){
  const name=localStorage.key(i);
  if(!name?.startsWith('TX-')||!name.endsWith('-shot-review-v3-jobs'))continue;
  const scope=name.slice(3,-'-shot-review-v3-jobs'.length);
  try{for(const id of JSON.parse(localStorage.getItem(name)||'[]'))if(/^[a-f0-9]{24}$/.test(id))map.set(id,scope)}catch{}
 }
 for(const id of jobs)if(!map.has(id))map.set(id,episode);
 return [...map].slice(-40);
}
let lastRepairPayload='', repairHistory=[], syncingCatalog=false;
const retryDrafts=new Map(), autoSyncedFiles=new Set();
const historyKey='TX-hidden-repair-history';
function hiddenHistory(){
 try{return new Set(JSON.parse(localStorage.getItem(historyKey)||'[]'))}catch{return new Set()}
}
function cleanupIds(tasks,cutoff){
 return tasks.filter(t=>['completed','needs-review','failed','interrupted'].includes(t.state)&&
                       (cutoff===null||(t.submittedAt>0&&t.submittedAt<cutoff))).map(t=>t.id);
}
function failedCleanupIds(tasks){
 return tasks.filter(t=>t.state==='failed'||(t.state==='needs-review'&&!t.outputs?.length)).map(t=>t.id);
}
function hideRepairJobs(candidates,label){
 const hidden=hiddenHistory();
 const ids=candidates.filter(id=>!hidden.has(id));
 if(!ids.length){alert('没有符合条件的'+label+'。');return}
 if(!confirm('从进度列表移除 '+ids.length+' 个'+label+'？新旧图片、反馈和审核记录都会保留。'))return;
 for(const id of ids)hidden.add(id);
 try{localStorage.setItem(historyKey,JSON.stringify([...hidden]))}
 catch(e){alert('清理未保存：'+e.message);return}
 lastRepairPayload='';void pollRepairs(true);
}
$('repairCleanup').onclick=()=>{
 const range=$('repairAge').value;
 const cutoff=range==='all'?null:Date.now()/1000-Number(range)*86400;
 hideRepairJobs(cleanupIds(repairHistory,cutoff),'已结束任务');
};
$('repairClearFailed').onclick=()=>hideRepairJobs(failedCleanupIds(repairHistory),'失败返修');

function repairGroupOf(task){
  if(['running','queued','policy-pending'].includes(task.state))return 'active';
  if(task.state==='completed')return 'done';
  return 'attention';
}
for(const btn of $('repairFilterTabs').querySelectorAll('.repair-tab')){
  btn.onclick=()=>{
    repairFilter=btn.dataset.filter||'all';
    for(const b of $('repairFilterTabs').querySelectorAll('.repair-tab'))b.classList.toggle('active',b===btn);
    renderRepairCards(repairHistory.filter(t=>!hiddenHistory().has(t.id)),new Map(knownJobs()));
  };
}

function renderRepairCards(entries,scopes){
  const list=$('repairTasks');
  if(list.contains(document.activeElement)&&document.activeElement.matches('textarea')){
    lastRepairPayload='';return;
  }
  const visible=entries.filter(t=>repairFilter==='all'||repairGroupOf(t)===repairFilter);
  list.replaceChildren();
  if(!visible.length){
    const empty=document.createElement('div');empty.className='repair-empty';
    empty.textContent=entries.length?'当前筛选条件下暂无任务。':'提交返修后在这里跟踪进度与新版成图。';
    list.append(empty);
    return;
  }
  for(const task of visible){
    const card=document.createElement('div');card.className='repair-card';card.dataset.state=task.state;
    const top=document.createElement('div');top.className='repair-card-top';
    const titleWrap=document.createElement('div');titleWrap.className='repair-card-title';
    const names=(task.shots||[]).map(s=>(s.label||s.shot||'').replace(/^ep0*(\d+)_sc0*(\d+)_0*(\d+[a-z]?)$/i,'$1-$2-$3')).filter(Boolean);
    const titleEl=document.createElement('strong');
    titleEl.textContent='TX '+(names.slice(0,3).join(' / ')||scopes.get(task.id)||'')+(names.length>3?' +'+(names.length-3):'');
    titleEl.title=names.join(' / ');
    titleWrap.append(titleEl);
    if(task.submittedAt){
      const tm=document.createElement('time');tm.textContent=day.format(new Date(task.submittedAt*1000));titleWrap.append(tm);
    }
    const status=document.createElement('span');status.className='repair-card-state';status.dataset.state=task.state;
    status.textContent={running:'处理中',queued:'排队中','policy-pending':'等待策略切换','awaiting-confirmation':'待确认',completed:'新图已出','needs-review':task.outputs?.length?'部分已出':'未出图',failed:'失败',interrupted:'已中断'}[task.state]||task.state;
    if(task.needsInput&&task.state==='failed')status.textContent='待复判';
    top.append(titleWrap,status);
    card.append(top);

    const tags=document.createElement('div');tags.className='repair-card-tags';
    const requested=task.shots?.[0]?.render_route;
    if(requested){
      const t1=document.createElement('span');t1.className='repair-tag';
      t1.textContent=(renderRoutes[requested.platform]?.label||requested.platform)+' / '+(modelLabels[requested.model]||requested.model);
      tags.append(t1);
    }
    const planner=task.shots?.[0]?.planner;
    if(planner){
      const t2=document.createElement('span');t2.className='repair-tag';
      t2.textContent='整理：'+(plannerOptions.backends?.[planner.backend]?(planner.backend==='proxy'?'代理 ':'Codex '):'')+(plannerOptions.models?.[planner.model]||planner.model||'默认')+' · '+(plannerOptions.efforts?.[planner.effort]||planner.effort);
      tags.append(t2);
    }
    if(tags.childElementCount)card.append(tags);

    if(['running','queued','policy-pending'].includes(task.state)){
      const live=document.createElement('div');live.className='repair-card-live';
      const bar=document.createElement('progress');bar.max=1;if(task.state!=='running')bar.value=0;
      const msg=document.createElement('span');msg.textContent=task.message||(task.state==='running'?'正在处理…':'等待前序任务完成');
      live.append(bar,msg);card.append(live);
    }else if(['failed','needs-review','interrupted'].includes(task.state)){
      const alertBox=document.createElement('div');alertBox.className='repair-card-alert';
      const lines=[];
      if(task.message)lines.push(task.message);
      for(const issue of task.issues||[]){
        const shot=(task.shots||[]).find(s=>s.key===issue.key);
        lines.push((shot?(shot.label||shot.shot)+'：':'')+issue.reason);
      }
      alertBox.textContent=lines.join('\n')||'任务未能完成，请查看详情或重发。';
      card.append(alertBox);
    }else if(task.state==='awaiting-confirmation'){
      const qBox=document.createElement('div');qBox.className='repair-card-quote';
      qBox.textContent=[task.quote,task.summary].filter(Boolean).join('\n');
      card.append(qBox);
    }

    const shots=task.shots||[];
    const jump=shot=>{
      if(!shot||window.txNavigationLocked?.())return;
      const i=rows.findIndex(r=>r.key===shot.key);
      if(i>=0){
        goto(i,'file');
        setRepairDrawerOpen(false);
      }else{
        const u=new URL(location.origin+'/');
        u.searchParams.set('scope',shot.scope||scopes.get(task.id)||episode);
        u.searchParams.set('version',shot.key);
        location.href=u;
      }
    };

    const actions=document.createElement('div');actions.className='repair-card-actions';
    for(const output of task.outputs||[]){
      const view=document.createElement('a');view.textContent='进入新版审核';
      const file=output.file.replaceAll(String.fromCharCode(92),'/');
      const u=new URL(location.origin+'/');
      u.searchParams.set('newfile',file);
      const found=byPath.get(file);
      if(found){
        u.searchParams.set('scope',episode);u.searchParams.set('version',found.key);
        view.onclick=e=>{if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey){
          e.preventDefault();goto(rows.indexOf(found),'file');setRepairDrawerOpen(false);
        }};
      }
      view.href=u;view.className='repair-main-action';actions.append(view);
    }
    if(task.state==='awaiting-confirmation'){
      const confirmBtn=document.createElement('button');confirmBtn.type='button';
      confirmBtn.textContent=task.phase==='upload'?'确认上传并询价':'确认付费出图';
      confirmBtn.className='repair-main-action';
      confirmBtn.onclick=async()=>{
        confirmBtn.disabled=true;
        try{await api('/repair-confirm/'+task.id,JSON.stringify({digest:task.digest}));lastRepairPayload='';await pollRepairs(true)}
        catch(e){alert(e.message);confirmBtn.disabled=false}
      };
      actions.append(confirmBtn);
    }
    if(task.retryAllowed){
      const fields=new Map();
      if(task.needsInput){
        const box=document.createElement('div');box.className='repair-card-retry';
        for(const shot of shots){
          const field=document.createElement('textarea');
          field.setAttribute('aria-label','补充返修意见 '+(shot.label||shot.shot));
          field.placeholder='可补充意见，也可保留原话，让模型看图重判';
          field.value=task.retryFeedback?.[shot.key]||'';
          field.addEventListener('input',()=>retryDrafts.set(task.id+'|'+shot.key,field.value));
          if(retryDrafts.has(task.id+'|'+shot.key))field.value=retryDrafts.get(task.id+'|'+shot.key);
          fields.set(shot.key,field);box.append(field);
        }
        card.append(box);
      }
      const retry=document.createElement('button');retry.type='button';retry.textContent=task.needsInput?'看图重判':'重新发送';retry.className='repair-main-action';
      retry.onclick=async()=>{
        retry.disabled=true;
        try{
          await flushColorGrades();
          const out=await api('/repair-retry/'+task.id,JSON.stringify(Object.fromEntries([...fields].map(([key,field])=>[key,field.value]))));
          jobs=[out.id,...jobs].slice(0,16);putLocal('-jobs',jobs);
          for(const s of shots)retryDrafts.delete(task.id+'|'+s.key);
          lastRepairPayload='';await pollRepairs(true);
        }catch(e){alert(e.message);retry.disabled=false}
      };
      actions.append(retry);
    }else if(task.retriedAs){
      const sent=document.createElement('small');sent.className='repair-note';sent.textContent='已创建新返修任务';actions.append(sent);
    }
    if(shots.length===1){
      const locate=document.createElement('button');locate.type='button';locate.textContent='定位镜头';
      locate.onclick=()=>jump(shots[0]);actions.append(locate);
    }else if(shots.length>1){
      for(const shot of shots){
        const locate=document.createElement('button');locate.type='button';locate.textContent=shot.label||shot.shot;
        locate.onclick=()=>jump(shot);actions.append(locate);
      }
    }
    if(['queued','policy-pending','awaiting-confirmation'].includes(task.state)){
      const cancel=document.createElement('button');cancel.type='button';cancel.textContent='取消排队';
      cancel.onclick=async()=>{
        if(!confirm('取消尚未开始的返修？原图与意见会保留。'))return;
        cancel.disabled=true;
        try{await api('/repair-cancel/'+task.id);lastRepairPayload='';await pollRepairs(true)}
        catch(e){alert(e.message);cancel.disabled=false}
      };
      actions.append(cancel);
    }
    if(actions.childElementCount)card.append(actions);
    list.append(card);
  }
}

function decodeDataJs(src){
  const data={};
  for(const line of src.split('\n')){
    const m=line.match(/^window\.([A-Z_]+)\s*=\s*(.*);\s*$/);
    if(m)data[m[1]]=JSON.parse(m[2]);
  }
  return data;
}
async function syncCatalogWithNewOutputs(unloadedFiles){
  if(syncingCatalog||!unloadedFiles.length)return;
  syncingCatalog=true;
  try{
    const res=await fetch('/data.js?scope='+encodeURIComponent(episode)+'&refresh=1');
    if(!res.ok)return;
    const fresh=decodeDataJs(await res.text());
    const ok=window.txSyncCatalog?.(fresh.CK_DATA||[],fresh.CK_ARCHIVED||[],new Set(unloadedFiles));
    if(ok){
      for(const f of unloadedFiles)autoSyncedFiles.add(f);
      const labels=unloadedFiles.map(f=>shotOf(byPath.get(f)||{shot:f.split('/').pop()}).shot).slice(0,3).join('、');
      copyNotice('返修新图已自动更新'+(labels?'：'+labels:''));
      lastRepairPayload='';
    }else{
      lastRepairPayload='';
    }
  }catch{}finally{syncingCatalog=false}
}

async function pollRepairs(force=false){
 if(pollingRepairs||(!force&&document.hidden))return;
 pollingRepairs=true;
 try{
   const known=knownJobs();
   const scopes=new Map(known);
   const response=known.length?await fetch('/repairs/'+known.map(([id])=>id).join(',')):null;
   if(response&&!response.ok)throw Error('repair status');
   let entries=(response?await response.json():[]).filter(t=>t.state!=='cancelled');
   const payload=JSON.stringify(entries);
   if(!force&&payload===lastRepairPayload)return;
   lastRepairPayload=payload;
   repairNew.clear();repairMissing.clear();repairSubmitted.clear();
   const resolved=new Set();
   const unloadedFiles=[];
   for(const task of entries){
     if(['queued','running','policy-pending','awaiting-confirmation','completed','needs-review'].includes(task.state)){
       for(const s of task.shots||[])if(s.key)repairSubmitted.add(s.key);
     }
     for(const o of task.outputs||[]){
       resolved.add(o.key);
       const file=o.file.replaceAll(String.fromCharCode(92),'/');
       repairNew.add(file);
       if(!byPath.has(file)&&!autoSyncedFiles.has(file)&&(task.shots||[]).some(s=>!s.scope||s.scope===episode))
         unloadedFiles.push(file);
     }
   }
   for(const task of entries)for(const s of task.shots||[])if(!resolved.has(s.key))repairMissing.add(s.key);
   refresh();applyFilter();
   repairHistory=entries;
   const hidden=hiddenHistory();
   entries=entries.filter(t=>!hidden.has(t.id));
   entries.sort((a,b)=>(b.submittedAt||0)-(a.submittedAt||0));
   const done=entries.filter(x=>x.state==='completed').length;
   const queued=entries.filter(x=>x.state==='queued'||x.state==='policy-pending').length;
   const running=entries.filter(x=>x.state==='running').length;
   const active=running+queued;
   const attention=entries.length-done-active;
   $('repairOverall').max=Math.max(1,entries.length);$('repairOverall').value=done;
   $('repairCounts').textContent=entries.length?(done+'/'+entries.length+' 批完成 · 进行中 '+active+(window.TX_REPAIR_PARALLEL?' (并发'+window.TX_REPAIR_PARALLEL+')':'')+(attention?' · 待处理 '+attention:'')):'暂无任务';
   $('rfAll').textContent=entries.length;
   $('rfActive').textContent=active;
   $('rfDone').textContent=done;
   $('rfAttn').textContent=attention;
   if(repairDrawerToggle){
     repairDrawerToggle.textContent=running?('进度 · 处理中 '+running):queued?('进度 · 排队 '+queued):attention?('进度 · 待处理 '+attention):done?('进度 · 新图 '+done):'进度';
     repairDrawerToggle.classList.toggle('has-active',active>0);
     repairDrawerToggle.classList.toggle('has-attn',active===0&&attention>0);
   }
   renderRepairCards(entries,scopes);
   if(unloadedFiles.length)void syncCatalogWithNewOutputs(unloadedFiles);
   if(!sending){
     const current=row();
     const own=entries.filter(t=>t.shots?.some(s=>s.key===current?.key));
     const ownActive=own.find(t=>t.state==='running')||own.find(t=>t.state==='queued');
     const finished=own.find(t=>t.state==='completed');
     if(ownActive)notice('本镜'+(ownActive.state==='running'?'处理中':'排队中'));
     else if(finished)notice('');
     else if(own.length)notice('本镜'+(own[0].issues?.find(s=>s.key===current?.key)?.reason||own[0].message||'待处理'));
     else notice('');
   }
 }catch(e){$('repairCounts').textContent='进度读取暂时中断，稍后自动重试。'}
 finally{pollingRepairs=false}
}
syncPlannerModels();
renderPlatform.value=window.TX_RENDER_DEFAULTS?.platform||'antigravity';renderPlatform.onchange();
if([...renderModel.options].some(o=>o.value===window.TX_RENDER_DEFAULTS?.model))renderModel.value=window.TX_RENDER_DEFAULTS.model;
renderRouteSync();void pollRepairs();setInterval(()=>pollRepairs(),5000);

const copyMenu=document.createElement('button');
copyMenu.type='button';copyMenu.textContent='复制图像';copyMenu.id='imageCopyMenu';copyMenu.hidden=true;
document.body.append(copyMenu);
const copyToast=document.createElement('div');
copyToast.id='imageCopyToast';copyToast.role='status';copyToast.hidden=true;document.body.append(copyToast);
let copySrc='',toastTimer;
function copyNotice(message){
 copyToast.textContent=message;copyToast.hidden=false;
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>{copyToast.hidden=true},3500);
}
viewer.addEventListener('contextmenu',e=>{
 const hit=e.target.closest('.ov-cell')?.querySelector('img');
 const image=hit||(e.target.closest('#frame')?pic:null);
 if(!image?.getAttribute('src'))return;
 e.preventDefault();copySrc=image.dataset.original||image.currentSrc||image.src;copyMenu.hidden=false;
 copyMenu.style.left=Math.max(0,Math.min(e.clientX,innerWidth-copyMenu.offsetWidth-8))+'px';
 copyMenu.style.top=Math.max(0,Math.min(e.clientY,innerHeight-copyMenu.offsetHeight-8))+'px';
});
copyMenu.onclick=async()=>{
 copyMenu.hidden=true;
 try{
   const src=copySrc;
   const png=fetch(src).then(async res=>{
     if(!res.ok)throw Error('图片读取失败');
     const blob=await res.blob();
     if(blob.type==='image/png')return blob;
     const bmp=await createImageBitmap(blob);
     try{
       const canvas=document.createElement('canvas');canvas.width=bmp.width;canvas.height=bmp.height;
       canvas.getContext('2d').drawImage(bmp,0,0);
       return await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('图片转换失败')),'image/png'));
     }finally{bmp.close()}
   });
   await navigator.clipboard.write([new ClipboardItem({'image/png':png})]);
   copyNotice('已复制图像，可直接粘贴');
 }catch(e){copyNotice('复制失败：'+e.message)}
};
document.addEventListener('pointerdown',e=>{if(e.target!==copyMenu)copyMenu.hidden=true});
document.addEventListener('keydown',e=>{if(e.key==='Escape')copyMenu.hidden=true});

const phonePanel=$('phonePanel'),phoneRec=$('phoneRecord');
$('phoneToggle').onclick=()=>{phonePanel.hidden=!phonePanel.hidden;if(!phonePanel.hidden)void phoneStatus()};
async function phoneStatus(){
  try{
    const data=await (await fetch('/wireless')).json();
    phoneReady=data.connected;
    $('phoneToggle').textContent=data.connected?'收音 · 已连':data.ready?'收音 · 待扫':'收音';
    $('phoneState').textContent=data.error|| (data.connected?'iPhone 已连接，电脑可开始录音':data.ready?'iPhone 无线收音已启动':'正在启动 iPhone 收音…');
    if(data.url&&$('phoneLink').href!==data.url){
      $('phoneLink').href=data.url;$('phoneLink').textContent=data.url;
      $('phoneSetup').href=data.setup;$('phoneQR').src='/wireless-qr';
    }
    lock();
  }catch{}
}
phoneRec.onclick=async()=>{
  if(working||clip&&!clip.wireless)return;
  working=true;lock();
  if(clip?.wireless){
    const c=clip;
    try{
      const rec=await api('/mic-stop/'+c.row.key+'?id='+c.id);
      (c.row.sessions??=[]).push(rec);edit(c.row,rows.indexOf(c.row));voiceDetails(c.row);
      hint('iPhone 录音已保存，FunASR 正在自动转写。');
    }catch(e){hint('收音未保存：'+e.message)}
    finally{clip=null;working=false;phoneRec.textContent='iPhone';lock()}
    return;
  }
  const r=row();if(!r){working=false;lock();return}
  const session={wireless:true,id:clipID(),start:performance.now(),row:r};
  try{
    await api('/mic-start/'+r.key+'?id='+session.id);clip=session;
    phoneRec.textContent='停止';hint('iPhone 收音中，可直接在图上圈画。');
  }catch(e){hint(e.message)}
  finally{working=false;lock()}
};
addEventListener('pagehide',()=>{
  if(clip?.wireless) void fetch('/mic-cancel/'+clip.row.key+'?id='+clip.id,
    {method:'POST',headers:{'X-TX-Token':window.TX_TOKEN},keepalive:true}).catch(()=>{});
});
if(!rows.length)phoneRec.disabled=true;
void phoneStatus();setInterval(()=>{if(!document.hidden&&(!phonePanel.hidden||clip?.wireless))void phoneStatus()},3000);

/* Non-destructive, per-version colour preview; source files stay untouched. */
const gradeFields=[
 ['exposure','曝光（EV）',-2,2,.1],['temperature','色温（冷 / 暖）',-100,100,1],
 ['tint','色调（绿 / 洋红）',-100,100,1],['contrast','对比度',-50,50,1],
 ['saturation','饱和度',-100,100,1],['lift','暗部 Lift',-50,50,1],
 ['gamma','中间调 Gamma',-50,50,1],['gain','高光 Gain',-50,50,1]
];
const gradeByVersion=new Map(rows.filter(r=>r.colorGrade).map(r=>[r.key,r.colorGrade]));
const gradePending=new Map(), gradeDraftKey='TX-color-grade-unsaved';
function readGradeDrafts(){
 try{return JSON.parse(localStorage.getItem(gradeDraftKey)||'{}')||{}}catch{return {}}
}
function storeGradeDraft(key,entry){
 try{
  const drafts=readGradeDrafts();
  if(entry)drafts[key]=entry;
  else delete drafts[key];
  localStorage.setItem(gradeDraftKey,JSON.stringify(drafts));
 }catch{}
}
const savedGradeDrafts=readGradeDrafts();
for(const r of rows){
 const draft=savedGradeDrafts[r.key];
 if(draft?.sha256===r.sha256){
  gradeByVersion.set(r.key,draft.values);gradePending.set(r.key,draft);
 }
}
let gradeSaveTimer, gradeSaveChain=Promise.resolve();
function flushColorGrades(){
 clearTimeout(gradeSaveTimer);
 const saving=gradeSaveChain.catch(()=>{}).then(async()=>{
  for(const [key,entry] of [...gradePending]){
   await api('/color-grade/'+key,JSON.stringify(entry));
   if(gradePending.get(key)===entry){
    gradePending.delete(key);
    const draft=readGradeDrafts()[key];
    if(JSON.stringify(draft)===JSON.stringify(entry))storeGradeDraft(key,null);
   }
  }
 });
 gradeSaveChain=saving;
 return saving;
}
function saveGradeDraft(r,values){
 const entry={sha256:r.sha256,values:{...values}};
 gradePending.set(r.key,entry);storeGradeDraft(r.key,entry);
 clearTimeout(gradeSaveTimer);
 gradeSaveTimer=setTimeout(()=>void flushColorGrades().catch(e=>{$('gradeSaveStatus').textContent='尚未保存：'+e.message}),350);
 $('gradeSaveStatus').textContent='调色将自动保存；导出和返修使用调色后的成图。';
}
addEventListener('pagehide',()=>{
 for(const [key,entry] of gradePending)
   void fetch('/color-grade/'+key,{method:'POST',headers:{'X-TX-Token':window.TX_TOKEN},keepalive:true,body:JSON.stringify(entry)}).catch(()=>{});
});
const gradePanel=document.createElement('section');
gradePanel.id='gradePanel';gradePanel.hidden=true;gradePanel.setAttribute('aria-label','调色预览');
gradePanel.innerHTML='<div class="grade-head"><strong>调色预览</strong><button id="gradeBypass" type="button">看原图</button><button id="gradeReset" type="button">重置</button><button id="gradeClose" type="button" aria-label="关闭调色">×</button></div><div id="gradeSliders"></div><small id="gradeSaveStatus">调色自动保存；导出 .pur 和返修使用调色图，不覆盖原图。</small>';
viewer.append(gradePanel);
const gradeSvg=document.createElementNS('http://www.w3.org/2000/svg','svg');
gradeSvg.setAttribute('width','0');gradeSvg.setAttribute('height','0');
gradeSvg.setAttribute('aria-hidden','true');gradeSvg.style.position='absolute';
gradeSvg.innerHTML='<filter id="txGradeFilter" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB"><feColorMatrix id="gradeTone" type="matrix"/><feComponentTransfer><feFuncR type="gamma"/><feFuncG type="gamma"/><feFuncB type="gamma"/></feComponentTransfer><feColorMatrix id="gradeSat" type="saturate" values="1"/></filter>';
document.body.append(gradeSvg);
const gradeInputs=new Map(), tone=$('gradeTone'), sat=$('gradeSat'), channels=gradeSvg.querySelectorAll('feComponentTransfer > *');
let gradeBypassed=false, gradeKey=null, gradeFrame=0;
for(const [key,title,min,max,step] of gradeFields){
 const label=document.createElement('label'), slider=document.createElement('input'), value=document.createElement('output');
 const text=document.createElement('span');text.textContent=title;
 slider.type='range';slider.min=min;slider.max=max;slider.step=step;slider.value=0;
 label.append(text,slider,value);$('gradeSliders').append(label);
 gradeInputs.set(key,[slider,value]);
 slider.oninput=()=>{
   if(!row())return;
   const values=gradeByVersion.get(row().key)||{};
   values[key]=Number(slider.value);gradeByVersion.set(row().key,values);saveGradeDraft(row(),values);
   gradeBypassed=false;
   if(!gradeFrame)gradeFrame=requestAnimationFrame(()=>{gradeFrame=0;syncGrade()});
 };
}
function syncGrade(){
 const k=row()?.key;
 if(k!==gradeKey){gradeKey=k;gradeBypassed=false}
 const values=gradeByVersion.get(k)||{},v=name=>values[name]||0;
 for(const [key,[slider,value]] of gradeInputs){slider.value=v(key);value.textContent=(v(key)>0?'+':'')+v(key)}
 $('gradeBypass').textContent=gradeBypassed?'看调色':'看原图';
 $('gradeToggle').classList.toggle('active',!gradePanel.hidden);
 const active=!gradeBypassed&&layer==='file'&&Object.values(values).some(Boolean);
 if(!active){pic.style.filter='';return}
 const e=2**v('exposure'),c=1+v('contrast')/100,t=v('temperature')/400,m=v('tint')/500;
 const scale=e*c, off=(1-c)*.5;
 tone.setAttribute('values',[(1+t+m)*scale,0,0,0,off,0,(1-m)*scale,0,0,off,
                            0,0,(1-t+m)*scale,0,off,0,0,0,1,0].join(' '));
 for(const f of channels){
   const lift=v('lift')/250,gain=1+v('gain')/100;
   f.setAttribute('exponent',String(2**(-v('gamma')/50)));
   f.setAttribute('amplitude',String(gain-lift));f.setAttribute('offset',String(lift));
 }
 sat.setAttribute('values',String(1+v('saturation')/100));
 pic.style.filter='url(#txGradeFilter)';
}
function setGradeOpen(open){
 gradePanel.hidden=!open;$('gradeToggle').setAttribute('aria-expanded',String(open));syncGrade();
}
$('gradeToggle').onclick=()=>setGradeOpen(gradePanel.hidden);
$('gradeClose').onclick=()=>setGradeOpen(false);
$('gradeBypass').onclick=()=>{gradeBypassed=!gradeBypassed;syncGrade()};
$('gradeReset').onclick=()=>{if(!row())return;gradeByVersion.delete(row().key);saveGradeDraft(row(),{});gradeBypassed=false;syncGrade()};
window.txGradeSync=syncGrade;
syncGrade();
if(gradePending.size)void flushColorGrades().catch(e=>{$('gradeSaveStatus').textContent='尚未保存：'+e.message});

/* Shot Lightbox: a lazy-load grid of the current episode's main versions. */
const shotLightbox=document.createElement('dialog');
shotLightbox.id='shotLightbox';shotLightbox.setAttribute('aria-labelledby','lightboxTitle');
shotLightbox.innerHTML='<div class="lightbox-top"><div><strong id="lightboxTitle">镜头光箱</strong><small id="lightboxCount"></small></div><label>缩略图大小 <input id="lightboxSize" type="range" min="140" max="380" step="20" value="220"></label><button type="button" id="lightboxClose">关闭 · Esc</button></div><div id="lightboxGrid"></div>';
document.body.append(shotLightbox);
const lightboxGrid=$('lightboxGrid'),lightboxToggle=$('lightboxToggle');
const lightboxTiles=[];
function syncLightbox(){
  if(!shotLightbox.open)return;
  for(const [r,i,button,dot,status] of lightboxTiles){
    const state=stateOf(r);
    dot.className='dot '+state.cls;
    status.textContent=state.text;
    button.classList.toggle('current',i===idx);
  }
}
function renderLightbox(){
  const fragment=document.createDocumentFragment();
  lightboxTiles.length=0;
  rows.forEach((r,i)=>{
    if(!primary(r))return;
    const button=document.createElement('button');button.type='button';button.className='lightbox-tile';
    const cell=document.createElement('span');cell.className='lightbox-thumb';
    const image=document.createElement('img');image.loading='lazy';image.decoding='async';image.src=thumbnail(r.file);image.dataset.original=r.file;image.alt='';
    cell.append(image);
    const meta=document.createElement('span');meta.className='lightbox-meta';
    const id=document.createElement('b');id.textContent=shotOf(r).shot;
    const ver=document.createElement('small');ver.textContent=r.version||'';
    const status=document.createElement('small');status.className='lightbox-status';
    const dot=document.createElement('i');dot.setAttribute('aria-hidden','true');
    meta.append(id,ver,dot,status);button.append(cell,meta);
    button.onclick=()=>{if(window.txNavigationLocked?.())return;shotLightbox.close();goto(i,'file')};
    fragment.append(button);lightboxTiles.push([r,i,button,dot,status]);
  });
  lightboxGrid.replaceChildren(fragment);
  $('lightboxTitle').textContent=episode+' · 镜头光箱';
  $('lightboxCount').textContent=lightboxTiles.length+' 镜 · 主版本';
}
lightboxToggle.disabled=!rows.length;
lightboxToggle.onclick=()=>{
 if(window.txNavigationLocked?.()||shotLightbox.open||!rows.length)return;
 renderLightbox();shotLightbox.showModal();syncLightbox();
 lightboxGrid.querySelector('.current')?.scrollIntoView({block:'nearest'});
};
$('lightboxClose').onclick=()=>shotLightbox.close();
$('lightboxSize').oninput=e=>lightboxGrid.style.setProperty('--tile-size',Number(e.target.value)+'px');
try{
 const n=Number(localStorage.getItem('TX-lightbox-size')||220);
 if(n>=140&&n<=380){$('lightboxSize').value=n;lightboxGrid.style.setProperty('--tile-size',n+'px')}
}catch{}
$('lightboxSize').onchange=e=>{try{localStorage.setItem('TX-lightbox-size',e.target.value)}catch{}};
window.txLightboxSync=syncLightbox;
window.txCatalogUpdated=()=>{
  for(const r of rows){
    if(r.colorGrade&&!gradeByVersion.has(r.key)&&!gradePending.has(r.key))gradeByVersion.set(r.key,r.colorGrade);
  }
  lightboxToggle.disabled=!rows.length;
  if(exportPurBtn)exportPurBtn.disabled=!rows.length;
  if(shotLightbox.open){renderLightbox();syncLightbox()}
};
const exportPurBtn=$('exportPur');
if(exportPurBtn){
  exportPurBtn.disabled=!rows.length;
  exportPurBtn.onclick=async()=>{
    const mainRows=rows.filter(primary);
    if(!mainRows.length){alert('当前批次没有可导出的镜头');return}
    const prevText=exportPurBtn.textContent;
    exportPurBtn.disabled=true;
    exportPurBtn.textContent='生成 .pur…';
    try{
      await flushColorGrades();
      const res=await fetch('/export-pur',{
        method:'POST',
        headers:{'Content-Type':'application/json','X-TX-Token':window.TX_TOKEN},
        body:JSON.stringify({scope:episode,keys:mainRows.map(r=>r.key)})
      });
      if(!res.ok){
        let msg='导出失败';
        try{msg=(await res.json()).error||msg}catch{}
        throw Error(msg);
      }
      const blob=await res.blob();
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob);
      a.download=(episode||'TX').replace(/[\\/:*?"<>|]/g,'_')+'_shots.pur';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),1500);
    }catch(e){
      alert(e.message);
    }finally{
      exportPurBtn.disabled=!rows.length;
      exportPurBtn.textContent=prevText;
    }
  };
}

// Auto-fill once per episode in this tab, without delaying first paint.
if(/^EP\d{3}$/.test(episode)&&rows.some(r=>!r.archived&&(!r.layout||!r.storyboard))){
 try{
  const autoKey='TX-evidence-auto-v2-'+episode;
  if(!sessionStorage.getItem(autoKey)){
   sessionStorage.setItem(autoKey,'1');
   setTimeout(()=>void fillEvidence(true),1200);
  }
 }catch{}
}
