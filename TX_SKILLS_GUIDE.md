# 《踏星》AI 影视制作全套技能说明书（2026-12-25 打包版）

本说明涵盖《踏星》项目从**资产同步 → 单帧院线级出图 → 审核返修 → 特效设计与参考板 → 本地深度提取与 HappyWan 1080p 重打光视频 → 达芬奇时间线导览与回填**的完整端到端 AI 技能体系。

---

## 一、全管线协作关系总览

```text
[中影年年资产同步] tx-art-image-sync
         │
         ▼
[净图入库 asset_vault] + [创意/特效参考] creative-reference-search
         │
         ▼
[单帧 4K 出图主控] tx-layout-atmosphere（★已升级 V04 新美学标准 + 奇门摄影 qimen-cinema-skill）
    ├── 特效镜头增补：vfx-shot-design / tx-vfx-director
    └── 审核台单轮返修：tx-review-render-router
         │
         ▼
[深度驱动洗视频] pv-video-relight + tx-cg-video-motion-prompt（RTX 3090 深度 + HappyWan 1080p）
         │
         ▼
[达芬奇工程同步] tx-resolve-scene-guide（SCENE GUIDE 导览轨 / 标记 / Zynn 热重载）
```

---

## 二、打包包含的全部 10 个技能明细

### 1. `tx-layout-atmosphere`（核心主力 · ★本次已全面升级新美学控制）
- **定位**：《踏星》单帧 4K（`3840px` 宽，21:9 无黑边）院线级离线最终渲染出图、同镜头精修，以及按镜号/剧情输出动态特效参考（GIF + 原生 PureRef `.pur` + 原片秒段）。
- **本次核心升级（V04 新美学标准）**：
  - **底图升级**：优先采用准确的 `AAI_Video` 组装预览或 `_lt` 灯光版帧，禁止 `100%锁定` 与 `UE5` 词条，重构为离线路径追踪最终渲染（Path-Traced Final Render）。
  - **双参考分离**：`asset_vault` Shading 净图只借结构，叠加 `VFX/FinalRender_Lookdev:fabric_skin` / `metal_armor` 切块锁死真实毛孔、织物磨损与金属划痕。
  - **参数化美学控制**（`references/atmosphere-presets.json`）：
    - **4 维数值档位（低/中/高，默认全 `mid` = `V04` 通量基准）**：`stylization`（风格化）、`richness`（浓郁度）、`haze_density`（烟雾浓度）、`dof_depth`（景深虚化）。
    - **景别 → 景深映射表**（`ELS/LS`, `WS`, `MS`, `OTS`, `MCU`, `CU`, `ECU/Macro`）。
    - **20 套全场景/全情绪氛围预设**：`dusk_storm`、`dawn_morning`、`outdoor_sunrise`、`golden_sunset`、`red_sky_apocalypse`、`orange_atmosphere`、`night_clear`、`night_overcast`、`combat_intense`、`memory_flashback`、`lonely_cold`、`rain_storm`、`snow_fall`、`fog_mist`、`smog_haze`、`sandstorm_dust`、`space_void`、`starry_night`、`interior_cinematic`、`interior_dark`。
  - **五条长期硬护栏**（`references/aai-final-render-workflow.md`）：
    1. 动态环境氛围（烟雾/灰烬/风沙/落叶/雨雪/打雷）**先问后加**；
    2. 本地资产/设计图**按需回查**（用户指出不对或缺发时触发）；
    3. 打斗及战后衔接戏延续**受妆与战损**；
    4. 底图人物无发/缺发**必补发且双看设定图+Shading 图**；
    5. **脸型五官、景别边界与环境结构一致性强锁**（禁换脸/推拉景别/增删门窗屏幕灯带与怪兽复眼肢体）。
- **核心脚本**：`scripts/tx_batch_runner.py`（`prepare` → `upload` → `render` → `qc-board` → `publish`）、`scripts/shot_delivery.py`、`scripts/build_vfx_pur.py`。

### 2. `tx-cg-video-motion-prompt`
- **定位**：面向《踏星》3D 写实 CG 深度驱动重打光视频（`HappyWan` / `Wan 3.0`）的视频提示词规范技能。
- **核心规则**：
  - 首句前 20% 权重锁死「全彩 3D 离线写实 CG 成片（严禁灰度/深度图）」+「`@视频1` 仅作纯几何与运镜引导」；
  - 默认**关闭**发丝动力、衣摆布料飘动与定向强风，避免篡改原动画；
  - 场景微粒、薄烟与光影呼吸须**先按镜列表分析 → 经用户确认后再写入**；
  - 内置防绿网脱敏词表与末尾洁净锁（`满幅 21:9 无黑边，无字幕，无水印，无背景音乐`）。

