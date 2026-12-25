---
name: qimen-cinema-skill
description: 蒸馏自奇门魔方 (qmdlaigc.com) 的影视工业化创作技能：内置美术/摄影/导演/编剧 4 类垂类风格增强预设、PGC 电影级分镜 JSON Schema（含焦距/光比/色温/L-Cut与J-Cut声画剪辑点/资产引用标签），并路由调用本地独立的 `qimen` CLI 执行静默生图、高端生视频、放大与 3D/音频等能力。当用户需要电影级分镜拆分、挂载摄影/美术风格增强、生成 `@@scene:@@`/`@@character:@@` 一致性资产清单，或调用奇门魔方 `qimen` CLI 生产时使用。不用于替代年轮 (`nianlun-canvas`) 默认工作流。
---

# 奇门影视工业化技能 (`qimen-cinema-skill`)

本技能蒸馏自对 **奇门魔方 (`qmdlaigc.com`)** 全站 156 个节点与真实出片结果的逆向实测，把平台最值钱的“垂类 Agent 风格约束 + PGC 自动分镜 Schema + 静默 CLI 路由”拆解为**零成本本地可用**的工作流。

> [!IMPORTANT]
> **与年轮 (`nianlun-canvas`) 完全隔离**：本技能只对接独立工具包 [qimen-cli](file:///y:/colab/qimen-cli)（`qimen` 命令），绝不修改或占用年轮凭证与画布。

---

## 1. 核心工作流：先本地零积分蒸馏，再按需花点执行

| 步骤 | 推荐方式 | 成本 | 说明 |
|---|---|---:|---|
| **1. 剧本拆分 → PGC 分镜表** | **默认用本技能本地生成** | **0 点** | 直接套用第 2 节的 PGC 分镜 JSON Schema（与奇门 `AutoStoryboardV2` 实测字段 1:1 对齐），立即省下 **100 点 / 4.5 分钟** |
| **2. 角色/场景/道具资产清单** | 本地提取 `@@character:@@` / `@@scene:@@` / `@@prop:@@` 标签 | **0 点** | 跨镜保持一致性占位引用，再按需送入生图节点出设定图 |
| **3. 风格规范注入（摄影/美术/导演/编剧）** | 套用 [presets.md](file:///C:/Users/zhoukunlin/.gemini/config/skills/qimen-cinema-skill/references/presets.md) 规则 | **0 点**（或在奇门挂载 `CinematographyEnhanceConfig` **+2 点**） | 实测 `neo_noir` **+2 点**即可显著消除“AI 拼贴感”与乱字招牌 |
| **4. 关键帧出图 / 视频生成** | 调用 `qimen` CLI（幽灵节点静默执行） | 按表计费 | 见第 3 节推荐路由与避坑指南 |

---

## 2. 蒸馏自 `AutoStoryboardV2` 的 PGC 电影级分镜 Schema

拆解任何剧本/剧情梗概时，严格按以下字段输出结构化 JSON（每镜独立，覆盖景别节奏、光比色温、镜头焦距、声画错位剪辑与资产引用）：

```json
{
  "scene_id": "SC-01",
  "style_preset": {
    "art": "live_action",
    "cinematography": "neo_noir",
    "director": "thriller"
  },
  "assets": {
    "scenes": ["@@scene:茶馆@@"],
    "characters": ["@@character:侦探@@", "@@character:妹妹@@"],
    "props": ["@@prop:旧账本@@"]
  },
  "frames": [
    {
      "shot_number": "SC-01-01",
      "duration": 6,
      "resolution": "2k",
      "description": "雨夜的@@scene:茶馆@@门面，雨水沿青瓦檐角成串坠下，铜风铃轻响摇曳。窗内透出昏黄钨丝灯光，将湿漉漉石阶染成琥珀色，巷口深处一片蓝黑雨幕。",
      "shot": {
        "shot_size": "远景 (LS)",
        "camera_angle": "平视",
        "camera_movement": "升降 (Crane)",
        "lens": "24mm / f/4 / 广角",
        "lighting": "低调照明 / 8:1 / 6500K (雨夜天光) + 2700K (窗内钨丝灯)",
        "color_palette": "冷蓝(雨夜) vs 暖琥珀(窗光) / 低饱和 / 高对比",
        "emotion_effect": "压抑的宿命感与不安的序幕",
        "sound_design": "[L-Cut] 密集雨声(延续至下一镜) | 夜风掠过檐角 | 低音氛围弦乐(极弱) | 铜风铃间歇轻响",
        "dialogue_action": "[无对白，风铃在夜风与雨声中轻响摇曳]",
        "transition": "切",
        "technical_notes": "窗内暖光与室外冷光色温分离需在调色阶段保留"
      },
      "ai_prompt": "用于生图/生视频的纯净提示词（严格应用摄影预设，禁止画面出现多余无关招牌/乱字）"
    }
  ]
}
```

### 拆镜 5 条硬约束（实测有效）
1. **景别推进有呼吸**：建立镜 `LS/FS` → 细节钩子 `ECU`（100mm Macro）→ 人物关系 `MS/MWS` → 情绪收口 `CU/ECU`，禁止连续 3 镜同景别。
2. **光比与双色温具体化**：写明 `光比 (如 8:1 / 5:1 / 4:1)` + `具体色温 (如 6500K 冷天光 + 2700K 钨丝灯)`，不要只写“电影感灯光”。
3. **声画错位剪辑点**：至少在转场与对白镜标注 `[J-Cut]`（下镜声音先入）或 `[L-Cut]`（本镜声音拖尾延续）。
4. **资产标签严格一致**：同一场景/角色在整场戏中使用相同的 `@@scene:名称@@`、`@@character:名称@@` 占位。
5. **反 AI 乱字约束**：除非剧情明确需要特写某个文字道具，否则在 `ai_prompt` 中主动避免生成店招、横幅、无关霓虹英文。

---

## 3. 奇门 `qimen` CLI 实测高性价比路由表

> 只有**实测跑通、性价比高**的档位列在这里；低级测试节点已排除。

### 生图主力（全支持静默执行）
| 场景 | 命令参数 | 实测点数 | 实测分辨率 / 备注 |
|---|---|---:|---|
| 性价比极速出图 / 参考图编辑 | `--model dream5.5 --resolution 1K\|1.5K\|2K` | 3 / 5 / 6 | `2K` 实测 `2816×1584`，速度快（~23s） |
| 电影静帧 / 光影质感首选 | `--model pro --resolution 1K\|2K\|4K` | 3 / 6 / 18 | Gemini Flash，`2K` 实测 `2752×1536` |
| 复杂排版 / 创意精修 | `--model plus --resolution 1K\|2K\|4K` | 5 / 9 / 27 | GPT Image 2 |
| 挂载真摄影 Agent（**推荐**） | `ShotToImageV2` + `CinematographyEnhanceConfig` | 8 (2K) | 仅多 `+2 点`，显著提升电影暗部质感与构图克制感 |
| 图片高清放大 | `qimen upscale --resolution 1080` | 10 | SeedVR2，实测 ~13s |

### 高端生视频主力（全支持音频 + 参考图）
| 场景 | 命令参数 | 实测点数 | 备注 |
|---|---|---:|---|
| **旗舰最高画质** | `--model v6 --resolution 1080p --duration 4` | 160 | 实测 292s 出片 **10.55 MB MP4**（最高支持 `4k`=320 点） |
| **原生 1080p 性价比王** | `--model mg2 --resolution 1080p --duration 5` | **40** | 实测出片 **8.63 MB MP4**，带音频 |
| **主力多模态参考** | `--model v5+ --resolution 720p --duration 5` | 80 | 实测出片 **8.25 MB MP4**，支持 30 图+10 视频+10 音频 |
| **首尾帧转场 (10s)** | `--model kl --resolution 480p\|1080p --duration 10` | 50 / 160 | 支持 `--start-image` / `--end-image` |

### 独家特色工具
- **视频字幕擦除**：`VideoEraseMultimodalV1`（仅 **3 点**，支持 4K）
- **图片分层拆解**：`ImageLayerSplit`（**2 点**起）
- **图生 3D 模型**：`qimen 3d --geometry high --texture 4k`（58 点）
- **声音克隆/生成**：`qimen audio --engine seed --ref-audios ref.mp3`（20 点/分钟，自动补接 `PreviewAudio`）

### 实测避坑规则
1. **超时设置**：`v5+`、`mg2` 高峰期云端耗时可能超过 **7 分钟**；建议提交后用 `qimen status --task-id <id> --wait --timeout 900 --out out.mp4` 轮询收片，不要重复提交浪费积分。
2. **非终端节点补接**：`TTSGenerate` / `SeedAudioGenerate` 必须串联 `PreviewAudio`，`ComposeScriptV2` 必须串联 `TextDisplay`（`qimen` CLI 已内置）。
3. **不稳定节点提醒**：当前实测中 `MultiAngle`、`PromptReverseImageBased`、`TTSGenerate`、`MultimodalVideoHW` 偶发上游报错（平台自动全额退点），重要任务建议先走 `--dry-run` 或准备备用节点。
4. **静默画布**：默认用幽灵节点 ID（`900000+`）不污染画布；在账号下建一个空画布 `_qimen_api_silent` 可自动优先承接，实现业务画布 100% 零触碰。
