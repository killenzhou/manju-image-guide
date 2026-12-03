"""Official local Dreamina Canvas CLI, using separate upload and paid gates."""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import uuid
from pathlib import Path
from PIL import Image
from a2e_repair import ratio_name,RATIOS,publish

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

def preflight(record):
    model={'seedream-5.5':'seedream_5.5','seedream-5.0-pro':'seedream_5.0_pro'}[record['render_route']['model']]
    if not call('auth','status').get('loggedIn'):raise ValueError('即梦官方画布账号未登录。')
    with Image.open(record['image']) as img:ratio=ratio_name(*img.size,RATIOS)
    if not ratio:raise ValueError('即梦原生没有与本镜原比例匹配的预设画幅。')
    models=call('model','find',model,'--type','image')['items']
    for m in models:
        if m.get('model')!=model:continue
        for mode in m.get('modes',[]):
            if mode.get('name')!='i2i':continue
            flags={f['flag']:f for f in mode['flags']}
            if ratio in flags['--ratio']['values'] and '2K' in flags['--resolution']['values'] and flags['--count']['min']<=1:
                return dict(model=model,ratio=ratio,resolution='2K')
    raise ValueError('即梦未公布本镜所需的精确模型、原画幅或单张图生图规格。')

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
        resource=str(uuid.uuid4())
        node='node_'+''.join(secrets.choice('0123456789abcdefghjkmnpqrstvwxyz') for _ in range(10))
        call('resource','upload','--type','image','--file',str(f),'--resource-id',resource,*args)
        call('node','create','image','--node-id',node,'--title',r['shot'],'--mode','i2i',
             '--model',spec['model'],'--ratio',spec['ratio'],'--resolution',spec['resolution'],
             '--count','1','--prompt',plan['prompt'],'--ref','res:'+resource,*args)
        plan['dreamina']=dict(project=project,node=node,resource=resource,submit_id=str(uuid.uuid4()))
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
    return publish(record,out,task,raw)
