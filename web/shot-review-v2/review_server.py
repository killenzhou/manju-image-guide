"""Local TX shot review: index existing deliveries, open batches, attach feedback."""
import argparse
import hashlib
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SHOT = re.compile(r'Ep\d{3}_sc\d{3}_\d{3}[a-z]?(?![a-z0-9])', re.I)
VER = re.compile(r'(?:^|[-_])v(\d+)(?!\d)', re.I)
IMAGE = {'.png', '.jpg', '.jpeg', '.webp'}
AUDIO = {'.wav', '.webm', '.ogg', '.mp4', '.m4a', '.mp3'}
S = {}
CACHE = {}
SKIP = {'evidence', 'review-assets', 'refs', 'reference', 'references', '.review-feedback'}


def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def write(p, data):
    p.parent.mkdir(exist_ok=True, parents=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(p)


def assignment(src, var, default):
    match = re.search(r'window\.' + var + r'\s*=\s*', src)
    if match:
        try:
            return json.JSONDecoder().raw_decode(src[match.end():])[0]
        except ValueError:
            pass
    return default


def date(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def version(*strings):
    return next((int(m[-1]) for v in strings if (m := VER.findall(str(v or '')))), 1)


def inside(p, root):
    try:
        return p.resolve().is_relative_to(root) and p.is_file()
    except OSError:
        return False


def asset(p):
    return '/media/' + urllib.parse.quote(p.relative_to(S['root']).as_posix())


CATALOG_LOCK=threading.Lock()
WRITE_LOCK=threading.Lock()
CATALOG_MAX_AGE=60

def cached_catalog(force=False):
    root=S['root']
    if not force and not S.get('catalog_dirty') and S.get('catalog_rebuilding') and S.get('catalog'):
        return S['catalog']
    with CATALOG_LOCK:
        force=force or bool(S.pop('catalog_dirty',False))
        snapshot=S.get('catalog')
        if snapshot and not force:
            if time.time()-S.get('catalog_at',0)>CATALOG_MAX_AGE and not S.get('catalog_rebuilding'):
                S['catalog_rebuilding']=True
                def background():
                    try:
                        cached_catalog(True)
                    finally:
                        S['catalog_rebuilding']=False
                threading.Thread(target=background,daemon=True).start()
            return snapshot
        file=root/'.review-feedback'/'catalog-v1.json'
        if not force:
            try:
                data=read(file)
                items={name:{root/r['path']:r for r in rr} for name,rr in data['items'].items()}
                archived=data['archived']
                S.update(catalog=(items,archived),catalog_at=file.stat().st_mtime,
                         rows={r['key']:r for rr in items.values() for r in rr.values()},
                         media={root/p for p in data['media']},
                         temporary={root/p for p in data.get('temporary',[])})
                if time.time()-S['catalog_at']>CATALOG_MAX_AGE and not S.get('catalog_rebuilding'):
                    S['catalog_rebuilding']=True
                    def warm():
                        try: cached_catalog(True)
                        finally: S['catalog_rebuilding']=False
                    threading.Thread(target=warm,daemon=True).start()
                return items,archived
            except (OSError,ValueError,KeyError,TypeError):
                pass
        items,archived=load_catalog()
        S.update(catalog=(items,archived),catalog_at=time.time())
        try:
            write(file,dict(items={s:list(g.values()) for s,g in items.items()},archived=archived,
                            media=[p.relative_to(root).as_posix() for p in S['media']],
                            temporary=[p.relative_to(root).as_posix() for p in S['temporary'] if p.is_relative_to(root)]))
        except OSError:
            pass
        return items,archived

def preview_image(root,p):
    from PIL import Image, ImageOps
    stat=p.stat()
    ident=hashlib.sha256(f'{p}|{stat.st_size}|{stat.st_mtime_ns}'.encode()).hexdigest()
    target=root/'.review-feedback'/'thumbs-v1'/f'{ident}.webp'
    if not target.is_file():
        target.parent.mkdir(parents=True,exist_ok=True)
        with Image.open(p) as image:
            image=ImageOps.exif_transpose(image)
            image.thumbnail((760,480),Image.Resampling.LANCZOS)
            tmp=target.with_name(target.stem+'-'+secrets.token_hex(6)+'.tmp')
            try:
                image.convert('RGB').save(tmp,format='WEBP',quality=82,method=1)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
    return target.read_bytes()

def load_catalog():
    root = S['root']
    flags = root / '.review-temporary.json'
    flags_data = read(flags) if flags.is_file() else []
    S['temporary'] = {(root / p).resolve() for p in flags_data}
    items, archived = {}, []
    media = set()
    listed = set()
    files = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP]
        files.extend(Path(directory) / n for n in names if
                     n.lower() == 'review-data.js' or n.lower().endswith(('.qa.json', '_4k.png')))

    def add(p, r, scope):
        if not inside(p, root) or p.suffix.lower() not in IMAGE:
            return
        p = p.resolve()
        match = SHOT.search(str(r.get('shot') or r.get('id') or p.stem))
        if not match and not scope:
            return
        shot = match[0].lower() if match else re.sub(r'-v\d+.*$', '', r['id'], flags=re.I)
        scope = scope or shot[:5].upper()
        try:
            stat = p.stat()
            cache = (stat.st_size, stat.st_mtime_ns)
            declared = r.get('sha256', '')
            if re.fullmatch(r'[0-9a-f]{64}', str(declared)):
                digest = declared
            else:
                old = CACHE.get(p)
                digest = old[1] if old and old[0] == cache else sha(p)
                CACHE[p] = cache, digest
        except OSError:
            return
        key = hashlib.sha256((str(p.relative_to(root)).casefold() + '\0' + digest).encode()).hexdigest()[:24]
        media.add(p)
        ident = r.get('id') or f'{match[0]}-v{version(r.get("version"), p.stem):02d}'
        row = {k:r[k] for k in ('size', 't', 'source', 'artSource', 'artNote', 'note', 'prompt',
                               'refs', 'hold', 'selfCheck', 'qa', 'group', 'compareLabel') if k in r}
        if digest != declared:
            row.pop('qa', None)
        row.update(id=ident, key=key, shot=shot, scope=scope, version=r.get('version') or f'v{version(ident):02d}',
                   order=version(ident, r.get('version'), p.stem), file=asset(p), path=str(p.relative_to(root)),
                   created=date(stat.st_mtime), sha256=digest, temporary=p in S['temporary'])
        for f in ('layout','storyboard','art','previous'):
            raw = r.get(f)
            if isinstance(raw, str) and raw:
                ref = (r.get('_dir', p.parent) / raw).resolve()
                if ref.suffix.lower() in IMAGE and inside(ref, root):
                    media.add(ref)
                    row[f] = asset(ref)
        items.setdefault(scope, {}).setdefault(p, row)
        listed.add(p)

    manifests = sorted((p for p in files if p.name.lower() == 'review-data.js'), reverse=True)
    for p in manifests:
        try:
            src = p.read_text(encoding='utf-8-sig')
            title = str(assignment(src, 'CK_EPISODE', p.parent.name))
            maps = assignment(src, 'CK_SHOTS', {})
            history = assignment(src, 'CK_ARCHIVED', [])
            archived.extend(history.get('records', []) if isinstance(history, dict) else history)
            ck = bool(re.search(r'(?:^|_)CK(?:_|$)', p.parent.name, re.I))
            for r in assignment(src, 'CK_DATA', []):
                if not isinstance(r, dict) or not r.get('file') or not r.get('id'):
                    continue
                mapped = maps.get(re.sub(r'-v\d+.*$', '', r['id'], flags=re.I), {})
                r = {**r, 'note':r.get('note') or mapped.get('name'), '_dir':p.parent}
                scope = title + ' · ' + p.parent.name if ck or not SHOT.search(str(r.get('shot') or r['id'])) else None
                if ck:
                    r.pop('shot', None)
                image=p.parent / r['file']
                add(image, r, scope)
                if scope and (row:=items.get(scope, {}).get(image.resolve())) and mapped.get('shot'):
                    row['reviewShot']=mapped['shot']
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    # Repair reports bind new images to their exact original shot, including CK candidates.
    outputs=[]
    submitted_keys=set()
    for report in (root/'.review-feedback'/'repairs').glob('*/state.json'):
        try:
            st=read(report)
            outputs.extend(st.get('outputs', []))
            if st.get('state') in ('queued', 'running', 'policy-pending', 'awaiting-confirmation', 'completed', 'needs-review'):
                fb_file=report.with_name('feedback.json')
                if fb_file.is_file():
                    recs=read(fb_file)
                    if isinstance(recs, list):
                        submitted_keys.update(rec.get('key') for rec in recs if isinstance(rec, dict) and rec.get('key'))
        except (OSError, ValueError, AttributeError):
            continue
    new_paths={(root/r['file']).resolve() for r in outputs}
    for p in files:
        isqa = p.name.lower().endswith('.qa.json')
        if isqa:
            try:
                q = read(p)
            except (OSError, ValueError):
                continue
            if not isinstance(q, dict) or q.get('kind') != 'shot_render' or not SHOT.fullmatch(str(q.get('shot') or '')):
                continue
            p = p.with_name(p.name[:-8] + ('' if p.name.lower().endswith('.png.qa.json') else '.png'))
            if p.resolve() in listed or p.resolve() in new_paths:
                continue
            add(p, dict(shot=q['shot'], sha256=q.get('sha256'), size=q.get('size'),
                        source=q.get('renderer'), note=q.get('visual_review')), None)
        elif SHOT.search(p.stem):
            if p.resolve() not in listed and p.resolve() not in new_paths:
                add(p, {}, None)

    by_key={r['key']:r for rr in items.values() for r in rr.values()}
    remaining=outputs
    while remaining:
        deferred=[]
        for result in remaining:
            old=by_key.get(result.get('key'))
            if not old:
                deferred.append(result)
                continue
            path=(root/result['file']).resolve()
            if path in listed:
                continue
            n=max(version(path.stem),old['order']+1)
            raw={f:urllib.parse.unquote(old[f][7:]) for f in ('layout','storyboard','art') if old.get(f)}
            raw.update(id=re.sub(r'-v\d+.*$', '', old['id'], flags=re.I)+f'-v{n:02d}',shot=old['shot'],
                       version=f'v{n:02d}',note=old.get('note'),source='审核返修',
                       previous=old['path'],_dir=root)
            add(path,raw,old['scope'])
            if row:=items.get(old['scope'],{}).get(path):
                by_key[row['key']]=row
                if old.get('reviewShot'):
                    row['reviewShot']=old['reviewShot']
        if len(deferred)==len(remaining):
            break
        remaining=deferred
    for group in items.values():
        for path,row in group.items():
            if path in new_paths:
                row['repairOutput']=True
            if row['key'] in submitted_keys:
                row['repairSubmitted']=True
            quality=path.with_suffix('.quality.json')
            if quality.is_file():
                try:
                    q=read(quality)
                    if q.get('sha256')==row['sha256']:
                        row['qualityIssues']=q.get('issues',[])
                except (OSError,ValueError):
                    pass
    archive = root / '.review-archive.json'
    if archive.is_file():
        cfg=read(archive)
        for group in cfg.get('groups',[]):
            targets={r['key'] for r in group['rows']}
            target=items.setdefault(group['scope'],{})
            for scope, group_rows in list(items.items()):
                if scope.startswith('档案 · '):
                    continue
                for p,row in list(group_rows.items()):
                    if row['key'] in targets:
                        group_rows.pop(p)
                        target[p]={**row,'scope':group['scope'],'archivedScope':scope,'archived':True,
                                   'hold':'旧批归档，仅供查阅；不作为本轮 CK 或正式镜头。'}
    for old_scope in list(items):
        if ' · ' not in old_scope or old_scope.startswith('档案 · '):
            continue
        ep=re.search(r'(?<![a-z])EP[ _-]?(\d{3})(?!\d)',old_scope,re.I)
        if not ep:
            continue
        merged='EP'+ep[1]
        for p,row in items.pop(old_scope).items():
            row.update(scope=merged, legacyScope=old_scope)
            items.setdefault(merged,{}).setdefault(p,row)
    from evidence_fill import apply as apply_evidence
    apply_evidence(root,items,media,asset)
    settings = preferences()
    for scope, rows in items.items():
        for r in rows.values():
            r['primary'] = (settings.get(scope,{}).get(r['shot']) or settings.get(r.get('legacyScope'),{}).get(r['shot'])) == r['key']
    S['media'] = media
    S['rows'] = {r['key']: r for rows in items.values() for r in rows.values()}
    return items, archived


from repair_policy import ROUTES, MODEL_LABELS, PLANNER_OPTIONS, DEFAULT_PLATFORM, DEFAULT_IMAGE_MODEL, DEFAULT_PAID_CAP
import antigravity_proxy
from review_actions import attach
services, preferences, extra_get, extra_post = attach(S,write,inside,sha,date)


class Handler(BaseHTTPRequestHandler):
    def send(self, status, payload, mime='application/json'):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store' if not mime.startswith('image/') else 'private, max-age=30')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def do_GET(self):
        if self.headers.get('Host') != S['host']:
            return self.send(403, {})
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path)
        try:
            if path in ('/', '/review.html', '/review.js', '/extras.js', '/review.css', '/retake.html'):
                p = HERE / ('review.html' if path == '/' else path[1:])
                return self.send(200, p.read_bytes(), (mimetypes.guess_type(p)[0] or 'text/plain') + '; charset=utf-8')
            if path=='/fill-evidence-progress':
                scope=urllib.parse.parse_qs(u.query).get('scope',[''])[0]
                return self.send(200,S.get('evidence_progress',{}).get(scope,{}))
            if path == '/data.js':
                query=urllib.parse.parse_qs(u.query)
                catalog, archived = cached_catalog(force=query.get('refresh')==['1'])
                scopes = sorted(catalog, key=lambda k:(not k.startswith('EP'), k))
                scope=query.get('scope',[''])[0]
                dest=query.get('newfile',[''])[0].replace(chr(92),'/')
                selected=None
                if dest:
                    file=(S['root']/dest).resolve()
                    for name, group in catalog.items():
                        if file in group:
                            scope=name
                            selected=group[file]['key']
                            break
                    if not selected and query.get('refresh')!=['1']:
                        catalog, archived = cached_catalog(True)
                        scopes=sorted(catalog, key=lambda k:(not k.startswith('EP'),k))
                        for name, group in catalog.items():
                            if file in group:
                                scope=name
                                selected=group[file]['key']
                                break
                    if not selected:
                        return self.send(404,{'error':'新版成图未找到，可能已移动或删除。'})

                if scope not in catalog:
                    scope = scopes[-1] if not scope and len(scopes) == 1 else next((k for k in reversed(scopes) if re.fullmatch(r'EP\d{3}', k)), scopes[0] if scopes else '')
                rows = [r.copy() for r in catalog.get(scope, {}).values()]
                keys={r['key'] for r in rows}
                ids={r['id'] for r in rows}
                archived=[r for r in archived if isinstance(r,dict) and (r.get('key') in keys or r.get('id') in ids)]
                from review_grade import grades,version_recipe
                color_grades=grades(S['root'])
                for r in rows:
                    if values:=version_recipe(color_grades,r):
                        r['colorGrade']=values
                audio_root = S['root'] / '.review-feedback'
                for r in rows:
                    p = audio_root / r['key'] / 'sessions.json'
                    decision=p.with_name('decision.json')
                    if decision.is_file():
                        try:
                            entry=read(decision)
                            if entry.get('key')==r['key'] and entry.get('sha256')==r['sha256'] and entry.get('version')==r['version']:
                                r['decision']=entry
                        except (OSError, ValueError, AttributeError):
                            pass
                    if p.is_file():
                        r['sessions'] = [{**rec,'transcript':S['speech'].status(r['key'],rec['id'])} for rec in read(p)]
                settings = dict(CK_EPISODE=scope, CK_DATA=rows, CK_ARCHIVED=archived,
                                TX_SCOPES=scopes, TX_SELECTED=selected, TX_RENDER_ROUTES=ROUTES, TX_RENDER_LABELS=MODEL_LABELS, TX_PLANNER=PLANNER_OPTIONS, TX_PROXY_CONFIG=antigravity_proxy.public_config(S['root']), TX_PAID_CAP=DEFAULT_PAID_CAP, TX_REPAIR_PARALLEL=S["repairs"].parallelism if hasattr(S.get("repairs"),"parallelism") else 1, TX_RENDER_DEFAULTS=dict(platform=DEFAULT_PLATFORM,model=DEFAULT_IMAGE_MODEL), TX_TOKEN=S['token'])
                js = ''.join('window.' + key + '=' + json.dumps(val, ensure_ascii=False) + ';\n'
                             for key, val in settings.items())
                return self.send(200, js.encode(), 'text/javascript; charset=utf-8')
            if path.startswith(('/thumb/','/media/')):
                p = (S['root'] / path[7:]).resolve()
                if p in S.get('media', set()) and inside(p, S['root']):
                    if path.startswith('/thumb/'):
                        return self.send(200,preview_image(S['root'],p),'image/webp')
                    return self.send(200, p.read_bytes(), mimetypes.guess_type(p)[0])
            if re.fullmatch(r'/audio/[a-f0-9]{24}/[a-f0-9]{16}\.\w+', path):
                p = (S['root'] / '.review-feedback' / path[7:]).resolve()
                if inside(p, S['root'] / '.review-feedback') and p.suffix in AUDIO:
                    return self.send(200, p.read_bytes(), mimetypes.guess_type(p)[0] or 'application/octet-stream')
            if extra_get(self,path):
                return
            if path == '/health':
                return self.send(200, {'project': str(S['root']), 'app': 'tx-shot-review'})
            if path == '/control':
                return self.send(200, {'project': str(S['root']), 'app': 'tx-shot-review', 'token': S['token']})
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            return self.send(400, {'error': str(e)})
        self.send(404, {})

    def do_POST(self):
        with WRITE_LOCK:
            self.post_locked()

    def post_locked(self):
        if (self.headers.get('Host') != S['host'] or self.headers.get('Origin') != 'http://' + S['host']
                or not secrets.compare_digest(self.headers.get('X-TX-Token', ''), S['token'])):
            return self.send(403, {'error': '请从本机审核页操作'})
        u = urllib.parse.urlsplit(self.path)
        if u.path == '/stop':
            self.send(200, {'stopping':True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if u.path=='/fill-evidence':
            from evidence_fill import fill
            progress=S.setdefault('evidence_progress',{})
            scope=''
            try:
                n=int(self.headers.get('Content-Length',0))
                if not 0<n<=512: raise ValueError('请选择一集')
                scope=json.loads(self.rfile.read(n)).get('scope','')
                if not isinstance(scope,str) or len(scope)>200:
                    raise ValueError('无效的审核范围')
                progress[scope]=dict(state='running',done=0)
                catalog,_=cached_catalog(True)
                if scope not in catalog: raise ValueError('未找到当前集')
                def report(done,total,filled,missing):
                    progress[scope]=dict(state='running',done=done,total=total,filled=filled,missing=missing)
                result=fill(S['root'],PROJECT,catalog,scope,report)
                if result['filled']:
                    catalog,_=cached_catalog(True)
                result['updated']={r['key']:{k:r[k] for k in ('layout','storyboard','evidenceSource') if k in r}
                                   for r in catalog[scope].values() if r.get('evidenceSource')}
                progress[scope]=dict(progress[scope],state='completed')
                return self.send(200,result)
            except (ValueError,OSError) as exc:
                if isinstance(scope,str):progress[scope]=dict(state='failed')
                return self.send(400,{'error':str(exc)})
        if re.fullmatch(r'/(delete|prune|promote)/[a-f0-9]{24}',u.path):
            S['catalog_dirty']=True
        if extra_post(self,u):
            return
        match = re.fullmatch(r'/audio/([a-f0-9]{24})', u.path)
        r = S.get('rows', {}).get(match[1]) if match else None
        if not r:
            return self.send(404, {'error': '版本不存在，请刷新'})
        if r.get('archived'):
            return self.send(409,{'error':'这是旧批档案，仅供查阅'})
        p = (S['root'] / r['path']).resolve()
        try:
            if not inside(p, S['root']):
                raise ValueError('原图已移动，请刷新')
            n = int(self.headers.get('Content-Length', 0))
            params = urllib.parse.parse_qs(u.query)
            ext = params.get('ext', [''])[0].lower()
            sid = params.get('id', [''])[0]
            kind = params.get('kind', [''])[0]
            if not re.fullmatch(r'[a-f0-9]{32}', sid) or kind not in ('record', 'import'):
                raise ValueError('录音会话不匹配')
            if ext not in AUDIO or not 0 < n <= 50 * 1024**2:
                raise ValueError('请选择 50 MB 以内的常见录音格式')
            name = secrets.token_hex(8) + ext
            folder = S['root'] / '.review-feedback' / r['key']
            if not folder.resolve().is_relative_to(S['root']):
                raise ValueError('录音目录不在输出目录内')
            folder.mkdir(parents=True, exist_ok=True)
            data = self.rfile.read(n)
            if len(data) != n:
                raise ValueError('录音文件未完整传入')
            (folder / name).write_bytes(data)
            meta = folder / 'sessions.json'
            recs = read(meta) if meta.is_file() else []
            rec = {'url': f"/audio/{r['key']}/{name}", 'at': date(time.time()), 'id':sid, 'kind':kind}
            write(meta, [*recs, rec])
            rec['transcript']=S['speech'].enqueue(r['key'],sid,folder/name)
            return self.send(200, rec)
        except (OSError, ValueError, TypeError) as e:
            return self.send(400, {'error': str(e)})


def serve(root, port):
    S.update(root=root, host=f'127.0.0.1:{port}', token=secrets.token_urlsafe(32), temporary=set())
    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as server:
        services(PROJECT)
        print('http://' + S['host'], flush=True)
        server.serve_forever()


def launch(root, port, scope, no_open):
    url = f'http://127.0.0.1:{port}'
    def health():
        try:
            with urllib.request.urlopen(url + '/health', timeout=.4) as response:
                data = json.load(response)
                return data.get('project') if data.get('app') == 'tx-shot-review' else None
        except (OSError, ValueError):
            return None
    if not health():
        with (HERE / '.server.log').open('ab') as log:
            subprocess.Popen([sys.executable, str(__file__), '--output', str(root), '--port', str(port), 'serve'],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), start_new_session=os.name!='nt')
        for _ in range(35):
            if health():
                break
            time.sleep(.15)
    if health() != str(root):
        raise ValueError('审核页未启动，或该端口正在审核其他目录；请确认端口或查看 .server.log。')
    target = url + '/?' + urllib.parse.urlencode({'scope':scope}) if scope else url
    if not no_open and not webbrowser.open(target, new=2):
        print('请手动打开以下地址。')
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=PROJECT / 'output')
    parser.add_argument('--port', type=int, default=8768)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('serve')
    sub.add_parser('stop')
    for cmd in ('open', 'publish'):
        a = sub.add_parser(cmd)
        a.add_argument('--scope', default='')
        a.add_argument('--no-open', action='store_true')
        if cmd == 'publish':
            a.add_argument('--temporary', action='store_true')
            a.add_argument('jobs', type=Path, help='JSON list of shot_delivery publish inputs')
    a = parser.parse_args()
    root = a.output.resolve(strict=True)
    if a.cmd == 'serve':
        return serve(root, a.port)
    if a.cmd == 'stop':
        url = f'http://127.0.0.1:{a.port}'
        with urllib.request.urlopen(url + '/control', timeout=2) as response:
            data = json.load(response)
        if data.get('app') != 'tx-shot-review' or data.get('project') != str(root):
            raise ValueError('指定端口并非此项目的审核服务')
        req = urllib.request.Request(url + '/stop', data=b'', headers={'Origin':url, 'X-TX-Token':data['token']})
        with urllib.request.urlopen(req, timeout=2) as response:
            print(json.load(response))
        return
    if a.cmd == 'publish':
        jobs = read(a.jobs)
        if not isinstance(jobs, list) or not jobs:
            raise ValueError('需要至少一条出图任务')
        flags = root / '.review-temporary.json'
        flags_data = read(flags) if flags.is_file() else []
        for job in jobs:
            out = (a.jobs.resolve().parent / job['out']).resolve()
            if not out.is_relative_to(root):
                raise ValueError('成图必须放在 output 中')
            args = [sys.executable, str(PROJECT / '.agents/skills/tx-layout-atmosphere/scripts/shot_delivery.py'), 'publish']
            for k in ('brief', 'raw', 'out', 'renderer', 'review', 'edge_evidence'):
                if k in job:
                    value = str((a.jobs.resolve().parent / job[k]).resolve()) if k in ('out', 'raw', 'brief') else job[k]
                    args.extend(['--'+k.replace('_','-'), value])
            subprocess.run(args, check=True)
            if not a.scope and not a.temporary:
                published = read(out.with_suffix('.qa.json'))
                a.scope = published['shot'][:5].upper()
            if a.temporary:
                write(flags, [*flags_data, str(out.relative_to(root))])
                flags_data.append(str(out.relative_to(root)))
        if a.temporary:
            print('已登记临时版，未打开浏览器。')
            return
    launch(root, a.port, a.scope, a.no_open)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
