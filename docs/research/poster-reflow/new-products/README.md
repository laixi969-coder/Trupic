# 跨品类新品一键出稿实测（不选模板、不锁标题）

验证 TruPic 满版商业杂志蓝图自动路由（`autoBlueprint`）联动 `hiccai-wenan` 现代极简文案、模型整图出稿与多尺度 OCR / 视觉复核在非茶饮品类上的泛化表现。

## 1. 雪松琥珀木质香水（美妆香氛 · 一次通过）

[商品原图](perfume-source.jpg) → [一键出稿成品](perfume-poster.png)

- **自然语言需求**：`给这瓶雪松琥珀木质调香水做一张新品海报，突出温暖沉静的雪松与琥珀尾调，高级杂志感。`
- **自动路由蓝图**：`industry-beauty`（满版光影奢品 KV）
- **`hiccai-wenan` 自动候选**：
  1. 「静得发烫」 / `雪松与琥珀的木质余温`（选用）
  2. 「晚风落地」 / `沉静雪松 温暖琥珀尾调`
  3. 「慢一点沉」 / `木质调的琥珀色温度`
- **结果**：**一次通过**（1080 × 1440，86.3s）。满版暖杏洞石与自然花影光斑，顶部居中 `CEDAR & AMBER` 1px 杂志眉标，右侧竖排雕塑感大宋体「静得发烫」与克制副标，空白棉纸酒标与瓶身完全忠实原图、零虚构商标。

## 2. 钛金属降噪头戴耳机（数码硬件 · 画面通过 / OCR 精准拦截错字）

[商品原图](headphones-source.jpg) → [模型出图](headphones-poster.png)

- **自然语言需求**：`给这款钛金属头戴式主动降噪耳机做一张新品海报，突出48dB深度降噪与60小时续航的沉浸静谧感。`
- **自动路由蓝图**：`industry-commerce`（满版暗调旗舰数码 KV）
- **`hiccai-wenan` 自动候选**：
  1. 「只剩心跳」 / `48dB降噪深度 · 60h超长续航`（选用）
  2. 「把世界关掉」 / `48dB 深度降噪 · 60小时续航`
  3. 「静得有点吵」 / `钛金属机身 · 60小时沉浸`
- **结果**：Qwen Vision 视觉复核通过（钛金属耳罩、按键、皮革头梁完全忠实原图，左上角 `PURE FOCUS` 1px 细线与深空暗调棚拍构图完成度高）；但图像模型将定稿「**只**剩心跳」误写为「**仅**剩心跳」，被 OCR 读字核对精准拦截。

## 3. 重庆牛油老火锅（餐饮晚市 · 一次通过）

[商品原图](hotpot-source.jpg) → [一键出稿成品](hotpot-poster.png)

- **自然语言需求**：`给这家重庆牛油老火锅做一张晚市新品宣传海报，突出纯正牛油红锅、现切肥牛与脆爽毛肚的热辣烟火气，周五晚市约朋友开涮。`
- **自动路由蓝图**：`product`（满版商业单品主视觉）
- **`hiccai-wenan` 自动候选**：
  1. 「周五开涮」 / `重庆牛油老火锅 · 现切肥牛与脆爽毛肚`（选用）
  2. 「热辣入局」 / `纯正牛油底料 · 一口回到重庆街头`
- **结果**：**一次通过**（1080 × 1440，88.3s）。红油锅底、现切雪花肥牛、毛肚与蘸料碗 100% 忠实原图，顶部 `FRIDAY NIGHT` 细线眉标与暖金粗黑「周五开涮」层级分明。

## 4. 24小时便利店鲜食套餐（零售社区 · 一次通过）

[商品原图](convenience-source.jpg) → [一键出稿成品](convenience-poster.png)

- **自然语言需求**：`给这家24小时社区便利店做一张早午鲜食海报，突出热乎关东煮、现做三明治和冰美式随手带走的松弛日常感。`
- **自动路由蓝图**：`product`（满版商业单品主视觉）
- **`hiccai-wenan` 自动候选**：
  1. 「醒着就好」（选用）
  2. 「顺手带」
  3. 「别急」
- **结果**：**一次通过**（1080 × 1440，84.4s）。晨光斜照、关东煮热气、三明治与冰美式 100% 忠实原图、零虚构商标，顶部 1px 细线 + `MORNING WAKE` 眉标配奶油纸感大字「醒着就好」。

## 已接入 TruPic 内置素材

上述 4 组一键出稿成图与素图已同步接入 TruPic 网页版、小程序网页预览与微信原生小程序：

- 封面图与蓝图参考：`public/designs/industry-beauty.webp`、`public/designs/industry-commerce.webp`、`public/designs/industry-retail.webp`、`public/designs/food-motion.webp`
- 灵感库素图底座：`server/scenes/gallery/industry-beauty.webp`、`server/scenes/gallery/industry-commerce.webp`、`server/scenes/gallery/industry-retail.webp`、`server/scenes/gallery/style-food-motion.webp`
- 微信原生小程序本地样张：`miniprogram/images/beauty.jpg`、`miniprogram/images/commerce.jpg`、`miniprogram/images/retail.jpg`
