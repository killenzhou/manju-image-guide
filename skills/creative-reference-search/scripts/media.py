"""Acquire only explicitly selected media and make verified archival derivatives."""

import ipaddress
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

LIMIT = 256 * 1024 * 1024


def public_https(url):
    p = urlsplit(url)
    if (p.scheme != 'https' or not p.hostname or p.username or p.password
            or p.port not in (None, 443)):
        raise ValueError('下载仅接受公开 HTTPS 原文件地址')
    addresses = socket.getaddrinfo(p.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError('下载地址必须位于公网')


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, folder):
    public_https(url)
    opener = build_opener(ProxyHandler({}), PublicRedirect())
    req = Request(url, headers={'User-Agent': 'CreativeReferenceSearch/1.0',
                                'Accept': 'video/*, image/*, application/octet-stream'})
    path = folder / 'downloaded.source'
    deadline = time.monotonic() + 180
    with opener.open(req, timeout=20) as resp:
        mime = resp.headers.get_content_type()
        if not mime.startswith(('image/', 'video/')) and mime != 'application/octet-stream':
            raise ValueError('地址返回的不是直接媒体文件')
        size = resp.headers.get('Content-Length')
        if size and int(size) > LIMIT:
            raise ValueError('原文件超过 256 MiB，请改用已核对的本地短片')
        with path.open('xb') as file:
            total = 0
            while block := resp.read(1024 * 1024):
                total += len(block)
                if total > LIMIT or time.monotonic() > deadline:
                    raise ValueError('下载超过大小或时间上限')
                file.write(block)
        if not total or size and total != int(size):
            raise ValueError('下载不完整')
    return path


def ffmpeg(*args):
    exe = shutil.which('ffmpeg')
    if not exe:
        try:
            import imageio_ffmpeg
        except ImportError:
            raise ValueError('视频转码需要本机 FFmpeg') from None
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [exe, '-hide_banner', '-v', 'error', '-nostdin', '-n', *map(str, args)]
    result = subprocess.run(cmd, capture_output=True, timeout=150,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip()
                           or 'FFmpeg 处理失败')


def video_input(path):
    return ['-protocol_whitelist', 'file', '-format_whitelist',
            'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mpegts,avi,flv,gif,apng,mpeg,ogg',
            '-i', path]


def archive_media(source, folder, kind, segment, still_gif=False):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ValueError('入库前需要本机图片处理组件 Pillow') from None

    def inspect(path, expected):
        with Image.open(path) as im:
            if im.format != expected:
                raise ValueError('输出文件格式不符')
            dimensions = {'width': im.width, 'height': im.height}
            im.load()
            return dimensions

    if kind == 'image':
        formats = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp', 'BMP': '.bmp',
                   'TIFF': '.tif', 'GIF': '.gif', 'AVIF': '.avif'}
        with Image.open(source) as im:
            if im.format not in formats or getattr(im, 'n_frames', 1) != 1:
                raise ValueError('静态图支持常见图片格式；动态原件请选择视频/动图类型')
            suffix = formats[im.format]
            original = 'original' + suffix
            im.load()
            shutil.copyfile(source, folder / original)
            fixed = ImageOps.exif_transpose(im)
            fixed.convert('RGBA' if 'A' in fixed.getbands() or 'transparency' in im.info
                          else 'RGB').save(folder / 'frame-01.png',
                                           icc_profile=im.info.get('icc_profile'))
            output = {'original': original, 'frames': ['frame-01.png'],
                      'size': inspect(folder / 'frame-01.png', 'PNG')}
            if still_gif:
                preview = fixed.convert('RGBA')
                preview.thumbnail((1080, 1080), Image.Resampling.LANCZOS)
                preview.save(folder / 'preview.gif')
                output.update(gif='preview.gif', gif_size=inspect(folder / 'preview.gif', 'GIF'))
            return output

    if kind != 'video':
        raise ValueError('字体、UI、文字资源第一版先收藏链接；预览图可按图片候选登记')
    start, end = segment
    seconds = end - start
    if not .5 <= seconds <= 15:
        raise ValueError('请选 0.5–15 秒的短片段，通常 2–5 秒')
    clip = folder / 'clip.mkv'
    ffmpeg('-ss', f'{start:.4f}', *video_input(source), '-t', f'{seconds:.4f}',
           '-map', '0:v:0', '-an', '-c:v', 'ffv1', '-level', '3', '-threads', '2', clip)
    # Look near the requested end to reject source clips that ended too early.
    end_check = folder / '.end-check.png'
    ffmpeg('-ss', f'{max(0, seconds - .15):.4f}', *video_input(clip),
           '-frames:v', '1', '-threads', '1', end_check)
    if not end_check.is_file():
        raise ValueError('原视频早于所选结束时间，请缩短秒段')
    end_check.unlink()
    frames = []
    for i, fraction in enumerate((.10, .50, .80), 1):
        name = f'frame-{i:02d}.png'
        ffmpeg('-ss', f'{seconds * fraction:.4f}', *video_input(clip),
               '-frames:v', '1', '-threads', '1', folder / name)
        inspect(folder / name, 'PNG')
        frames.append(name)
    gif = folder / 'preview.gif'
    filters = (
        "fps=20,scale='if(gte(iw,ih),min(1080,iw),-1)':'if(gte(iw,ih),-1,min(1080,ih))':"
        "flags=lanczos,split[a][b];"
        "[a]palettegen=max_colors=256:reserve_transparent=0:stats_mode=full[p];"
        "[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle"
    )
    ffmpeg(*video_input(clip), '-filter_threads', '1', '-filter_complex_threads', '1',
           '-vf', filters, '-loop', '0', gif)
    with Image.open(gif) as im:
        if im.format != 'GIF' or im.n_frames < 2:
            raise ValueError('该秒段没有可用动态，请选其他秒段或保存静帧')
        im.seek(im.n_frames - 1)
        im.load()
        dimensions = {'width': im.width, 'height': im.height, 'frames': im.n_frames}
    return {'clip': clip.name, 'gif': gif.name, 'frames': frames, 'gif_size': dimensions,
            'size': inspect(folder / frames[0], 'PNG')}


