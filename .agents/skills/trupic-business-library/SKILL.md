---
name: trupic-business-library
description: 为 TruPic 商家经营助理路由和执行“懂生意”的商业方法（活动算账与货盘组合、多轮跟进与聊天诊断、好评引导与差评灭火、复购唤醒与低尴尬老带新、微信群日常活跃、本地异业联盟引流、5 分钟活动复盘），并衔接视觉与物料制作。用户描述经营卡点时自动路由，不让用户选择内部技能名。
---

# TruPic 经营方法库（商业大脑 Skill 体系）

与负责视觉与成片交付的 [创作方法库](../trupic-creative-library/SKILL.md) 区分，本目录承载 TruPic 的**商业策略、算账护栏、成交推进、老客留存、社群与异业获客及轻量复盘方法**。

## 三层协作原则

1. **L1 诊断与路由**：根据商家身份（`store_owner` / `staff_sales` / `solo_advisor`）、所在行业、当前咨询模式（`sales_coach` / `playbook` / `screenshot_reply`）及具体提问，从 [business_catalog.json](references/business_catalog.json) 选择唯一最匹配的经营方法，不把无关方法混入回答。
2. **L2 经营策略与话术交付（每日咨询额度，零制作积分）**：
   - 严禁输出空泛的 MBA 术语与 AI 套话（禁用「赋能、抓手、闭环、生态、维度、矩阵」等词）。
   - 每一次回答必须包含**下一秒能直接说、发或算账用的具体内容**。
   - **事实与数字锚定**：未由商家提供的客单价、进价、毛利、赠品成本、转化人数、折扣、疗效、赔付和售后承诺一律不得编造；算账或复盘缺少关键数字时，明确列出需补报的 2–3 个数并给出透明公式。
   - **合规与记忆底线**：所有输出统一经过 L1/L2/L3 行业合规检查与医疗/金融禁词过滤；复盘提炼的经营经验仅作为 `candidate` 候选记忆，必须由商家确认后生效（TP-07）。
3. **L3 视觉与物料衔接（独立报价确认，积分结算）**：
   - 经营方法卡完成后，按商家勾选或点击的转制动作（海报、朋友圈配文、口播短片、桌牌、优惠券、X 展架等），自动把已确认的卖点、规则和活动条件带入现有制作与报价流，不擅自发起付费制作。

## 已接入的经营方法（7 项）

- **P0 · 活动算账与货盘组合**（[trupic-offer-economics](../trupic-offer-economics/SKILL.md)）：先算保本线、最大亏损上限和回本单量，再用「引流体验款 + 主力利润款 + 顺手连带款」搭盘子。
- **P0 · 多轮跟进、自然升单与聊天诊断**（[trupic-sales-followup](../trupic-sales-followup/SKILL.md)）：覆盖“再想想/已读不回”分节奏跟进、体验券转正价与连带升单、以及微信聊天截图卡点诊断。
- **P0 · 好评引导与差评/客诉灭火**（[trupic-reputation-rescue](../trupic-reputation-rescue/SKILL.md)）：覆盖真实差评/上菜慢/退卡纠纷的 4 步灭火与公开回复，以及结账/服务峰值时的自然邀好评。
- **P0 · 复购周期唤醒与低尴尬老带新**（[trupic-retention-referral](../trupic-retention-referral/SKILL.md)）：结合行业消耗周期唤醒沉睡老客，并在客户最满意的峰值时刻触发老带新，附带替老客写好的转发推荐语。
- **P1 · 客户微信群日常活跃与接龙变现**（[trupic-private-group-ops](../trupic-private-group-ops/SKILL.md)）：提供一周 3 节奏群运营安排（实拍破冰、限时接龙、口碑互动）+ 可一键复制的群接龙模板。
- **P1 · 5 分钟语音/文字活动复盘与记忆沉淀**（[trupic-campaign-postmortem](../trupic-campaign-postmortem/SKILL.md)）：按商家实数算转化率、单客成本与主卡点，给下轮保留/调整清单，并生成待确认的候选经验记忆。
- **P1 · 本地三公里与异业联盟引流**（[trupic-local-alliance](../trupic-local-alliance/SKILL.md)）：按行业推荐 3 类互补搭档，提供老板谈合作的现成开场白与联名券核销步骤。

## 储备中的 P2 经营方法（`reserve`）

`business_catalog.json` 中的储备条目（行业生意日历与提前蓄水、新人带教与模拟顾客对练）仅保存方法规划，尚未接入自动执行路由，不得自动触发。

运行时由 `server/business_skills.py` 加载并结合 `server/skill_library.py` 的后台启停与版本覆盖状态路由，运营后台可查看、启停和测试修订。
