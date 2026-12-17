"""Official local Dreamina Canvas CLI, using separate upload and paid gates."""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import uuid
from pathlib import Path
from PIL import Image, ImageOps
from a2e_repair import ratio_name,publish

def cli():
    for p in (os.environ.get('DREAMINA_CANVAS_BIN'),shutil.which('dreamina-canvas'),
              Path.home()/'.local/bin/dreamina-canvas.exe'):
        if p and Path(p).is_file():return str(p)
    raise ValueError('未找到即梦官方画布程序。')

def call(*args,timeout=120):
    p=subprocess.run([cli(),*args,'--non-interactive','--format','json'],capture_output=True,timeout=timeout)
    try:d=json.loads(p.stdout.decode('utf-8-sig'))
    except (UnicodeError,ValueError):d={}
    if p.returncode or not d.get('ok'):
        err=d.get('error') or {}
        code=err.get('code','') if isinstance(err,dict) else ''
        raise ValueError(f'即梦官方画布 {args[0]} {args[1]} 未成功（{code or p.returncode}）。')
    return d['data']

def frame_spec(w,h,supported):
    """Keep exact matches. Only adapt small deviations from the project ultra-wide preset."""
    direct=ratio_name(w,h,supported)
    if direct:
        return direct,None
    if "21:9" not in supported or w<=0 or h<=0 or abs((w/h)/(21/9)-1)>0.03:
        return None,None
    cw=max(w,round(h*21/9))
    ch=max(h,round(w*9/21))
    if ratio_name(cw,ch,{"21:9"})!="21:9":
        return None,None
    left=(cw-w)//2
    top=(ch-h)//2
    return "21:9",dict(source=[w,h],canvas=[cw,ch],box=[left,top,left+w,top+h])

def preflight(record):
    model={'seedream-5.5':'seedream_5.5','seedream-5.0-pro':'seedream_5.0_pro'}[record['render_route']['model']]
    if not call('auth','status').get('loggedIn'):raise ValueError('即梦官方画布账号未登录。')
    with Image.open(record['image']) as img:w,h=img.size
    models=call('model','find',model,'--type','image')['items']
    for m in models:
        if m.get('model')!=model:continue
        for mode in m.get('modes',[]):
            if mode.get('name')!='i2i':continue
            flags={f['flag']:f for f in mode['flags']}
            if not all(k in flags for k in ('--ratio','--resolution','--count')):continue
            if '2K' not in flags['--resolution']['values'] or flags['--count']['min']>1:continue
            ratio,frame=frame_spec(w,h,flags['--ratio']['values'])
            if ratio:
                return dict(model=model,ratio=ratio,resolution='2K',frame=frame)
            raise ValueError(f'即梦没有适合 {w}×{h} 的预设画幅，本镜超出无拉伸适配范围，未提交。')
    raise ValueError('即梦未公布本镜所需的精确模型、原画幅或单张图生图规格。')

def pad_for_canvas(src,dst,frame):
    w,h=frame['source']; cw,ch=frame['canvas']; x,y,rx,by=frame['box']
    with Image.open(src) as source:
        if source.size!=(w,h):raise ValueError('底图尺寸已变化。')
        icc=source.info.get('icc_profile'); image=source.convert('RGB')
    wide=Image.new('RGB',(cw,h));wide.paste(image,(x,0))
    if x:wide.paste(ImageOps.mirror(image.crop((0,0,x,h))),(0,0))
    if cw-rx:wide.paste(ImageOps.mirror(image.crop((w-(cw-rx),0,w,h))),(rx,0))
    canvas=Image.new('RGB',(cw,ch));canvas.paste(wide,(0,y))
    if y:canvas.paste(ImageOps.flip(wide.crop((0,0,cw,y))),(0,0))
    if ch-by:canvas.paste(ImageOps.flip(wide.crop((0,h-(ch-by),cw,h))),(0,by))
    with dst.open('xb') as f:canvas.save(f,'PNG',**({'icc_profile':icc} if icc else {}))

def restore_frame(raw,dst,frame,ratio):
    w,h=frame['source']; cw,ch=frame['canvas']
    with Image.open(raw) as img:
        rw,rh=img.size
        if ratio_name(rw,rh,{ratio})!=ratio:
            raise ValueError(f'即梦返回 {rw}×{rh}，与报价使用的 {ratio} 不一致；已保留原始结果，未登记成图。')
        sx,sy=rw/cw,rh/ch
        x,y,rx,by=frame['box']
        img.resize((3840,round(3840*h/w)),Image.Resampling.LANCZOS,(x*sx,y*sy,rx*sx,by*sy)).save(dst,'PNG')

def read_node(data):
    if isinstance(data.get('node'),dict):return data['node']
    nodes=data.get('nodes',[])
    if len(nodes)==1 and isinstance(nodes[0].get('node'),dict):return nodes[0]['node']
    raise ValueError('即梦未找到唯一对应节点。')

def node_credits(data,node):
    q=data.get('quote',data)
    entries=q.get('items',[])
    if entries and (len(entries)!=1 or entries[0].get('nodeId')!=node):
        raise ValueError('即梦返回的报价节点与本镜不一致。')
    cost=q.get('totalMaxCredits',q.get('maxCredits'))
    if cost is None and entries:cost=entries[0].get('maxCredits')
    if type(cost) is not int or not 0<=cost<10000 or q.get('confirmable') is False:
        raise ValueError('即梦未返回可确认的积分上限，未提交生成。')
    return cost

