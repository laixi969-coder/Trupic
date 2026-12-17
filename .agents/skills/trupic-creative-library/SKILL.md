---
name: trupic-creative-library
description: 为 Trupic 商家创作选择海报、商品图、广告、社交与视频方法；维护后台技能储备和执行状态。用户表达业务目标时选择相关方法，不让用户选择内部技能名称。
---

# Trupic 创作方法库

先确定商家的交付目标与已有素材，再从 [catalog.json](references/catalog.json) 读取匹配条目。只将该条目的输入、执行指导、验收规则与限制带入任务，不把全部技能一起注入创作。

明确要求单点精修、字阶校样、跨幅重排、审美定向、材质转译、界面状态审查或可编辑文字层时，按[设计校样](references/design/README.md)选用[对应方法](references/design/methods.json)。界面审查交付状态表与验收步骤，文字层排样交付 JSON 和 SVG。两者均不发起付费生成。

`workflow` 表示已接入本地素材包；`integrated` 表示方法已进入现有单图或短片策划；`reserve` 仅保存方法，尚无完整执行路径。储备条目不能自动标成可生成或直接提交收费任务。选择媒介由用户目标决定，不因发现视频技能而把图片任务变成视频。

每个条目的 `source` 记录参考入口和观察日期。这些是 Trupic 编写的本地适配方法，未取得 Lovart 内部定义，不是原版技能包。没有拷贝示例图片、私人项目或作者未公开的提示词。不调用 Lovart API。

海报任务使用 [海报设计](../trupic-poster-design/SKILL.md)，由[视觉排版](../trupic-visual-layout/SKILL.md)综合定稿、商品保护区、字阶与风格决定改法，商品保真与排版执行规则使用 [商业海报](../trupic-commercial-poster/SKILL.md)。列表套图用 ecommerce_listing，详情长页用 detail_page，品牌规范、应用卡和横幅用 brand。其他业务按目录中的交付规格和适用范围选择。

安排商品布光、电商套图、品牌系列或广告海报时，使用商业视觉制作 Skill。它按交付物选择选稿、取景及验收要求，再按媒介、简报和商家标注选取课例。白底图、列表主图和品牌规范卡按各自的交付规格制作。适用的布光与原图特写也控制分层排版器。[商业视觉制作](../trupic-commercial-visuals/SKILL.md) · [课例索引](../trupic-commercial-visuals/references/cases.json) · [学习手册与实测](../../../docs/research/super-i-commercial-visuals.md)

文案和画面共用商品事实、目标受众、核心命题及版式约束。文案为画面保留可读空间，画面反馈标题长度与遮挡问题。价格、规格和限定条件不参与创意改写。视频增加统一的镜头编号、时间、画面动作、字幕与声音指令。

商家给顾客讲知识时，从已选内容取问题、核心事实与适用条件，严禁做成生硬的信息文字图、要点列表卡或数据图表，统一采用 5 种带故事情节的画面玩法：剧情科普单图（1 幕完整生活故事瞬间 + 极简点题句）、四格小故事（起承转合人物互动漫画 + 6–12 字气泡）、3张连环故事图（起因→转折→结局 3 张连贯 3:4 故事图）、反差对比剧情图（踩坑 vs 懂行上下分屏生活反差）、门店对话小剧场（门店互动小剧场 + 极简双人气泡）；默认全部走明亮干净的手绘漫画风，也支持切换清新生活感 / 干净胶片感，所有画风严格要求环境整洁卫生、人物清爽体面、严禁破损脏旧。

优化 AI 出图质感、系列教程字清、海报风格探索（日式留白 / 艺术概念视觉）、建筑店铺摄影再设计以及科普数据逻辑时，按需求自动路由 [视觉质感方法](../trupic-visual-craft/SKILL.md)（含 [方法索引](../trupic-visual-craft/references/craft_methods.json)）。

商家选择科普动画时，把同一份定稿拆成带起止时间的镜头，逐笔画出解释对象，留出读字幕的时间。报价确认后，本地渲染并交付配乐 MP4、SRT 和含 SVG 字层的 Motion Canvas 工程。[Motion Canvas 动画时序](https://motioncanvas.io/docs/flow/) · [MoneyPrinterTurbo 视频流程](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/app/services/task.py)

运行时由 `server/skill_library.py` 选择并保存条目版本、阶段指令与验收条件。商家在作品的优化指令中可核对本次取景参考的名称及来源。运营后台展示技能版本和适用范围。
