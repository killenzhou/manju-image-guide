"""Local Douyin video parser & watermark-free downloader powered by Evil0ctal/Douyin_TikTok_Download_API (dtk)."""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any
from urllib.parse import urlsplit

import cv2
import httpx

SKILL_DIR = Path(__file__).resolve().parents[1]
WORKSPACE_DIR = SKILL_DIR.parents[2]
DEFAULT_DTK_REPO = WORKSPACE_DIR / "tools" / "Douyin_TikTok_Download_API"
DEFAULT_COOKIE_FILE = WORKSPACE_DIR / "work" / "douyin_cookie.txt"
DEFAULT_GUEST_SESSION_FILE = WORKSPACE_DIR / "work" / "douyin_guest_session.json"

MAX_VIDEO_BYTES = 256 * 1024 * 1024
GUEST_SESSION_TTL_SECONDS = 12 * 3600
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
CAPTCHA_MARKERS = (
    "verifycenter",
    "secsdk-captcha",
    "captcha",
    "安全验证",
    "滑动拼图",
    "请完成下列验证",
)


class DouyinDownloadError(RuntimeError):
    """Raised when Douyin parsing or downloading fails."""


class DouyinCaptchaBlockedError(DouyinDownloadError):
    """Raised when Douyin presents a CAPTCHA / verification challenge."""


def _ensure_dtk_on_path() -> Path:
    repo_dir = Path(os.environ.get("DTK_REPO_DIR") or DEFAULT_DTK_REPO).resolve()
    src_dir = repo_dir / "src"
    if not (src_dir / "dtk").is_dir():
        raise DouyinDownloadError(
            f"未找到 Douyin_TikTok_Download_API 源码目录：{src_dir}；"
            "请确认仓库已克隆或设置 DTK_REPO_DIR"
        )
    src_str = str(src_dir)
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
    return repo_dir


def parse_cookie_header(raw: str) -> dict[str, str]:
    """Parse a raw Cookie header string or JSON object into a cookie dict."""
    text = raw.strip()
    if not text:
        return {}
    if text.startswith("{"):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise DouyinDownloadError("Cookie JSON 必须是键值对象")
        return {str(k).strip(): str(v).strip() for k, v in data.items() if str(k).strip()}

    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    joined = "; ".join(lines)
    if joined.lower().startswith("cookie:"):
        joined = joined.split(":", 1)[1].strip()
    cookies: dict[str, str] = {}
    for part in joined.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        if name:
            cookies[name] = value
    return cookies


def _has_valid_uifid(cookies: dict[str, str], websign_mod: Any) -> bool:
    uifid = websign_mod.pick_uifid(cookies)
    return bool(uifid and len(uifid) >= 32)


def _chrome_major(user_agent: str) -> int:
    m = re.search(r"Chrome/(\d+)", user_agent)
    return int(m.group(1)) if m else 130


def _build_fingerprint(meta: dict[str, Any]) -> Any:
    from dtk.core.types import BrowserFamily
    from dtk.transport.base import Fingerprint
    from dtk.transport.emulation import DRIFT_WARN_MAX, known_majors

    ua = str(meta.get("user_agent") or DEFAULT_UA)
    major = _chrome_major(ua)
    majors = known_majors(BrowserFamily.CHROME)
    if majors and abs(major - max(majors)) > DRIFT_WARN_MAX and major > max(majors):
        fallback_major = max(majors)
        ua = re.sub(r"Chrome/\d+(?:\.\d+)*", f"Chrome/{fallback_major}.0.0.0", ua)
        major = fallback_major

    return Fingerprint(
        browser_family=BrowserFamily.CHROME,
        browser_major=major,
        user_agent=ua,
        platform=str(meta.get("platform") or "Win32"),
        screen=str(meta.get("screen") or "1920x1080"),
        language=str(meta.get("language") or "zh-CN"),
        timezone=str(meta.get("timezone") or "Asia/Shanghai"),
        hardware_concurrency=int(meta.get("hardware_concurrency") or 12),
        device_memory=int(meta.get("device_memory") or 8),
    )


