"""《踏星》SCENE GUIDE 1920x224 导览卡片生成、接触表拼图与精确帧长 MP4 压制工具。"""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
import cv2
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT_PATH = r"C:\Windows\Fonts\msyh.ttc"
_FONT_CACHE = {}


def get_font(size):
    if size not in _FONT_CACHE:
        try:
            _FONT_CACHE[size] = ImageFont.truetype(FONT_PATH, size)
        except Exception:
            _FONT_CACHE[size] = ImageFont.load_default()
    return _FONT_CACHE[size]


def tc(n, fps=25):
    n = int(n)
    return f"{n // (fps * 3600):02}:{(n // (fps * 60)) % 60:02}:{(n // fps) % 60:02}:{n % fps:02}"


def wrap_lines(draw, text, font_obj, max_w):
    lines = [""]
    for ch in text:
        if draw.textlength(lines[-1] + ch, font=font_obj) > max_w:
            lines.append("")
        lines[-1] += ch
    return lines


def find_ep_range(baseline, ep_num):
    v1_items = next(t["items"] for t in baseline["tracks"] if t["type"] == "video" and t["index"] == 1)
    pat = rf"(?:^|[^0-9A-Z])EP0*{ep_num}(?:[^0-9]|$)"
    ep_clips = [c for c in v1_items if re.search(pat, c["name"].upper())]
    assert ep_clips, f"baseline 中未找到 EP{ep_num:03d} 对应的 V1 片段"
    ep_start = min(int(c["start"]) for c in ep_clips)
    ep_end = max(int(c["end"]) for c in ep_clips)
    return ep_start, ep_end


def create_card(item, ep_abs_start, out_png, fps=25):
    card = Image.new("RGB", (1920, 224), (0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((20, 2, 1900, 220), radius=15, fill=(13, 21, 32), outline=(58, 88, 111), width=2)

    asset_path = item.get("asset", "")
    assert asset_path and os.path.exists(asset_path), f"{item['id']} 美术设计参考图不存在: {asset_path}"
    with Image.open(asset_path) as im:
        im = im.convert("RGB")
        crop_box = item.get("crop")
        if crop_box and len(crop_box) == 4:
            x1, y1, x2, y2 = crop_box
            wo, ho = im.size
            im = im.crop((int(x1 * wo), int(y1 * ho), int(x2 * wo), int(y2 * ho)))
        thumb = ImageOps.contain(im, (352, 174))
        tx = 34 + (352 - thumb.width) // 2
        ty = 19 + (174 - thumb.height) // 2
        card.paste(thumb, (tx, ty))

    d.text((44, 195), "项目美术设计参考", font=get_font(16), fill=(160, 183, 197))

    title_text = f"{item['id'].replace('_', ' · ')}   {item['scene']}"
    d.text((407, 14), title_text, font=get_font(33), fill=(230, 241, 249))

    rel_s = int(item["start"]) - ep_abs_start
    rel_e = int(item["end"]) - ep_abs_start
    period_str = f"本集 {tc(rel_s, fps)}~{tc(rel_e, fps)}    |    时间线 {tc(item['start'], fps)}~{tc(item['end'], fps)}"
    label_text = f"{item['daypart']} · {item['setting']}    |    {period_str}"
    d.text((409, 60), label_text, font=get_font(24), fill=(98, 196, 220))

    story = item["story"]
    chosen_size = None
    chosen_lines = None
    for sz in (27, 26, 25, 24, 23):
        lines = wrap_lines(d, story, get_font(sz), 1440)
        if len(lines) <= 3:
            chosen_size = sz
            chosen_lines = lines
            break
    assert chosen_lines is not None and len(chosen_lines) <= 3, f"{item['id']} 剧情文本超出 3 行限额 ({len(story)} 字)"

    orphan_warnings = []
    for k, line in enumerate(chosen_lines):
        if k > 0 and line and line[0] in ("”", "。", "，", "；", "！", "？", "、", "）"):
            orphan_warnings.append(f"第{k+1}行行首出现孤立标点 '{line[0]}'")

    line_step = 34 if chosen_size >= 26 else 32
    start_y = 100 if len(chosen_lines) == 3 else 108
    for k, line in enumerate(chosen_lines):
        d.text((409, start_y + k * line_step), line, font=get_font(chosen_size), fill=(236, 238, 240))

    out_p = Path(out_png)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_p, format="PNG")
    return chosen_size, len(chosen_lines), orphan_warnings


def render_video(png_path, duration_frames, out_mp4, fps=25):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    out_p = Path(out_mp4)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ff, "-hide_banner", "-y",
        "-loop", "1",
        "-framerate", str(fps),
        "-i", str(png_path),
        "-frames:v", str(duration_frames),
        "-an",
        "-c:v", "libx264",
        "-threads", "2",
        "-preset", "ultrafast",
        "-tune", "stillimage",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_p),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert res.returncode == 0, f"ffmpeg 压制失败 ({out_mp4}): {res.stderr}"

    cap = cv2.VideoCapture(str(out_p))
    fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    assert fc == duration_frames, f"{out_mp4} 帧数不匹配: 实测 {fc} != 预期 {duration_frames}"


