---
name: pv-video-relight
description: >-
  AI 影视/PV 镜头重打光与灯光洗视频端到端技能，内置直连年轮 CLI（nianlun-canvas）与一键视频封装脚本。
  支持两种入口：1) 全流程模式（切镜 -> Seedream 5.5 单帧精修审核 -> 出视频）；2) 直出视频模式（用户直接指定单镜/多镜视频 + 自备参考图，跳过生图直接洗视频）。
  支持单镜或一组镜头、自由选择先出小稿或直接出大稿，默认走「本地深度视频 + 起/中/尾关键帧」工作流，按定板优先级（HappyWan 1080p → Wan 3.0 1080p → MiniMax H3 2K / 可灵 4.0 4K / Seedance 2.6 辅助）自主完成封装、无水印出片与精确回填。不用于通用海报或纯文本创作。
---

# PV / 影视镜头灯光洗视频技能（`pv-video-relight`）

本技能直接集成 **`nianlun` CLI**（`C:\Users\zhoukunlin\.gemini\config\skills\nianlun-canvas\scripts\nianlun_client.py`）、本地 **`Video-Depth-Anything-Large`** 深度视频工具（`Y:\TX\AI\pv_relight\tools\generate_depth_video.py`）与执行脚本 [relight_video_runner.py](scripts/relight_video_runner.py)，实现从原片切镜、深度视频提取、关键帧精修到洗视频成片的完整闭环（**默认纯 API 不脏画布**，**默认经 `getOriginAsset` 自动拉 100% 无水印原图/原视频**）。

---

## 一、两种入口 & 开跑前确认（未指定时简短确认，已指定直接执行）

- **入口 A｜全流程模式（重点镜/大运镜首选）**：抽起/中/尾关键帧 → `Seedream 5.5` 精修统一 → 本地 RTX 3090 跑深度视频 → 喂入 **`深度视频 + 起/中/尾关键帧`** 出视频。
- **入口 B｜指定素材直出模式（用户自备参考图 + 指定镜头）**：**跳过生图**，按需直出原视频 `video_edit` 或先跑 30 秒深度视频再走 `multi_modal_to_video`。

开跑前只需确认：
1. **镜头与参考图来源**：全流程多关键帧+深度，还是直接用指定镜头 + 参考图？
2. **出片档位**：**先出小稿（`--quality draft`）**，还是 **直接出大稿（`--quality final`）**？
3. **画幅与模型顺序**：默认 **`21:9`**；默认视频模型优先级 **`HappyWan 1080p（首选） → Wan 3.0 1080p（次选） → MiniMax H3 2K / 可灵 4.0 4K / Seedance 2.6（辅助）`**。

---

## 二、标准六步执行流程（一步步走，每步可直调年轮 CLI）

### 第 1 步：体检年轮登录与积分（直调年轮 CLI）
```powershell
python -X utf8 C:\Users\zhoukunlin\.gemini\config\skills\nianlun-canvas\scripts\nianlun_client.py queue
```
- 确认登录有效、`availablePoints` 充足、`concurrencyLimit` 并发上限（如为 `1` 则严格顺序排程）。若失效运行 `nianlun login`。

### 第 2 步：切镜抽帧与过滤（单镜可跳过切镜直接抽中帧）
- 整段视频/多镜组：用 `Y:\TX\AI\pv_relight\pv_relight.py ingest` 切出精确帧段（支持右上角文件名烧录检测），自动跳过文字卡、黑场和用户要求跳过的白模/Maya HUD 拍屏镜；
- 单个镜头：直接抽取原片首/中/尾代表帧给用户确认修改方向。

### 第 3 步：单帧重打光精修（三路节奏，用户只审图）
- 默认使用 **`Seedream 5.5` `2K` `21:9`**，直调年轮 CLI（自动拉官方无水印原图，不脏画布）：
```powershell
python -X utf8 C:\Users\zhoukunlin\.gemini\config\skills\nianlun-canvas\scripts\nianlun_client.py image `
  --model "Seedream 5.5" --scene img_to_img --resolution 2K --ratio 21:9 `
  --ref-images "<原图路径>" --prompt "<电影级布光+材质+镜头专属氛围提示词>" `
  --force-takeover --wait --out "<输出精修图.png>"
```
- **默认电影布光基线**：30–60° 侧主光 + 负补光（Negative Fill）+ 轮廓光；60-30-10 亮度层次；皮肤/发丝/金属/织物微细节；分层体积雾；自动抹除右上角文件名与底部字幕；严格锁死人物服装与核心道具造型（如平口圆柱形钢管严禁画成刀剑）。
- 每批给出**前后堆叠对比图 + 下 3 镜预览图**，用户只回复通过或微调意见；通过后锁定无水印精修底图进入出视频阶段。

### 第 4 步：原片净化 + 短时长自动规划（单镜 & 一组镜头全覆盖）
调用自带封装脚本 [relight_video_runner.py](scripts/relight_video_runner.py) 自动完成（绝不把带字原片或带水印旧图喂给视频模型）：

1. **原片净化（按需开启，不误伤干净原片）**：原片带右上角文件名烧录条时追加 `--clean-top-right`，带底部字幕时追加 `--subtitle-indices 0,2` 自动 `inpaint` 抹除；干净原片不开启则零改动。小稿自动缩至 `1280px` 提速，大稿保留原生全分辨率（`crf=14`）。
2. **单镜 `< 最短时长` 解决方案**（设单镜时长 `D`，模型最短时长 `M`：`Wan 3.0=2s`、`可灵 4.0=3s`、`MiniMax H3=4s`）：
   - `D ≥ M` → **`native`**（原速直出，零拉伸）；
   - `0.5·M ≤ D < M` → **`retime_slowmo`**（`≤ 2.0×` 轻微匀速慢放凑满 `M` 秒，出片后 `--conform` 精准加速回缩到原片帧数）；
   - `D < 0.5·M`（极短单镜如 `0.3s–0.9s`）→ **`tail_pad_trim`**（原速正播 + 柔和倒放尾段缓冲凑满 `M` 秒，出片后 `--conform` 严格裁取前段精确帧数，保原速不失真）；
   - 精修图彻底改了机位/远景构图（如 `S12`）→ 切 **`kling-4.5-preview`** `img_to_video`（21:9 净图或双图白板首帧，裁掉开头 ~0.2s 闪帧）。
3. **一组镜头打包方案**：
   - 将相邻且**同色温/同场次**的 **2–4 个镜头**拼成 `≥ M` 秒（理想 `2.0s–5.5s`）的净化参考视频原速直出（避免把极冷镜和极暖镜硬绑同组串色，单组不超过 5 镜）。

### 第 5 步：按定板梯队自主出视频（直调年轮 CLI）

| 优先级 | 模型 ID | 模式 | 最短时长 | 小稿 (`draft`) | 大稿 (`final`) | 适用定位 |
|---|---|---|---|---|---|---|
| **首选 #1** | `happywan`（默认年轮 `1080p`；显式要 4K 可走即梦画布 `dreamina_happywan_prime`） | `multi_modal_to_video` | **`2s`** | `480p`/`720p` | **`1080p`**（默认） | **主力首选**：配合「深度视频+多关键帧」时结构锁定、火光/蓝电质感最稳（最长 45s） |
| **次选 #2** | `wan3.0-video` | `multi_modal_to_video` / `video_edit` | **`2s`** | `480p` | **`1080p`** (`2206×946`) | **主力次选**：速度是 HappyWan 的 2–3 倍，推镜微距与短镜原速直出极强 |
| **辅助 #3** | `MiniMax-H3` | `multi_modal_to_video` | `4s` | `768p` | **`2k`** (`2944×1248`) | 辅助高锐度准 3K 方案（毛孔肤质极细） |
| **辅助 #4** | `kling-4.0` | `video_edit` / `multi_modal_to_video` | `3s` | `720p` | **`4k`** (`4448×1864`) | 辅助真 4K / 极速方案（兼作绿网拦截兜底） |
| **辅助 #5** | `seedance2.6-ve` | `multi_modal_to_video` / `video_edit` | `4s` | `720p` | **`4K`** (`4398×1886`) | 辅助真 4K 方案（成本与耗时偏高） |
| **构图大改特例** | `kling-4.5-preview` | `img_to_video` | `3s` | `480p` | `1080p` | 机位/背景大改镜头专属（不吃原视频） |

**一键执行命令（全流程或用户自备参考图直出通用；`--prompt` 可留空自动生成标准重打光词，也可填补充要求）**：
```powershell
python -X utf8 C:\Users\zhoukunlin\.gemini\config\skills\pv-video-relight\scripts\relight_video_runner.py `
  --clips "<clip1.mp4>" "<clip2.mp4>" `
  --images "<ref1.png>" "<ref2.png>" `
  --model wan3.0-video `
  --quality draft `
  --conform `
  --out "<输出.mp4>"
```
*(若原片带右上角文件名烧录条追加 `--clean-top-right`；含底部字幕追加 `--subtitle-indices 0,1`；如需补充镜头专属要求追加 `--prompt "..."`；如需把结果呈现在可编辑画布上，追加 `--sync-canvas` 或事后执行 `nianlun materialize`。)*

> **避坑铁律**：
> 1. `Seedance 2.6` 与 `HappyWan` 带原视频会大面积抄回灰绿平光（`HappyWan` 排队可达 25 分钟），不用于灯光洗视频。
> 2. **防绿网误拦**：视频提示词严禁出现「尸体、腐肉、血腥、血渍、残肢、骷髅」等易触发审核误判的词汇，统一转译为中性 CG 美术词（如「暗红异形生物甲壳、次表面散射湿润肌理、废墟遗骸轮廓」）；若单个模型仍因画面像素触发绿网拦截，自动按 `Wan 3.0 → MiniMax H3 → 可灵 4.0` 梯队切换模型继续执行。

### 第 6 步：内部静默自检、自主回退与直出交付
1. **内部静默自检（不向用户贴对比图）**：`relight_video_runner.py` 会在后台生成 `*_qc.png` 供 Agent 内部静默核验（0 水印、0 串字、光影贴近目标图、运镜表演一致）；**验证通过后直接向用户交付成品视频直链，不再展示或拼接对比图**。
2. **自主梯队升级**：首选 `Wan 3.0` 若出现色温串色/开场臂影/氛围偏弱，Agent 自主升级尝试 **`MiniMax H3`** → **`可灵 4.0`**（改构图镜切 **`可灵 4.5`**），仅在全部方案都无法过关时才打扰用户，并将结论追加记入工程目录 `VIDEO_PLAYBOOK.md`。
3. **小稿串片 → 大稿终版 → DaVinci 回填**：小稿审定后按 `--quality final --conform` 出大稿并精准对齐工程帧率（如 `25fps`）与原片帧数，非破坏性回填 DaVinci Resolve 时间线并保留原片音轨。
