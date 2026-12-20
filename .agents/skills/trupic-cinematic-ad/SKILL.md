---
name: trupic-cinematic-ad
description: 为 TruPic 商品短片注入商业广告大片级镜头语言：真 3D 环绕运镜、液体流动微距、商业扫光、热气烟火与奢品棚拍光影；同步驱动云端首帧图生视频（I2V）与本地光学扫光/亚像素运镜，并锁定末镜商品原图与价格不变量。
---

# 商业广告大片导演（Cinematic Product Ad）

本技能综合三组开源商业影视与 AI 视频导演方法，并按 TruPic 门店商品保真边界完成本地可执行适配：

- **5 段式商业微距与反塑料感纪律**：适配自 `jnMetaCode/ai-shortfilm-prompts`（MIT：`product-commercial.zh.md`、`food-asmr.zh.md`、`car-commercial.zh.md`、`camera-move-library.zh.md`）。
- **商品图生视频（I2V）商业广告运镜与扫光配方**：适配自 `AtlasCloudAI/atlas-cloud-skills`（`product-render-to-ad.md`、`seedance-2-5-skill/references/cinematography.zh-CN.md`）。
- **商品不变量与镜头分工规范**：沿用项目内 `integrations/openmontage/skills/creative/commercial-product-video.md` 与 `video-gen-prompting.md`。

## 核心原则（拒绝 PPT 感与塑料感 CG）

1. **只写可见物理事件，不写空泛形容词**：用“一道宽光带沿瓶身左向右平滑扫过，折射出玻璃边缘高光”替代“高端大气电影感”。
2. **一镜一主导运镜**：每个镜头只指定一个主导运镜（缓慢推近 / 15°–25° 平稳环绕 / 低角探针微距 / 水平掠过），严禁同时叠加旋转+急推+摇镜导致包装崩坏。
3. **不变量锁定 + 末镜原图定版**：
   - 首帧 I2V 提示词必须显式锁定商品轮廓、配色、包装版式与盖口状态，禁止模型生成画面文字、水印或扭曲商标。
   - **前段镜头**展现真 3D 运镜 / 液体流动 / 扫光 / 热气烟火；**末镜定版（Packshot）**始终切回商家原始高清商品图与精确价格/活动条款，保证下单信息 100% 清晰无变形。
4. **双轨可达**：
   - 服务端配置了云端视频连接（火山方舟 Seedance / 阿里云百炼 Wan / Atlas Cloud Seedance・Kling）且有商品图时，自动走**首帧商品图生视频（I2V）**生成真物理光影与运镜。
   - 无云端视频连接或本地模式时，自动使用**浮点亚像素 2.5D 视差运镜 + 物理感斜向扫光（Light Sweep）+ 镜头间平滑叠化 + BT.709 色彩还原**，消除 1px 抖动与偏色。

## 五套商业大片配方

详见 [references/cinema_presets.json](references/cinema_presets.json)：

1. `light_sweep`（商业扫光·材质高光）：宽光带掠过金属/玻璃/釉面，适合饮品杯身、美妆瓶、数码、腕表、礼盒。
2. `liquid_flow`（液体流动·清透感官）：100mm 微距自然窗光 + 液体倾倒/挂壁水珠/冰块涟漪，适合茶饮、咖啡、酒水、护肤精华。
3. `orbit_hero`（真 3D 环绕·立体主视觉）：15°–25° 克制弧线环绕 + 低角抬升揭示轮廓，适合新品发布、家电、潮玩、包装礼盒。
4. `sensory_steam`（热气烟火·美食微距）：探针微距 + 低斜暖窗光 + 真实升腾蒸汽/油脂微光，适合火锅、烘焙、餐饮熟食。
5. `studio_minimal`（奢品棚拍·克制扫影）：暗调石材/深胡桃木台面 + 浅景深散景 + 缓慢移焦与光影呼吸，适合茶叶、香水、工艺品。
