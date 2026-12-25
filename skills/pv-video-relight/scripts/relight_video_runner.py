"""Self-contained video relight runner for the pv-video-relight skill.

Calls the installed nianlun CLI (nianlun_client.py) directly:
- Sanitizes input clip(s) (top-right burn-in pill & optional bottom subtitle bar)
- Handles BOTH single shots (< min_dur via gentle retime_slowmo <=2.0x or tail_pad_trim)
  AND multi-shot groups (concat into >= min_dur at native speed)
- Supports user's exact model priority: wan3.0-video -> MiniMax-H3 -> kling-4.0 (plus kling-4.5-preview)
- Supports --quality draft (小稿) or final (大稿)
- Downloads watermark-free origin via nianlun's built-in getOriginAsset
- Generates TARGET | ORIG | GEN visual QC contact sheet and optional exact-frame conform
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

import cv2
import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

NIANLUN_PY = pathlib.Path(r"C:\Users\zhoukunlin\.gemini\config\skills\nianlun-canvas\scripts\nianlun_client.py")
FF = imageio_ffmpeg.get_ffmpeg_exe()

MODEL_SPECS = {
    "wan3.0-video": {"scene": "video_edit", "min_dur": 2.0, "draft": "480p", "final": "1080p", "ratio": "adaptive", "fixed_neg1": True},
    "MiniMax-H3": {"scene": "multi_modal_to_video", "min_dur": 4.0, "draft": "768p", "final": "2k", "ratio": "21:9", "fixed_neg1": False},
    "kling-4.0": {"scene": "video_edit", "min_dur": 3.0, "draft": "720p", "final": "4k", "ratio": "adaptive", "fixed_neg1": True},
    "kling-4.5-preview": {"scene": "img_to_video", "min_dur": 3.0, "draft": "480p", "final": "1080p", "ratio": "adaptive", "fixed_neg1": False},
}


def sanitize_frame(fr: np.ndarray, clean_top_right: bool, clean_subtitle: bool) -> np.ndarray:
    if not clean_top_right and not clean_subtitle:
        return fr
    h, w = fr.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    if clean_top_right:
        mask[0:int(h * 0.085), int(w * 0.74):w] = 255
    if clean_subtitle:
        mask[int(h * 0.89):int(h * 0.99), int(w * 0.28):int(w * 0.72)] = 255
    return cv2.inpaint(fr, mask, 5, cv2.INPAINT_TELEA)


def prepare_ref_video(
    clips: list[pathlib.Path],
    out_ref: pathlib.Path,
    min_dur: float,
    *,
    fps: float = 25.0,
    quality: str = "draft",
    clean_top_right: bool = True,
    subtitle_indices: set[int] | None = None,
) -> dict:
    """Concat & sanitize input clips and resolve < min_dur automatically.

    Strategies:
    - native: total_dur >= min_dur (exact original speed)
    - retime_slowmo: 0.5*min_dur <= total_dur < min_dur (gentle <=2.0x uniform slowmo, conform back after gen)
    - tail_pad_trim: total_dur < 0.5*min_dur (append gentle reverse tail to hit min_dur, trim head frames after gen)
    """
    subtitle_indices = subtitle_indices or set()
    frames: list[np.ndarray] = []
    spans: list[tuple[int, int]] = []
    for idx, cp in enumerate(clips):
        cap = cv2.VideoCapture(str(cp))
        s0 = len(frames)
        has_sub = idx in subtitle_indices
        while True:
            ok, fr = cap.read()
            if not ok:
                break
            frames.append(sanitize_frame(fr, clean_top_right, has_sub))
        cap.release()
        spans.append((s0, len(frames)))

    if not frames:
        raise ValueError("输入视频未读取到任何帧")

    orig_frames = len(frames)
    orig_dur = orig_frames / fps
    target_frames = int(round(min_dur * fps))

    if orig_dur >= min_dur:
        strategy = "native"
        slowmo = 1.0
        gen_dur = int(round(orig_dur))
    elif min_dur / orig_dur <= 2.0:
        strategy = "retime_slowmo"
        slowmo = min_dur / orig_dur
        gen_dur = int(round(min_dur))
    else:
        strategy = "tail_pad_trim"
        slowmo = 1.0
        gen_dur = int(round(min_dur))
        # Append reverse-pingpong tail so motion stays continuous without harsh jump
        tail_pool = list(reversed(frames))
        while len(frames) < target_frames:
            frames.extend(tail_pool)
        frames = frames[:target_frames]

    h, w = frames[0].shape[:2]
    out_ref.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_ref.with_suffix(".raw.mp4")
    vw = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for fr in frames:
        vw.write(fr)
    vw.release()

    vf_parts = []
    out_frame_count = len(frames)
    if strategy == "retime_slowmo":
        vf_parts.append(f"setpts={slowmo:.6f}*PTS")
        vf_parts.append(f"fps={fps:g}")
        out_frame_count = target_frames
    if quality == "draft" and w > 1280:
        nh = int(round(h * (1280 / w) / 2)) * 2
        vf_parts.append(f"scale=1280:{nh}:flags=lanczos")

    cmd = [FF, "-y", "-i", str(tmp)]
    if vf_parts:
        cmd += ["-vf", ",".join(vf_parts)]
    cmd += [
        "-frames:v", str(out_frame_count),
        "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "16" if quality == "draft" else "14",
        "-pix_fmt", "yuv420p", "-an",
        str(out_ref),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    tmp.unlink(missing_ok=True)
    return {
        "ref_video": str(out_ref),
        "orig_frames": orig_frames,
        "orig_dur": round(orig_dur, 3),
        "strategy": strategy,
        "slowmo_factor": round(slowmo, 4),
        "gen_duration": max(int(round(min_dur)), gen_dur),
        "spans": spans,
        "out_frames": out_frame_count,
    }


def conform_video(gen_mp4: pathlib.Path, out_mp4: pathlib.Path, prep: dict, fps: float = 25.0) -> None:
    """Conform generated video back to exact original frame count and target fps."""
    strategy = prep["strategy"]
    orig_frames = prep["orig_frames"]
    cap = cv2.VideoCapture(str(gen_mp4))
    gf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    gfps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    cap.release()
    gen_dur = gf / gfps if gfps else prep["orig_dur"]

    if strategy == "tail_pad_trim":
        # Keep only the head proportion corresponding to orig_frames
        keep_sec = gen_dur * (orig_frames / max(1, prep["out_frames"]))
        pts_scale = (orig_frames / fps) / max(0.04, keep_sec)
        vf = f"trim=0:{keep_sec:.6f},setpts={pts_scale:.6f}*(PTS-STARTPTS),fps={fps:g}"
    else:
        # native or retime_slowmo: map full generated span cleanly onto exact orig_dur
        pts_scale = (orig_frames / fps) / max(0.04, gen_dur)
        vf = f"setpts={pts_scale:.6f}*PTS,fps={fps:g}"

    subprocess.run(
        [FF, "-y", "-i", str(gen_mp4), "-vf", vf, "-frames:v", str(orig_frames),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-pix_fmt", "yuv420p", "-an",
         str(out_mp4)],
        check=True, capture_output=True,
    )


def build_qc_sheet(ref_imgs: list[pathlib.Path], ref_vid: pathlib.Path, gen_vid: pathlib.Path, prep: dict, out_png: pathlib.Path) -> None:
    def grab(p: pathlib.Path, frac: float):
        cap = cv2.VideoCapture(str(p))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(max(0, n - 1), int(round(frac * max(0, n - 1)))))
        ok, fr = cap.read()
        cap.release()
        return Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)) if ok else None

    tw = 500
    rows = []
    total = max(1, prep["orig_frames"])
    for idx, (s0, s1) in enumerate(prep["spans"]):
        frac = ((s0 + s1) / 2.0) / total
        if prep["strategy"] == "tail_pad_trim":
            frac *= prep["orig_frames"] / max(1, prep["out_frames"])
        im_t = Image.open(ref_imgs[min(idx, len(ref_imgs) - 1)]).convert("RGB")
        im_o = grab(ref_vid, frac)
        im_g = grab(gen_vid, frac)
        ims = []
        for lbl, im in [(f"#{idx+1} TARGET", im_t), (f"#{idx+1} ORIG", im_o), (f"#{idx+1} GEN", im_g)]:
            if im is None:
                continue
            r = im.resize((tw, int(round(im.height * tw / im.width))), Image.Resampling.LANCZOS)
            d = ImageDraw.Draw(r)
            d.rectangle([0, 0, 180, 24], fill=(10, 12, 16))
            d.text((6, 5), lbl, fill=(170, 255, 170))
            ims.append(r)
        row = Image.new("RGB", (tw * len(ims) + 4 * (len(ims) - 1), max(i.height for i in ims)), (20, 22, 26))
        for k, i in enumerate(ims):
            row.paste(i, (k * (tw + 4), 0))
        rows.append(row)
    W = max(r.width for r in rows)
    canvas = Image.new("RGB", (W, sum(r.height for r in rows) + 4 * (len(rows) - 1)), (20, 22, 26))
    y = 0
    for r in rows:
        canvas.paste(r, (0, y))
        y += r.height + 4
    canvas.save(out_png, optimize=True)


def build_default_prompt(num_clips: int, num_images: int, extra: str | None = None) -> str:
    if num_clips == 1 and num_images == 1:
        base = (
            "最高电影画质视频重打光/重渲染任务：完整1:1保留 @视频1 的每一帧构图、摄影机运动以及人物与主体的动作表演和时序，不增删主体。"
            "严禁保留 @视频1 原有的灰暗平光与旧材质，将整段画面的光影、色彩影调、暗部对比、材质细节与氛围100%对齐参考图 @图片1。"
            "满幅无黑边，无任何文字、字幕或水印。"
        )
    elif num_images == 1:
        base = (
            f"最高电影画质多镜头统一重打光任务：完整1:1保留 @视频1 中全部 {num_clips} 段镜头的构图、硬切时机、摄影机运动与主体动作表演。"
            "严禁保留 @视频1 原有平光质感，将所有镜头的光影氛围、色彩影调与材质精度统一对齐参考图 @图片1。"
            "满幅无黑边，无任何文字、字幕或水印。"
        )
    else:
        segs = "；".join(f"第{i}段严格对齐 @图片{i}" for i in range(1, num_images + 1))
        base = (
            "最高电影画质多镜头重打光/重渲染任务：完整1:1保留 @视频1 的每一帧构图、摄影机运动、硬切时机以及人物与主体的动作表演和时序，不增删主体。"
            f"严禁保留 @视频1 原有灰暗平光，按硬切顺序逐段替换光影、色彩与材质：{segs}。"
            "满幅无黑边，无任何文字、字幕或水印。"
        )
    if extra and extra.strip():
        return f"{base}\n补充要求：{extra.strip()}"
    return base


def main() -> None:
    ap = argparse.ArgumentParser(description="PV/影视镜头洗视频执行器（直连年轮 CLI）")
    ap.add_argument("--clips", nargs="+", required=True, help="1 个（单镜）或多个（一组镜头）原片 MP4/MOV")
    ap.add_argument("--images", nargs="+", required=True, help="1 张（统一风格）或对应顺序的多张参考图")
    ap.add_argument("--out", required=True, help="输出视频 MP4 路径")
    ap.add_argument("--model", default="wan3.0-video", choices=list(MODEL_SPECS.keys()))
    ap.add_argument("--quality", default="draft", choices=["draft", "final"], help="draft=小稿，final=大稿最高画质")
    ap.add_argument("--resolution", default=None, help="可选：显式覆盖分辨率如 480p/720p/1080p/2k/4k")
    ap.add_argument("--ratio", default=None, help="可选：覆盖比例（默认 21:9 或 video_edit 自动 adaptive）")
    ap.add_argument("--prompt", default="", help="可选：自定义重打光/氛围提示词（留空自动按镜头与参考图数量生成标准词）")
    ap.add_argument("--fps", type=float, default=25.0)
    ap.add_argument("--clean-top-right", action="store_true", help="仅当原片右上角带文件名烧录条时开启局部抹除")
    ap.add_argument("--subtitle-indices", default="", help="含底部字幕的片段序号（0起始，逗号分隔，如 1,3）")
    ap.add_argument("--conform", action="store_true", help="生成后自动对齐回原片精确帧数与 fps")
    ap.add_argument("--sync-canvas", action="store_true", help="按需同步到年轮画布（默认不脏画布）")
    ap.add_argument("--dry-run", action="store_true", help="仅预检输入封装与年轮 CLI 参数，不扣积分")
    args = ap.parse_args()

    spec = MODEL_SPECS[args.model]
    res = args.resolution or spec[args.quality]
    ratio = args.ratio or spec["ratio"]
    eff_prompt = build_default_prompt(len(args.clips), len(args.images), args.prompt)
    out_mp4 = pathlib.Path(args.out)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ref_mp4 = out_mp4.with_name(out_mp4.stem + "_ref_clean.mp4")

    sub_idxs = {int(x) for x in args.subtitle_indices.split(",") if x.strip().isdigit()}
    prep = prepare_ref_video(
        [pathlib.Path(c) for c in args.clips],
        ref_mp4,
        spec["min_dur"],
        fps=args.fps,
        quality=args.quality,
        clean_top_right=bool(args.clean_top_right),
        subtitle_indices=sub_idxs,
    )

    dur_arg = "-1" if spec["fixed_neg1"] else str(prep["gen_duration"])
    cmd = [
        "python", "-X", "utf8", str(NIANLUN_PY), "video",
        "--model", args.model,
        "--scene", spec["scene"],
        "--resolution", res,
        "--ratio", ratio,
        "--duration", dur_arg,
        "--ref-images", *args.images,
        "--prompt", eff_prompt,
        "--force-takeover",
    ]
    if spec["scene"] != "img_to_video":
        cmd += ["--ref-videos", str(ref_mp4)]
    if args.sync_canvas:
        cmd += ["--sync-canvas"]
    if args.dry_run:
        cmd += ["--dry-run"]
    else:
        cmd += ["--wait", "--out", str(out_mp4), "--timeout", "1200"]

    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print(json.dumps({"ok": False, "prep": prep, "stdout": p.stdout[-1000:], "stderr": p.stderr[-1000:]}, ensure_ascii=False, indent=2))
        sys.exit(p.returncode)

    result = {"ok": True, "model": args.model, "scene": spec["scene"], "quality": args.quality, "resolution": res, "prep": prep}
    if args.dry_run:
        result["nianlunDryRun"] = json.loads(p.stdout) if p.stdout.strip().startswith("{") else p.stdout
    else:
        qc_png = out_mp4.with_name(out_mp4.stem + "_qc.png")
        build_qc_sheet([pathlib.Path(i) for i in args.images], ref_mp4, out_mp4, prep, qc_png)
        result["outVideo"] = str(out_mp4)
        result["qcSheet"] = str(qc_png)
        if args.conform:
            conf_mp4 = out_mp4.with_name(out_mp4.stem + f"_conform_{int(args.fps)}fps.mp4")
            conform_video(out_mp4, conf_mp4, prep, fps=args.fps)
            result["conformedVideo"] = str(conf_mp4)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
