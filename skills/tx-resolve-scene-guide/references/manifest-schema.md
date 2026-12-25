# Manifest 数据结构与多宫格裁切规范

参考样板：已核验的 EP006 18 段清单 [`manifest.json`](file:///Y:/TX/AI/output/ep006_scene_guide_20261125/manifest.json)

## 1. `manifest.json` 字段定义

文件为 JSON 数组，按时间顺序排列，须严格满足：
- 首段 `start == ep_start`（V1 目标集起始绝对帧），末段 `end == ep_end`；
- 相邻两段 `seg[i]["end"] == seg[i+1]["start"]`，零缝隙、零重叠；
- `sum(duration) == ep_end - ep_start`。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `id` | string | 唯一段号，格式 `EP{集号:03d}_{序号:02d}`（如 `EP006_05`） |
| `episode` | int | 集数整数（如 `6`） |
| `scene` | string | 简明场景与事件标题（如 `地下冰窟·刘少歌密报青宇`） |
| `setting` | string | 内外景：`内景` / `外景` / `异空间` |
| `daypart` | string | 昼夜时段：`日` / `夜` / `黄昏` / `夜/幽暗` / `无昼夜` |
| `slugline` | string | 自动或手动拼装：`{setting} · {scene} · {daypart}` |
| `rel_start` | int | 相对该集视频第 0 帧的起始帧号（`0` 起） |
| `rel_end` | int | 相对该集视频的结束帧号（开区间） |
| `start` | int | 时间线绝对起始帧：`ep_start + rel_start` |
| `end` | int | 时间线绝对结束帧：`ep_start + rel_end` |
| `duration` | int | 持续帧数：`rel_end - rel_start` |
| `story` | string | 85–140 字详尽分段剧情与关键动作/视效说明 |
| `asset` | string | 本地场景美术设计图或 Shading 图绝对路径 |
| `crop` | `list[float] \| null` | 归一化裁切框 `[x1, y1, x2, y2]`（`0.0~1.0`）；单格净图填 `null` |
| `basis` | string | 昼夜/光照判定依据（优先引用剧本标注或实景光源） |
| `marker_name` | string | `EP006_05｜内景 · 地下冰窟·刘少歌密报青宇 · 夜/幽暗` |
| `marker_note` | string | 含 `【剧情概要】`、`【设计参考】`、`【时段依据】` 三行 |

> `build_guide_cards.py` 支持只提供核心字段（`id`、`scene`、`setting`、`daypart`、`rel_start`、`rel_end`、`story`、`asset`、`crop`、`basis`），脚本会自动补齐 `episode`、`slugline`、`start`、`end`、`duration`、`marker_name`、`marker_note`、`card`、`video` 并写回完整 `manifest.json`。
>
> **Zynn 插件清单发布规范**：`sync_resolve_guide.py --mode apply` 会将校验后的 `manifest.json` 原子发布至 `Y:\TX\AI\output\ep{N:03d}_manifest.json`（保留原文件备份 `<output_dir>\before_ep{N:03d}_manifest.json`），供达芬奇 Zynn 插件（`G:\dlss\zynn_pipeline\zynn_review_service.py` 与 `script_reader_service.py`）热加载读取，并按集自动覆盖 `EP002–EP005` 旧主清单。

---

## 2. 时间码换算公式（25 fps）

- 帧转时间码：`tc(n) = f"{n//90000:02}:{(n//1500)%60:02}:{(n//25)%60:02}:{n%25:02}"`
- 时间线 Marker 相对位置（`AddMarker` 的 `frameId`）：`pos = abs_start - timeline.GetStartFrame()`（当前 `TXfianl` `StartFrame = 90000`）。

---

## 3. 项目常见多宫格设计板标准裁切参考

当对应场景没有现成单图或 `asset_vault` 未收录对应角度时，可按以下常用板式归一化坐标裁切（裁后务必通过 `cards_contact_*.jpg` 目视确认）：

| 板式规格 | 常见文件特征 | 推荐单格 `crop` 坐标 |
| :--- | :--- | :--- |
| **6 宫格 Shading/Design 板** | `8191x2149` / `14103x3700`（如 `*_BG_Shade.jpg`） | 左上 `[0.205, 0.19, 0.405, 0.51]`<br>中上 `[0.415, 0.19, 0.615, 0.51]`<br>右上 `[0.622, 0.19, 0.822, 0.51]`<br>右下 `[0.622, 0.535, 0.822, 0.86]` |
| **8 宫格板** | `8191x2149`（如 `JingChengWai_ShanDing_BG_Shade.jpg`） | 右上 `[0.692, 0.185, 0.87, 0.495]` |
| **上下双格板** | `2271x2190` / `2128x1956`（如 `FengJingKuangDong_BG_2.jpg`、`JingCheng_GuangChang_BG.jpg`） | 上格 `[0.02, 0.06, 0.98, 0.49]`<br>下格 `[0.01, 0.56, 0.99, 0.99]` |
| **拼贴概设板（左下/右下主图）** | `2560x1440`（如 `FeiQiShangChang_Nei_BG.jpg`） | 右下主图 `[0.27, 0.355, 0.99, 0.99]` |
| **左图右注概念板** | `8191x2149`（如 `FeiQiChaoShi_TanTaBan_BG.jpg`） | 左侧主图 `[0.025, 0.30, 0.305, 0.80]` |
