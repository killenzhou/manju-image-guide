"""Antigravity Tools API Proxy client for planning prompts and image-edit repairs."""
import base64
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

DEFAULT_BASE_URL = 'http://127.0.0.1:8045'
VALID_IMAGE_SIZES = ('auto', '1K', '2K', '4K')
DEFAULT_IMAGE_SIZE = '2K'
IMAGE_MODEL_RE = re.compile(r'(?:image|imagen|flux|seedream|dall[-_]?e|banana|gpt-image)', re.I)
GEMINI_MODEL_RE = re.compile(r'(?:gemini|imagen|banana)', re.I)
ASPECT_RATIOS = (
    ('21:9', 21 / 9),
    ('16:9', 16 / 9),
    ('3:2', 3 / 2),
    ('4:3', 4 / 3),
    ('5:4', 5 / 4),
    ('1:1', 1.0),
    ('4:5', 4 / 5),
    ('3:4', 3 / 4),
    ('2:3', 2 / 3),
    ('9:16', 9 / 16),
)
MAX_PREVIEW_DIM = (960, 600)
MAX_REF_DIM = (680, 500)


def config_path(out):
    return Path(out) / '.review-feedback' / 'antigravity-proxy.json'


def normalize_base_url(raw):
    text = str(raw or '').strip()
    if not text:
        raise ValueError('请填写 Antigravity Proxy 代理地址（例如 http://127.0.0.1:8045）。')
    text = text.rstrip('/')
    if text.lower().endswith('/v1'):
        text = text[:-3].rstrip('/')
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        raise ValueError('代理地址格式无效，须为 http:// 或 https:// 开头的有效地址。')
    base_path = parsed.path.rstrip('/')
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc, base_path, '', ''))


def mask_key(key):
    text = str(key or '').strip()
    if not text:
        return ''
    if len(text) <= 8:
        return '***'
    return f'{text[:3]}***{text[-4:]}'


def is_image_model(model_id):
    return bool(IMAGE_MODEL_RE.search(str(model_id or '')))


def _dedupe_models(items):
    seen = set()
    result = []
    for item in items or ():
        if isinstance(item, dict):
            mid = item.get('id') or item.get('name') or ''
        else:
            mid = str(item or '')
        mid = mid.strip()
        if mid and mid not in seen:
            seen.add(mid)
            result.append(mid)
    return result


def _atomic_write(path, obj, write_fn=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if write_fn is not None:
        write_fn(path, obj)
        return
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    for attempt in range(8):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.03 * (attempt + 1))


def normalize_image_size(raw, strict=False):
    text = str(raw or '').strip()
    if not text:
        return DEFAULT_IMAGE_SIZE
    for choice in VALID_IMAGE_SIZES:
        if text.lower() == choice.lower():
            return choice
    if strict:
        raise ValueError(f"不支持的出图分辨率：{text}，可选值：{', '.join(VALID_IMAGE_SIZES)}")
    return DEFAULT_IMAGE_SIZE


def load_config(out):
    cfg = {
        'base_url': os.environ.get('TX_AGY_PROXY_URL', DEFAULT_BASE_URL),
        'api_key': os.environ.get('TX_AGY_PROXY_KEY', ''),
        'planner_model': os.environ.get('TX_AGY_PLANNER_MODEL', ''),
        'image_model': os.environ.get('TX_AGY_IMAGE_MODEL', ''),
        'image_size': os.environ.get('TX_AGY_IMAGE_SIZE', DEFAULT_IMAGE_SIZE),
        'models_cache': [],
        'models_updated_at': 0.0,
    }
    p = config_path(out)
    if p.is_file():
        try:
            stored = json.loads(p.read_text(encoding='utf-8-sig'))
            if isinstance(stored, dict):
                for key in ('base_url', 'api_key', 'planner_model', 'image_model', 'image_size'):
                    if isinstance(stored.get(key), str):
                        cfg[key] = stored[key]
                if isinstance(stored.get('models_cache'), list):
                    cfg['models_cache'] = _dedupe_models(stored['models_cache'])
                if isinstance(stored.get('models_updated_at'), (int, float)):
                    cfg['models_updated_at'] = float(stored['models_updated_at'])
        except (OSError, ValueError):
            pass
    try:
        cfg['base_url'] = normalize_base_url(cfg.get('base_url') or DEFAULT_BASE_URL)
    except ValueError:
        cfg['base_url'] = DEFAULT_BASE_URL
    cfg['api_key'] = str(cfg.get('api_key') or '').strip()
    cfg['planner_model'] = str(cfg.get('planner_model') or '').strip()
    cfg['image_model'] = str(cfg.get('image_model') or '').strip()
    cfg['image_size'] = normalize_image_size(cfg.get('image_size'), strict=False)
    return cfg


