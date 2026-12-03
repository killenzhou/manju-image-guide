"""Version-scoped review grading and non-destructive source materialization."""
from io import BytesIO
import hashlib
import json
import math
import os
import secrets

LIMITS={'exposure':2,'temperature':100,'tint':100,'contrast':50,'saturation':100,'lift':50,'gamma':50,'gain':50}
ALGORITHM='srgb-svg-v1'

def recipe(value):
    if not isinstance(value,dict) or set(value)-set(LIMITS):
        raise ValueError('调色参数格式不正确。')
    result={}
    for k,n in value.items():
        if type(n) not in (float,int) or not math.isfinite(n) or abs(n)>LIMITS[k]:
            raise ValueError('调色参数超出范围。')
        if n:
            result[k]=round(n,3)
    return result

def dbfile(root):
    return root/'.review-feedback'/'color-grades-v1.json'

def grades(root):
    try:return json.loads(dbfile(root).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:return {}

def version_recipe(data,row):
    item=data.get(row['key'],{})
    return recipe(item['values']) if item.get('sha256')==row['sha256'] else {}

def save(root,row,values,write):
    data=grades(root)
    if values:data[row['key']]=dict(sha256=row['sha256'],values=values)
    else:data.pop(row['key'],None)
    write(dbfile(root),data)

def materialize(root,row,source,values):
    if not values:return source
    digest=hashlib.sha256(json.dumps([ALGORITHM,row['sha256'],values],sort_keys=True).encode()).hexdigest()[:20]
    parent=(root/'.review-feedback'/'graded-images').resolve()
    if not parent.is_relative_to(root):raise ValueError('调色图存储目录不在项目内。')
    dest=parent/f"{row['key']}-{digest}.png"
    if dest.is_file():return dest
    parent.mkdir(parents=True,exist_ok=True)
    from PIL import Image, ImageCms
    import numpy as np
    v=lambda k:values.get(k,0)
    gain=(2**v('exposure'))*(1+v('contrast')/100)
    balance=np.array([1+v('temperature')/400+v('tint')/500,1-v('tint')/500,1-v('temperature')/400+v('tint')/500],dtype='float32')
    offsets=(1-(1+v('contrast')/100))*.5
    lift=v('lift')/250
    amp=1+v('gain')/100-lift
    power=2**(-v('gamma')/50)
    sat=1+v('saturation')/100
    luma=np.array([.213,.715,.072],dtype='float32')
    srgb=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
    tmp=dest.with_suffix(f'.{secrets.token_hex(5)}.tmp')
    try:
        with Image.open(source) as raw:
            pixels=raw.convert('RGBA')
            alpha=pixels.getchannel('A')
            rgb=pixels.convert('RGB')
            if profile:=raw.info.get('icc_profile'):
                try:rgb=ImageCms.profileToProfile(rgb,BytesIO(profile),srgb,outputMode='RGB')
                except (OSError,ValueError,ImageCms.PyCMSError):pass
            result=Image.new('RGB',rgb.size)
            for y in range(0,rgb.height,256):
                block=rgb.crop((0,y,rgb.width,min(y+256,rgb.height)))
                a=np.asarray(block,dtype='float32')/255
                a=np.clip(a*(balance*gain)+offsets,0,1)
                a=np.clip(amp*(a**power)+lift,0,1)
                grey=(a*luma).sum(axis=2,keepdims=True)
                a=np.clip(grey+(a-grey)*sat,0,1)
                result.paste(Image.fromarray(np.rint(a*255).astype('uint8')),(0,y))
            if alpha.getextrema()!=(255,255):result.putalpha(alpha)
            result.save(tmp,format='PNG',icc_profile=srgb.tobytes())
        os.replace(tmp,dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest
