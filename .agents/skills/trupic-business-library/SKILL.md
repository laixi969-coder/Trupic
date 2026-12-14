---
name: trupic-business-library
description: 为 TruPic 商家经营助理路由和执行“懂生意”的商业方法（今日待办、内容获客、空档补位、顾客决策、首购到二购、分段复盘、一句话生意诊断、活动算账与货盘组合、多轮跟进与聊天诊断、好评引导与差评灭火、复购唤醒与低尴尬老带新、微信群日常活跃、本地异业联盟引流、5 分钟活动复盘、行业生意日历、新人模拟对练、发布前检查），并衔接视觉与物料制作。用户描述经营卡点时自动路由，不让用户选择内部技能名。
---

# TruPic 经营方法库（商业大脑 Skill 体系）

与负责视觉与成片交付的 [创作方法库](../trupic-creative-library/SKILL.md) 区分，本目录承载 TruPic 的**商业诊断、算账护栏、成交推进、老客留存、社群与异业获客、节点蓄水、新人带教及轻量复盘方法**。

## 三层协作原则

1. **L1 诊断与路由**：
   - 当商家只说“生意不好/没单子/不知从哪下手”时，先由 **一句话生意诊断**（[trupic-business-diagnosis](../trupic-business-diagnosis/SKILL.md)）按「流量 → 转化 → 复购 → 利润」四环找卡点，再一键跳转对应经营 Skill。
   - 当商家已明确具体卡点时，直接从 [business_catalog.json](references/business_catalog.json) 选择唯一最匹配的经营方法。
2. **L2 经营策略与话术交付（每日咨询额度，零制作积分）**：
   - 严禁空泛 MBA 术语与 AI 套话（禁用「赋能、抓手、闭环、生态、维度、矩阵」等词）。
   - 每一次回答必须包含**下一秒能直接说、发、算账或演练的具体内容**。
   - **事实与数字锚定**：未由商家提供的价格、成本、毛利、赠品花费、转化人数、折扣、疗效、赔付和售后承诺一律不得编造；算账或复盘缺数时明确提示补报。
   - **合规与记忆底线**：全部输出经 L1/L2/L3 行业合规过滤；复盘提炼经验仅写入 `status='candidate'` 候选记忆，须商家一键确认后生效（TP-07）。
3. **L3 视觉与物料衔接（独立报价确认，积分结算）**：
   - 经营方法卡完成后，按商家勾选或点击的转制动作（海报、朋友圈配文、口播短片、桌牌、优惠券、X 展架等），自动带入已确认事实进入报价与制作流。

## 已接入的经营方法（24 项）

- **P0 · 今日经营待办与客户跟进**（[trupic-daily-todos](../trupic-daily-todos/SKILL.md)）
- **P0 · 内容获客与咨询承接**（[trupic-content-leads](../trupic-content-leads/SKILL.md)）
- **P0 · 淡时补客与预约补位**（[trupic-slot-fill](../trupic-slot-fill/SKILL.md)）
- **总路由 · 一句话生意诊断**（[trupic-business-diagnosis](../trupic-business-diagnosis/SKILL.md)）
- **P0 · 活动算账与货盘组合**（[trupic-offer-economics](../trupic-offer-economics/SKILL.md)）
- **P0 · 决策辅助、多轮跟进、自然升单与聊天诊断**（[trupic-sales-followup](../trupic-sales-followup/SKILL.md)）
- **P0 · 好评引导与差评/客诉灭火**（[trupic-reputation-rescue](../trupic-reputation-rescue/SKILL.md)）
- **P0 · 首购到二购、复购周期唤醒与低尴尬老带新**（[trupic-retention-referral](../trupic-retention-referral/SKILL.md)）
- **P1 · 客户微信群日常活跃与接龙变现**（[trupic-private-group-ops](../trupic-private-group-ops/SKILL.md)）
- **P0 · 咨询至二购分段复盘与候选记忆沉淀**（[trupic-campaign-postmortem](../trupic-campaign-postmortem/SKILL.md)）
- **P1 · 本地三公里与异业联盟引流**（[trupic-local-alliance](../trupic-local-alliance/SKILL.md)）
- **P2 · 行业生意日历与提前蓄水**（[trupic-seasonal-calendar](../trupic-seasonal-calendar/SKILL.md)）
- **P1 班前会与 P2 模拟顾客对练**（[trupic-staff-drill](../trupic-staff-drill/SKILL.md)）

## 第二批经营场景

新增十项方法。丢单分析和报价跟进沿用销售跟进，首用指导和老客分组沿用留存，班前会、找准客源、客诉回访和渠道算账分别沿用员工对练、异业联盟、口碑与活动复盘。各场景使用所属方法的运营开关。

- **P1 · 周目标与服务容量拆解**（[trupic-weekly-goal](../trupic-weekly-goal/SKILL.md)）
- **P1 · 门头实拍与进店检查**（[trupic-storefront](../trupic-storefront/SKILL.md)）
- **P1 · 团购页面检查与转化**（[trupic-deal-page](../trupic-deal-page/SKILL.md)）
- **P1 · 意向转预约与改期**（[trupic-appointment](../trupic-appointment/SKILL.md)）
- **P1 · 多人决策与试用计划**（[trupic-buying-group](../trupic-buying-group/SKILL.md)）
- **P1 · 按目标选活动与预算核对**（[trupic-campaign-choice](../trupic-campaign-choice/SKILL.md)）
- **P1 · 新品小批试卖**（[trupic-pilot](../trupic-pilot/SKILL.md)）
- **P1 · 团购券核销与履约**（[trupic-redemption](../trupic-redemption/SKILL.md)）
- **P1 · 尾货清理与正价保护**（[trupic-stock](../trupic-stock/SKILL.md)）
- **P1 · 交付验收与回款核对**（[trupic-collection](../trupic-collection/SKILL.md)）

## P3 · [发布前检查](../trupic-compliance-audit/SKILL.md)

`business_compliance_audit` 通过「顾客这么问」、已有配文或明确的检查请求触发。保留待查原文，标注建议修改和需核实的内容。打开空卡不计次，首次有效检查用一次咨询，同卡改写和复查不重复计次。检查卡不转制、不自动发布、不形成商家记忆。

运行时由 `server/business_skills.py` 加载并结合 `server/skill_library.py` 的后台启停与版本覆盖状态路由，运营后台可查看、启停和测试修订。