def public_config(out):
    cfg = load_config(out)
    models = cfg['models_cache']
    return {
        'base_url': cfg['base_url'],
        'has_api_key': bool(cfg['api_key']),
        'api_key_preview': mask_key(cfg['api_key']),
        'planner_model': cfg['planner_model'],
        'image_model': cfg['image_model'],
        'image_size': cfg['image_size'],
        'models_cache': models,
        'image_models': [m for m in models if is_image_model(m)],
        'models_updated_at': cfg['models_updated_at'],
        'defaults': {
            'input_max_edge': 2048,
            'delivery_width': 3840,
            'ratio_tolerance_pct': 12,
            'protocols': ['gemini-generateContent', 'openai-chat-completions', 'openai-images-edits'],
        },
    }


def save_config(out, patch, write_fn=None):
    if not isinstance(patch, dict):
        raise ValueError('代理配置格式不正确。')
    cfg = load_config(out)
    if 'base_url' in patch and patch['base_url'] is not None:
        cfg['base_url'] = normalize_base_url(patch['base_url'])
    if patch.get('clear_api_key') is True:
        cfg['api_key'] = ''
    elif isinstance(patch.get('api_key'), str) and patch['api_key'].strip():
        cfg['api_key'] = patch['api_key'].strip()
    for field in ('planner_model', 'image_model'):
        if field in patch and patch[field] is not None:
            val = str(patch[field]).strip()
            if len(val) > 160:
                raise ValueError('模型名称过长。')
            cfg[field] = val
    if 'image_size' in patch and patch['image_size'] is not None:
        cfg['image_size'] = normalize_image_size(patch['image_size'], strict=True)
    if 'models_cache' in patch:
        if not isinstance(patch['models_cache'], list):
            raise ValueError('模型列表格式不正确。')
        cfg['models_cache'] = _dedupe_models(patch['models_cache'])
        cfg['models_updated_at'] = float(patch.get('models_updated_at') or time.time())
    _atomic_write(config_path(out), cfg, write_fn=write_fn)
    return public_config(out)


def _http_error_message(status, raw_body, base_url):
    text = ''
    try:
        parsed = json.loads(raw_body.decode('utf-8', errors='replace'))
        if isinstance(parsed, dict):
            err = parsed.get('error')
            if isinstance(err, dict):
                text = str(err.get('message') or err.get('code') or '')
            elif isinstance(err, str):
                text = err
            elif parsed.get('message'):
                text = str(parsed['message'])
    except (ValueError, TypeError):
        text = raw_body.decode('utf-8', errors='replace').strip()
    text = text[:240]
    if status in (401, 403):
        return f'Antigravity Proxy 鉴权失败（HTTP {status}），请检查 API Key 是否正确。'
    if status == 404:
        return f'代理接口不存在（HTTP 404），请确认 {base_url} 的 API Proxy 已开启。'
    return f'Antigravity Proxy 请求失败（HTTP {status}）：{text}' if text else f'Antigravity Proxy 请求失败（HTTP {status}）。'


