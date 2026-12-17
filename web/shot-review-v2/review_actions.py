"""Group controls, repair dispatch and wireless endpoints."""
import json
import re
import secrets
import urllib.parse
from pathlib import Path

def attach(S, write, inside, sha, date):
    import time
    from repairs import Repairs
    from wireless import Wireless
    from speech import Speech
    from repair_policy import normalize_issues, render_route, planner_choice, paid_cap, default_paid_cap
    import os

    def read(p, default):
        return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else default

    def start(project):
        S['wireless'] = Wireless(int(os.environ.get('TX_MIC_SETUP_PORT','8774')),int(os.environ.get('TX_MIC_PORT','8775')))
        S['repairs'] = Repairs(S['root'],project)
        S['speech'] = Speech(S['root'],write)
        if os.environ.get('TX_MIC_DISABLED') != '1':
            S['wireless'].start()

    def preferences():
        return read(S['root']/'.review-display.json',{})

    def path(r):
        p = (S['root']/r['path']).resolve()
        if not inside(p,S['root']) or sha(p)!=r['sha256']:
            raise ValueError('本地成图已改动或移动，请刷新')
        return p

    def group(r):
        return [x for x in S['rows'].values() if (x['scope'],x['shot'])==(r['scope'],r['shot'])]

    def remove(items):
        targets = []
        active = set()
        for job in S['repairs'].root.glob('*/state.json'):
            if read(job,{}).get('state') in ('queued','running'):
                active.update(x['key'] for x in read(job.parent/'feedback.json',[]))
        for r in items:
            if r['key'] in active:
                raise ValueError('这个版本正在返修，稍后再删除')
            p = path(r)
            side = p.with_suffix('.qa.json')
            targets.append((r,p,side if inside(side,S['root']) and read(side,{}).get('sha256')==r['sha256'] else None))
        done, errors = [], []
        for r,p,side in targets:
            try:
                p.unlink()
                done.append(r['key'])
                S['media'].discard(p)
                S['rows'].pop(r['key'],None)
                if side:
                    side.unlink()
            except OSError as exc:
                errors.append(f"{r['version']}：{exc}")
        return dict(deleted=done,warning='；'.join(errors))

    def body(h):
        n = int(h.headers.get('Content-Length',0))
        if not 0<n<=2*1024**2:
            raise ValueError('反馈内容为空或过大')
        return json.loads(h.rfile.read(n))

    transcript_route=re.compile(r'/transcript/([a-f0-9]{24})/([a-f0-9]{32})')

    def clip_path(key,sid):
        folder=(S['root']/'.review-feedback'/key).resolve()
        if key not in S.get('rows',{}) or not folder.is_relative_to(S['root']):
            raise ValueError('未找到对应版本')
        for rec in read(folder/'sessions.json',[]):
            if rec['id']==sid:
                p=(folder/Path(rec['url']).name).resolve()
                if inside(p,folder):
                    return p
        raise ValueError('未找到这段录音')

    def get(h, route):
        if route=='/wireless':
            h.send(200,S['wireless'].status())
        elif route=='/wireless-qr':
            qr=S['wireless'].qr
            h.send(200,qr.encode(),'image/svg+xml') if qr else h.send(404,{})
        elif m:=transcript_route.fullmatch(route):
            try:
                clip_path(*m.groups())
                h.send(200,S['speech'].status(*m.groups()))
            except (OSError,ValueError) as exc:
                h.send(404,{'error':str(exc)})
        elif m:=re.fullmatch(r'/repairs/((?:[a-f0-9]{24},){0,39}[a-f0-9]{24})',route):
            out=[]
            for id in m[1].split(','):
                try:
                    out.append(S['repairs'].status(id))
                except (OSError, ValueError):
                    continue
            h.send(200,out)
        elif m:=re.fullmatch(r'/repair/([a-f0-9]{24})',route):
            h.send(200,S['repairs'].status(m[1]))
        elif route=='/proxy-config':
            import antigravity_proxy
            h.send(200,antigravity_proxy.public_config(S['root']))
        else:
            return False
        return True

    def visual_context(r,feedback):
        continuity=[]
        if re.search(r'前后镜|前一镜|后一镜|相邻|接上|统一光|同一套|同一件|同款|参照|对齐|衣服.*色|衣料.*色|服装.*色|战甲.*色',feedback):
            pattern=r'(?i)ep(\d{3})_sc(\d{3})_(\d{3})([a-z]?)'
            match=re.search(pattern,r.get('reviewShot') or r['shot'])
            if match:
                sides={}
                current=(int(match[3]),match[4].lower())
                for neighbor in list(S['rows'].values()):
                    nm=re.search(pattern,neighbor.get('reviewShot') or neighbor['shot'])
                    if (not nm or nm.groups()[:2]!=match.groups()[:2] or
                        neighbor['scope']!=r['scope'] or neighbor.get('archived') or neighbor.get('temporary')):
                        continue
                    pos=(int(nm[3]),nm[4].lower())
                    if pos==current:continue
                    side=0 if pos<current else 1
                    score=(abs(pos[0]-current[0]),pos[1]!=current[1],not neighbor.get('primary'),-neighbor.get('order',1))
                    candidate=(S['root']/neighbor['path']).resolve()
                    if inside(candidate,S['root']) and (side not in sides or score<sides[side][0]):
                        sides[side]=(score,dict(direction='前镜' if side==0 else '后镜',shot=neighbor.get('reviewShot') or neighbor['shot'],version=neighbor['version'],file=str(candidate)))
                continuity=[sides[k][1] for k in sorted(sides)]
        return continuity

    def post(h,u):
        from review_grade import grades,version_recipe,save as save_grade,recipe,materialize
        def render_source(row,data):
            original=path(row)
            values=version_recipe(data,row)
            return materialize(S['root'],row,original,values),values
        grade=re.fullmatch(r'/color-grade/([a-f0-9]{24})',u.path)
        if grade:
            try:
                row=S.get('rows',{}).get(grade[1])
                req=body(h)
                if not row or not isinstance(req,dict) or req.get('sha256')!=row['sha256']:
                    raise ValueError('调色未保存：镜头版本已变化，请刷新。')
                values=recipe(req.get('values'))
                save_grade(S['root'],row,values,write)
                h.send(200,{'values':values})
            except (OSError,ValueError) as exc:
                h.send(400,{'error':str(exc)})
            return True
        decision=re.fullmatch(r'/decision/([a-f0-9]{24})',u.path)
        if decision:
            try:
                key=decision[1]
                r=S.get('rows',{}).get(key)
                if not r or r.get('archived'):
                    raise ValueError('版本不存在或仅供查阅')
                rec=body(h)
                if not isinstance(rec,dict) or rec.get('status')!='通过' or rec.get('sha256')!=r['sha256']:
                    raise ValueError('审核结果与当前版本不匹配')
                path(r)
                target=S['root']/'.review-feedback'/key/'decision.json'
                if not target.resolve().is_relative_to(S['root']):
                    raise ValueError('审核记录目录无效')
                entry={k:rec[k] for k in ('feedback','basis','checks','evidence','marks') if k in rec}
                entry.update(key=key,id=r['id'],sha256=r['sha256'],version=r['version'],status='通过',
                             at=date(time.time()),approvalSource='manual-review')
                write(target,entry)
                h.send(200,entry)
            except (OSError,ValueError) as exc:
                h.send(409,{'error':str(exc)})
            return True
        if t:=transcript_route.fullmatch(u.path):
            try:
                p=clip_path(*t.groups())
                h.send(200,S['speech'].enqueue(*t.groups(),p,retry=True))
            except (OSError,ValueError) as exc:
                h.send(400,{'error':str(exc)})
            return True
        m=re.fullmatch(r'/(delete|prune|promote|mic-start|mic-stop|mic-cancel)/([a-f0-9]{24})',u.path)
        approval=re.fullmatch(r'/repair-confirm/([a-f0-9]{24})',u.path)
        if approval:
            try:
                h.send(202,S['repairs'].confirm_external(approval[1],body(h)))
            except (OSError,ValueError) as exc:
                h.send(409,{'error':str(exc)})
            return True
        retry=re.fullmatch(r'/repair-retry/([a-f0-9]{24})',u.path)
        if retry:
            try:
                data=grades(S['root'])
                def retry_grade(key):
                    row=S.get('rows',{}).get(key)
                    if not row or row.get('archived'):raise ValueError('原返修镜头版本已移除。')
                    f,values=render_source(row,data)
                    return dict(image=str(f),sha256=sha(f) if values else row['sha256'],
                                source_sha256=row['sha256'],color_grade=values)
                h.send(202,S['repairs'].retry(retry[1],body(h),lambda key,feedback:visual_context(S['rows'][key],feedback) if key in S.get('rows',{}) else None,retry_grade))
            except (OSError,ValueError) as exc:
                h.send(409,{'error':str(exc)})
            return True
        cancel=re.fullmatch(r'/repair-cancel/([a-f0-9]{24})',u.path)
        if cancel:
            try:
                h.send(200,S['repairs'].cancel(cancel[1]))
            except (OSError, ValueError) as exc:
                h.send(409,{'error':str(exc)})
            return True
        if u.path=='/export-pur':
            import tempfile
            from pur_export import export_episode_pur
            try:
                req=body(h)
                if not isinstance(req,dict):
                    raise ValueError('请求格式无效')
                scope=str(req.get('scope') or '').strip()
                keys=req.get('keys')
                if not isinstance(keys,list) or not keys:
                    raise ValueError('当前批次没有可导出的镜头')
                shot_items=[]
                color_grades=grades(S['root'])
                for key in keys:
                    r=S.get('rows',{}).get(key)
                    if not r:
                        continue
                    layout_path=None
                    raw_layout=r.get('layout')
                    if isinstance(raw_layout,str) and raw_layout.startswith('/media/'):
                        cand=(S['root']/urllib.parse.unquote(raw_layout[7:])).resolve()
                        if inside(cand,S['root']) and cand.is_file():
                            layout_path=cand
                    shot_items.append((str(r.get('shot') or r.get('id') or key), render_source(r,color_grades)[0], layout_path))
                if not shot_items:
                    raise ValueError('未找到可导出的本地成图')
                with tempfile.TemporaryDirectory() as tmpdir:
                    out_file=Path(tmpdir)/'export.pur'
                    export_episode_pur(scope, shot_items, out_file)
                    h.send(200, out_file.read_bytes(), 'application/octet-stream')
            except (OSError, ValueError) as exc:
                h.send(400,{'error':str(exc)})
            return True
        if u.path=='/proxy-config':
            import antigravity_proxy
            try:
                req=body(h)
                h.send(200,antigravity_proxy.save_config(S['root'],req,write))
            except (OSError,ValueError) as exc:
                h.send(400,{'error':str(exc)})
            return True
        if u.path=='/proxy-models':
            import antigravity_proxy
            try:
                n=int(h.headers.get('Content-Length',0))
                req=json.loads(h.rfile.read(n)) if n>0 else {}
                if not isinstance(req,dict):
                    raise ValueError('请求格式无效')
                saved=antigravity_proxy.load_config(S['root'])
                base_url=req.get('base_url') or saved['base_url']
                if req.get('clear_api_key') is True:
                    api_key=''
                elif isinstance(req.get('api_key'),str) and req['api_key'].strip():
                    api_key=req['api_key'].strip()
                elif req.get('use_saved_key',True):
                    api_key=saved['api_key']
                else:
                    api_key=''
                res=antigravity_proxy.fetch_models(base_url,api_key)
                if req.get('save'):
                    patch={'base_url':res['base_url'],'models_cache':res['models']}
                    if req.get('clear_api_key') is True:
                        patch['clear_api_key']=True
                    elif isinstance(req.get('api_key'),str) and req['api_key'].strip():
                        patch['api_key']=req['api_key'].strip()
                    for field in ('planner_model','image_model'):
                        if isinstance(req.get(field),str) and req[field].strip():
                            patch[field]=req[field].strip()
                    res['config']=antigravity_proxy.save_config(S['root'],patch,write)
                h.send(200,res)
            except (OSError,ValueError) as exc:
                h.send(400,{'error':str(exc)})
            return True
        if not m and u.path!='/repair':
            return False
        try:
            if u.path=='/repair':
                arr = body(h)
                if not isinstance(arr,list) or not 1<=len(arr)<=80:
                    raise ValueError('请选择 1–80 个待返修镜头')
                records, seen = [], set()
                color_grades=grades(S['root'])
                for req in arr:
                    r=S['rows'].get(req['key'])
                    if not r or r.get('archived') or (r['scope'],r['shot']) in seen:
                        raise ValueError('存在未识别的版本，或同镜选择了多个版本')
                    seen.add((r['scope'],r['shot']))
                    route=render_route(req.get('render_route'))
                    planner=planner_choice(req.get('planner'))
                    raw_cap=req.get('paid_cap')
                    cap=paid_cap(default_paid_cap(route) if raw_cap is None else raw_cap,route)
                    if records and records[0]['paid_cap']!=cap:
                        raise ValueError('同批返修须使用同一个积分总上限。')
                    if records and records[0]['render_route']!=route:
                        raise ValueError('同批返修须使用同一出图路线')
                    if records and records[0]['planner']!=planner:
                        raise ValueError('同一次批量返修须使用同一组整理模型配置')
                    f,grade_values=render_source(r,color_grades)
                    feedback=str(req.get('feedback','')).strip()
                    marks=req.get('marks',{})
                    if not isinstance(marks,dict):
                        raise ValueError('批注格式不匹配')
                    folder=S['root']/'.review-feedback'/r['key']
                    audio=[{**rec,'file':str(folder/Path(rec['url']).name)} for rec in read(folder/'sessions.json',[])]
                    selected_qa=normalize_issues(req.get('selected_qa',[]))
                    if audio and not (feedback or selected_qa):
                        raise ValueError('这个镜头有录音。请先确认转写并加入修改意见，或直接填写文字意见')
                    if not (feedback or selected_qa or any(marks.values()) or audio):
                        raise ValueError('先写修改意见、圈画或录音')
                    refs={}
                    for lay in ('layout','storyboard','art'):
                        if val:=r.get(lay):
                            ref=(S['root']/urllib.parse.unquote(val[7:])).resolve()
                            if ref in S['media'] and inside(ref,S['root']):
                                refs[lay]=str(ref)
                    continuity=visual_context(r,feedback)
                    records.append(dict(key=r['key'],shot=r['shot'],label=r.get('reviewShot'),scope=r['scope'],version=r['version'],
                                        sha256=sha(f) if grade_values else r['sha256'],image=str(f),size=r.get('size'),refs=refs,
                                        source_sha256=r['sha256'],color_grade=grade_values,
                                        feedback=feedback,marks=marks,audio=audio,selected_qa=selected_qa,
                                        design_review=req.get('design_review') is True,render_route=route,planner=planner,continuity_refs=continuity,paid_cap=cap))
                job=secrets.token_hex(12)
                S['repairs'].submit(job,records)
                h.send(202,{'id':job})
                return True
            action,key=m.groups()
            r=S['rows'].get(key)
            if not r:
                raise ValueError('版本不存在，请刷新')
            if r.get('archived'):
                raise ValueError('这是旧批档案，仅供查阅')
            if action=='promote':
                path(r)
                settings=preferences()
                settings.setdefault(r['scope'],{})[r['shot']]=key
                write(S['root']/'.review-display.json',settings)
                h.send(200,{})
            elif action=='prune':
                others=[x for x in group(r) if x['key']!=key]
                wanted=body(h)
                saved=preferences().get(r['scope'],{}).get(r['shot'])
                if (saved and any(x['key']==saved for x in others)) or set(wanted)!={x['key'] for x in others}:
                    raise ValueError('组内版本已变化，请刷新后再操作')
                path(r)
                h.send(200,remove(others))
            elif action=='delete':
                res=remove([r])
                h.send(200 if res['deleted'] else 400,res if res['deleted'] else {'error':res['warning']})
            else:
                sid=urllib.parse.parse_qs(u.query).get('id',[''])[0]
                if not re.fullmatch(r'[a-f0-9]{32}',sid):
                    raise ValueError('录音会话不匹配')
                w=S['wireless']
                if action=='mic-start':
                    w.begin(key,sid)
                    h.send(200,{})
                else:
                    data,lead=w.finish(key,sid,cancel=action=='mic-cancel')
                    if data is None:
                        h.send(200,{})
                    else:
                        folder=S['root']/'.review-feedback'/key
                        if not folder.resolve().is_relative_to(S['root']):
                            raise ValueError('录音目录不在输出目录内')
                        folder.mkdir(parents=True,exist_ok=True)
                        name=secrets.token_hex(8)+'.wav'
                        (folder/name).write_bytes(data)
                        meta=folder/'sessions.json'
                        rec=dict(url=f'/audio/{key}/{name}',at=date(time.time()),id=sid,kind='wireless',lead=lead)
                        write(meta,[*read(meta,[]),rec])
                        rec['transcript']=S['speech'].enqueue(key,sid,folder/name)
                        h.send(200,rec)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            h.send(400,{'error':str(exc)})
        return True

    return start,preferences,get,post
