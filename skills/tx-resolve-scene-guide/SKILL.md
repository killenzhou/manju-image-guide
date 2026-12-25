---
name: tx-resolve-scene-guide
description: 用于《踏星》达芬奇工程（全部分镜helayout / TXfianl）单集 SCENE GUIDE 导览轨更新、详细分段切点核验、1920x224 底部 HUD 导览卡压制与时间线 Cyan 范围标记同步，支持备份与无损回滚。
---

# 踏星｜DaVinci Resolve SCENE GUIDE 单集更新与同步

本技能专用于《踏星》总剪辑时间线（工程 `全部分镜helayout`，时间线 `TXfianl`，25 fps）中**单集 `SCENE GUIDE` 导览条（V2 轨）与时间线青色范围标记（Cyan Timeline Range Markers）的精细化更新、核验与无损同步**。

- **适用场景**：某集 Layout（`Y:\TX\Video_Final\Layout\EPXXX_ly.mov`）或 StoryBook、台本/剧本更新后，需要新增、拆细或重制该集的底部 HUD 导览条与时间线范围标记。
- **不适用场景**：普通镜头 AI 出图、UE/Houdini 特效设计、单镜头返修（改走 `.agents/skills/tx-layout-atmosphere/SKILL.md`）。

---

## 五步标准工作流

建议按集号与日期建立独立输出目录（绝不覆盖历史旧版），例如：`Y:\TX\AI\output\ep007_scene_guide_YYYYMMDD\`。

### 1. 工程备份与基线快照（`scripts/backup_and_inspect.py`）
操作任何时间线前，先导出 `.drp` 工程快照并保存 `baseline.json`（记录 V1/V2/V3 所有片段起止帧、`leftOffset`、属性与全部 Marker）：

```powershell
# 只读巡检某集当前状态（安全无写入）
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/backup_and_inspect.py --ep 6 --inspect-only

# 正式建档：导出 before.drp + baseline.json 并创建 probes/ cards/ videos/ verify/
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/backup_and_inspect.py --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125
```

> **多片段集注意**：若某集在 V1 上由多个串联片段组成（如 EP002），须按每个 V1 片段的 `start..end`、`left` 及对应视频帧区间分别换算，确认首尾覆盖全集后再生成卡片。

### 2. 切点探测、目视锁帧与详细分段策划（`scripts/probe_episode_cuts.py`）
结合最新台本（`Y:\TX\剧本\台本\`）、剧本定稿（`Y:\TX\AI\episodes_text\`）与实片视频：

```powershell
# 全片扫描黑场过渡与左右画面跳变，输出 black_runs.json 与 cuts.json
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/probe_episode_cuts.py --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --scan

# 按指定帧号或步长生成带帧号/时间码水印的高清接触表，用 read_file 目视锁定精确切点
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/probe_episode_cuts.py --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --range 0:24000:200 --sheet-name sheet_overview.jpg
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/probe_episode_cuts.py --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --frames 919,920,1030,1031,7074,7075 --sheet-name verify_cuts.jpg
```

按照 [Manifest 数据规范](references/manifest-schema.md) 编写 `manifest.json`（每段含精确 `rel_start`、`rel_end`、`start`、`end`、`duration`、`story`、`asset`、`crop`、`basis`）。

### 3. 生成导览卡片、接触表目视复核与 MP4 压制（`scripts/build_guide_cards.py`）

```powershell
# 先只生成 1920x224 PNG 卡片与接触表，用 read_file 全量目视检查排版与缩略图
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/build_guide_cards.py --manifest Y:\TX\AI\output\ep007_scene_guide_20261125\manifest.json --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --cards-only

# 确认无误后压制精确帧长的 25 fps MP4（内置 OpenCV 逐条帧数断言）
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/build_guide_cards.py --manifest Y:\TX\AI\output\ep007_scene_guide_20261125\manifest.json --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125
```

### 4. 单集隔离上轨、范围标记同步与 Zynn 插件联动（`scripts/sync_resolve_guide.py`）

```powershell
# 写入 V2 轨道 + 同步 Cyan 时间线范围标记 + 原子发布 Y:\TX\AI\output\ep{N:03d}_manifest.json 并热重载 Zynn 插件（8792 端口）
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/sync_resolve_guide.py --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --manifest Y:\TX\AI\output\ep007_scene_guide_20261125\manifest.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --mode apply