def _http_json(method, url, headers=None, payload=None, timeout=60, base_url=''):
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        hdrs.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp else b''
        raise ValueError(_http_error_message(exc.code, body, base_url or url)) from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, 'reason', exc)
        if isinstance(reason, TimeoutError) or 'timed out' in str(reason).lower():
            raise ValueError('连接 Antigravity Proxy 超时，请稍后重试。') from None
        raise ValueError(f'无法连接 Antigravity Proxy（{base_url or url}），请确认软件已启动并打开 API Proxy 开关。') from None
    except TimeoutError:
        raise ValueError('连接 Antigravity Proxy 超时，请稍后重试。') from None
    try:
        return json.loads(raw.decode('utf-8-sig'))
    except (UnicodeError, ValueError):
        raise ValueError('Antigravity Proxy 返回了非 JSON 响应。') from None


def _auth_headers(api_key, gemini=False):
    headers = {'Accept': 'application/json'}
    key = str(api_key or '').strip()
    if key:
        headers['Authorization'] = f'Bearer {key}'
        if gemini:
            headers['x-goog-api-key'] = key
    return headers


def fetch_models(base_url, api_key='', timeout=15):
    root = normalize_base_url(base_url)
    data = _http_json('GET', f'{root}/v1/models', headers=_auth_headers(api_key), timeout=timeout, base_url=root)
    if isinstance(data, dict):
        raw_list = data.get('data') if isinstance(data.get('data'), list) else data.get('models')
    elif isinstance(data, list):
        raw_list = data
    else:
        raw_list = None
    if not isinstance(raw_list, list):
        raise ValueError('Antigravity Proxy /v1/models 返回格式未识别。')
    models = _dedupe_models(raw_list)
    return {
        'base_url': root,
        'models': models,
        'image_models': [m for m in models if is_image_model(m)],
        'count': len(models),
    }


def _parse_color(raw):
    text = str(raw or '').strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}', text):
        return text
    return '#ff8957'


def render_annotated_preview(src_path, marks_list, dest_path):
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_path) as src:
        im = ImageOps.exif_transpose(src).convert('RGB')
        im.thumbnail(MAX_PREVIEW_DIM, Image.Resampling.LANCZOS)
        w, h = im.size
        draw = ImageDraw.Draw(im)
        line_w = max(3, round(min(w, h) * 0.006))
        pin_r = max(11, round(min(w, h) * 0.024))
        font = ImageFont.load_default()
        for m in marks_list or ():
            if not isinstance(m, dict):
                continue
            color = _parse_color(m.get('color'))
            if m.get('type') == 'pin':
                try:
                    px = max(0.0, min(1.0, float(m['x']))) * w
                    py = max(0.0, min(1.0, float(m['y']))) * h
                except (KeyError, TypeError, ValueError):
                    continue
                draw.ellipse((px - pin_r, py - pin_r, px + pin_r, py + pin_r), fill=color, outline='#111111', width=2)
                label = str(m.get('n', ''))
                if label:
                    draw.text((px, py), label, fill='#111111', font=font, anchor='mm')
            else:
                pts = []
                for pt in m.get('points') or ():
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        try:
                            pts.append((max(0.0, min(1.0, float(pt[0]))) * w, max(0.0, min(1.0, float(pt[1]))) * h))
                        except (TypeError, ValueError):
                            continue
                if len(pts) >= 2:
                    draw.line(pts, fill=color, width=line_w, joint='curve')
                elif len(pts) == 1:
                    x0, y0 = pts[0]
                    draw.ellipse((x0 - line_w, y0 - line_w, x0 + line_w, y0 + line_w), fill=color)
        im.save(dest_path, 'JPEG', quality=86)
    return str(dest_path)


