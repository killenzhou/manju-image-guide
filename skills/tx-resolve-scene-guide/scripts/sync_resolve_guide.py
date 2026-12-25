"""《踏星》DaVinci Resolve 单集 SCENE GUIDE 上轨与 Cyan 时间线范围标记同步脚本。
支持 --mode apply 与 --mode rollback。
严格保护 V1 / V3 及 V2 上非目标集的所有片段与手工标记。
"""

import argparse
import json
import os
import re
import shutil
import urllib.request
from pathlib import Path
from resolve_env import get_resolve_context

CUSTOM_PREFIX = "TX_SCENE_GUIDE_V1"
CANONICAL_OUTPUT_DIR = Path(r"Y:\TX\AI\output")
ZYNN_SERVICE_URL = "http://127.0.0.1:8792"
GUIDE_PROPS = {
    "Pan": 0.0,
    "Tilt": -2025.0,
    "ZoomX": 1.0,
    "ZoomY": 1.0,
    "Opacity": 100.0,
    "CompositeMode": 0,
}


def all_folder_clips(folder):
    clips = list(folder.GetClipList())
    for sf in folder.GetSubFolderList():
        clips.extend(all_folder_clips(sf))
    return clips


def find_ep_range(baseline, ep_num):
    v1_items = next(t["items"] for t in baseline["tracks"] if t["type"] == "video" and t["index"] == 1)
    pat = rf"(?:^|[^0-9A-Z])EP0*{ep_num}(?:[^0-9]|$)"
    ep_clips = [c for c in v1_items if re.search(pat, c["name"].upper())]
    assert ep_clips, f"baseline 中未找到 EP{ep_num:03d} 对应的 V1 片段"
    return min(int(c["start"]) for c in ep_clips), max(int(c["end"]) for c in ep_clips)


def norm_markers(m_dict):
    return {int(float(k)): v for k, v in (m_dict or {}).items()}