### 3. `pv-video-relight`
- **定位**：AI 影视/PV 镜头重打光与洗视频端到端闭环技能。
- **核心能力**：
  - 集成年轮 CLI（`nianlun-canvas`，自动拉官方无水印原片 `getOriginAsset`）与本地 RTX 3090 `Video-Depth-Anything-Large` 深度提取（`pv_relight/pipeline_v1`）；
  - 短镜（`< 2s`）自动 `retime_slowmo` / `tail_pad_trim` 封装并在出片后 `conform` 精确回缩至 `25fps` 原片帧数；
  - 支持定板模型梯队：`HappyWan 1080p`（首选）→ `Wan 3.0 1080p` → `MiniMax H3 2K` / `可灵 4.0 4K`；支持无损回填 DaVinci Resolve。

### 4. `tx-review-render-router`
- **定位**：《踏星》审核台单轮返修路由技能。
- **核心能力**：读取审核台 `feedback.json`、文字意见、圈画批注与确认语音，按指定底图与参考图在 Codex 原生 / A2E API / 即梦官方画布间做单轮返修，不重搜全库、不自动循环抽图。

### 5. `tx-vfx-director`
- **定位**：《踏星》VFX Director v2 交互式特效工作台技能。
- **核心能力**：面向复杂局部改效、多人不同特效、场景分区、环形气流、刀光拖尾与特效包装，打开可视化编辑器绘制影响区/保护区/流向/发射点并管理分组参考图与渲染计划。

### 6. `vfx-shot-design`
- **定位**：影视镜头 AI 特效设计、局部改效、UE/Houdini 落地参考与风格统一技能。
- **核心能力**：按意图路由 `Concept` / `Production` / `Hybrid` / `Style Match` 四种模式，配合《踏星》`LuYin_MasterV3` 质感红线与 UE Niagara Ribbon/Mesh 线条语言落地。

### 7. `tx-resolve-scene-guide`
- **定位**：DaVinci Resolve 工程（`全部分镜helayout` / `TXfianl`）单集 `SCENE GUIDE` 导览轨更新与同步技能。
- **核心能力**：自动 `.drp` 备份与 `baseline.json` 留档、压制 `1920×224` 底部 HUD 导览卡、同步青色范围标记（Cyan Range Markers）、真机实帧复核，并自动刷新 `ep{N:03d}_manifest.json` 热重载 Zynn 插件（端口 `8792`）。

### 8. `tx-art-image-sync`
- **定位**：从中影年年（Nteam/Zynn，项目 ID: 8）核对《踏星》资产记录并增量补齐 `Y:\TX\Assets` 美术设计图。
- **核心能力**：直接覆盖本地旧图、不留冗余旧图副本，保障 `asset_vault` 源库最新。

### 9. `creative-reference-search`
- **定位**：跨来源创意与动态特效参考检索技能。
- **核心能力**：支持按剧情/提示词检索特效、灯光氛围、场景与排版参考，内置抖音无水印成片下载入库（`reference.py douyin-save`，自动生成 `clip.mp4` / `preview.gif` / 关键帧存至 `Y:\TX\参考资料\镜头参考库\`）。

### 10. `qimen-cinema-skill`
- **定位**：奇门影视工业化摄影/美术/导演垂类预设字典（零积分本地注入）+ `qimen` CLI 路由。
- **核心作用**：为 `tx-layout-atmosphere` 提供 `industrial_sci_fi`、`large_format_naturalism`、`neo_noir`、`gothic_fairy_tale`、`epic_fantasy_realism` 等摄影大师光比、双色温、焦距光圈与反 AI 乱字规则。

---

## 三、关联基础协同技能（全局环境已有，未重复打入主包）
- 电影布光与色彩协同：`wuxin-film-skill`、`cinematic-lighting-techniques`、`cinematography-three-point-lighting`、`color-expert`、`doudou-color`
- 达芬奇通用剪辑：`davinci-resolve-editor`、`davinci-autoedit-agent`
- PureRef 拼板：`pureref-generator`
- 云端通道 CLI：`nianlun-canvas`、`a2e-cli`、`dreamina-cli`

---

## 四、安装与恢复说明
1. **解压部署**：
   - 将压缩包内 `skills/` 下的项目技能复制到工作区 `<workspace>\.agents\skills\`（全局共用技能可同步至 `%USERPROFILE%\.agents\skills\` 与 `%USERPROFILE%\.gemini\config\skills\`）。
2. **本次旧版备份位置**：
   - 升级前的全部 3 份旧版 `tx-layout-atmosphere` 已无损备份至：`Y:\TX\AI\backups\tx-layout-atmosphere_backup_20261225\`，随时可一键回滚。