def summarize_marks(marks):
    if not isinstance(marks, dict):
        return ''
    layer_names = {'file': '成图底图', 'layout': 'Layout参考', 'storyboard': '分镜参考', 'art': '美术参考'}
    parts = []
    for layer, items in marks.items():
        if not isinstance(items, list) or not items:
            continue
        desc = []
        for idx, m in enumerate(items, 1):
            if not isinstance(m, dict):
                continue
            if m.get('type') == 'pin':
                try:
                    desc.append(f"#{m.get('n', idx)}@({float(m['x'])*100:.0f}%,{float(m['y'])*100:.0f}%)")
                except (KeyError, TypeError, ValueError):
                    continue
            else:
                pts = [p for p in (m.get('points') or ()) if isinstance(p, (list, tuple)) and len(p) >= 2]
                if not pts:
                    continue
                xs = [float(p[0]) * 100 for p in pts]
                ys = [float(p[1]) * 100 for p in pts]
                desc.append(f"笔触{idx}[x={min(xs):.0f}%-{max(xs):.0f}%,y={min(ys):.0f}%-{max(ys):.0f}%]")
        if desc:
            parts.append(f"{layer_names.get(layer, layer)}：{'；'.join(desc)}")
    return ' | '.join(parts)


def _jpeg_data_url(path, max_dim=MAX_REF_DIM, quality=82):
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src).convert('RGB')
        im.thumbnail(max_dim, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    return f'data:image/jpeg;base64,{b64}'


def _extract_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict) and isinstance(item.get('text'), str):
                chunks.append(item['text'])
        return '\n'.join(chunks)
    return ''