def sync_zynn_plugin_manifest(ep_num, manifest_items, out_dir, mode="apply"):
    """原子同步 Y:\\TX\\AI\\output\\ep{N:03d}_manifest.json 并热重载达芬奇 Zynn 插件 (8792 端口)。"""
    ep_tag = f"EP{ep_num:03d}"
    CANONICAL_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    canon_file = CANONICAL_OUTPUT_DIR / f"ep{ep_num:03d}_manifest.json"
    backup_file = out_dir / f"before_ep{ep_num:03d}_manifest.json"
    absent_flag = out_dir / f"before_ep{ep_num:03d}_manifest.absent"

    action_desc = ""
    if mode == "apply":
        if canon_file.exists() and not backup_file.exists() and not absent_flag.exists():
            shutil.copy2(canon_file, backup_file)
        elif not canon_file.exists() and not backup_file.exists() and not absent_flag.exists():
            absent_flag.write_text("absent_before_apply", encoding="utf-8")
        tmp_file = canon_file.with_suffix(".json.tmp")
        tmp_file.write_text(json.dumps(manifest_items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_file, canon_file)
        action_desc = "published"
    else:
        if backup_file.exists():
            tmp_file = canon_file.with_suffix(".json.tmp")
            shutil.copy2(backup_file, tmp_file)
            os.replace(tmp_file, canon_file)
            action_desc = "restored_from_backup"
        elif absent_flag.exists() and canon_file.exists():
            canon_file.unlink()
            action_desc = "removed_newly_created"
        else:
            action_desc = "no_backup_change"

    result = {
        "canonical_manifest": str(canon_file),
        "backup_manifest": str(backup_file) if backup_file.exists() else None,
        "file_action": action_desc,
        "service_online": False,
        "reloaded": False,
        "verified_count": None,
    }

    try:
        req = urllib.request.Request(f"{ZYNN_SERVICE_URL}/api/reload_scene_manifest", data=b"{}", method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=5) as resp:
            reload_res = json.loads(resp.read().decode("utf-8"))
        result["service_online"] = True
        result["reloaded"] = bool(reload_res.get("success"))

        with urllib.request.urlopen(f"{ZYNN_SERVICE_URL}/api/scene_manifest?episode={ep_tag}", timeout=5) as resp2:
            ep_res = json.loads(resp2.read().decode("utf-8"))
        scenes = ep_res.get("scenes") or []
        result["verified_count"] = len(scenes)
        if mode == "apply":
            assert len(scenes) == len(manifest_items), (
                f"Zynn 插件 {ep_tag} 返回段数不一致: {len(scenes)} != {len(manifest_items)}"
            )
            assert int(scenes[0]["start"]) == int(manifest_items[0]["start"]) and int(scenes[-1]["end"]) == int(manifest_items[-1]["end"]), (
                "Zynn 插件返回首尾帧范围与清单不一致"
            )
    except Exception as e:
        if result["service_online"]:
            raise
        result["note"] = f"8792 服务离线或未启动，已更新磁盘清单待下次启动自动加载: {e}"

    return result


def sync_resolve(baseline_path, manifest_path, ep_num, output_dir, mode="apply", v2_index=2, pool_folder=None, still_ids=None, skip_plugin_sync=False):
    out_dir = Path(output_dir)
    verify_dir = out_dir / "verify"
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))

    ctx = get_resolve_context()
    pm = ctx["pm"]
    proj = ctx["project"]
    tl = ctx["timeline"]

    assert proj.GetName() == baseline["project"], f"工程不匹配: {proj.GetName()} != {baseline['project']}"
    assert tl.GetUniqueId() == baseline["uid"], f"时间线 UID 不匹配: {tl.GetUniqueId()} != {baseline['uid']}"

    pool = proj.GetMediaPool()
    tl_start_frame = int(tl.GetStartFrame())
    fps = int(round(float(baseline.get("fps") or 25)))
    ep_tag = f"EP{ep_num:03d}"
    marker_prefix = f"{CUSTOM_PREFIX}:{ep_tag}_"
    ep_start, ep_end = find_ep_range(baseline, ep_num)

    v2_track = next(t for t in baseline["tracks"] if t["type"] == "video" and int(t["index"]) == v2_index)
    assert tl.GetTrackName("video", v2_index) == v2_track["name"], f"V{v2_index} 轨道名称发生意外变动"

    # 1. 仅清理目标集区间 [ep_start, ep_end] 内的 V2 片段
    live_v2 = tl.GetItemListInTrack("video", v2_index) or []
    to_del_v2 = [c for c in live_v2 if int(c.GetStart()) >= ep_start and int(c.GetEnd()) <= ep_end]
    if to_del_v2:
        assert tl.DeleteClips(to_del_v2, False), "清理 V2 目标集旧片段失败"

    # 2. 仅清理时间线上属于目标集的 TX_SCENE_GUIDE_V1 标记
    for fk, m in list((tl.GetMarkers() or {}).items()):
        cd = m.get("customData") or ""
        if cd.startswith(marker_prefix):
            assert tl.DeleteMarkerAtFrame(int(float(fk))), f"删除旧标记失败: frame={fk}"

    if mode == "rollback":
        # 还原 baseline 中的 V2 目标集片段与标记
        root_folder = pool.GetRootFolder()
        existing_clips = {c.GetClipProperty("File Path").replace("\\", "/").lower(): c for c in all_folder_clips(root_folder)}
        restored_v2 = 0
        for old in v2_track["items"]:
            if int(old["start"]) >= ep_start and int(old["end"]) <= ep_end:
                key = (old["path"] or "").replace("\\", "/").lower()
                clip = existing_clips.get(key)
                if clip is None and old["path"]:
                    imp = pool.ImportMedia([old["path"]])
                    assert imp, f"回滚导入原媒体失败: {old['path']}"
                    clip = imp[0]
                dur = int(old["duration"])
                left = int(old.get("left") or 0)
                added = pool.AppendToTimeline([{
                    "mediaPoolItem": clip,
                    "startFrame": left,
                    "endFrame": left + dur - 1,
                    "mediaType": 1,
                    "trackIndex": v2_index,
                    "recordFrame": int(old["start"]),
                }])
                assert added and len(added) == 1
                item = added[0]
                if int(item.GetEnd()) != int(old["end"]):
                    tl.DeleteClips([item], False)
                    added = pool.AppendToTimeline([{
                        "mediaPoolItem": clip,
                        "startFrame": left,
                        "endFrame": left + dur,
                        "mediaType": 1,
                        "trackIndex": v2_index,
                        "recordFrame": int(old["start"]),
                    }])
                    assert added and len(added) == 1
                    item = added[0]
                for pk, pv in old["properties"].items():
                    if item.GetProperty().get(pk) != pv:
                        item.SetProperty(pk, pv)
                restored_v2 += 1

        restored_m = 0
        for fk, m in baseline["markers"].items():
            cd = m.get("customData") or ""
            if cd.startswith(marker_prefix):
                assert tl.AddMarker(int(float(fk)), m["color"], m["name"], m["note"], int(m["duration"]), cd)
                restored_m += 1
        assert pm.SaveProject()
        plugin_sync = None
        if not skip_plugin_sync:
            plugin_sync = sync_zynn_plugin_manifest(ep_num, manifest, out_dir, mode="rollback")
        print(f"回滚完成 ({ep_tag}): 恢复 V2 片段 {restored_v2} 个, 时间线标记 {restored_m} 条, 工程已保存, 插件联动={plugin_sync}")
        return

    # 3. 导入新视频至 MediaPool
    folder_name = pool_folder or f"SCENE_GUIDE_{ep_tag}_{out_dir.name[-8:]}"
    root_folder = pool.GetRootFolder()
    prev_folder = pool.GetCurrentFolder()
    target_folder = next((sf for sf in root_folder.GetSubFolderList() if sf.GetName() == folder_name), None)
    if target_folder is None:
        target_folder = pool.AddSubFolder(root_folder, folder_name)
    assert pool.SetCurrentFolder(target_folder)

    existing_clips = {c.GetClipProperty("File Path").replace("\\", "/").lower(): c for c in all_folder_clips(root_folder)}
    missing_paths = [m["video"] for m in manifest if m["video"].replace("\\", "/").lower() not in existing_clips]
    if missing_paths:
        imported = pool.ImportMedia(missing_paths)
        assert imported and len(imported) == len(missing_paths), f"ImportMedia 失败: {len(imported or [])}/{len(missing_paths)}"
        existing_clips = {c.GetClipProperty("File Path").replace("\\", "/").lower(): c for c in all_folder_clips(root_folder)}

    # 4. 逐段追加至 V2 并校验起止帧与贴底属性
    placed = []
    for m in manifest:
        clip = existing_clips[m["video"].replace("\\", "/").lower()]
        dur = int(m["duration"])
        added = pool.AppendToTimeline([{
            "mediaPoolItem": clip,
            "startFrame": 0,
            "endFrame": dur - 1,
            "mediaType": 1,
            "trackIndex": v2_index,
            "recordFrame": int(m["start"]),
        }])
        assert added and len(added) == 1, f"AppendToTimeline 失败: {m['id']}"
        item = added[0]
        if int(item.GetEnd()) != int(m["end"]):
            tl.DeleteClips([item], False)
            added = pool.AppendToTimeline([{
                "mediaPoolItem": clip,
                "startFrame": 0,
                "endFrame": dur,
                "mediaType": 1,
                "trackIndex": v2_index,
                "recordFrame": int(m["start"]),
            }])
            assert added and len(added) == 1
            item = added[0]

        assert int(item.GetStart()) == int(m["start"]) and int(item.GetEnd()) == int(m["end"]), (
            f"{m['id']} 帧区间不一致: got [{item.GetStart()}..{item.GetEnd()}], expected [{m['start']}..{m['end']}]"
        )
        for pk, pv in GUIDE_PROPS.items():
            if item.GetProperty().get(pk) != pv:
                assert item.SetProperty(pk, pv), f"设置属性失败: {m['id']} {pk}"
        props = item.GetProperty()
        for pk, pv in GUIDE_PROPS.items():
            assert props.get(pk) == pv, f"属性回读校验失败: {m['id']} {pk}={props.get(pk)}"
        placed.append({
            "id": m["id"],
            "start": int(item.GetStart()),
            "end": int(item.GetEnd()),
            "duration": int(item.GetDuration()),
            "tilt": props.get("Tilt"),
            "path": item.GetMediaPoolItem().GetClipProperty("File Path"),
        })

    # 5. 写入时间线 Cyan 范围标记（禁止写 Clip Marker）
    marker_log = []
    for m in manifest:
        pos = int(m["start"]) - tl_start_frame
        dur = int(m["duration"])
        cd = f"{CUSTOM_PREFIX}:{m['id']}"
        assert tl.AddMarker(pos, "Cyan", m["marker_name"], m["marker_note"], dur, cd), f"AddMarker 失败: {m['id']}@{pos}"
        marker_log.append({
            "id": m["id"],
            "frame": pos,
            "abs_frame": int(m["start"]),
            "duration": dur,
            "name": m["marker_name"],
            "customData": cd,
        })

    assert pool.SetCurrentFolder(prev_folder)

    # 6. 全量校验非目标集轨道与标记 100% 未被修改
    def verify_track_unchanged(tt, t_idx, exclude_ep=False):
        b_track = next(t for t in baseline["tracks"] if t["type"] == tt and int(t["index"]) == t_idx)
        live = tl.GetItemListInTrack(tt, t_idx) or []
        if exclude_ep:
            live_other = [c for c in live if not (int(c.GetStart()) >= ep_start and int(c.GetEnd()) <= ep_end)]
            b_other = [c for c in b_track["items"] if not (int(c["start"]) >= ep_start and int(c["end"]) <= ep_end)]
            assert len(live_other) == len(b_other), f"V{t_idx} 非目标集片段数量变动"
            for lc, bc in zip(live_other, b_other):
                assert int(lc.GetStart()) == int(bc["start"]) and int(lc.GetEnd()) == int(bc["end"]) and lc.GetName() == bc["name"]
        else:
            assert len(live) == len(b_track["items"]), f"{tt}{t_idx} 片段数量变动"
            for lc, bc in zip(live, b_track["items"]):
                assert int(lc.GetStart()) == int(bc["start"]) and int(lc.GetEnd()) == int(bc["end"])
                assert norm_markers(lc.GetMarkers()) == norm_markers(bc.get("markers")), f"{tt}{t_idx} 片段标记变动: {bc['name']}"

    verify_track_unchanged("video", 1)
    verify_track_unchanged("video", v2_index, exclude_ep=True)
    if tl.GetTrackCount("video") >= 3:
        verify_track_unchanged("video", 3)

    live_v2_ep = [c for c in (tl.GetItemListInTrack("video", v2_index) or []) if int(c.GetStart()) >= ep_start and int(c.GetEnd()) <= ep_end]
    live_v2_ep.sort(key=lambda c: int(c.GetStart()))
    assert len(live_v2_ep) == len(manifest)
    assert int(live_v2_ep[0].GetStart()) == ep_start and int(live_v2_ep[-1].GetEnd()) == ep_end
    for i in range(1, len(live_v2_ep)):
        assert int(live_v2_ep[i].GetStart()) == int(live_v2_ep[i - 1].GetEnd()), "V2 目标集片段存在间隙或重叠"

    live_markers_after = tl.GetMarkers() or {}
    base_non_ep = {int(float(k)): v for k, v in baseline["markers"].items() if not (v.get("customData") or "").startswith(marker_prefix)}
    live_non_ep = {int(float(k)): v for k, v in live_markers_after.items() if not (v.get("customData") or "").startswith(marker_prefix)}
    assert live_non_ep == base_non_ep, "非目标集时间线标记发生意外变动！"

    live_ep_markers = {int(float(k)): v for k, v in live_markers_after.items() if (v.get("customData") or "").startswith(marker_prefix)}
    assert len(live_ep_markers) == len(manifest)

    # 7. 导出 3 张真机静帧（注意：调用 proj.ExportCurrentFrameAsStill）
    verify_dir.mkdir(parents=True, exist_ok=True)
    if still_ids:
        sample_ids = [s.strip() for s in still_ids.split(",") if s.strip()]
    else:
        sample_ids = [manifest[0]["id"], manifest[len(manifest) // 2]["id"], manifest[-1]["id"]]
        sample_ids = list(dict.fromkeys(sample_ids))

    stills = []
    for sid in sample_ids:
        m = next(x for x in manifest if x["id"] == sid)
        sample_abs = int(m["start"]) + min(120, int(m["duration"]) // 2)
        tc_str = f"{sample_abs // (fps * 3600):02}:{(sample_abs // (fps * 60)) % 60:02}:{(sample_abs // fps) % 60:02}:{sample_abs % fps:02}"
        tl.SetCurrentTimecode(tc_str)
        out_still = str((verify_dir / f"still_{sid}.png").resolve())
        ok_still = proj.ExportCurrentFrameAsStill(out_still)
        stills.append({"id": sid, "tc": tc_str, "path": out_still, "success": bool(ok_still)})

    assert tl.SetCurrentTimecode(baseline["timecode"])
    assert pm.SaveProject()

    plugin_sync = None
    if not skip_plugin_sync:
        plugin_sync = sync_zynn_plugin_manifest(ep_num, manifest, out_dir, mode="apply")

    report = {
        "mode": mode,
        "episode": ep_num,
        "project": proj.GetName(),
        "timeline": tl.GetName(),
        "ep_range": [ep_start, ep_end],
        "v2_clips_placed": placed,
        "ep_markers_written": marker_log,
        "non_ep_tracks_and_markers_preserved": True,
        "zynn_plugin_sync": plugin_sync,
        "stills": stills,
        "saved": True,
    }
    (verify_dir / "verification_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"同步完成 ({ep_tag}): V2 上轨 {len(placed)} 段, Cyan 范围标记 {len(marker_log)} 条, 导出静帧 {len(stills)} 张, 工程已保存。插件同步: {plugin_sync}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="《踏星》DaVinci Resolve 单集 SCENE GUIDE 写入与回滚工具")
    ap.add_argument("--baseline", required=True, help="baseline.json 路径")
    ap.add_argument("--manifest", required=True, help="manifest.json 路径")
    ap.add_argument("--ep", type=int, required=True, help="目标集数整数")
    ap.add_argument("--output-dir", required=True, help="输出工作目录")
    ap.add_argument("--mode", choices=["apply", "rollback"], default="apply", help="apply 写入 / rollback 回滚")
    ap.add_argument("--v2-index", type=int, default=2, help="SCENE GUIDE 轨道序号（默认 2）")
    ap.add_argument("--pool-folder", help="MediaPool 目标子目录名")
    ap.add_argument("--stills", help="指定导出复核静帧的段 ID（逗号分隔），默认抽首/中/尾")
    ap.add_argument("--skip-plugin-sync", action="store_true", help="跳过同步 Zynn 插件规范清单与热重载")
    args = ap.parse_args()
    sync_resolve(args.baseline, args.manifest, args.ep, args.output_dir, args.mode, args.v2_index, args.pool_folder, args.stills, args.skip_plugin_sync)