# 如需无损回滚至更新前状态（同步回滚 V2 轨道、Cyan 标记与 Zynn 插件清单）
python -X utf8 .agents/skills/tx-resolve-scene-guide/scripts/sync_resolve_guide.py --baseline Y:\TX\AI\output\ep007_scene_guide_20261125\baseline.json --manifest Y:\TX\AI\output\ep007_scene_guide_20261125\manifest.json --ep 7 --output-dir Y:\TX\AI\output\ep007_scene_guide_20261125 --mode rollback
```

> **Zynn 插件三端联动机制**：`--mode apply` 默认会自动备份并原子更新 `Y:\TX\AI\output\ep{N:03d}_manifest.json`，随即调用 `POST http://127.0.0.1:8792/api/reload_scene_manifest` 与 `GET /api/scene_manifest?episode=EP{N:03d}` 热刷新达芬奇 Zynn 插件（`com.zynn.review.hub`）的焦 HUD【剧情场景】与【剧本查阅】模块（含对 `EP002–EP005` 旧主清单的按集覆盖）。若暂不需要刷新插件，可附加 `--skip-plugin-sync`。

### 5. 真机实帧目视验收
使用 `read_file` 打开 `verify/verification_report.json` 与 `verify/still_*.png`，确认：
- 底部 `1920x224` 导览条精准贴底对齐（黑边区内无裁切、不遮挡正片 Layout 有效区、字迹清晰）；
- 时间线与 V2 片段内容、时间码完全匹配当下画面。

---

## 详细分段与卡片质量规范

1. **按空间/事件精细拆段**：不将多个独立小场景粗暴压成一段（例如战斗前哨/屋顶合围/破层入室/异空间修炼/复时反杀、或蒙太奇中的矿洞/山顶/商场/仓库/广场/飞车应拆清），过短转场（如几帧纯黑/闪回）并入黑场中点过渡。
2. **黑场中点切割原则**：段间若有黑场淡入淡出（`black_runs.json`），切点取黑场正中帧，使前段在黑场收尾、下段从黑场开启。
3. **美术缩略图纯净原则**：
   - 优先选用 `asset_vault` 单格净图或 `Shading/PNG` 单图；
   - 若原图是 `8191x2149` 6宫格或 `6336x2688` 多格设计板，**必须配置精确 `crop: [x1, y1, x2, y2]` 裁切出单格**，禁止把带标题栏/灰底边框的多宫格直接缩进左侧缩略图。
4. **剧情文案零截断、无孤立标点**：
   - 每段剧情介绍建议 **85–140 字**，写明人物动作、关键冲突/对白转折与核心视效节点；
   - `build_guide_cards.py` 会从 `27px → 23px` 自适应字号，硬性断言 `<= 3` 行；同时检查接触表，避免行首出现孤立右引号 `”`、句号 `。` 或逗号 `，`。

---

## 硬性红线与实测避坑清单

1. **先备份再动工程**：任何写入前必须已有当次 `before.drp` 与 `baseline.json`。
2. **严格单集区间隔离**：仅删除/写入 V2 轨道中落于目标集 `[ep_start, ep_end]` 的片段，以及 `customData` 以 `TX_SCENE_GUIDE_V1:EP{N:03d}_` 开头的时间线标记；严禁碰其他集片段或任何导演/剪辑师手工标记（`DIRECTOR CARDS` / Blue / Red 等）。
3. **禁止写 Clip Marker**：仅写入 Timeline Range Markers（Cyan），保持 V1 Layout/StoryBook 片段干净。
4. **V2 贴底参数锁定**：所有导览条统一设置 `Pan=0.0, Tilt=-2025.0, ZoomX=1.0, ZoomY=1.0, Opacity=100.0, CompositeMode=0`，与现有 `EP002–EP019` 导览轨保持一致。
5. **Resolve API 实测坑点**：
   - **AppendToTimeline 帧边界**：`sync_resolve_guide.py` 会先以 `endFrame = dur - 1` 追加，若检测到 `GetEnd() != expected_end` 会自动撤回改用 `endFrame = dur` 重插，确保无缝零偏差。
   - **真机静帧导出**：须调用 `project.ExportCurrentFrameAsStill(path)`，**不是** `timeline.ExportCurrentFrameAsStill`（后者为 `NoneType`）。
   - **Marker 键比对**：`baseline.json` 序列化后帧号键为字符串，Resolve API 返回整数键；校验是否窜改非目标集标记时必须统一转为 `{int(float(k)): v}` 再比较。