def _parse_json_object(raw_text):
    text = re.sub(r'<think>.*?</think>', '', str(raw_text or ''), flags=re.S | re.I).strip()
    fence = re.search(r'```(?:json)?\s*(\{.*\})\s*```', text, flags=re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch == '{':
            try:
                obj, _ = decoder.raw_decode(text[idx:])
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    raise ValueError('代理模型未返回可解析的 JSON 提示词结构。')


def _chat_completion_with_effort(root, api_key, payload, effort):
    headers = _auth_headers(api_key)
    req_body = dict(payload)
    if effort in ('low', 'medium', 'high'):
        req_body['reasoning_effort'] = effort
    try:
        return _http_json('POST', f'{root}/v1/chat/completions', headers=headers, payload=req_body, timeout=180, base_url=root)
    except ValueError as exc:
        if 'reasoning_effort' in req_body and 'HTTP 400' in str(exc):
            req_body.pop('reasoning_effort', None)
            return _http_json('POST', f'{root}/v1/chat/completions', headers=headers, payload=req_body, timeout=180, base_url=root)
        raise


def plan_prompts(task_dir, records, project, cfg, model_id, effort, write_fn, step_fn=None):
    root = normalize_base_url(cfg.get('base_url'))
    api_key = cfg.get('api_key', '')
    model = str(model_id or cfg.get('planner_model') or '').strip()
    if not model:
        raise ValueError('尚未配置 Antigravity Proxy 整理模型，请先在「API 代理设置」中选择或填写整理模型。')

    task_dir = Path(task_dir)
    preview_dir = task_dir / 'planner-previews'
    preview_dir.mkdir(exist_ok=True)
    system_prompt = (
        '你是《踏星》镜头返修提示词整理助手。先实际查看所附底图、圈画标注图与参考图，再写出可直接送去图生图改图的最终中文提示词。\n'
        '规则：\n'
        '1. 颜色不对、太亮、太灰、参考前后镜等日常描述可直接依据画面判断，不要因为缺少色号或术语拒绝执行。\n'
        '2. 优先执行用户手写修改意见与圈画坐标/标注；若标注「预审参考」，只在画面依据充分且不与手写意见冲突时采纳。\n'
        '3. 默认只改明确点名或圈画的区域，严格保留原画幅、机位、构图、人物身份与姿态、场景结构及非目标区域；不加黑边、不裁切、不加字幕或标注框。\n'
        '4. 输出严格 JSON：正常情况输出 {"prompt": "可直接出图的最终提示词"}（5000字以内，禁止空串）；仅当没有任何可执行的明确改动或信息严重矛盾到选错会换错人/反转意图时输出 {"reason": "需要向用户确认的1个具体问题"}。'
    )

    shots_out = []
    debug_log = {'provider': 'antigravity-proxy', 'base_url': root, 'model': model, 'effort': effort, 'shots': []}

    for idx, r in enumerate(records):
        if step_fn:
            step_fn(f'Antigravity Proxy 看图整理提示词 · {idx + 1}/{len(records)} 镜')
        key = r['key']
        marks = r.get('marks') or {}
        refs = r.get('refs') or {}
        images = [('干净底图（待改图原貌）', r['image'], MAX_PREVIEW_DIM)]

        # Render annotated overlay only for the planner to locate marks; never sent to image-edit APIs.
        layer_sources = {
            'file': r['image'],
            'layout': refs.get('layout'),
            'storyboard': refs.get('storyboard'),
            'art': refs.get('art'),
        }
        for layer, items in marks.items():
            src_img = layer_sources.get(layer)
            if isinstance(items, list) and items and src_img and Path(src_img).is_file():
                ann_path = preview_dir / f'{idx:02d}-ann-{layer}.jpg'
                render_annotated_preview(src_img, items, ann_path)
                images.append((f'圈画标注叠加图（图层：{layer}，仅用于定位修改区域）', str(ann_path), MAX_PREVIEW_DIM))

        for cref in (r.get('continuity_refs') or [])[:2]:
            if cref.get('file') and Path(cref['file']).is_file():
                images.append((f"{cref.get('direction') or '连续镜'}（{cref.get('shot', '')}）", cref['file'], MAX_REF_DIM))
        if refs.get('art') and Path(refs['art']).is_file():
            images.append(('已有美术设计', refs['art'], MAX_REF_DIM))
        if refs.get('layout') and Path(refs['layout']).is_file():
            images.append(('Layout', refs['layout'], MAX_REF_DIM))
        if refs.get('storyboard') and Path(refs['storyboard']).is_file():
            images.append(('分镜', refs['storyboard'], MAX_REF_DIM))

        content_parts = []
        image_roles = []
        for n, (role, src_file, max_dim) in enumerate(images, 1):
            try:
                data_url = _jpeg_data_url(src_file, max_dim=max_dim)
            except (OSError, ValueError):
                if n == 1:
                    raise ValueError('返修底图无法读取生成预览。') from None
                continue
            image_roles.append(f'图{n}：{role}')
            content_parts.append({'type': 'image_url', 'image_url': {'url': data_url}})

        qa_lines = [q.get('text', '') for q in (r.get('selected_qa') or []) if isinstance(q, dict) and q.get('text')]
        mark_summary = summarize_marks(marks)
        user_text = '\n'.join([
            f"镜头：{r.get('label') or r.get('shot')}（版本key：{key}，集数：{r.get('scope', '')}）",
            f"出图路线：{(r.get('render_route') or {}).get('platform', '')} / {(r.get('render_route') or {}).get('model', '')}",
            f"用户修改意见：{r.get('feedback') or '（无文字，仅圈画/勾选）'}",
            f"圈画定位摘要：{mark_summary or '无'}",
            f"已选预审参考：{'；'.join(qa_lines) if qa_lines else '无'}",
            f"design_review（设计图核查标记）：{'是' if r.get('design_review') else '否'}",
            '附图顺序：' + '；'.join(image_roles),
            '请严格输出一个 JSON 对象，不要包含额外解释文字。',
        ])
        content_parts.insert(0, {'type': 'text', 'text': user_text})

        resp = _chat_completion_with_effort(
            root,
            api_key,
            {
                'model': model,
                'messages': [
                    {'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': content_parts},
                ],
                'temperature': 0.2,
            },
            effort,
        )
        choices = resp.get('choices') if isinstance(resp, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ValueError('Antigravity Proxy 未返回有效的提示词整理结果。')
        raw_reply = _extract_text((choices[0].get('message') or {}).get('content'))
        parsed = _parse_json_object(raw_reply)
        debug_log['shots'].append({'key': key, 'shot': r.get('shot'), 'image_roles': image_roles, 'reply': raw_reply[:2000]})

        if parsed.get('reason'):
            plan = {'reason': str(parsed['reason']).strip()[:500]}
            _atomic_write(task_dir / 'proxy-prepare.json', debug_log, write_fn=write_fn)
            _atomic_write(task_dir / 'prompt-plan.json', plan, write_fn=write_fn)
            return plan

        prompt_text = parsed.get('prompt')
        if not prompt_text and isinstance(parsed.get('shots'), list):
            for s in parsed['shots']:
                if isinstance(s, dict) and s.get('key') == key and isinstance(s.get('prompt'), str):
                    prompt_text = s['prompt']
                    break
            if not prompt_text and len(parsed['shots']) == 1 and isinstance(parsed['shots'][0], dict):
                prompt_text = parsed['shots'][0].get('prompt')
        if not isinstance(prompt_text, str) or not 0 < len(prompt_text.strip()) <= 5000:
            raise ValueError(f"Antigravity Proxy 未为镜头 {r.get('shot')} 生成有效提示词。")
        shots_out.append({'key': key, 'prompt': prompt_text.strip()})

    plan = {'shots': shots_out}
    _atomic_write(task_dir / 'proxy-prepare.json', debug_log, write_fn=write_fn)
    _atomic_write(task_dir / 'prompt-plan.json', plan, write_fn=write_fn)
    return plan


def _closest_aspect_ratio(w, h):
    target = w / max(1, h)
    best_name, best_val = min(ASPECT_RATIOS, key=lambda item: abs(item[1] - target) / target)
    if abs(best_val - target) / target <= 0.03:
        return best_name
    return None


def _clean_png_bytes(src_path):
    with Image.open(src_path) as img:
        ow, oh = img.size
        im = ImageOps.exif_transpose(img)
        if max(im.size) > 2048:
            im.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
        if im.mode not in ('RGB', 'RGBA'):
            im = im.convert('RGB')
        buf = io.BytesIO()
        im.save(buf, format='PNG')
        return ow, oh, buf.getvalue()


def _decode_data_uri_or_b64(text):
    raw = str(text or '').strip()
    if raw.startswith('data:'):
        comma = raw.find(',')
        if comma >= 0:
            raw = raw[comma + 1:]
    return base64.b64decode(raw)


def _download_image_url(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.read()


def _extract_image_from_gemini(resp):
    for cand in resp.get('candidates') or ():
        parts = ((cand.get('content') or {}).get('parts')) or ()
        for part in parts:
            if not isinstance(part, dict):
                continue
            inline = part.get('inlineData') or part.get('inline_data')
            if isinstance(inline, dict) and inline.get('data'):
                return _decode_data_uri_or_b64(inline['data'])
    return None


def _extract_image_from_chat(resp, auth_headers):
    for choice in resp.get('choices') or ():
        msg = choice.get('message') or {}
        for img_item in msg.get('images') or ():
            if isinstance(img_item, dict):
                url = (img_item.get('image_url') or {}).get('url') or img_item.get('url') or ''
                if url.startswith('data:image/'):
                    return _decode_data_uri_or_b64(url)
                if url.startswith(('http://', 'https://')):
                    return _download_image_url(url, auth_headers)
                if isinstance(img_item.get('b64_json'), str):
                    return _decode_data_uri_or_b64(img_item['b64_json'])
        content = msg.get('content')
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get('type') in ('image_url', 'image', 'output_image'):
                    url = (part.get('image_url') or {}).get('url') or part.get('url') or ''
                    if url.startswith('data:image/'):
                        return _decode_data_uri_or_b64(url)
                    if url.startswith(('http://', 'https://')):
                        return _download_image_url(url, auth_headers)
                    if isinstance(part.get('b64_json'), str):
                        return _decode_data_uri_or_b64(part['b64_json'])
        text = _extract_text(content)
        m_data = re.search(r'data:image/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+', text, flags=re.I)
        if m_data:
            return _decode_data_uri_or_b64(re.sub(r'\s+', '', m_data.group(0)))
        m_url = re.search(r'https?://[^\s)\]>"]+\.(?:png|jpg|jpeg|webp)(?:\?[^\s)\]>"]*)?', text, flags=re.I)
        if m_url:
            return _download_image_url(m_url.group(0), auth_headers)
    return None


def _post_images_edit(root, api_key, model, prompt, png_bytes):
    boundary = f'----TXBoundary{uuid.uuid4().hex}'
    parts = []
    for name, val in (('model', model), ('prompt', prompt), ('n', '1'), ('response_format', 'b64_json')):
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode('utf-8')
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="source.png"\r\n'
        f'Content-Type: image/png\r\n\r\n'.encode('utf-8') + png_bytes + b'\r\n'
    )
    parts.append(f'--{boundary}--\r\n'.encode('utf-8'))
    body = b''.join(parts)
    headers = _auth_headers(api_key)
    headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
    req = urllib.request.Request(f'{root}/v1/images/edits', data=body, headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            data = json.loads(resp.read().decode('utf-8-sig'))
    except urllib.error.HTTPError as exc:
        err_body = exc.read() if exc.fp else b''
        raise ValueError(_http_error_message(exc.code, err_body, root)) from None
    except urllib.error.URLError:
        raise ValueError(f'无法连接 Antigravity Proxy（{root}）。') from None
    except (UnicodeError, ValueError):
        raise ValueError('Antigravity Proxy /v1/images/edits 返回了无效数据。') from None

    rows = data.get('data') if isinstance(data, dict) else None
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        if rows[0].get('b64_json'):
            return _decode_data_uri_or_b64(rows[0]['b64_json'])
        if rows[0].get('url'):
            return _download_image_url(rows[0]['url'], _auth_headers(api_key))
    return None


def execute_image_edit(record, prompt, out, task_dir, cfg, model_id, write_fn):
    from a2e_repair import publish

    root = normalize_base_url(cfg.get('base_url'))
    api_key = cfg.get('api_key', '')
    model = str(model_id or cfg.get('image_model') or '').strip()
    if not model:
        raise ValueError('尚未配置 Antigravity Proxy 出图模型。')

    src = Path(record['image'])
    with src.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != record['sha256']:
            raise ValueError('已确认的底图内容有变化，未发送代理出图。')

    task_dir = Path(task_dir)
    marker = task_dir / f"antigravity-{record['key']}.json"
    if marker.exists():
        raise ValueError('本镜已有 Antigravity Proxy 提交记录，请勿重复提交。')

    ow, oh, png_bytes = _clean_png_bytes(src)
    ratio = _closest_aspect_ratio(ow, oh)
    b64_png = base64.b64encode(png_bytes).decode('ascii')
    edit_instruction = (
        f'基于输入参考图执行局部/针对性影视画面返修，严格保持原画幅比例（{ow}x{oh}）、机位、景别、主体身份与未修改区域：\n'
        f'{prompt}'
    )

    _atomic_write(marker, {'state': 'submitting', 'model': model, 'base_url': root}, write_fn=write_fn)

    img_bytes = None
    used_protocol = None
    last_error = None

    if GEMINI_MODEL_RE.search(model):
        gem_url = f"{root}/v1beta/models/{urllib.parse.quote(model, safe='.-_')}:generateContent"
        gem_headers = _auth_headers(api_key, gemini=True)
        image_size = normalize_image_size(cfg.get('image_size'), strict=False)
        gen_cfg = {'responseModalities': ['TEXT', 'IMAGE']}
        image_cfg = {}
        if ratio:
            image_cfg['aspectRatio'] = ratio
        if image_size != 'auto':
            image_cfg['imageSize'] = image_size
        if image_cfg:
            gen_cfg['imageConfig'] = image_cfg
        gem_payload = {
            'contents': [{
                'role': 'user',
                'parts': [
                    {'text': edit_instruction},
                    {'inlineData': {'mimeType': 'image/png', 'data': b64_png}},
                ],
            }],
            'generationConfig': gen_cfg,
        }
        try:
            try:
                gem_resp = _http_json('POST', gem_url, headers=gem_headers, payload=gem_payload, timeout=240, base_url=root)
            except ValueError as exc:
                if 'imageConfig' in gen_cfg and 'HTTP 400' in str(exc):
                    if 'imageSize' in gen_cfg['imageConfig']:
                        gen_cfg['imageConfig'].pop('imageSize', None)
                        if not gen_cfg['imageConfig']:
                            gen_cfg.pop('imageConfig', None)
                        try:
                            gem_resp = _http_json('POST', gem_url, headers=gem_headers, payload=gem_payload, timeout=240, base_url=root)
                        except ValueError as exc2:
                            if 'imageConfig' in gen_cfg and 'HTTP 400' in str(exc2):
                                gen_cfg.pop('imageConfig', None)
                                gem_resp = _http_json('POST', gem_url, headers=gem_headers, payload=gem_payload, timeout=240, base_url=root)
                            else:
                                raise
                    else:
                        gen_cfg.pop('imageConfig', None)
                        gem_resp = _http_json('POST', gem_url, headers=gem_headers, payload=gem_payload, timeout=240, base_url=root)
                else:
                    raise
            img_bytes = _extract_image_from_gemini(gem_resp)
            if img_bytes:
                used_protocol = 'gemini-generateContent'
        except ValueError as exc:
            last_error = exc

    if img_bytes is None:
        chat_headers = _auth_headers(api_key)
        chat_payload = {
            'model': model,
            'messages': [{
                'role': 'user',
                'content': [
                    {'type': 'text', 'text': edit_instruction},
                    {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{b64_png}'}},
                ],
            }],
        }
        try:
            chat_resp = _http_json('POST', f'{root}/v1/chat/completions', headers=chat_headers, payload=chat_payload, timeout=240, base_url=root)
            img_bytes = _extract_image_from_chat(chat_resp, chat_headers)
            if img_bytes:
                used_protocol = 'openai-chat-completions'
        except ValueError as exc:
            last_error = exc

    if img_bytes is None:
        try:
            img_bytes = _post_images_edit(root, api_key, model, edit_instruction, png_bytes)
            if img_bytes:
                used_protocol = 'openai-images-edits'
        except ValueError as exc:
            last_error = exc

    if not img_bytes:
        msg = str(last_error) if last_error else f'模型 {model} 未返回图像数据，请确认所选模型支持图生图。'
        _atomic_write(marker, {'state': 'failed', 'model': model, 'reason': msg}, write_fn=write_fn)
        raise ValueError(msg)

    raw = task_dir / f"antigravity-{record['key']}-raw.png"
    try:
        with Image.open(io.BytesIO(img_bytes)) as out_img:
            out_img = ImageOps.exif_transpose(out_img)
            rw, rh = out_img.size
            if out_img.mode not in ('RGB', 'RGBA'):
                out_img = out_img.convert('RGB')
            out_img.save(raw, format='PNG')
    except (OSError, ValueError):
        _atomic_write(marker, {'state': 'failed', 'model': model, 'reason': '代理返回的图片数据无法解码。'}, write_fn=write_fn)
        raise ValueError('代理返回的图片数据无法解码。') from None

    orig_ratio = ow / max(1, oh)
    new_ratio = rw / max(1, rh)
    if abs(new_ratio - orig_ratio) / orig_ratio > 0.12:
        msg = f'代理返回画幅（{rw}x{rh}）与原图画幅（{ow}x{oh}）不符，未交付。'
        _atomic_write(marker, {'state': 'ratio-mismatch', 'model': model, 'protocol': used_protocol, 'raw': raw.name, 'reason': msg}, write_fn=write_fn)
        raise ValueError(msg)

    target = publish(record, Path(out), task_dir, raw)
    _atomic_write(marker, {'state': 'completed', 'model': model, 'protocol': used_protocol, 'file': target.name}, write_fn=write_fn)
    return target