def stage(records,shots,task,write):
    project=str(uuid.uuid4())
    write(task/'dreamina-canvas.json',dict(project=project))
    call('canvas','create','TX 返修 '+task.name[:8],'--project-id',project)
    args=['--project-id',project]
    for r,plan in zip(records,shots):
        f=Path(r['image'])
        with f.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=r['sha256']:
                raise ValueError('底图已变化，请重新提交审核。')
        spec=preflight(r)
        frame=spec['frame']
        if frame:
            staging=task/f"canvas-{r['key']}-21x9.png"
            if staging.exists():raise ValueError('本镜已有画幅适配暂存；请勿重复上传这一任务。')
            pad_for_canvas(f,staging,frame)
            f=staging
            plan['prompt']+='\n画幅适配：只对中间原始镜头区做返修，保留机位与构图；边缘细窄镜像带仅用于预设尺寸，将在输出时移除，不得扩展叙事、拉伸或挪动原镜头。'
        resource=str(uuid.uuid4())
        node='node_'+''.join(secrets.choice('0123456789abcdefghjkmnpqrstvwxyz') for _ in range(10))
        call('resource','upload','--type','image','--file',str(f),'--resource-id',resource,*args)
        call('node','create','image','--node-id',node,'--title',r['shot'],'--mode','i2i',
             '--model',spec['model'],'--ratio',spec['ratio'],'--resolution',spec['resolution'],
             '--count','1','--prompt',plan['prompt'],'--ref','res:'+resource,*args)
        plan['dreamina']=dict(project=project,node=node,resource=resource,submit_id=str(uuid.uuid4()),frame=frame)
    for plan in shots:
        ctx=plan['dreamina']
        ctx['credits']=node_credits(call('node','quote','--node-id',ctx['node'],*args),ctx['node'])
    return sum(x['dreamina']['credits'] for x in shots)

def execute(record,plan,out,task,write):
    ctx=plan['dreamina']; args=['--project-id',ctx['project']]; node=ctx['node']; sid=ctx['submit_id']
    if node_credits(call('node','quote','--node-id',node,*args),node)!=ctx['credits']:
        raise ValueError('即梦报价已改变，未提交生成。')
    marker=task/f"dreamina-{record['key']}.json"
    if marker.exists():raise ValueError(f'此镜已有提交记录，请查询 {sid}，不重复提交。')
    spec=preflight(record)
    if ctx.get('frame')!=spec['frame']:raise ValueError('即梦画幅适配与确认方案不同；未提交。')
    draft=read_node(call('node','show','--node-id',node,*args)).get('generation',{})
    expected=dict(model=spec['model'],ratio=spec['ratio'],resolution=spec['resolution'],mode='i2i',outputCount=1)
    if (any(draft.get(k)!=v for k,v in expected.items()) or draft.get('prompt')!=plan['prompt']
        or [r.get('id') for r in draft.get('references',[])]!=[ctx['resource']]):
        raise ValueError('即梦节点参数或底图与已确认计划不同，未提交生成。')
    write(marker,dict(state='submitting',submit_id=sid,project=ctx['project'],node=node))
    data={}
    try:
        data=call('node','edit','image','--node-id',node,'--submit-id',sid,
                  '--mode','i2i','--model',spec['model'],'--ratio',spec['ratio'],'--resolution',spec['resolution'],
                  '--count','1','--prompt',plan['prompt'],'--ref','res:'+ctx['resource'],
                  '--credit-ceiling',str(ctx['credits']),'--run','--wait','--timeout','8m',*args,timeout=500)
    except (ValueError,subprocess.TimeoutExpired):
        # Submission may already exist. Query this same ID only.
        try:
            data=call('operation','wait',sid,'--timeout','2m',*args,timeout=140)
        except (ValueError,subprocess.TimeoutExpired):
            raise ValueError(f'即梦还未取得终态，请按任务编号 {sid} 查询，不重复提交。') from None
    sub=data.get('submission') or data.get('operation') or data
    resources=sub.get('resources',[]) or data.get('resources',[])
    candidates=[r.get('resourceId') for r in resources if isinstance(r,dict) and r.get('resourceId') not in (None,ctx['resource'])]
    if not candidates:
        view=call('node','show','--node-id',node,*args)
        n=read_node(view)
        if str(n.get('status','')).lower() not in ('success','succeeded','completed'):
            raise ValueError(f'即梦任务 {sid} 没有可交付的新图。')
        candidates=[r.get('resourceId') for r in n.get('resources',[]) if isinstance(r,dict) and r.get('resourceId') not in (None,ctx['resource'])]
    if not candidates:raise ValueError(f'即梦任务 {sid} 没有返回新图资源。')
    raw=task/f"dreamina-{record['key']}-raw.png"
    call('resource','download',candidates[0],'--output',str(raw),*args)
    if spec['frame']:
        restored=task/f"dreamina-{record['key']}-original-frame.png"
        restore_frame(raw,restored,spec['frame'],spec['ratio'])
        return publish(record,out,task,restored)
    return publish(record,out,task,raw)
