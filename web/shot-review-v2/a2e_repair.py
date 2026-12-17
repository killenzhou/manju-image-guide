"""A2E shot edit transport. Quotes do not upload project data."""
import importlib.util
import json
import mimetypes
import os
import re
import time
import urllib.request
import uuid
from pathlib import Path
from PIL import Image

API='/api/v1'
RATIOS={'1:1','4:3','3:4','16:9','9:16','2:3','3:2','21:9'}
GPT_RATIOS=RATIOS|{'2:1','1:2','3:1','1:3','5:4','4:5','9:21','27:16','16:27','9:8','8:9'}
NANO_RATIOS=RATIOS|{'4:5','5:4','1:4','4:1','1:8','8:1'}

def a2e():
    path=Path(os.environ.get('TX_A2E_SCRIPT') or Path.home()/'.codex/skills/a2e/scripts/a2e.py')
    if not path.is_file():raise ValueError('未找到 A2E API 工具，请配置 TX_A2E_SCRIPT。')
    spec=importlib.util.spec_from_file_location('tx_a2e_skill',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def request(method,endpoint,body=None,*,single=False):
    try:
        data=a2e().request(method,endpoint,body)
    except SystemExit as e:
        s=str(e)
        # Never send token-bearing responses or URLs to the review panel.
        match=re.search(r'HTTP (\d{3})',s)
        raise ValueError('A2E API HTTP '+match[1] if match else 'A2E 登录或接口请求失败。') from None
    if not isinstance(data,dict) or data.get('code')!=0:
        code=data.get('code') if isinstance(data,dict) else None
        safe_code=code if isinstance(code,int) or isinstance(code,str) and re.fullmatch('[A-Za-z0-9_]{1,64}',code) else '未知'
        raise ValueError(f'A2E 拒绝请求（{safe_code}）。')
    value=data.get('data')
    if single and isinstance(value,list) and len(value)==1:
        value=value[0]
    if not isinstance(value,dict):
        raise ValueError('A2E 返回意外的任务数量或回执格式，请先查平台记录，勿重复提交。')
    return value

def ratio_name(w,h,supported):
    matching=[s for s in supported if abs(round(3840*h/w)-round(3840*int(s.split(':')[1])/int(s.split(':')[0])))<=2]
    return sorted(matching)[0] if matching else None

def params(record,prompt='Image edit quote',input_urls=None):
    model=record['render_route']['model']
    with Image.open(record['image']) as img:w,h=img.size
    urls=input_urls if input_urls is not None else ['https://example.com/quote-only.png']
    if model=='seedream-5.5':
        # Maintain the input aspect ratio; 2K is the provider tier, not the delivery size.
        scale=min(1,2048/max(w,h))
        ww,hh=round(w*scale),round(h*scale)
        if abs(round(3840*hh/ww)-round(3840*h/w))>2:raise ValueError('A2E 可请求的取整尺寸超出原画幅容差。')
        return API+'/userText2Image/start',dict(prompt=prompt,model_type='seedream',model_version='5.5',
                    width=ww,height=hh,resolution='2K',output_format='png',input_images=urls)
    if model=='seedream-5.0-pro':
        ratio=ratio_name(w,h,RATIOS)
        if not ratio:raise ValueError('A2E Seedream 5.0 Pro 只接受预设画幅，本镜原比例未匹配，请选择支持原画幅的路线。')
        return API+'/userText2Image/start',dict(prompt=prompt,model_type='seedream',model_version='5.0-pro',
                     aspect_ratio=ratio,resolution='2K',input_images=urls)
    if model=='nano-banana-3':
        ratio=ratio_name(w,h,NANO_RATIOS) or 'auto'
        return API+'/userNanoBanana/start',dict(name='TX shot revision',prompt=prompt,model=model,
                     aspect_ratio=ratio,image_size='2K',input_images=urls)
    if model=='gpt-image-2.6-sunburst':
        ratio=ratio_name(w,h,GPT_RATIOS)
        if not ratio:raise ValueError('A2E GPT Image 2.6 Sunburst 预设画幅与本镜不匹配。')
        return API+'/userGptImage/start',dict(name='TX shot revision',prompt=prompt,model=model,
                     aspect_ratio=ratio,resolution='2K',quality='medium',output_format='png',input_images=urls)
    raise ValueError('未知 A2E 改图模型')

def quote(record):
    endpoint,body=params(record)
    q=request('POST',API+'/generation/quote',dict(endpoint=endpoint,requestBody=body,count=1))
    cost=q.get('coins')
    if not q.get('available') or q.get('exact') is not True or type(cost) not in (int,float) or not 0<cost<10000:
        raise ValueError('A2E 未返回可用的单张报价，未上传素材。')
    return cost

def upload(path):
    mime=mimetypes.guess_type(path.name)[0] or 'image/png'
    size=path.stat().st_size
    ticket=request('POST',API+'/r2/upload-presigned-url',dict(key=f'tx-repair-{uuid.uuid4().hex}{path.suffix}',
                        purpose='STAGING',contentType=mime,fileSize=size))
    if not all(str(ticket.get(k,'')).startswith('https://') for k in ('uploadUrl','cdnUrl')):
        raise ValueError('A2E 未返回 HTTPS 上传地址。')
    put=urllib.request.Request(ticket['uploadUrl'],data=path.read_bytes(),method='PUT',
                                headers={'Content-Type':mime,'Content-Length':str(size)})
    try:
        with urllib.request.urlopen(put,timeout=120):pass
    except OSError:raise ValueError('A2E 素材上传失败，未开始改图。') from None
    return ticket['cdnUrl']

def execute(record,prompt,out,task_dir,expected,write):
    from PIL import Image
    src=Path(record['image'])
    import hashlib
    with src.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=record['sha256']:
            raise ValueError('已确认的底图内容有变化，未上传。')
    if quote(record)!=expected:
        raise ValueError('A2E 报价变化，未上传、未提交。')
    marker=task_dir/f"a2e-{record['key']}.json"
    if marker.exists():raise ValueError('本镜已有提交通路记录，请按任务编号查结果，不重复提交。')
    url=upload(src)
    endpoint,body=params(record,prompt,[url])
    write(marker,dict(state='submitting',endpoint=endpoint))
    submitted=request('POST',endpoint,body,single=True)
    if submitted.get('nsfw_detected'):
        raise ValueError('A2E 内容审核拦截了本次请求，未生成图片。')
    id=submitted.get('_id')
    if not isinstance(id,str) or not re.fullmatch('[A-Za-z0-9_-]{6,100}',id):
        raise ValueError('A2E 未返回任务号，请检查平台任务记录，勿重复提交。')
    write(marker,dict(state='submitted',task_id=id,endpoint=endpoint))
    return recover(record,out,task_dir,endpoint,id,write)

def recover(record,out,task_dir,endpoint,id,write):
    if not isinstance(id,str) or not re.fullmatch('[A-Za-z0-9_-]{6,100}',id):
        raise ValueError('A2E 任务号无效。')
    marker=task_dir/f"a2e-{record['key']}.json"
    if 'userGptImage' in endpoint:
        detail=API+'/userGptImage/detail/'+id
    elif 'userNanoBanana' in endpoint:
        detail=API+'/userNanoBanana/detail/'+id
    else:
        detail=API+'/userText2Image/'+id
    for _ in range(100):
        d=request('GET',detail)
        state=str(d.get('current_status','')).lower()
        if state in ('success','completed','done','succeed','succeeded'):
            url=d.get('result_image_url') or d.get('image_url')
            if not url:
                arr=d.get('result_image_urls') or d.get('image_urls') or []
                url=arr[0] if arr else None
            if not isinstance(url,str) or not url.startswith('https://'):raise ValueError('A2E 任务已结束但没有返回图片地址。')
            break
        if state in ('failed','fail','error','cancelled','canceled','refunded'):raise ValueError(f'A2E 任务未产出图片（{state}，任务号 {id}）。')
        time.sleep(3)
    else:raise ValueError(f'A2E 等待超时，任务号 {id}，请查原任务。')
    raw=task_dir/f"a2e-{record['key']}-raw.png"
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'image/*'})
        with urllib.request.urlopen(req,timeout=90) as response, raw.open('wb') as f:
            import shutil
            shutil.copyfileobj(response,f)
    except OSError:raise ValueError(f'A2E 图片尚未下载成功，任务号 {id}。') from None
    target=publish(record,out,task_dir,raw)
    write(marker,dict(state='downloaded',task_id=id,file=target.name))
    return target

def publish(record,out,task_dir,raw):
    with Image.open(raw) as img:
        w,h=img.size
        target=out/f"TX_Repair_{record['shot']}_{task_dir.name[:8]}_4K.png"
        if target.exists():raise ValueError('返修成图路径已存在，不覆盖。')
        img.resize((3840,round(3840*h/w)),Image.Resampling.LANCZOS).save(target,'PNG')
    return target
