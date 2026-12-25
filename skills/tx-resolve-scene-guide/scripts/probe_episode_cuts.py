"""《踏星》分集视频切点与黑场扫描及接触表核验工具。"""

import argparse
import json
import re
from pathlib import Path
import cv2
import numpy as np


def resolve_video_from_baseline(baseline_path, ep_num):
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    v1_items = next(t["items"] for t in baseline["tracks"] if t["type"] == "video" and t["index"] == 1)
    pat = rf"(?:^|[^0-9A-Z])EP0*{ep_num}(?:[^0-9]|$)"
    matches = [c for c in v1_items if re.search(pat, c["name"].upper())]
    if not matches:
        raise ValueError(f"baseline 中未找到 EP{ep_num:03d} 对应的 V1 片段")
    paths = []
    for c in matches:
        if c["path"] and c["path"] not in paths:
            paths.append(c["path"])
    if len(paths) > 1:
        print(f"[提示] EP{ep_num:03d} 对应多个源文件，默认选取首个: {paths[0]}")
    return paths[0]


def scan_video(video_path, out_dir):
    cap = cv2.VideoCapture(str(video_path))
    assert cap.isOpened(), f"无法打开视频: {video_path}"
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(cap.get(cv2.CAP_PROP_FPS))

    black_runs = []
    cuts = []
    in_black = False
    b_start = 0
    prev_lp = None
    prev_rp = None

    for f in range(total):
        ret, im = cap.read()
        if not ret:
            break
        small = cv2.resize(im, (700, 215))
        mean_val = float(np.mean(small))
        if mean_val < 5.0:
            if not in_black:
                in_black = True
                b_start = f
        else:
            if in_black:
                black_runs.append({"start": b_start, "end": f - 1, "duration": f - b_start})
                in_black = False

        lp = cv2.cvtColor(small[30:175, 15:275], cv2.COLOR_BGR2GRAY)
        rp = cv2.cvtColor(small[30:175, 298:685], cv2.COLOR_BGR2GRAY)
        if prev_lp is not None:
            dl = float(np.mean(np.abs(lp.astype(np.int16) - prev_lp.astype(np.int16))))
            dr = float(np.mean(np.abs(rp.astype(np.int16) - prev_rp.astype(np.int16))))
            if dl > 14.0 or dr > 28.0:
                cuts.append({
                    "frame": f,
                    "sec": round(f / (fps or 25.0), 2),
                    "diff_l": round(dl, 1),
                    "diff_r": round(dr, 1),
                })
        prev_lp, prev_rp = lp, rp

    if in_black:
        black_runs.append({"start": b_start, "end": total - 1, "duration": total - b_start})
    cap.release()

    probes_dir = Path(out_dir) / "probes"
    probes_dir.mkdir(parents=True, exist_ok=True)
    (probes_dir / "black_runs.json").write_text(json.dumps(black_runs, ensure_ascii=False, indent=2), encoding="utf-8")
    (probes_dir / "cuts.json").write_text(json.dumps({"video": str(video_path), "fps": fps, "total_frames": total, "cuts": cuts}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"扫描完成: 总帧数 {total} ({fps} fps) | 黑场 {len(black_runs)} 段 | 候选切点 {len(cuts)} 处")
    for b in black_runs:
        mid = (b["start"] + b["end"]) // 2
        print(f"  黑场 [{b['start']}..{b['end']}] dur={b['duration']}f (建议中点={mid})")


def render_contact_sheet(video_path, frames, out_path, cols=4, w=900, h=276):
    cap = cv2.VideoCapture(str(video_path))
    assert cap.isOpened(), f"无法打开视频: {video_path}"
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = int(round(cap.get(cv2.CAP_PROP_FPS) or 25))

    imgs = []
    for f in frames:
        if f < 0 or f >= total:
            continue
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ret, im = cap.read()
        if not ret:
            continue
        im_s = cv2.resize(im, (w, h))
        tc = f"{f // (fps * 3600):02}:{(f // (fps * 60)) % 60:02}:{(f // fps) % 60:02}:{f % fps:02}"
        cv2.rectangle(im_s, (0, 0), (310, 30), (0, 0, 0), -1)
        cv2.putText(im_s, f"f={f} ({tc})", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 255), 2)
        imgs.append(im_s)
    cap.release()

    if not imgs:
        raise RuntimeError("没有可写入接触表的有效帧。")
    rows = (len(imgs) + cols - 1) // cols
    canvas = np.zeros((rows * h, cols * w, 3), dtype=np.uint8)
    for idx, im_s in enumerate(imgs):
        r, c = divmod(idx, cols)
        canvas[r * h:(r + 1) * h, c * w:(c + 1) * w] = im_s
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_p), canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"已生成核验接触表 ({len(imgs)} 帧): {out_p}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="《踏星》分集切点探测与接触表工具")
    ap.add_argument("--video", help="目标集视频文件路径")
    ap.add_argument("--baseline", help="baseline.json 路径（与 --ep 配合自动定位视频）")
    ap.add_argument("--ep", type=int, help="目标集数整数")
    ap.add_argument("--output-dir", required=True, help="输出工作目录")
    ap.add_argument("--scan", action="store_true", help="扫描全片黑场与镜头切点")
    ap.add_argument("--frames", help="逗号分隔帧号列表，例如 919,920,1030,1031")
    ap.add_argument("--range", dest="frame_range", help="步长采样范围 start:end:step，例如 0:24000:200")
    ap.add_argument("--sheet-name", default="sheet_probe.jpg", help="输出接触表文件名（保存于 probes/ 下）")
    args = ap.parse_args()

    video_path = args.video
    if not video_path:
        if not (args.baseline and args.ep is not None):
            ap.error("必须指定 --video 或同时指定 --baseline 与 --ep")
        video_path = resolve_video_from_baseline(args.baseline, args.ep)

    if args.scan:
        scan_video(video_path, args.output_dir)

    target_frames = []
    if args.frames:
        target_frames.extend(int(x.strip()) for x in args.frames.split(",") if x.strip())
    if args.frame_range:
        parts = [int(x) for x in args.frame_range.split(":")]
        if len(parts) == 2:
            target_frames.extend(range(parts[0], parts[1], 100))
        elif len(parts) == 3:
            target_frames.extend(range(parts[0], parts[1], parts[2]))
        else:
            ap.error("--range 格式须为 start:end:step")

    if target_frames:
        sheet_p = Path(args.output_dir) / "probes" / args.sheet_name
        render_contact_sheet(video_path, target_frames, sheet_p)
