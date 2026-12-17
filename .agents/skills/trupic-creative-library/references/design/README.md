# 设计校样

按[方法清单](methods.json)中的媒介和意图选用。来自 TruPic-Design-Skills 的每个 ID 只对应一条规则。通用版提供交付标准，TruPic 版提供阶段和匹配词。后台按归属技能展示和停用，拒绝重复上传同 ID。无需导入 LuminaFlow 文件。

| 方法 | 归属 | 保留的增量 |
| --- | --- | --- |
| 01 视觉层级与单点精修 | aesthetic-upgrade | 区分期望与推测的视线路径，只改一处，列出保持项和缩略图验收条件 |
| 02 中文排版与字阶校样 | poster_design、layout-grid | 最窄版减去两边边距、价格栏和间隙，实测字宽，按文字角色给断行与字阶 |
| 03 网格间距与跨幅重排 | poster_design、layout-grid | 反算列宽，跨列加回内部沟宽，逐幅给出文字和主体区域 |
| 04 审美定向三视角 | aesthetic-upgrade | 比较结构秩序、情绪色彩、东方留白，选一个方向。用户已选时直接深化 |
| 05 视觉规范与材质转译 | trupic-commercial-visuals | 约束色彩角色、光向与材质范围，核对主稿和缩略图 |
| 06 界面质感与状态审查 | interface_states | 独立文案方法。按一条主路径给出六态表、失败恢复、焦点、减少动态和键盘及窄屏验收 |
| 07 可编辑文字层排样 | poster_design、layout-grid | 按原文和禁入框排单行文字，交付可编辑 SVG 与图层 JSON |

## 选择和交付

- 商家可在对话直接提问或从「设计校样」改写示例。仅在明确要求时匹配，跳过否定指令、引号内标题与原文。六项海报方法依赖 `poster_design`。正常海报制作按命中项附加画面指导和验收规则，保留原报价确认流程。专门的状态审查和文字层排样走咨询。
- 状态审查可附一张当前界面的截图。写明入口、目标和已有约束，例如「界面状态审查，从画布批量导出照片，等待期间可取消，失败后保留选择」。静态图只支持可见观察。连续点击、取消、撤销和实际保存行为需另行操作验证。
- 文字层示例为 `可编辑文字层，1080×1440，禁入框[520,380,500,820]，原文：["北岸咖啡","冰拿铁","¥28"]`。原文放最后，空格敏感时使用字符串数组。禁入框为左、上、宽、高，使用源图像素，多个框用嵌套数组。纯色背景，底图另备。换字体后需按成品尺寸检查。
- 图层文件包含 `width`、`height`、`background`、`avoid` 和 `layers`。各层按阅读顺序保存 `text,x,y,w,size,color`，左上角为原点。最多 24 层，逐行预留 1.2 倍字号的高度和至少 5% 的估算宽度余量。行文拼接须与原文逐字相同。服务端使用 Node.js 18+ 从标准输入校验，失败不交付文件。

## 复验

在项目根目录运行。离线校验使用新输出文件名，第三个文件为逐条原文的 JSON 数组。

```sh
.venv/bin/python -m unittest discover -s tests -p test_design_methods.py
node .agents/skills/trupic-creative-library/references/design/proof.cjs layers.json new.svg copy.json
```

本机模型复验使用项目的 llama-server 和 Qwen3-VL-2B-Instruct 权重。第一条在独立终端运行。第二条仅允许本机无密钥且没有备用路由的服务，单轮上限为四次文本和一次读图。省略 `--screen` 和路径可跳过读图。报告与样张写入 `.trupic/proofs/design-*/`，测试库临时创建。

```sh
TRUPIC_LOCAL_VISION_PORT=17395 npm run vision:serve
.venv/bin/python scripts/proof-design.py --port 17395 --screen 经营待办表单.png
```

## 来源

根据交接包和公开方法适配。[OJO Design Skills](https://github.com/touchine-ojo/OJO-Design-Skills/tree/3ef911afdc605395a9d74b39eacd0298b70960f9/skills) 与 [Owl-Listener designer-skills](https://github.com/Owl-Listener/designer-skills/tree/42241ae6e1f74a536a731923b4ea3ec24a3a6a43) 的 MIT 声明分别见 [OJO](OJO-LICENSE.txt) 和 [Owl-Listener](Owl-Listener-LICENSE.txt)。[校验器](proof.cjs)保留原包文件模式，并增加标准输入模式。
