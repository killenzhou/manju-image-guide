"""Durable local handoff to Antigravity Proxy, Codex CLI, A2E or Dreamina."""
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
import antigravity_proxy
from repair_policy import paid_cap, default_paid_cap, planner_choice, render_route, invocation, prompt as repair_prompt, normalize_issues


def needs_codex(records):
    for r in records or ():
        route = render_route(r.get('render_route'))
        if route['platform'] == 'codex':
            return True
        if planner_choice(r.get('planner'))['backend'] == 'codex':
            return True
    return False


def preflight_records(out, records):
    if needs_codex(records) and not find_codex():
        raise ValueError('尚未找到 Codex 命令行，请检查本机安装，或把整理方式/平台切为 Antigravity Proxy。')
    need_proxy_planner = any(
        render_route(r.get('render_route'))['platform'] != 'codex'
        and planner_choice(r.get('planner'))['backend'] == 'proxy'
        for r in (records or ())
    )
    need_proxy_image = any(
        render_route(r.get('render_route'))['platform'] == 'antigravity'
        for r in (records or ())
    )
    if need_proxy_planner or need_proxy_image:
        cfg = antigravity_proxy.load_config(out)
        antigravity_proxy.normalize_base_url(cfg.get('base_url'))
        if need_proxy_planner:
            for r in records:
                if render_route(r.get('render_route'))['platform'] != 'codex':
                    p = planner_choice(r.get('planner'))
                    if p['backend'] == 'proxy' and not (p['model'] or cfg.get('planner_model')):
                        raise ValueError('尚未配置 Antigravity Proxy 整理模型，请先点右上角「API 代理设置」拉取 /v1/models 并选择整理模型。')
        if need_proxy_image:
            for r in records:
                route = render_route(r.get('render_route'))
                if route['platform'] == 'antigravity' and not (route['model'] or cfg.get('image_model')):
                    raise ValueError('尚未配置 Antigravity Proxy 出图模型，请先点右上角「API 代理设置」选择出图模型。')



def find_codex():
    exe = shutil.which('codex')
    if exe or os.name != 'nt':
        return exe
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        return None
    root = Path(local) / 'OpenAI' / 'Codex' / 'bin'
    candidates = []
    for path in (root / 'codex.exe', *root.glob('*/codex.exe')):
        try:
            if path.is_file():
                candidates.append((path.stat().st_mtime_ns, str(path)))
        except OSError:
            continue
    return max(candidates)[1] if candidates else None


