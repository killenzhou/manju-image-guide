"""《踏星》达芬奇单集状态巡检、工程备份与基线快照工具。"""

import argparse
import json
import os
import re
from pathlib import Path
from resolve_env import get_resolve_context


def match_ep_clip(clip_name, ep_num):
    """判断 V1 片段名称是否属于目标集数 EP{ep_num:03d}。"""
    u = clip_name.upper()
    pat = rf"(?:^|[^0-9A-Z])EP0*{ep_num}(?:[^0-9]|$)"
    return re.search(pat, u) is not None


def snapshot_track_items(tl, track_type, idx):
    items = tl.GetItemListInTrack(track_type, idx) or []
    res = []
    for it in items:
        mpi = it.GetMediaPoolItem()
        res.append({
            "uid": it.GetUniqueId(),
            "name": it.GetName(),
            "start": int(it.GetStart()),
            "end": int(it.GetEnd()),
            "duration": int(it.GetDuration()),
            "left": int(it.GetLeftOffset()),
            "path": mpi.GetClipProperty("File Path") if mpi else "",
            "properties": it.GetProperty(),
            "markers": it.GetMarkers() or {},
        })
    return res


def inspect_and_backup(ep_num, output_dir=None, inspect_only=False):
    ctx = get_resolve_context()
    pm = ctx["pm"]
    proj = ctx["project"]
    tl = ctx["timeline"]

    tracks = []
    for tt in ("video", "audio"):
        for idx in range(1, tl.GetTrackCount(tt) + 1):
            tracks.append({
                "type": tt,
                "index": idx,
                "name": tl.GetTrackName(tt, idx),
                "items": snapshot_track_items(tl, tt, idx),
            })

    markers = tl.GetMarkers() or {}
    baseline = {
        "project": proj.GetName(),
        "timeline": tl.GetName(),
        "uid": tl.GetUniqueId(),
        "fps": tl.GetSetting("timelineFrameRate"),
        "start_frame": int(tl.GetStartFrame()),
        "end_frame": int(tl.GetEndFrame()),
        "timecode": tl.GetCurrentTimecode(),
        "tracks": tracks,
        "markers": markers,
    }

    ep_tag = f"EP{ep_num:03d}"
    v1_items = next((t["items"] for t in tracks if t["type"] == "video" and t["index"] == 1), [])
    v1_ep = [c for c in v1_items if match_ep_clip(c["name"], ep_num)]

    print(f"=== 达芬奇状态巡检 ({ep_tag}) ===")
    print(f"工程: {baseline['project']} | 时间线: {baseline['timeline']} | FPS: {baseline['fps']} | StartFrame: {baseline['start_frame']}")
    if not v1_ep:
        print(f"[警告] V1 轨道未匹配到 {ep_tag} 片段！")
    else:
        ep_start = min(c["start"] for c in v1_ep)
        ep_end = max(c["end"] for c in v1_ep)
        print(f"V1 {ep_tag} 片段 ({len(v1_ep)} 个): [{ep_start}..{ep_end}] 总时长 {ep_end - ep_start} 帧")
        for c in v1_ep:
            print(f"  - {c['name']}: [{c['start']}..{c['end']}] ({c['duration']}f, left={c['left']}) | {c['path']}")

        v2_items = next((t["items"] for t in tracks if t["type"] == "video" and t["index"] == 2), [])
        v2_ep = [c for c in v2_items if c["start"] >= ep_start and c["end"] <= ep_end]
        print(f"V2 区间现有导览片段: {len(v2_ep)} 个")
        for c in v2_ep:
            print(f"  - {c['name']}: [{c['start']}..{c['end']}] ({c['duration']}f, Tilt={c['properties'].get('Tilt')})")

    ep_markers = []
    for k, m in sorted(markers.items(), key=lambda x: float(x[0])):
        cd = m.get("customData") or ""
        nm = m.get("name") or ""
        if f":{ep_tag}_" in cd or nm.startswith(f"{ep_tag}_"):
            ep_markers.append((int(float(k)), m))
    print(f"时间线 {ep_tag} 范围标记: {len(ep_markers)} 条")
    for f, m in ep_markers:
        print(f"  - M@{f} (abs={baseline['start_frame'] + f}, dur={m.get('duration')}, {m.get('color')}) {m.get('name')} | cd={m.get('customData')}")

    if not inspect_only:
        if not output_dir:
            raise ValueError("非只读模式下必须指定 --output-dir")
        out_p = Path(output_dir)
        for sub in ("probes", "cards", "videos", "verify"):
            (out_p / sub).mkdir(parents=True, exist_ok=True)
        drp_path = str((out_p / "before.drp").resolve())
        ok_exp = pm.ExportProject(proj.GetName(), drp_path)
        assert ok_exp and os.path.exists(drp_path), f"ExportProject 失败: {drp_path}"
        (out_p / "baseline.json").write_text(json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已导出工程备份: {drp_path}")
        print(f"已保存基线快照: {out_p / 'baseline.json'}")

    return baseline


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="《踏星》达芬奇单集状态巡检与工程备份")
    ap.add_argument("--ep", type=int, required=True, help="目标集数整数，例如 6")
    ap.add_argument("--output-dir", help="工作输出目录（非 --inspect-only 时必填）")
    ap.add_argument("--inspect-only", action="store_true", help="仅只读巡检，不导出备份")
    args = ap.parse_args()
    inspect_and_backup(args.ep, args.output_dir, args.inspect_only)
