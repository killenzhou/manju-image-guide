"""Fill missing review evidence only from registered same-shot sources."""
import json
import re
import shutil
import subprocess
from pathlib import Path

SHOT=re.compile(r'ep(\d{3})_sc(\d{3})_\d{3}[a-z]?(?![a-z0-9])',re.I)
KINDS=('layout','storyboard')

def index_path(root):
    return root/'.review-feedback'/'evidence-v1.json'

def read_index(root):
    try: return json.loads(index_path(root).read_text(encoding='utf-8'))
    except FileNotFoundError: return {}

def shot_id(row):
    for field in ('reviewShot','shot','id'):
        if match:=SHOT.search(str(row.get(field) or '')):
            return match[0].lower()

def apply(root,items,media,asset):
    import urllib.parse
    index=read_index(root)
    for group in items.values():
        for row in group.values():
            for kind,rec in index.get(row['key'],{}).items():
                if kind not in KINDS or row.get(kind):continue
                dst=(root/rec['path']).resolve()
                if dst.is_relative_to(root) and dst.is_file():
                    media.add(dst)
                    row[kind]=asset(dst)
                    row.setdefault('evidenceSource',{})[kind]=rec['source']

def ffmpeg_exe():
    exe=shutil.which('ffmpeg')
    if exe:return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError,RuntimeError):
        return None

def ep004_refs(root,project):
    """Read the verified landmark map and use the embedded same-time panel."""
    folder=project/'work'/'EP004_LandmarkShots'
    manifest=folder/'manifest.json'
    if not manifest.is_file():return {}
    table={}
    for rec in json.loads(manifest.read_text(encoding='utf-8-sig')):
        shot=shot_id({'shot':rec.get('shot_id')})
        if not shot:continue
        raw=str(rec.get('plate_path','')).replace(chr(92),'/').split('/')[-1]
        path=folder/'plates'/raw
        stamp=rec.get('t_sec')
        if raw and path.is_file() and SHOT.search(raw) and SHOT.search(raw)[0].lower()==shot and type(stamp) in (int,float):
            table[shot]=(path,stamp)
    return table

def import_layout(root,shot,source):
    from PIL import Image
    dest=root/'.review-feedback'/'evidence'/f'{shot}_landmark_layout.png'
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not dest.is_file():
        with Image.open(source) as img:img.verify()
        shutil.copyfile(source,dest)
    return dict(path=dest.relative_to(root).as_posix(),source='同镜制作清单：'+source.name)

def panel_at(root,shot,stamp,cap):
    import cv2
    import numpy as np
    dest=root/'.review-feedback'/'evidence'/f'{shot}_embedded_storyboard.png'
    if not dest.is_file():
        if not cap or not cap.isOpened() or not 0<=stamp<cap.get(cv2.CAP_PROP_FRAME_COUNT)/max(1,cap.get(cv2.CAP_PROP_FPS)):
            return None
        cap.set(cv2.CAP_PROP_POS_MSEC,stamp*1000)
        ok,frame=cap.read()
        # EP004 reviewed master is 2800x858; do not apply this panel geometry to other exports.
        if not ok or frame.shape[:2]!=(858,2800):return None
        panel=frame[:,:876]
        g=cv2.cvtColor(panel,cv2.COLOR_BGR2GRAY)
        if g.mean()<5 or (g>24).mean()<.01:return None
        ys=np.flatnonzero(g.max(axis=1)>12)
        xs=np.flatnonzero(g.max(axis=0)>12)
        if not len(xs) or not len(ys) or xs[-1]-xs[0]<120 or ys[-1]-ys[0]<70:return None
        dest.parent.mkdir(parents=True,exist_ok=True)
        # Extract the embedded picture panel, not a crop of the delivered image.
        ok, png=cv2.imencode('.png',panel[ys[0]:ys[-1]+1,xs[0]:xs[-1]+1])
        if not ok:return None
        dest.write_bytes(png.tobytes())
    return dict(path=dest.relative_to(root).as_posix(),source=f'EP004_ly.mov｜同镜清单 {stamp:g}s 的内嵌分镜')

def fill(root,project,catalog,scope,progress=None):
    import urllib.parse
    from review_server import write
    index=read_index(root)
    total=sum(not row.get(kind) for row in catalog[scope].values()
              if not row.get('archived') for kind in KINDS)
    def report(done,filled,missing):
        if progress is not None:progress(done,total,filled,missing)
    report(0,0,0)
    exact={}
    landmarks=ep004_refs(root,project) if scope=='EP004' else {}
    cap=None
    if landmarks:
        import cv2
        cap=cv2.VideoCapture(str(project.parent/'Video_Final/Layout/EP004_ly.mov'))
    for row in catalog[scope].values():
        shot=shot_id(row)
        if not shot or row.get('archived'):continue
        for kind in KINDS:
            url=row.get(kind,'')
            if not url.startswith('/media/'):continue
            source=(root/urllib.parse.unquote(url[7:])).resolve()
            if source.is_relative_to(root) and source.is_file() and (m:=SHOT.search(source.stem)) and m[0].lower()==shot:
                exact.setdefault((shot,kind),set()).add(source)
    filled=0
    unresolved=[]
    video_cache={}
    recovered={}
    for row in catalog[scope].values():
        if row.get('archived'):continue
        shot=shot_id(row)
        missing=[kind for kind in KINDS if not row.get(kind)]
        if not missing:continue
        key=row['key']
        for kind in missing:
            candidates=exact.get((shot,kind),set())
            if len(candidates)==1:
                path=next(iter(candidates))
                rec=dict(path=path.relative_to(root).as_posix(),source='已登记同镜证据：'+path.name)
            elif shot in landmarks:
                if (shot,kind) not in recovered:
                    source,stamp=landmarks[shot]
                    recovered[shot,kind]=import_layout(root,shot,source) if kind=='layout' else panel_at(root,shot,stamp,cap)
                rec=recovered[shot,kind]
            elif shot and kind=='layout' and not candidates:
                if shot not in video_cache:
                    m=SHOT.fullmatch(shot)
                    scene=project.parent/f'EP{m[1]}'/'Layout'/'Story'/'Pr'/f'sc{m[2]}'
                    mov=next((p for p in scene.glob('*.mov') if p.stem.casefold()==shot+'_ly'),None)
                    match=None
                    if mov and (exe:=ffmpeg_exe()):
                        dest=root/'.review-feedback'/'evidence'/f'{shot}_layout.png'
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        try:
                            result=subprocess.run([exe,'-y','-hide_banner','-loglevel','error','-i',str(mov),'-frames:v','1',str(dest)],
                                              timeout=15,capture_output=True)
                        except (OSError,subprocess.TimeoutExpired):
                            result=None
                        if result and result.returncode==0 and dest.is_file() and dest.stat().st_size:
                            match=dict(path=dest.relative_to(root).as_posix(),source=f'{mov.name}｜首帧（仅用于审核对照）')
                    video_cache[shot]=match
                rec=video_cache[shot]
            else:
                rec=None
            if rec:
                index.setdefault(key,{})[kind]=rec
                filled+=1
            else:
                unresolved.append(f"{shot or row['id']} {'Layout' if kind=='layout' else '分镜'}")
            report(filled+len(unresolved),filled,len(unresolved))
    if cap:cap.release()
    if filled: write(index_path(root),index)
    return dict(filled=filled,missing=len(unresolved),examples=list(dict.fromkeys(unresolved))[:6])
