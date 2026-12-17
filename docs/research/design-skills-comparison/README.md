# 冰抹茶拿铁 · 同图同文案首稿对照

四张图都使用[项目茶饮案例](../gallery-remix/README.md)里的同一张 [Pexels 实拍](https://www.pexels.com/photo/refreshing-layered-iced-matcha-latte-on-wooden-table-33493391/)。以下均为模型返回的 864 × 1152 原图，点击可放大。北岸咖啡与周五价均为测试文案。

| 模型 | 融合前 · 34d2260 | 融合后 · f3c412c |
| --- | --- | --- |
| Seedream 5.5 | [![融合前，深色背景与木桌](seedream-before.png)](seedream-before.png) | [![融合后，浅色背景与墨绿标题](seedream-after.png)](seedream-after.png) |
| Nano Banana 3 | [![融合前，价格在右下](banana-before.jpg)](banana-before.jpg) | [![融合后，品名与价格在左下](banana-after.jpg)](banana-after.jpg) |

**定稿**　北岸咖啡　｜　先别搅，看看这层绿　｜　冰抹茶拿铁　｜　¥18.90/杯　｜　仅限周五到店

## 看图结论

- Seedream 旧稿有暖光和木桌的现场感，但标题末字碰到杯口，底部冰块与抹茶粉也分散视线。新稿的墨绿标题、斜光、琥珀色杯脚呼应得更好，杯口留出了空间。品名字色偏灰，且与价格隔得远。
- Nano Banana 3 两张都保留了蓝色布景、竖纹玻璃和杯中的分层。旧稿将品名和售价分开，金额横跨杯脚边缘。新稿把品名、价格和条件对齐在左下，更方便扫读，但价格比旧稿小。
- 按原图对照五段定稿，四张都未见错字、缺字、增字或误价。RapidOCR 漏读 Seedream 旧稿的逗号和新稿的货币符号，放大后均可见。按可见字形判断，不区分等义符号的全半角编码。

## 对照条件

分别从两次提交运行 `skill_library.attach` 与 `prompt_agent.full_poster_prompt`。[旧指令](before.txt)与[新指令](after.txt)使用同一简报和定稿。新稿增加视觉层级、中文排版、审美定向和材质转译四段规则，去掉这四段后两份指令逐字一致。单一画幅未触发跨幅重排，未调用界面审查、分层排样、二次校字或返修。两模型均未提供固定随机种子选项，每组只取一张首稿，效果判断限于这次样本。

[实拍输入文件](https://images.pexels.com/photos/33493391/pexels-photo-33493391.jpeg?auto=compress&cs=tinysrgb&w=1080)的 SHA-256 为 `7ce1f619bf2a3313959c5a0e2d9d7e7df49be9985986e47fb697cffe3aa3d933`。在同一版本中，两个模型收到的指令和参考图均完全相同。

| Atlas Cloud 接口 | 输出参数 | 融合前 USD | 融合后 USD |
| --- | --- | ---: | ---: |
| `bytedance/seedream-v5.5/edit` | 864 × 1152，PNG | 0.0196000 | 0.0196000 |
| `google/nano-banana-3/reference-to-image` | 3:4，1K | 0.0208725 | 0.0285945 |

四个不同任务均返回 `completed` 和 `charged`，按任务回执的 `price` 相加为 0.088667 美元。仅本次测试指定模型，项目默认路由保持原样。
