# 漫剧项目出图指南

本仓库沉淀自 CG 漫剧项目《踏星》（TX）实际生产管线中的 Agent Skills 与工程规范，覆盖**分镜与 Layout 取证 → 资产/灯光对照 → 轻量 AI 氛围出图与景别提示词分级 → VFX 光照设计 → 审核台单轮返修 → 动态特效 PureRef 参考交付 → 创意参考搜索**完整出图工作流。

> 说明：本仓库聚焦 CG 漫剧/动画影视项目的标准出图、提示词规范、特效设计与审核返修流程；所有工作流文档、引用路径与辅助脚本均已脱敏并做通用化整理。

---

## 出片审核与场次 CK

- 整集或整场先按 Layout 选代表全景定氛围和色调；打斗另定特效标准镜。范围内必需 CK 全部通过并归档后，才进入后续制作；明确跳过则另记（或按即梦 5.5 长词跨镜一致性路线直接出图送审）。
- CK、正式镜头、返修共用[出片审核规范](skills/tx-layout-atmosphere/references/ck-review.md)：制作端先自检；候选纵向排列，可直接写意见、画线、编号，或通过／退回，支持可选本地 VLM 五维初审。模型与渲染方式不改变审核标准。
- 退回后逐条返修、重出、复检，再按新版本重新送审。仓库内置完整的**踏星审核台 v2**（[web/shot-review-v2/](web/shot-review-v2/README.md)）及[可复用审核页模板](skills/tx-layout-atmosphere/assets/ck-review/)：支持接入 **Antigravity Tools API Proxy**（`/v1/models` 拉取模型、多模态看图整理提示词与代理出图）、即梦原生 / A2E / Codex 多路线调度、新图自动无刷新热更新、底部胶片条绿框（新图）/红框（待发）提醒、非破坏性调色预览及[整集纯图 PureRef 展示板导出](skills/tx-layout-atmosphere/references/ck-review.md#整集-pureref-展示板导出纯图对照)；仓库不含项目实际图片或审核数据。

## 核心规范与工作流原则

项目根规范详见 [AGENTS.md](AGENTS.md)、[.vfx/project.json](.vfx/project.json) 与 [《踏星》创意出图提示词规范](踏星_创意出图提示词规范.md)：

1. **零裁切与原画幅锁定**：严格保持 Layout/原图景别（Shot Scale / FOV）、机位、角色身份与场景结构；禁止通过物理裁切或上下/左右补黑边强制适配固定比例。
2. **场景先行，Shading 优先与物理清杂**：按本帧可见内容检索角色、场景与道具的 Shading 图，缺图时再回退设计图；官方拼版/三视图需裁出干净单格，场景参考图中多余发光体（如不需要的灯管、过曝窗）须先物理抹除。
3. **取消固定风格样板，自主布光**：首版默认不传预设固定风格图，按剧本时段、Layout 已有光源与设计固有色自主布光；每镜出图一次，只做明显穿帮检查，不循环抽图。
4. **特写精简与前后镜光照衔接**：特写/微距/单人近景（ECU/CU/MCU）重点注意前后镜头的光照连续性，突出特写主体让观众明显看清并增强局部细节；精简提示词与参考图——只要人物对、表情对、光照对即可，切忌过多提示词与参考导致跑偏。
5. **VFX 人物与特效光照关系**：含 VFX 特效的镜头核心是突出人物与特效的光照关系——大场面采用**环境光与特效光影响的结合**，表现特效对人物和场景的作用；近景表现特效时**主动压暗背景**，突出人物与 VFX 的明暗对比与受光。
6. **即梦 5.5 大场景写透与 V8.2 独立创意线**：大场景/多人/复杂特效/多参考图镜头保持详尽扎实描述（上限 5000 字，写透即止、不硬凑固定字数）支撑跳过 CK 的跨镜一致性，宽银幕 `i2i` 须显式 `--ratio 21:9`，且不直接照抄带引号台词防烧字幕；V8.2 仅作独立概念探索线（不锁构图）。
7. **按需启用特效设计**：仅在明确涉及特效设计、改效或风格统一时启用特效模式路由（`Concept` / `Production` / `Hybrid` / `Style Match`），并遵守 UE Niagara 线条感美学。
8. **UE5 质感特效红线与陆隐招数基准**：气流/风压与主角全套招数统一执行[UE5 质感特效提示词蓝图](skills/tx-layout-atmosphere/references/ue-vfx-prompt-blueprint.md)（锚点核 + 菲涅尔曲面丝带/断裂气环 + 暗骨细丝 + 前景物理碎屑景深 + 物理打光四层解剖，`tight`/`full` 双档）；已批准基准与总锚点登记于 [.vfx/style-references.json](.vfx/style-references.json)。
9. **净图资产库与批量出图执行器**：单格净图参考统一先查 `asset_vault/vault.py resolve`（FRESH 直用、缺失/过期裁切入库、源图更新只报警不覆盖）；即梦 5.5 批量出图走 `batch_spec.json` + `skills/tx-layout-atmosphere/scripts/tx_batch_runner.py`（prepare→upload→render→qc-board→publish）。

---

## 出图与审核简表

出图前只定三件事（详见[出图与审核简表](skills/tx-layout-atmosphere/references/cinematic-look-standard.md)）：锁画面、锁连续性、按景别与 VFX 需要写清光照与焦点。具体用光与材质按场次和审片反馈调整，实际镜头图和素材不纳入本仓库。

## 技能清单（`skills/`，详表见 [TX_SKILLS_GUIDE.md](TX_SKILLS_GUIDE.md)）

> **2026-12-25 更新**：`tx-layout-atmosphere` 全面升级为 **V04 院线离线最终渲染新美学标准**（`AAI_Video/_lt` 底图优先、4 维参数化数值控制、景别景深标准、20 套氛围预设 `atmosphere-presets.json` 及 5 条长期硬护栏），并补齐视频重打光、达芬奇导览、资产同步与特效工作台全套技能。

| 技能目录 | 功能定位 |
| :--- | :--- |
| [tx-layout-atmosphere](skills/tx-layout-atmosphere/SKILL.md) | **AAI/Layout → 院线离线最终渲染 4K 出图主控**（内置 `aai-final-render-workflow.md`、`atmosphere-presets.json` 20 套氛围与景深标准、`tx_batch_runner.py`、PureRef `.pur` 交付） |
| [tx-cg-video-motion-prompt](skills/tx-cg-video-motion-prompt/SKILL.md) | **3D 写实 CG 深度驱动重打光视频提示词**（HappyWan / Wan 3.0，默认保原画，微粒/氛围先问后加，防绿网脱敏） |
| [pv-video-relight](skills/pv-video-relight/SKILL.md) | **深度视频 + 关键帧洗视频闭环**（本地 RTX 3090 深度提取、短镜自动封装回缩 25fps、HappyWan 1080p / Wan 3.0 出片与达芬奇回填） |
| [tx-review-render-router](skills/tx-review-render-router/SKILL.md) | **审核台单轮返修路由**（Codex / A2E / 即梦画布单轮返修） |
| [tx-vfx-director](skills/tx-vfx-director/SKILL.md) | **踏星交互式特效工作台 v2**（局部改效、分区影响/保护区绘制与分组渲染） |
| [vfx-shot-design](skills/vfx-shot-design/SKILL.md) | **镜头 AI 特效设计主技能**（Concept / Production / Hybrid / Style Match 与 UE 线条语言） |
| [tx-resolve-scene-guide](skills/tx-resolve-scene-guide/SKILL.md) | **达芬奇 SCENE GUIDE 导览轨更新与同步**（HUD 压制、青色范围标记与 Zynn 热重载） |
| [tx-art-image-sync](skills/tx-art-image-sync/SKILL.md) | **中影年年资产设计图增量同步**（查缺补齐本地 `Y:\TX\Assets`） |
| [creative-reference-search](skills/creative-reference-search/SKILL.md) | **跨来源创意参考搜索与抖音无水印入库**（交互候选板 + `TXREF` 归档） |
| [qimen-cinema-skill](skills/qimen-cinema-skill/SKILL.md) | **奇门影视摄影预设字典**（焦距/光圈/光比/双色温与反乱字规则本地零成本注入） |

---

## 仓库目录结构

```text
manju-image-guide/
├── README.md                          # 本指南（漫剧项目出图指南）
├── AGENTS.md                          # 项目级出图、特写/VFX 光照与特效路由总则
├── 踏星_创意出图提示词规范.md          # 按需求分配细节的创意与贴镜提示词写作规范
├── .vfx/
│   ├── project.json                   # 项目路径与路由配置
│   ├── examples.md                    # 典型调用示例与验收场景
│   └── style-references.json          # 风格参考登记表（含已批准特效基准）
├── asset_vault/                       # 单格净图资产库（vault.py + 索引；净图本体不入库）
├── web/
│   └── shot-review-v2/                # 踏星审核台 v2（本地审片服务、Antigravity Proxy 接入、多路线返修、.pur 导出）
└── skills/                            # 全部 4 个核心出图技能包
    ├── tx-layout-atmosphere/
    ├── tx-review-render-router/
    ├── vfx-shot-design/
    └── creative-reference-search/
```

---

## 快速使用

### 1. 安装或引入技能

- **通用 Agent Skills CLI**：
  ```bash
  npx skills add killenzhou/manju-image-guide
  ```
- **手动接入项目**：将 `skills/` 下的所需目录复制到项目 `.agents/skills/` 或用户全局技能目录，并参考根目录 [AGENTS.md](AGENTS.md) 与 [.vfx/project.json](.vfx/project.json) 映射你自己的项目素材路径。

### 2. 环境变量与路径映射

对于涉及本地资产根目录或管线客户端的工具脚本，可通过环境变量或命令行参数适配不同机器环境：

- `TX_VFX_GIF_LIBRARY`：本地特效 GIF 索引目录（用于 `tx-layout-atmosphere` 补充参考检索）
- `PUREREF_EXE`：PureRef 2.x 可执行文件路径（用于生成原生 `.pur` 参考板）
- `TX_AI_ROOT` / `TX_ASSETS_ROOT` / `TX_VAULT_DIR`：AI 工作区根、美术资产源根与净图库目录（`asset_vault/vault.py`、`tx_batch_runner.py` 与 `shot_delivery.py` 共用）
- `DREAMINA_CANVAS_BIN`：即梦画布官方 CLI 可执行文件（`tx_batch_runner.py` 与审核台即梦路线）
- `TX_AGY_PROXY_URL` / `TX_AGY_PROXY_KEY` / `TX_AGY_PLANNER_MODEL` / `TX_AGY_IMAGE_MODEL` / `TX_AGY_IMAGE_SIZE`：踏星审核台 Antigravity Tools API Proxy 默认配置（亦可在页面「代理」弹窗中保存）
- `TX_MIC_APP`：无线收音接收端目录（可选，用于审核台 iPhone 无线收音）