def probe_video(source):
    """Return basic video metadata using OpenCV and verify the first frame is readable."""
    import cv2

    cap = cv2.VideoCapture(str(source))
    try:
        if not cap.isOpened():
            raise ValueError(f'无法打开视频文件：{source}')
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ok, _ = cap.read()
        if not ok or width <= 0 or height <= 0:
            raise ValueError(f'视频首帧解码失败：{source}')
        duration = (frame_count / fps) if fps > 0 and frame_count > 0 else 0.0
        return {
            'width': width,
            'height': height,
            'fps': round(fps, 3) if fps > 0 else None,
            'frame_count': frame_count,
            'duration_s': round(duration, 3) if duration > 0 else None,
        }
    finally:
        cap.release()


def archive_douyin_video(source_mp4, folder, fmt='both', segment=None, gif_fps=15, gif_width=720):
    """Archive a downloaded watermark-free Douyin MP4 into MP4/clip/GIF/keyframes."""
    try:
        from PIL import Image
    except ImportError:
        raise ValueError('入库前需要本机图片处理组件 Pillow') from None

    if fmt not in {'mp4', 'gif', 'both'}:
        raise ValueError(f'不支持的输出格式：{fmt}（仅支持 mp4 / gif / both）')

    meta = probe_video(source_mp4)
    duration = meta['duration_s'] or 0.0
    if duration <= 0:
        raise ValueError('无法读取视频有效时长')

    if segment is not None:
        start, end = float(segment[0]), float(segment[1])
        if start < 0 or end <= start:
            raise ValueError('秒段必须满足 0 <= 开始 < 结束')
        if start >= duration:
            raise ValueError(f'所选起始时间 {start}s 超出视频总时长 {duration:.2f}s')
        end = min(end, duration)
        seconds = end - start
        if seconds < 0.5:
            raise ValueError('裁剪片段过短（至少 0.5 秒）')
        if seconds > 30.0:
            raise ValueError('裁剪片段过长（最多 30 秒）')
        resolved_segment = [round(start, 4), round(end, 4)]
    else:
        resolved_segment = None

    def inspect_image(path, expected):
        with Image.open(path) as im:
            if im.format != expected:
                raise ValueError('输出文件格式不符')
            dims = {'width': im.width, 'height': im.height}
            im.load()
            return dims

    files = {}
    if fmt in {'mp4', 'both'}:
        orig = folder / 'original.mp4'
        shutil.copyfile(source_mp4, orig)
        files['original_mp4'] = orig.name
        if resolved_segment is not None:
            start, end = resolved_segment
            clip_mp4 = folder / 'clip.mp4'
            ffmpeg(
                '-ss', f'{start:.4f}', *video_input(source_mp4), '-t', f'{end - start:.4f}',
                '-map', '0:v:0', '-map', '0:a?', '-c:v', 'libx264', '-crf', '18',
                '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                clip_mp4,
            )
            probe_video(clip_mp4)
            files['clip_mp4'] = clip_mp4.name

    gif_segment = resolved_segment or [0.0, round(min(4.0, duration), 4)]
    gif_seconds = gif_segment[1] - gif_segment[0]
    if fmt in {'gif', 'both'}:
        if not 0.5 <= gif_seconds <= 15.0:
            raise ValueError('GIF 秒段须在 0.5–15 秒之间')
        gif_path = folder / 'preview.gif'
        filters = (
            f"fps={int(gif_fps)},"
            f"scale='if(gte(iw,ih),min({int(gif_width)},iw),-1)':'if(gte(iw,ih),-1,min({int(gif_width)},ih))':"
            "flags=lanczos,split[a][b];"
            "[a]palettegen=max_colors=256:reserve_transparent=0:stats_mode=full[p];"
            "[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle"
        )
        ffmpeg(
            '-ss', f'{gif_segment[0]:.4f}', *video_input(source_mp4), '-t', f'{gif_seconds:.4f}',
            '-filter_threads', '1', '-filter_complex_threads', '1',
            '-vf', filters, '-loop', '0', gif_path,
        )
        with Image.open(gif_path) as im:
            if im.format != 'GIF' or im.n_frames < 2:
                raise ValueError('生成的 GIF 帧数不足，请调整秒段')
            im.seek(im.n_frames - 1)
            im.load()
            files['gif'] = gif_path.name
            files['gif_size'] = {'width': im.width, 'height': im.height, 'frames': im.n_frames}

    frame_range = resolved_segment or [0.0, duration]
    span = frame_range[1] - frame_range[0]
    frames = []
    for i, fraction in enumerate((0.10, 0.50, 0.80), 1):
        ts = min(max(0.0, frame_range[0] + span * fraction), max(0.0, duration - 0.05))
        name = f'frame-{i:02d}.png'
        ffmpeg('-ss', f'{ts:.4f}', *video_input(source_mp4), '-frames:v', '1', '-threads', '1', folder / name)
        inspect_image(folder / name, 'PNG')
        frames.append(name)

    files['frames'] = frames
    files['size'] = inspect_image(folder / frames[0], 'PNG')
    files['video_size'] = {'width': meta['width'], 'height': meta['height'], 'duration_s': meta['duration_s']}
    if resolved_segment is not None:
        files['segment'] = resolved_segment
    return files