def build_all(manifest_path, baseline_path, ep_num, output_dir, cards_only=False):
    m_path = Path(manifest_path)
    out_dir = Path(output_dir)
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    fps = int(round(float(baseline.get("fps") or 25)))
    ep_start, ep_end = find_ep_range(baseline, ep_num)
    ep_dur = ep_end - ep_start

    raw_items = json.loads(m_path.read_text(encoding="utf-8"))
    assert raw_items, "manifest.json 为空"

    normalized = []
    for i, it in enumerate(raw_items):
        if "rel_start" in it and "rel_end" in it:
            rs, re_ = int(it["rel_start"]), int(it["rel_end"])
        else:
            rs, re_ = int(it["start"]) - ep_start, int(it["end"]) - ep_start
        dur = re_ - rs
        assert dur > 0, f"{it['id']} 时长非正: {dur}"
        abs_s = ep_start + rs
        abs_e = ep_start + re_
        if i == 0:
            assert abs_s == ep_start, f"首段起始帧 {abs_s} != V1 起始帧 {ep_start}"
        else:
            assert abs_s == normalized[-1]["end"], f"{it['id']} 起始帧 {abs_s} 与上段结束帧 {normalized[-1]['end']} 不连续"

        slug = it.get("slugline") or f"{it['setting']} · {it['scene']} · {it['daypart']}"
        card_p = str(out_dir / "cards" / f"{it['id']}.png")
        video_p = str(out_dir / "videos" / f"{it['id']}.mp4")
        item = {
            "id": it["id"],
            "episode": ep_num,
            "scene": it["scene"],
            "slugline": slug,
            "setting": it["setting"],
            "daypart": it["daypart"],
            "rel_start": rs,
            "rel_end": re_,
            "start": abs_s,
            "end": abs_e,
            "duration": dur,
            "story": it["story"],
            "asset": it["asset"],
            "crop": it.get("crop"),
            "basis": it.get("basis", "剧本/人工设定"),
            "marker_name": it.get("marker_name") or f"{it['id']}｜{slug}",
            "marker_note": it.get("marker_note") or (
                f"【剧情概要】{it['story']}\n【设计参考】{it['asset']}\n【时段依据】{it.get('basis', '剧本/人工设定')}"
            ),
            "card": card_p,
            "video": video_p,
        }
        sz, nlines, warns = create_card(item, ep_start, card_p, fps=fps)
        warn_str = f" [提示: {'; '.join(warns)}]" if warns else ""
        if not cards_only:
            render_video(card_p, dur, video_p, fps=fps)
        print(f"Built {item['id']}: [{abs_s}..{abs_e}] ({dur}f, {dur/fps:.2f}s) font={sz} lines={nlines}{warn_str}")
        normalized.append(item)

    assert normalized[-1]["end"] == ep_end, f"末段结束帧 {normalized[-1]['end']} != V1 结束帧 {ep_end}"
    assert sum(x["duration"] for x in normalized) == ep_dur

    # 回写规范化 manifest.json
    m_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")

    # 生成全量接触表（每张最多 9 行）供 read_file 目视核验
    probes_dir = out_dir / "probes"
    probes_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(0, len(normalized), 9):
        chunk = normalized[idx:idx + 9]
        sheet_num = idx // 9 + 1
        canvas = Image.new("RGB", (1920, len(chunk) * 224), (0, 0, 0))
        for r, m in enumerate(chunk):
            with Image.open(m["card"]) as cim:
                canvas.paste(cim, (0, r * 224))
        sheet_path = probes_dir / f"cards_contact_{sheet_num}.jpg"
        canvas.save(sheet_path, quality=90)
        print(f"生成卡片核验接触表: {sheet_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="《踏星》SCENE GUIDE 导览卡与精确帧长 MP4 构建工具")
    ap.add_argument("--manifest", required=True, help="manifest.json 路径")
    ap.add_argument("--baseline", required=True, help="baseline.json 路径")
    ap.add_argument("--ep", type=int, required=True, help="目标集数整数")
    ap.add_argument("--output-dir", required=True, help="输出工作目录")
    ap.add_argument("--cards-only", action="store_true", help="仅生成 PNG 卡片与接触表，暂不压制 MP4")
    args = ap.parse_args()
    build_all(args.manifest, args.baseline, args.ep, args.output_dir, args.cards_only)
