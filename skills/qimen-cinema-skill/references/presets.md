# 奇门魔方 4 大垂类 Agent 预设字典（蒸馏版）

本文件收录从奇门魔方 `ArtEnhanceConfig`、`CinematographyEnhanceConfig`、`MovieDirectorEnhanceConfig`、`DirectorEnhanceConfig`、`MovieScriptEnhanceConfig`、`WriterEnhanceConfig` 提取的全部枚举与对应的本地提示词注入规则。

---

## 1. 美术风格预设（`ArtEnhanceConfig` · 8 种）

| 枚举值 | 中文定位 | 本地零成本注入规则（画风 / 材质 / 渲染约束） |
|---|---|---|
| `live_action` | 真人写实 | 真实摄影皮肤毛孔与织物纹理，自然物理光衰减，真实景深，去塑料感与过度磨皮 |
| `aaa_game_realistic` | 3A 游戏写实 | 次世代 PBR 材质，微观法线与粗糙度细节，体积雾与全局光照，强轮廓分离 |
| `guoman_3d` | 国漫 3D | 东方审美建模比例，精致发丝与丝绸次表面散射，仙侠/玄幻粒子氛围，通透高动态光效 |
| `2d_animation` | 2D 动画 | 清晰手绘线稿，赛璐珞或厚涂分层上色，动态残影与表现性光影色块 |
| `cartoon_3d` | 卡通 3D | 圆润夸张角色比例，干净柔和材质，温暖三点布光，鲜明角色剪影辨识度 |
| `stop_motion_clay` | 定格黏土 | 手工捏制指纹微瑕质感，微缩实景道具，硬边缘小光源，定格动画微跳帧韵律 |
| `flat_cartoon` | 扁平卡通 | 几何化色块与极简轮廓，低纹理噪声，强色彩对比与清晰图形构图 |
| `ink_guofeng` | 水墨国风 | 宣纸纤维肌理，焦浓重淡清墨韵晕染，大量留白构图，点缀朱砂/青绿/赭石低饱和国色 |

---

## 2. 摄影大师预设（`CinematographyEnhanceConfig` · 8 种）

| 枚举值 | 中文定位 | 本地零成本注入规则（光比 / 色温 / 镜头 / 反 AI 乱字） |
|---|---|---|
| `neo_noir` | 新黑色电影 | 低调照明 `8:1`，深邃暗部保留细节，冷蓝雨夜(`6500K`) vs 暖琥珀(`2700K`)双色温分离，湿地反光虚化，构图克制留负空间，**禁止无关店招与乱字** |
| `large_format_naturalism` | 大画幅自然主义 | 65mm/70mm 大画幅景深层次，柔和自然天光，克制低对比胶片过渡，宏大环境中的真实人物尺度 |
| `industrial_sci_fi` | 工业科幻 | 粗粝金属磨损质感，钠灯琥珀/青灰冷荧光，逆光烟雾体积光束，广角压迫感几何透视 |
| `gothic_fairy_tale` | 哥特童话 | 高反差侧逆光与幽暗边缘光，月光银蓝+暗红/墨绿点缀，对称舞台化构图，雾气与复古纹理 |
| `epic_fantasy_realism` | 史诗奇幻写实 | 真实材质与自然地貌承载宏大奇观，黄金时刻低角度长影，大气透视分层清晰 |
| `naturalistic_social_realism` | 写实社会现实 | 手持微晃纪实感，顶光/实用光源自然曝光，略褪色生活化色温，35mm/50mm 平视不炫技 |
| `graphic_noir` | 漫画黑色 | 极致明暗剪影切割，强几何阴影与局部高饱和单色点缀，锐利戏剧张力 |
| `technicolor_musical` | 特艺彩歌舞 | 饱满高饱和三色胶片色调，华丽均匀舞台布光，流畅横向/升降调度感 |

---

## 3. 导演叙事预设（`MovieDirectorEnhanceConfig` 8 种 & `DirectorEnhanceConfig` 10 种）

- **电影导演（8 种）**：`sci_fi`（科幻）、`animation`（动画）、`action`（动作）、`fantasy`（奇幻）、`epic`（史诗）、`thriller`（悬疑惊悚）、`drama`（剧情）、`oriental_myth`（东方神话）
- **短剧导演（10 种）**：`urban_satisfaction`（都市爽剧）、`costume_sweet_comedy`（古装甜宠喜剧）、`costume_satisfaction`（古装爽剧）、`anti_fraud`（反诈）、`female_growth`（大女主成长）、`suspense_thriller`（悬疑惊悚）、`compound_transmigration`（复合穿越）、`urban_sweet`（都市甜宠）、`rural_supernatural`（乡村志怪）、`family_revenge`（家庭复仇）

---

## 4. 编剧模式预设（`MovieScriptEnhanceConfig` 8 种 & `WriterEnhanceConfig` 8 种）

- **电影编剧（8 种）**：`action`、`comedy`、`romance`、`thriller`、`horror`、`sci_fi`、`crime`、`drama`
- **短剧编剧（8 种）**：`power_fantasy`（逆袭爽文）、`revenge`（复仇）、`sweet_romance`（甜宠）、`tragic_romance`（虐恋）、`family_melodrama`（家庭伦理）、`mystery`（悬疑）、`supernatural`（超自然）、`period_drama`（古装/年代）