def _captcha_guidance(cookie_file: Path) -> str:
    return (
        "抖音触发验证码/风控拦截（按规范不自动绕过或识别验证码）。\n"
        f"请用本机浏览器正常打开 https://www.douyin.com/ 登录后，复制请求头中的 Cookie 字符串保存到：\n"
        f"  {cookie_file}\n"
        "或通过 --cookie / DOUYIN_COOKIE 传入后再重试。"
    )


async def _mint_guest_session(
    target_url: str | None = None,
    session_file: Path = DEFAULT_GUEST_SESSION_FILE,
    cookie_file: Path = DEFAULT_COOKIE_FILE,
) -> dict[str, Any]:
    _ensure_dtk_on_path()
    from playwright.async_api import async_playwright
    from dtk.signing.native import websign

    landing = target_url or "https://www.douyin.com/"
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-first-run", "--no-default-browser-check", "--disable-blink-features=AutomationControlled"],
        )
        try:
            context = await browser.new_context(
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                viewport={"width": 1920, "height": 1080},
            )
            page = await context.new_page()
            await page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            try:
                await page.goto(landing, wait_until="domcontentloaded", timeout=25000)
            except Exception as exc:
                raise DouyinDownloadError(f"打开抖音页面铸造访客 Cookie 失败: {exc}") from exc

            cookies: dict[str, str] = {}
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                raw_cookies = await context.cookies(["https://www.douyin.com"])
                cookies = {
                    c["name"]: c["value"]
                    for c in raw_cookies
                    if c.get("name") and c.get("value") is not None
                }
                if _has_valid_uifid(cookies, websign):
                    break
                cur_url = (page.url or "").lower()
                title = (await page.title() or "").lower()
                body_hint = ""
                try:
                    body_hint = (await page.inner_text("body"))[:400].lower()
                except Exception:
                    pass
                if any(m in cur_url or m in title or m in body_hint for m in CAPTCHA_MARKERS):
                    raise DouyinCaptchaBlockedError(_captcha_guidance(cookie_file))
                await page.wait_for_timeout(600)

            if not _has_valid_uifid(cookies, websign):
                body_hint = ""
                try:
                    body_hint = (await page.inner_text("body"))[:400].lower()
                except Exception:
                    pass
                if any(m in (page.url or "").lower() or m in body_hint for m in CAPTCHA_MARKERS):
                    raise DouyinCaptchaBlockedError(_captcha_guidance(cookie_file))
                raise DouyinDownloadError(
                    "未能从抖音页面获取到有效的 UIFID/UIFID_TEMP 访客 Cookie；"
                    + _captcha_guidance(cookie_file)
                )

            fp = await page.evaluate(
                """() => ({
                  user_agent: navigator.userAgent,
                  platform: navigator.platform,
                  screen: `${screen.width}x${screen.height}`,
                  language: navigator.language,
                  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
                  hardware_concurrency: navigator.hardwareConcurrency || 12,
                  device_memory: navigator.deviceMemory || 8
                })"""
            )
        finally:
            await browser.close()

    session_data = {
        "cookies": cookies,
        "user_agent": str(fp.get("user_agent") or DEFAULT_UA).replace("HeadlessChrome/", "Chrome/"),
        "platform": fp.get("platform") or "Win32",
        "screen": fp.get("screen") or "1920x1080",
        "language": fp.get("language") or "zh-CN",
        "timezone": fp.get("timezone") or "Asia/Shanghai",
        "hardware_concurrency": int(fp.get("hardware_concurrency") or 12),
        "device_memory": int(fp.get("device_memory") or 8),
        "minted_at": time.time(),
    }
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text(json.dumps(session_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return session_data


def _load_cached_guest(session_file: Path, websign_mod: Any) -> dict[str, Any] | None:
    if not session_file.is_file():
        return None
    try:
        data = json.loads(session_file.read_text(encoding="utf-8"))
        minted_at = float(data.get("minted_at") or 0)
        cookies = data.get("cookies") or {}
        if (time.time() - minted_at) < GUEST_SESSION_TTL_SECONDS and _has_valid_uifid(
            cookies, websign_mod
        ):
            return data
    except Exception:
        return None
    return None


async def _load_session(
    *,
    cookie: str | None = None,
    cookie_file: Path = DEFAULT_COOKIE_FILE,
    session_file: Path = DEFAULT_GUEST_SESSION_FILE,
    target_url: str | None = None,
    force_mint: bool = False,
) -> tuple[dict[str, Any], str]:
    _ensure_dtk_on_path()
    from dtk.signing.native import websign

    raw_cookie = (cookie or os.environ.get("DOUYIN_COOKIE") or "").strip()
    if raw_cookie:
        parsed = parse_cookie_header(raw_cookie)
        if not parsed:
            raise DouyinDownloadError("传入的 --cookie / DOUYIN_COOKIE 内容为空或格式无效")
        return {"cookies": parsed, "user_agent": DEFAULT_UA}, "explicit"

    if cookie_file.is_file():
        file_text = cookie_file.read_text(encoding="utf-8-sig").strip()
        if file_text:
            parsed = parse_cookie_header(file_text)
            if parsed:
                return {"cookies": parsed, "user_agent": DEFAULT_UA}, "file"

    if not force_mint:
        cached = _load_cached_guest(session_file, websign)
        if cached is not None:
            return cached, "guest_cache"

    minted = await _mint_guest_session(
        target_url=target_url,
        session_file=session_file,
        cookie_file=cookie_file,
    )
    return minted, "guest_minted"


async def resolve_douyin_target(text: str) -> dict[str, str]:
    """Extract and expand a Douyin URL / share text into aweme_id and canonical URL."""
    _ensure_dtk_on_path()
    from dtk.core.errors import DtkError
    from dtk.core.types import Platform
    from dtk.urls import ResourceKind, is_allowed_host, resolve

    async def fetcher(url: str) -> str | None:
        if not is_allowed_host(url):
            raise DouyinDownloadError(f"不允许的域名跳转：{url}")
        async with (
            httpx.AsyncClient(
                follow_redirects=False,
                timeout=10.0,
                headers={"User-Agent": DEFAULT_UA},
            ) as client,
            client.stream("GET", url) as resp,
        ):
            if resp.status_code in {301, 302, 303, 307, 308}:
                return resp.headers.get("location") or None
            return None

    try:
        kind = await resolve(text, fetcher)
    except DtkError as exc:
        raise DouyinDownloadError(f"抖音链接解析失败：{exc}") from exc

    if kind.platform is not Platform.DOUYIN:
        raise DouyinDownloadError(f"当前仅支持抖音链接，识别到的平台为：{kind.platform}")
    if kind.resource is not ResourceKind.VIDEO or not kind.resource_id:
        raise DouyinDownloadError(f"链接未指向抖音单个作品（识别类型：{kind.resource}）")
    return {
        "aweme_id": kind.resource_id,
        "canonical_url": kind.url or f"https://www.douyin.com/video/{kind.resource_id}",
    }


def _select_video_streams(content: Any) -> list[dict[str, Any]]:
    from dtk.core.types import ContentKind

    if content.kind is ContentKind.IMAGE_ALBUM:
        raise DouyinDownloadError(
            f"该作品为抖音图文/图集（共 {len(content.media.images)} 张图片），非视频作品"
        )

    candidates = [s for s in [content.media.video, *content.media.streams] if s is not None]
    if not candidates:
        raise DouyinDownloadError("未能从作品详情中解析出可下载的视频流")

    no_wm = [s for s in candidates if not s.watermark]
    pool = no_wm if no_wm else candidates

    def stream_rank(stream: Any) -> tuple[int, int, int, int, int]:
        fmt = (stream.format or "mp4").lower()
        is_mp4 = 1 if fmt == "mp4" else 0
        url_l = (stream.url or "").lower()
        is_h264 = 0 if ("h265" in url_l or "hevc" in url_l or "bytevc1" in url_l) else 1
        pixels = int(stream.width or 0) * int(stream.height or 0)
        bitrate = int(stream.bitrate or 0)
        size = int(stream.size_bytes or 0)
        return (is_mp4, pixels, is_h264, bitrate, size)

    ranked = sorted(pool, key=stream_rank, reverse=True)
    result: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for s in ranked:
        urls = [u for u in [s.url, *s.urls] if u and u not in seen_urls]
        if not urls:
            continue
        seen_urls.update(urls)
        result.append(
            {
                "url": urls[0],
                "mirrors": urls,
                "width": s.width,
                "height": s.height,
                "bitrate": s.bitrate,
                "format": s.format or "mp4",
                "size_bytes": s.size_bytes,
                "watermark": bool(s.watermark),
            }
        )
    return result


async def _fetch_content_via_dtk_local(
    aweme_id: str,
    canonical_url: str,
    *,
    cookie: str | None = None,
    cookie_file: Path = DEFAULT_COOKIE_FILE,
    session_file: Path = DEFAULT_GUEST_SESSION_FILE,
) -> dict[str, Any]:
    _ensure_dtk_on_path()
    from dtk.core.errors import DtkError, UpstreamRiskControl
    from dtk.core.types import Platform
    from dtk.platforms.douyin import endpoints
    from dtk.platforms.douyin.adapter import ADAPTER
    from dtk.signing.base import RequestSpec as SignRequestSpec
    from dtk.signing.base import SigningSession, StaticFingerprint
    from dtk.signing.native.signer import NativeSigner
    from dtk.transport.base import RequestSpec as TransportRequestSpec
    from dtk.transport.base import TransportIdentity
    from dtk.transport.wreq_transport import WreqTransport

    session_meta, source_kind = await _load_session(
        cookie=cookie,
        cookie_file=cookie_file,
        session_file=session_file,
        target_url=canonical_url,
    )

    async def attempt(meta: dict[str, Any]) -> tuple[Any, dict[str, str], str]:
        fp = _build_fingerprint(meta)
        cookies = dict(meta.get("cookies") or {})
        profile = ADAPTER.profile_for(fp)
        raw_spec = ADAPTER.build_request(
            endpoints.CONTENT_DETAIL, aweme_id=aweme_id, profile=profile
        )
        signer = NativeSigner(Platform.DOUYIN)
        signed = await signer.sign(
            SignRequestSpec.of(raw_spec),
            StaticFingerprint.of(fp),
            SigningSession(cookies=cookies),
        )
        headers = {**(raw_spec.get("headers") or {}), **(signed.headers or {})}
        transport_spec = TransportRequestSpec(
            url=signed.signed_url(raw_spec["url"]),
            method=raw_spec["method"],
            params=None,
            headers=headers,
            body=raw_spec.get("body"),
            endpoint=endpoints.CONTENT_DETAIL,
        )
        identity = TransportIdentity(
            id="tx-local-douyin",
            platform=Platform.DOUYIN,
            fingerprint=fp,
            cookies=cookies,
        )
        transport = WreqTransport()
        try:
            raw_resp = await transport.request(identity, transport_spec)
        finally:
            await transport.close()

        body_text = raw_resp.text.lower()
        if raw_resp.status == 403 or any(m in body_text for m in CAPTCHA_MARKERS):
            raise UpstreamRiskControl(
                f"HTTP {raw_resp.status} 风控拒绝",
                details={"status": raw_resp.status, "snippet": raw_resp.text[:160]},
            )
        payload = raw_resp.json_or_none()
        if payload is None:
            raise UpstreamRiskControl(
                f"抖音返回非 JSON 内容（HTTP {raw_resp.status}）",
                details={"status": raw_resp.status, "snippet": raw_resp.text[:160]},
            )
        content = ADAPTER.parse_content(payload, fetched_at=datetime.now(UTC))
        merged_cookies = {**cookies, **(raw_resp.set_cookies or {})}
        return content, merged_cookies, fp.user_agent or DEFAULT_UA

    try:
        content, merged_cookies, ua = await attempt(session_meta)
    except UpstreamRiskControl as exc:
        if source_kind == "guest_cache":
            session_meta, source_kind = await _load_session(
                cookie_file=cookie_file,
                session_file=session_file,
                target_url=canonical_url,
                force_mint=True,
            )
            try:
                content, merged_cookies, ua = await attempt(session_meta)
            except UpstreamRiskControl as exc2:
                raise DouyinCaptchaBlockedError(
                    f"刷新访客会话后仍被抖音风控拦截：{exc2}\n" + _captcha_guidance(cookie_file)
                ) from exc2
        elif source_kind == "guest_minted":
            raise DouyinCaptchaBlockedError(
                f"抖音访客接口拦截：{exc}\n" + _captcha_guidance(cookie_file)
            ) from exc
        else:
            raise DouyinCaptchaBlockedError(
                f"当前提供的 Cookie 被抖音风控拒绝或已失效：{exc}\n"
                + _captcha_guidance(cookie_file)
            ) from exc
    except DtkError as exc:
        raise DouyinDownloadError(f"抖音详情解析失败：{exc}") from exc

    if source_kind in {"guest_cache", "guest_minted"} and merged_cookies != session_meta.get(
        "cookies"
    ):
        session_meta["cookies"] = merged_cookies
        session_file.write_text(
            json.dumps(session_meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if content.is_deleted or content.is_private:
        raise DouyinDownloadError("该抖音作品已删除或设为私密，无法下载")

    streams = _select_video_streams(content)
    covers = [c.url for c in content.media.covers if c.url]
    return {
        "mode": "dtk_local",
        "cookie_source": source_kind,
        "aweme_id": content.content_id,
        "url": content.web_url,
        "title": content.title,
        "description": content.description,
        "author": content.author.nickname,
        "author_id": content.author.uid,
        "duration_s": round(content.duration_ms / 1000.0, 3) if content.duration_ms else None,
        "referer": content.media.access.referer or "https://www.douyin.com/",
        "user_agent": ua,
        "covers": covers,
        "streams": streams,
        "best_stream": streams[0],
    }


async def _fetch_content_via_api(
    url: str,
    api_base: str,
    api_token: str | None = None,
) -> dict[str, Any]:
    base = api_base.rstrip("/")
    headers = {"Accept": "application/json"}
    if api_token:
        headers["Authorization"] = f"Bearer {api_token}"
    async with httpx.AsyncClient(timeout=45.0, headers=headers) as client:
        resp = await client.post(
            f"{base}/api/v1/parse",
            params={"wait": 30},
            json={"url": url, "include_raw": False},
        )
        if resp.status_code >= 400:
            raise DouyinDownloadError(
                f"远端 DTK API 请求失败 ({resp.status_code}): {resp.text[:300]}"
            )
        envelope = resp.json()
    data = envelope.get("data") or {}
    if data.get("state") == "failed":
        raise DouyinDownloadError(f"远端 DTK API 解析失败: {data.get('error')}")
    result = data.get("result") or data
    if not isinstance(result, dict) or not result.get("media"):
        raise DouyinDownloadError(f"远端 DTK API 返回异常结构：{str(envelope)[:300]}")

    _ensure_dtk_on_path()
    from dtk.models import Content

    content = Content.model_validate(result)
    streams = _select_video_streams(content)
    return {
        "mode": "dtk_api",
        "cookie_source": "remote_api",
        "aweme_id": content.content_id,
        "url": content.web_url,
        "title": content.title,
        "description": content.description,
        "author": content.author.nickname,
        "author_id": content.author.uid,
        "duration_s": round(content.duration_ms / 1000.0, 3) if content.duration_ms else None,
        "referer": content.media.access.referer or "https://www.douyin.com/",
        "user_agent": DEFAULT_UA,
        "covers": [c.url for c in content.media.covers if c.url],
        "streams": streams,
        "best_stream": streams[0],
    }


async def inspect_douyin_async(
    url_or_text: str,
    *,
    cookie: str | None = None,
    cookie_file: Path = DEFAULT_COOKIE_FILE,
    session_file: Path = DEFAULT_GUEST_SESSION_FILE,
    api_base: str | None = None,
    api_token: str | None = None,
) -> dict[str, Any]:
    remote = (api_base or os.environ.get("DTK_API_BASE") or "").strip()
    if remote:
        token = (api_token or os.environ.get("DTK_API_TOKEN") or "").strip() or None
        return await _fetch_content_via_api(url_or_text, remote, token)

    target = await resolve_douyin_target(url_or_text)
    return await _fetch_content_via_dtk_local(
        target["aweme_id"],
        target["canonical_url"],
        cookie=cookie,
        cookie_file=cookie_file,
        session_file=session_file,
    )


def inspect_douyin(url_or_text: str, **kwargs: Any) -> dict[str, Any]:
    return asyncio.run(inspect_douyin_async(url_or_text, **kwargs))


def _probe_video_file(path: Path) -> dict[str, Any]:
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise DouyinDownloadError(f"下载后的视频无法由 OpenCV 打开：{path}")
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ok, _ = cap.read()
        if not ok or width <= 0 or height <= 0:
            raise DouyinDownloadError(f"视频文件解码首帧失败：{path}")
        duration_s = round(frame_count / fps, 3) if fps > 0 and frame_count > 0 else None
        return {
            "width": width,
            "height": height,
            "fps": round(fps, 2) if fps > 0 else None,
            "frame_count": frame_count,
            "duration_s": duration_s,
            "size_bytes": path.stat().st_size,
        }
    finally:
        cap.release()


def _download_stream_to_file(
    mirrors: list[str],
    dest: Path,
    *,
    referer: str,
    user_agent: str,
) -> tuple[str, dict[str, Any]]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "Referer": referer,
        "User-Agent": user_agent,
        "Accept": "*/*",
    }
    errors: list[str] = []
    with httpx.Client(follow_redirects=True, timeout=60.0, headers=headers) as client:
        for url in mirrors:
            scheme = urlsplit(url).scheme.lower()
            if scheme not in {"http", "https"}:
                continue
            fd, tmp_name = tempfile.mkstemp(prefix=".dy-", suffix=".part", dir=dest.parent)
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                with client.stream("GET", url) as resp:
                    if resp.status_code not in {200, 206}:
                        errors.append(f"{urlsplit(url).netloc}: HTTP {resp.status_code}")
                        continue
                    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype and not ctype.startswith("video/") and ctype != "application/octet-stream":
                        errors.append(f"{urlsplit(url).netloc}: 非视频 Content-Type ({ctype})")
                        continue
                    clen = resp.headers.get("content-length")
                    if clen and int(clen) > MAX_VIDEO_BYTES:
                        raise DouyinDownloadError(
                            f"视频体积 {int(clen)} 字节超过 256 MiB 上限"
                        )
                    total = 0
                    with tmp_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=256 * 1024):
                            total += len(chunk)
                            if total > MAX_VIDEO_BYTES:
                                raise DouyinDownloadError("下载流超过 256 MiB 上限")
                            fh.write(chunk)
                    if total < 4096 or (clen and total != int(clen)):
                        errors.append(f"{urlsplit(url).netloc}: 下载不完整 ({total}/{clen})")
                        continue
                video_info = _probe_video_file(tmp_path)
                os.replace(tmp_path, dest)
                return url, video_info
            except DouyinDownloadError as exc:
                errors.append(str(exc))
            except Exception as exc:
                errors.append(f"{urlsplit(url).netloc}: {exc}")
            finally:
                tmp_path.unlink(missing_ok=True)
    raise DouyinDownloadError("所有抖音视频镜像下载均失败：" + " | ".join(errors[:5]))


def download_douyin(
    url_or_text: str,
    out_path: Path,
    *,
    cookie: str | None = None,
    cookie_file: Path = DEFAULT_COOKIE_FILE,
    session_file: Path = DEFAULT_GUEST_SESSION_FILE,
    api_base: str | None = None,
    api_token: str | None = None,
) -> dict[str, Any]:
    """Inspect and download the highest-quality watermark-free Douyin MP4 to out_path."""
    meta = inspect_douyin(
        url_or_text,
        cookie=cookie,
        cookie_file=cookie_file,
        session_file=session_file,
        api_base=api_base,
        api_token=api_token,
    )
    mirrors: list[str] = []
    for stream in meta["streams"]:
        for m in stream.get("mirrors") or [stream["url"]]:
            if m not in mirrors:
                mirrors.append(m)
    used_url, video_info = _download_stream_to_file(
        mirrors,
        out_path.resolve(),
        referer=meta.get("referer") or "https://www.douyin.com/",
        user_agent=meta.get("user_agent") or DEFAULT_UA,
    )
    return {
        **meta,
        "output_path": str(out_path.resolve()),
        "downloaded_url": used_url,
        "video": video_info,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_common_auth(p: argparse.ArgumentParser) -> None:
        p.add_argument("--cookie", help="显式传入抖音 Cookie 字符串")
        p.add_argument("--cookie-file", type=Path, default=DEFAULT_COOKIE_FILE)
        p.add_argument("--session-file", type=Path, default=DEFAULT_GUEST_SESSION_FILE)
        p.add_argument("--api-base", help="可选：自建 Douyin_TikTok_Download_API HTTP 服务地址")
        p.add_argument("--api-token", help="可选：自建 API Bearer Token")

    p_ins = sub.add_parser("inspect", help="解析抖音视频元数据与无水印流地址")
    p_ins.add_argument("url", help="抖音视频链接或分享文本")
    add_common_auth(p_ins)

    p_dl = sub.add_parser("download", help="下载最高清无水印抖音视频 MP4")
    p_dl.add_argument("url", help="抖音视频链接或分享文本")
    p_dl.add_argument("--out", type=Path, required=True, help="输出 MP4 路径")
    add_common_auth(p_dl)

    p_mint = sub.add_parser("mint-cookie", help="使用 Playwright 刷新本地访客会话 Cookie 缓存")
    p_mint.add_argument("--url", default="https://www.douyin.com/", help="用于铸造的抖音页面 URL")
    p_mint.add_argument("--cookie-file", type=Path, default=DEFAULT_COOKIE_FILE)
    p_mint.add_argument("--session-file", type=Path, default=DEFAULT_GUEST_SESSION_FILE)

    args = parser.parse_args()
    try:
        if args.cmd == "inspect":
            result = inspect_douyin(
                args.url,
                cookie=args.cookie,
                cookie_file=args.cookie_file,
                session_file=args.session_file,
                api_base=args.api_base,
                api_token=args.api_token,
            )
            # 简化列表输出同时保留完整 streams
            summary = {k: v for k, v in result.items() if k != "streams"}
            summary["stream_count"] = len(result["streams"])
            summary["streams"] = result["streams"]
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        elif args.cmd == "download":
            result = download_douyin(
                args.url,
                args.out,
                cookie=args.cookie,
                cookie_file=args.cookie_file,
                session_file=args.session_file,
                api_base=args.api_base,
                api_token=args.api_token,
            )
            summary = {k: v for k, v in result.items() if k != "streams"}
            summary["stream_count"] = len(result["streams"])
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        elif args.cmd == "mint-cookie":
            data = asyncio.run(
                _mint_guest_session(
                    target_url=args.url,
                    session_file=args.session_file,
                    cookie_file=args.cookie_file,
                )
            )
            print(
                json.dumps(
                    {
                        "ok": True,
                        "session_file": str(args.session_file),
                        "cookie_names": sorted((data.get("cookies") or {}).keys()),
                        "user_agent": data.get("user_agent"),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
    except DouyinDownloadError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