def write(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    for attempt in range(8):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt==7:
                raise
            time.sleep(.03*(attempt+1))


def planner_previews(task,records):
    """Avoid asking the planner to decode or derive 4K previews itself."""
    from PIL import Image,ImageOps
    folder=task/'planner-previews'
    folder.mkdir(exist_ok=True)
    manifest=[]
    attached=[]
    for idx,r in enumerate(records):
        candidates=[('底图',r['image'])]
        refs=r.get('refs') or {}
        # The nearest documented continuity frames only exist when relevant.
        candidates.extend((x.get('direction') or '连续镜',x.get('file')) for x in r.get('continuity_refs',[])[:2])
        if refs.get('art'):candidates.append(('已有美术',refs['art']))
        if refs.get('layout'):candidates.append(('Layout',refs['layout']))
        if refs.get('storyboard'):candidates.append(('分镜',refs['storyboard']))
        rows=[]
        for n,(role,source) in enumerate(candidates):
            if not source:continue
            f=folder/f'{idx:02d}-{n:02d}.jpg'
            try:
                with Image.open(source) as src:
                    im=ImageOps.exif_transpose(src).convert('RGB')
                    im.thumbnail((960,600) if n==0 else (680,500),Image.Resampling.LANCZOS)
                    im.save(f,'JPEG',quality=85 if n==0 else 80)
            except (ValueError,OSError):
                if n==0:raise ValueError('返修底图无法生成预览。') from None
                continue
            take=(len(records)<=3 and (n==0 or len(records)==1 and n<=2))
            if take:attached.append(f)
            rows.append(dict(role=role,file=str(f),attached=take))
        manifest.append(dict(key=r['key'],shot=r['shot'],views=rows))
    write(task/'planner-previews.json',manifest)
    return attached


class Repairs:
    def __init__(self, out, project, handoff_ids=None):
        self.root = out / '.review-feedback' / 'repairs'
        self.out = out
        self.project = project
        self.lock = threading.RLock()
        self.workers=0
        self.handoff_ids=frozenset(handoff_ids or ())
        self.parallelism=2 if self.handoff_ids else 3
        self.claims=set()
        self.codex_slots=threading.BoundedSemaphore(2)
        self.quota_pause_until=0
        for p in (() if self.handoff_ids else self.root.glob('*/state.json')):
            try:
                item=json.loads(p.read_text(encoding='utf-8'))
                if item['state']=='policy-pending':
                    self.state(p.parent,'queued','等待执行')
                elif item['state']=='running':
                    self.state(p.parent,'interrupted','审核服务曾退出，请先核对平台任务，不自动重发。')
            except (ValueError,OSError,KeyError):
                continue
        with self.lock:
            if self.queued():
                self.wake()

    def queued(self):
        found=[]
        for p in self.root.glob('*/state.json'):
            try:
                item=json.loads(p.read_text(encoding='utf-8'))
                if self.handoff_ids:
                    if p.parent.name not in self.handoff_ids or item.get('state')!='policy-pending':continue
                elif item.get('state')!='queued':continue
                # Billing-approved jobs wait on remote generation, not Codex planning.
                paid=(p.parent/'authorization.json').is_file()
                found.append((not paid,p.stat().st_mtime_ns,p.parent))
            except (OSError,ValueError):
                continue
        return [x[2] for x in sorted(found)]

    def wake(self):
        count=min(self.parallelism-self.workers,len(self.queued()))
        for _ in range(count):
            self.workers+=1
            threading.Thread(target=self.worker,daemon=True).start()

    def worker(self):
        try:self.run()
        finally:
            with self.lock:self.workers-=1

    def state(self, p, state, message='', **extra):
        with self.lock:
            write(p / 'state.json', dict(id=p.name,state=state,message=message,**extra))

    def status(self, id):
        p = self.root / id / 'state.json'
        with self.lock:
            item = json.loads(p.read_text(encoding='utf-8'))
            records = json.loads((p.parent/'feedback.json').read_text(encoding='utf-8'))
            if item['state']=='needs-review' and 'issues' not in item:
                try:
                    results=json.loads((p.parent/'result.json').read_text(encoding='utf-8-sig'))
                    item['issues']=[{'key':v.get('key'),'reason':str(v['reason'])[:800]}
                                    for v in results if isinstance(v,dict) and v.get('reason')]
                except (OSError, ValueError, TypeError):
                    item['issues']=[]
            task=p.parent
            child=task/'retry-link.json'
            if child.is_file():
                item['retriedAs']=json.loads(child.read_text(encoding='utf-8')).get('id')
            safe_retry=(item['state']=='failed' and not item.get('retriedAs') and bool(records)
                        and all((r.get('render_route') or {}).get('platform') in ('a2e','dreamina','antigravity') for r in records)
                        and not (task/'authorization.json').exists() and not (task/'upload-authorization.json').exists()
                        and not any(task.glob('a2e-*.json')) and not any(task.glob('dreamina-*.json'))
                        and not any(task.glob('antigravity-*.json')))
            reason=item.get('failure_kind')=='needs-input'
            if not reason and item['state']=='failed':
                try:
                    plan=json.loads((task/'prompt-plan.json').read_text(encoding='utf-8-sig'))
                    reason=isinstance(plan,dict) and bool(plan.get('reason'))
                except (OSError,ValueError):pass
            item.update(retryAllowed=safe_retry,needsInput=reason,retryFeedback={
                r['key']:r.get('feedback','') for r in records
            } if safe_retry and reason else {})
            return {**item, 'submittedAt': (p.parent/'feedback.json').stat().st_mtime, 'shots': [{k:r.get(k) for k in ('key','shot','scope','label','render_route','planner')} for r in records]}

    def cancel(self, id):
        with self.lock:
            item = self.status(id)
            if item['state'] not in ('queued','policy-pending','awaiting-confirmation'):
                raise ValueError('任务已开始或结束，不能取消排队')
            self.state(self.root/id, 'cancelled', '已取消排队；保留反馈记录')
            return self.status(id)

    def confirm_external(self, id, request):
        p=self.root/id
        with self.lock:
            item=self.status(id)
            if item['state']!='awaiting-confirmation' or not isinstance(request,dict):
                raise ValueError('任务不在待确认状态')
            digest=hashlib.sha256((p/'prepared.json').read_bytes()).hexdigest()
            if request.get('digest')!=digest or item.get('digest')!=digest:
                raise ValueError('简报或报价已变化，请刷新后核对')
            records=json.loads((p/'feedback.json').read_text(encoding='utf-8'))
            if needs_codex(records) and not find_codex():
                raise ValueError('未找到 Codex 命令行')
            plan=json.loads((p/'prepared.json').read_text(encoding='utf-8-sig'))
            phase=item.get('phase')
            if not plan.get('provider') or phase not in ('upload','generate'):
                raise ValueError('这是旧版预检记录，请重新提交返修。')
            write(p/('upload-authorization.json' if phase=='upload' else 'authorization.json'),
                  dict(digest=digest,quote=item['quote'],at=time.time()))
            self.state(p,'queued','已确认外部出图')
            self.wake()
            return self.status(id)

    def retry(self,id,edits,visual_context=None,grade_source=None):
        import secrets
        with self.lock:
            item=self.status(id)
            if not item.get('retryAllowed') or not isinstance(edits,dict):
                raise ValueError('原任务已重发、已送平台或不适合自动重发；请先核对原任务。')
            prior=self.root/id
            records=json.loads((prior/'feedback.json').read_text(encoding='utf-8'))
            for r in records:
                key=r['key']
                old=r.get('feedback','').strip()
                feedback=edits.get(key,old)
                if not isinstance(feedback,str) or len(feedback)>16000:
                    raise ValueError('修改意见无效。')
                feedback=feedback.strip()
                # One deliberate retry applies the updated visual-first policy, even with unchanged notes.
                file=Path(r['image']).resolve()
                if not file.is_relative_to(self.out) or not file.is_file():
                    raise ValueError('原返修底图已移动，未重发。')
                with file.open('rb') as f:
                    if hashlib.file_digest(f,'sha256').hexdigest()!=r['sha256']:
                        raise ValueError('原返修底图已变化，未重发。')
                if grade_source:
                    target=grade_source(key)
                    if target['source_sha256']!=r.get('source_sha256',r['sha256']):
                        raise ValueError('原返修镜头已变化，未重发。')
                    r.update(target)
                r['paid_cap']=default_paid_cap(render_route(r.get('render_route')))
                r['feedback']=feedback
                if visual_context and (context:=visual_context(key,feedback)) is not None:
                    r['continuity_refs']=context
            new=secrets.token_hex(12)
            self.submit(new,records)
            write(prior/'retry-link.json',dict(id=new))
            return {'id':new}

    def submit(self, id, records):
        preflight_records(self.out, records)
        p = self.root / id
        with self.lock:
            p.mkdir(parents=True)
            known=[]
            for base, folders, files in os.walk(self.out):
                folders[:]=[d for d in folders if not d.startswith('.') and d.lower() not in ('evidence','review-assets')]
                known.extend(str((Path(base)/name).relative_to(self.out)) for name in files if name.lower().endswith('.png'))
            write(p/'previous-files.json',known)
            write(p / 'feedback.json', records)
            self.state(p, 'queued')
            self.wake()

    def run(self):
        while True:
            with self.lock:
                for p in self.queued():
                    try:
                        recs=json.loads((p/'feedback.json').read_text(encoding='utf-8'))
                        claim={(r.get('scope'),r.get('shot') or r['key']) for r in recs}
                        if not recs:raise ValueError('empty feedback')
                        if claim & self.claims:continue
                        self.state(p,'running','开始处理')
                    except (ValueError,OSError,KeyError,TypeError):
                        self.state(p,'failed','无法读取返修意见，未出图。')
                        continue
                    self.claims.update(claim)
                    break
                else:return
            try:
                routes=[render_route(r.get('render_route')) for r in recs]
                planner=planner_choice(recs[0].get('planner'))
                platform=routes[0]['platform']
                if any(route!=routes[0] for route in routes):
                    raise ValueError('同批返修需要相同平台与模型。')
                cap=paid_cap(recs[0].get('paid_cap'),routes[0])
                started=time.time()
                def step(label,**meta):
                    self.state(p,'running',label,startedAt=started,**meta)
                auth=p/'authorization.json'
                upload_auth=p/'upload-authorization.json'
                prepared=p/'prepared.json'
                def call_codex(prompt,logname,limit=1800,previews=()):
                    exe=find_codex()
                    if not exe:
                        raise ValueError('尚未找到 Codex 命令行，请检查本机安装。')
                    argv=invocation(exe,self.project,planner)
                    step('等待 Codex 槽位')
                    with self.codex_slots, (p/logname).open('wb') as log:
                        if time.time()<self.quota_pause_until:
                            raise ValueError('Codex 刚达到用量上限，暂不重复调用。')
                        label={'codex-prepare.jsonl':'Codex 正在看图整理提示词',
                               }.get(logname,'Codex 原生：看图与返修出图')
                        step(label)
                        try:
                            rc=subprocess.run(invocation(exe,self.project,planner,previews) if previews else argv,input=prompt.encode(),stdout=log,stderr=subprocess.STDOUT,
                                              cwd=self.project,timeout=limit,
                                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).returncode
                        except subprocess.TimeoutExpired:
                            raise ValueError(f'Codex 本阶段超过 {limit//60} 分钟，已停止等待。') from None
                    if rc:
                        with (p/logname).open('rb') as log:
                            log.seek(max(0,(p/logname).stat().st_size-65536))
                            tail=log.read().lower()
                        if b'usage limit' in tail or b'usage_limit_reached' in tail:
                            self.quota_pause_until=time.time()+120
                            raise ValueError('Codex 用量已到上限；本阶段未完成，不自动重试。')
                    return rc
                def compose_prompt_plan():
                    views=planner_previews(p,recs)
                    if planner['backend']=='proxy':
                        cfg=antigravity_proxy.load_config(self.out)
                        step('Antigravity Proxy 正在看图整理提示词')
                        return antigravity_proxy.plan_prompts(p,recs,self.project,cfg,planner['model'],planner['effort'],write,step_fn=step)
                    prompt=repair_prompt(p,'compose',self.project)
                    step('Codex 正在看图整理提示词')
                    rc=call_codex(prompt,'codex-prepare.jsonl',240,views)
                    if rc:raise ValueError(f'Codex 提示词整理失败（{rc}），未上传素材。')
                    return json.loads((p/'prompt-plan.json').read_text(encoding='utf-8-sig'))
                def validate_prompt_plan(plan):
                    if plan.get('reason'):
                        self.state(p,'failed',str(plan['reason'])[:500],failure_kind='needs-input')
                        return None
                    raw=plan.get('shots',[])
                    prompts={x.get('key'):x.get('prompt') for x in raw if isinstance(x,dict)}
                    if len(raw)!=len(recs) or any(not isinstance(prompts.get(r['key']),str) or
                        not 0<len(prompts[r['key']].strip())<=5000 for r in recs):
                        raise ValueError('模型未为每镜写出有效提示词，未执行出图。')
                    return prompts
                def confirm_state(plan,phase,quote,summary):
                    write(prepared,plan)
                    digest=hashlib.sha256(prepared.read_bytes()).hexdigest()
                    self.state(p,'awaiting-confirmation',
                               '确认上传底图以取得即梦报价；这一步不生成、不扣费。' if phase=='upload' else '核对报价，确认后才开始出图。',
                               phase=phase,quote=quote,summary=summary,digest=digest)
                def automatic_auth(plan):
                    if cap is None:
                        raise ValueError('缺少送单时的额度授权。')
                    total=sum(plan['costs'])
                    if total>cap:
                        raise ValueError(f'本批报价 {total} 积分，超过送单上限 {cap} 积分，未提交生成。')
                    write(prepared,plan)
                    write(auth,dict(digest=hashlib.sha256(prepared.read_bytes()).hexdigest(),quote=f'{total} 积分',
                                    cap=cap,at=time.time(),source='submit'))
                proxy_cfg=antigravity_proxy.load_config(self.out) if planner['backend']=='proxy' else {}
                write(p/'execution-policy.json',dict(planner_backend=planner['backend'],
                                                     model=planner['model'] or proxy_cfg.get('planner_model',''),
                                                     reasoning=planner['effort'],render_routes=routes,
                                                     max_renders_per_shot=1,qa_mode='direct-human-review'))
                if platform=='codex':
                    step('Codex 原生：看图与返修出图')
                    rc=call_codex(repair_prompt(p,'native',self.project),'codex.jsonl')
                    if rc:
                        self.state(p,'failed',f'Codex 退出（{rc}），请查看返修记录。')
                        continue
                elif platform=='antigravity':
                    plan=compose_prompt_plan()
                    prompts=validate_prompt_plan(plan)
                    if prompts is None:
                        continue
                    cfg=antigravity_proxy.load_config(self.out)
                    output=[]
                    for idx,r in enumerate(recs):
                        step(f'Antigravity Proxy 正在出图 · {idx+1}/{len(recs)} 镜',currentShot=r['shot'])
                        try:
                            target=antigravity_proxy.execute_image_edit(r,prompts[r['key']],self.out,p,cfg,routes[0]['model'],write)
                            output.append(dict(key=r['key'],file=str(target),qa_issues=[]))
                        except (ValueError,OSError) as err:
                            output.append(dict(key=r['key'],reason=str(err)))
                    write(p/'result.json',output)
                    step('新图已取回，正在登记到审核台')
                else:
                    if platform=='a2e':import a2e_repair as provider
                    else:import dreamina_repair as provider
                    if not auth.is_file() and not upload_auth.is_file():
                        step('正在核对平台与报价')
                        if platform=='a2e':
                            costs=[provider.quote(r) for r in recs]
                            if cap is not None and sum(costs)>cap:
                                raise ValueError(f'本批报价 {sum(costs)} 积分，超过送单上限 {cap} 积分，未上传或提交。')
                        else:
                            costs=[]
                            for r in recs:provider.preflight(r)
                        plan=compose_prompt_plan()
                        prompts=validate_prompt_plan(plan)
                        if prompts is None:
                            continue
                        plan={'provider':platform,'shots':[dict(key=r['key'],prompt=prompts[r['key']]) for r in recs],
                              'costs':costs}
                        summary=f"{routes[0]['model']}｜每镜 1 张，仅上传下面的已选底图：\n"+'\n'.join(Path(r['image']).name for r in recs)
                        if cap is not None:
                            if platform=='dreamina':
                                step('即梦：上传已选底图并询价')
                                provider.stage(recs,plan['shots'],p,write)
                                plan['costs']=[shot['dreamina']['credits'] for shot in plan['shots']]
                            automatic_auth(plan)
                        elif platform=='a2e':
                            confirm_state(plan,'generate',f'A2E 实时报价 {sum(costs)} 积分',summary)
                        else:
                            confirm_state(plan,'upload','此步骤不扣费；先上传后由画布报价',summary)
                            continue
                        if cap is None:continue
                    phase_auth=auth if auth.is_file() else upload_auth
                    payload=prepared.read_bytes()
                    if json.loads(phase_auth.read_text(encoding='utf-8')).get('digest')!=hashlib.sha256(payload).hexdigest():
                        raise ValueError('已确认的简报已改变。')
                    plan=json.loads(payload.decode('utf-8-sig'))
                    if plan.get('provider')!=platform:
                        raise ValueError('确认记录的出图路线不一致。')
                    if not auth.is_file():
                        if platform!='dreamina':raise ValueError('意外的上传授权。')
                        cost=provider.stage(recs,plan['shots'],p,write)
                        confirm_state(plan,'generate',f'即梦画布实时报价上限 {cost} 积分',
                                      f"{routes[0]['model']}｜{len(recs)} 镜，每镜 1 张；底图已上传，将使用已报价节点。")
                        continue
                    ordered=plan['shots']
                    if [x['key'] for x in ordered]!=[r['key'] for r in recs]:
                        raise ValueError('确认记录的镜头清单不一致。')
                    output=[]
                    for idx,(r,plan_shot) in enumerate(zip(recs,ordered)):
                        step(f'平台正在出图及回传 · {idx+1}/{len(recs)} 镜',currentShot=r['shot'])
                        try:
                            target=(provider.execute(r,plan_shot['prompt'],self.out,p,plan['costs'][idx],write)
                                    if platform=='a2e' else provider.execute(r,plan_shot,self.out,p,write))
                            output.append(dict(key=r['key'],file=str(target),qa_issues=[]))
                        except (ValueError,OSError,subprocess.TimeoutExpired) as err:
                            output.append(dict(key=r['key'],reason=str(err)))
                    write(p/'result.json',output)
                    step('新图已取回，正在登记到审核台')
                results = json.loads((p/'result.json').read_text(encoding='utf-8-sig')) if (p/'result.json').is_file() else []
                if not isinstance(results,list):
                    results=[]
                valid = []
                issues_by_key = {}
                def issue(key, reason):
                    issues_by_key[key]={'key':key,'reason':reason}
                known = set(json.loads((p/'previous-files.json').read_text(encoding='utf-8')))
                for item in results:
                    if not isinstance(item,dict):
                        continue
                    src = next((r for r in recs if r['key']==item.get('key')), None)
                    if src and not item.get('file'):
                        issue(src['key'],str(item.get('reason') or '执行记录未提交新图。')[:800])
                    if src and item.get('file'):
                        out = Path(item['file'])
                        if not out.is_absolute():
                            out = self.out / out
                        out = out.resolve()
                        orig = Path(src['image'])
                        if not (out.is_relative_to(self.out) and out.suffix.lower()=='.png' and out.is_file()
                                and self.out / out.relative_to(self.out) != orig and str(out.relative_to(self.out)) not in known):
                            issue(src['key'],'返修文件不存在、不在出片目录、不是 PNG，或指向已有版本。')
                            continue
                        issues=normalize_issues(item.get('qa_issues',[]))
                        with out.open('rb') as stream:
                            digest=hashlib.file_digest(stream,'sha256').hexdigest()
                        write(out.with_suffix('.quality.json'),dict(schema=1,sha256=digest,issues=issues,
                                                                  review_state='待用户确认',source_job=p.name))
                        valid.append({'key':src['key'],'file':str(out.relative_to(self.out)),'qa_issues':issues})
                accepted={r['key'] for r in valid}
                count=len(accepted)
                failures=[issues_by_key.get(r['key'],{'key':r['key'],'reason':'执行记录未提交该镜头的新图路径。'})
                          for r in recs if r['key'] not in accepted]
                self.state(p,'completed' if count==len(recs) else 'needs-review',
                           f'{count}/{len(recs)} 镜有可送审的新成图。', outputs=valid, issues=failures)
            except Exception as exc:
                self.state(p,'failed',str(exc))
            finally:
                with self.lock:self.claims.difference_update(claim)
