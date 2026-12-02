# 三个品牌主题的 3:4 海报对照

每个主题都从一张新生成的概念摄影和一句定稿出发。两版使用相同的参考图、文案、署名和图像工具。所有海报文字都由模型直接绘入画面。每张成图为 **1086 × 1448 像素**。

文案使用 TruPic 的 [hiccai-wenan](../../../.agents/skills/hiccai-wenan/SKILL.md)。原方案采用项目的 [商业海报](../../../.agents/skills/trupic-commercial-poster/SKILL.md) 和[视觉质感](../../../.agents/skills/trupic-visual-craft/SKILL.md)方法。新方案由 [hiccai-haibao 的固定版本](https://github.com/laixi969-coder/hiccai-haibao/blob/1d66aec908cc15d469c247259bfe2349d997e299/SKILL.md) 决定主体、动作、字位和配色。

| 主题与定稿 | TruPic 方案 | hiccai-haibao 方案 |
| --- | --- | --- |
| **重庆三步梯火锅**<br>上三步，烫一筷 | [![重庆三步梯火锅，TruPic 版](trupic/hotpot.webp)](trupic/hotpot.webp) | [![重庆三步梯火锅，hiccai-haibao 版](hiccai-haibao/hotpot.webp)](hiccai-haibao/hotpot.webp) |
| **李若桃酸奶**<br>酸奶，嚼着喝 | [![李若桃酸奶，TruPic 版](trupic/yogurt.webp)](trupic/yogurt.webp) | [![李若桃酸奶，hiccai-haibao 版](hiccai-haibao/yogurt.webp)](hiccai-haibao/yogurt.webp) |
| **Nike 球鞋搭马丁工装**<br>卷起裤脚，让鞋露脸 | [![Nike 球鞋搭马丁工装，TruPic 版](trupic/workwear.webp)](trupic/workwear.webp) | [![Nike 球鞋搭马丁工装，hiccai-haibao 版](hiccai-haibao/workwear.webp)](hiccai-haibao/workwear.webp) |

## 用在什么位置

- **重庆三步梯火锅**。新稿把米白大字错开一级，朱红和炭黑画出梯坎，店名有了图形记号，适合做门店主海报。原稿里整锅红油和毛肚占得更满，适合突出菜品。
- **李若桃酸奶**。新稿把青瓷勺放大到能看见糯米，顾客能看懂“嚼着喝”的理由。原稿保留整杯，适合放在点单页。选白糯米作为画面依据，取自品牌对产品的介绍。[品牌方简介](https://m.zhipin.com/companys/515dedd5203d625603d739i_F1s~.html)
- **Nike 球鞋搭马丁工装**。按日常穿搭概念处理。新稿让黄色标题条的折角碰到手指和裤边，视线顺势落在鞋侧标上。要展示靛蓝裤料和米白鞋面的颜色，可以用原稿。

## 在原标题下补充文案

| 原稿 | 补在标题下的亮点 | 行动文案 |
| --- | --- | --- |
| 重庆三步梯火锅 · 上三步，烫一筷 | 毛肚从九宫格里夹起来，边上还挂着红油。 | 第一片毛肚归谁？约上那位手快的，来三步梯见。 |
| 李若桃酸奶 · 酸奶，嚼着喝 | 勺里看得见一粒粒白糯米。 | 来店里舀一勺，试试第一口能嚼到几粒米。 |
| Nike 球鞋搭马丁工装 · 卷起裤脚，让鞋露脸 | 靛蓝工装裤搭米白球鞋。 | 对镜卷一折，再卷一折。鞋侧刚好露出来的那折就留着。 |

有确认售价时，把金额、计价单位和适用条件放在一起，接在亮点和行动句之间。这三份品牌简报没有提供售价。

## 做同款

打开对应主题的输入图，把它与所选版本的完整制图提示词一起交给支持参考图的图像模型。火锅新稿另有一次模型校字，使用第一稿作为校样输入。复做会受到模型与随机采样的影响。三组实际使用的文字、底图指令和每一步的输入文件均已保存。[同款提示词与流程](prompts.md)

## 交付校验

逐张核对画幅、标题、品牌署名和商品动作，并在缩略图上检查阅读顺序。火锅新稿经过一次模型校字，放松了标题字距。两套文字识别各自读出了火锅终稿的标题或店名，放大图像复核了整句及落款。酸奶与穿搭两组的两版均读到了完整文案。仓库中的 WebP 均已与相应 PNG 逐像素核对。

新增的纯模型稿和两种已有方案可以逐品牌并排查看。[三种方式的九张实稿](model-only/README.md)
