# 搭两把手（TruPic）隐私与数据说明

生效日期：2026 年 12 月 19 日

本说明适用于搭两把手（TruPic）网页版、微信小程序及其运营后台所处理的数据，涵盖商家工作空间、商品素材与 AI 创作服务，以及独立的 Pinterest 参考连接。

## 一、我们收集与保存的信息

1. **账号与工作空间信息**：商家主动注册的登录名、加盐哈希后的密码（不存明文）、店铺资料（店名、行业、主营商品、客群、所在城市、品牌语气）以及自定义品牌字体。
2. **上传素材与创作记录**：商家主动上传的商品实拍图、视频参考、实拍片段、语音口述输入、对话记录、生成的海报/文案/宣传短片及多版本修订记录。
3. **积分与订单记录**：充值订单金额、套餐状态、积分流水、优惠券核销与渠道来源。支付环节由外部收款桥完成，本系统**不采集、不存储**银行卡号、CVV 或支付密码。
4. **安全与运行日志**：登录失败计数、限流记录、操作审计日志（如改密、退出全部设备、后台角色与积分调整）。审计日志不记录明文密码或接口密钥。
5. **向开发者吐槽**　提交时保存反馈内容、问题分类、选填的联系方式、行业、版本、来源端、时间和工作空间标识，用来处理意见、识别重复提交和统计高频问题。选图后可先预览、删除，提交时才上传，最多 9 张。服务器重新编码图片并去掉原文件附带的元数据。按住说话后，录音会发给本服务转为可编辑的文字，原录音不随反馈保存。请先遮挡截图中的敏感信息，勿填写密码或顾客隐私。

   从出品旁点「不满意」会预选当前结果，提交前可改为「不关联」。关联时开发者能看到所选成品或助理回复、相应版本或页码及已记录的模型、技能信息。不会自动附带整段聊天或原始素材库。只有提交反馈的工作空间和后台超级管理员能查看反馈附件。超级管理员可按用户主动提供的联系方式跟进，也可在「我的反馈」中回复。未注册用户请保留当前工作空间，以便查看进度。

6. **今日安排与经营结果**　为同步进度和改进建议，按工作空间记录当天首次载入今日安排的时间、经营身份、行业与商品组合的摘要、所选事项、完成时间以及你主动填写的结果。待办和计划通过记录编号关联。最近 7 天的反馈可用于推荐下一件事。可撤销完成或更正反馈。办事日报仅汇总商家数、件数、耗时、回访和反馈分类，不展示待办正文或顾客对话。系统不会因此向顾客发送消息。

使用「传聊天截图，帮我回」时，请先在本机裁剪或遮挡头像、姓名、电话、地址及无关消息。确认发送后，处理过的图会上传到素材库并供所配置的视觉模型分析。输入框草稿不会随截图发送。请逐项核对图片，系统不会自动识别并遮挡全部个人信息。也可取消上传，仅输入必要的顾客原话。普通咨询可使用相关店铺记忆和近期对话。

## 二、第三方处理与传输

1. **云端 AI 模型供应商**：在生成文案、海报、视觉质检、语音朗读或视频首帧动态时，系统会将当前任务所需的商品描述与对应素材发送给管理员配置的云端模型服务商（如阿里百炼、Atlas Cloud、火山引擎、MiniMax 等）完成推理。请勿在商品描述或素材中录入患者病历、身份证号或非必要的个人敏感隐私信息。
2. **对象存储（可选）**：当部署环境配置了腾讯云 COS 私有桶时，商家素材与成品会镜像备份至私有存储桶，访问受服务端鉴权控制。
3. **支付收款桥（可选）**：收款桥按订单号核对商品、金额和支付状态。系统验证回调签名，开启主动查单后也验证查询结果，保留核对和异常处理记录。

## 三、数据保留、安全与删除

- **会话与密码控制**：商家可在“商家账号”随时修改密码、退出当前会话或一键“退出全部设备”（服务端递增会话版本，立即撤销所有旧端登录态）；忘记密码时可通过客服或管理员签发 30 分钟有效的一次性重置码重新设密。
- **作品与临时数据清理**：商家可在页面删除作品（支持短暂撤销）；启用维护任务后只清理过期安全记录，不会因访客未绑定或长期未下单自动删除工作室。
- **备份与密钥安全**：启用整店备份任务后，备份包含业务数据、作品、上传素材和配置，每次在隔离目录验证恢复。生产环境要求加密保存供应商 API 密钥与两步验证密钥。
- **访问与删除申请**：如需导出或彻底删除已绑定商家账号及其数据，请通过部署运营方渠道或项目 [Issue 跟踪](https://github.com/laixi969-coder/Trupic/issues) 发起私密联系请求（请勿在公开页面贴出密码、重置码或密钥）。

---

# CAI 搭两把手 privacy policy for the Pinterest connection

Effective November 25, 2026

This policy covers the Pinterest connection in the account owner's local 搭两把手 workspace. The owner uses it to view visual references from their own board. The 搭两把手 project maintainer operates this integration for a single account.

## Information the owner provides

The workspace saves the board ID, reference-use conditions and any public feed address entered by the owner. To enable the API view, the owner supplies a read-only Pinterest access token. The local 搭两把手 process keeps this credential in its settings or reads it from an environment variable. It sends the token to Pinterest to authenticate board requests. A public Pinterest feed can be viewed without a token.

## What happens when the owner opens a preview

搭两把手 requests the board or public feed from Pinterest at the owner's request. It uses Pin identifiers and titles to display links back to Pinterest. The preview is held in memory, and the response asks the browser not to cache it. Closing the preview or leaving the settings panel removes it from the view. Preview data is not written to the case library, sent to AI providers, used to train models, shared with advertisers or sold. Following a Pin link opens Pinterest, which processes that visit under its own [privacy policy](https://policy.pinterest.com/en/privacy-policy).

## Retention and removal

The owner can remove the saved token in 搭两把手's reference-source settings and clear the saved board ID or feed address. If the operator supplied a setting through the environment, the operator can remove that value and restart the local service. The owner can also revoke the app's authorization in Pinterest. Configuration backups are under the control of the workspace operator. Reference records created by older imports are separate from the live preview and can be identified for removal by the local workspace operator.

## Contact

To ask about the integration or request assistance with access or deletion, contact the maintainer through the [搭两把手 project issue tracker](https://github.com/laixi969-coder/Trupic/issues). The tracker is public. For a private matter, request a private follow-up without posting tokens, private Pin links or identifying details. The operator of the local workspace controls its data.
