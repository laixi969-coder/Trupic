"""Private decision support in the existing chat. Only draft customer copy on request."""
import re
from decimal import Decimal
from typing import NamedTuple

from .industries import find_industry


# Things to verify, never assumed shop facts, prices or availability.
# Only public line items and scheduling checks may appear in drafts. Never interpolate the merchant's numbers.
_FACTORS = {
    "tea": ("茶叶净重、等级和包装", "现货和分装进度"),
    "hotpot": ("锅底、菜品和蘸料", "桌位和翻台情况"),
    "chinese_food": ("每桌菜品和包间费用", "包间和后厨接单情况"),
    "snacks": ("单个价格和打包费", "下一笼的出锅时间"),
    "barbecue": ("串数、份量和桌位费", "烤炉排单和桌位"),
    "coffee": ("杯型、用豆和加料", "吧台排单和备豆情况"),
    "milk_tea": ("杯型和小料", "门店出杯队列"),
    "bakery": ("原料、份量和包装", "烘焙排单和制作工时"),
    "world_food": ("尺寸、饼底和加料", "烤炉排单"),
    "bar": ("酒水、低消和服务费", "当晚卡座预订情况"),
    "fruit": ("果肉净重和切配费", "当天到货和切配进度"),
    "fresh_food": ("净重和分装费", "进货、分拣和配送时段"),
    "meat": ("肉品部位、净重和加工费", "到货和分切排单"),
    "seafood": ("去皮净重和处理费", "当天到货和打包装运安排"),
    "deli": ("熟食净重和配菜", "下一炉出炉和切配进度"),
    "grocery": ("规格、净重和包装", "库存和装袋进度"),
    "snack_retail": ("每克单价和包装费", "备货和封装情况"),
    "apparel": ("款号、面料和改衣费", "尺码库存和发货排期"),
    "convenience": ("件数和促销实付价", "货架库存和送货安排"),
    "jewelry": ("克重、金价和工费", "圈口库存和加工进度"),
    "cosmetics": ("容量、套装和赠品条件", "对应规格的库存和出库时间"),
    "mother_baby": ("车型、配件和运费", "款式库存和配送排期"),
    "flowers": ("花材、包装和配送费", "花材到货和配送路线"),
    "electronics": ("型号、容量和配件", "对应版本的到货安排"),
    "books": ("版次、套数和包装", "版本库存和调书时间"),
    "online_store": ("商品规格、优惠和运费", "仓库截单和发货批次"),
    "resale": ("使用状态、配件和验机费用", "验机和交接进度"),
    "beauty": ("发长、药水和护理", "发型师档期和操作时长"),
    "nails": ("甲型、款式和卸甲费", "美甲师预约表"),
    "wellness": ("服务部位、时长和加项", "师傅和房间排班"),
    "spa": ("护理步骤和耗材", "护理师和房间排班"),
    "clinic": ("挂号及另计的检查费用", "出诊安排和实时号源"),
    "dental": ("材料、检查和治疗项目", "医生排班和诊室预约"),
    "optics": ("镜架、镜片和验光", "镜片库存和加工排单"),
    "pharmacy": ("药品规格、数量和配送费", "药师核验和库存情况"),
    "fitness": ("课次、时长和场地费", "教练排班与剩余名额"),
    "yoga": ("课次和器械使用费", "课程表和器械空位"),
    "sports": ("场地时长和灯光费", "场地空档"),
    "outdoors": ("营位、装备租金和清洁费", "营位和装备余量"),
    "dance": ("课次、服装和演出费用", "班级进度和开课时间"),
    "early_ed": ("托管时段和餐费", "班级名额和入托安排"),
    "academic": ("课时和教材费", "教师排课和班级名额"),
    "languages": ("课次和教材费", "授课老师和开班计划"),
    "art_lessons": ("课时、画材和场地费", "教室和老师的课表"),
    "vocational": ("课时、实训和考试费", "开班计划和实训名额"),
    "science_ed": ("营期、器材和材料费", "营期安排和剩余名额"),
    "interior": ("主材、人工和增项", "量房、备料和施工排期"),
    "homeware": ("板材、五金和安装费", "库存、生产和安装排期"),
    "building": ("铺贴面积、损耗和搬运费", "色号库存和运输排期"),
    "property": ("租金、押金和服务费", "房源状态和看房档期"),
    "estate": ("车位费用和管理费", "车位登记和手续进度"),
    "gardening": ("苗木、施工和养护", "苗木备货和进场条件"),
    "cars": ("车价、税费和上牌项目", "车辆库存和交车手续"),
    "auto_repair": ("配件和工时", "配件到货和维修工位"),
    "car_care": ("清洗部位和加项", "工位和洗车队列"),
    "bikes": ("车型和随车配件", "库存和装车调试时间"),
    "car_rental": ("租期、里程和保障项目", "车辆调度和取车网点"),
    "driving": ("班型、练车和考试费", "报名审核和训练场排班"),
    "cleaning": ("面积、工时和清洁范围", "服务区域和人员档期"),
    "care": ("照护时段和节假日费用", "人员档期和交接时间"),
    "laundry": ("面料、件数和去渍项目", "洗护工序和取衣安排"),
    "repairs": ("检测、配件和工时", "师傅路线和配件库存"),
    "moving": ("车型、里程和搬运楼层", "车辆调度和搬运人员档期"),
    "pet_care": ("寄养天数和单独照料", "寄养位置和接收条件"),
    "pet_clinic": ("检查项目和报告服务", "兽医排班和设备预约"),
    "weddings": ("布置、人员和撤场", "场地和团队档期"),
    "hotel": ("房型、晚数和早餐", "房态和清扫进度"),
    "travel": ("交通、住宿和自费项目", "成团情况和交通余位"),
    "attractions": ("票种、游玩项目和接驳费", "开放时段和可约名额"),
    "games": ("人数、时长和主持服务", "场次和房间空档"),
    "music_venue": ("票档和服务费", "主办方出票和入场安排"),
    "photo": ("拍摄时长、场地和精修", "摄影师和场地档期"),
    "film": ("片长、剪辑版本和字幕", "素材齐备时间和后期排期"),
    "design": ("应用范围、源文件和修改轮次", "设计和审稿排期"),
    "creator": ("内容形式、渠道和授权", "内容制作和发布排期"),
    "craft": ("材质、工序和刻字", "材料库存和工坊排单"),
    "writing": ("字数、专业程度和排版", "翻译和校对排期"),
    "insurance": ("保障责任、保额和缴费期", "资料完整度和承保审核进度"),
    "accounting": ("票据量和服务项目", "资料交接和人员安排"),
    "legal": ("服务范围和计费方式", "律师档期"),
    "consulting": ("交付成果、人天和差旅", "顾问档期和启动条件"),
    "hr": ("岗位要求和服务阶段", "岗位确认和顾问排期"),
    "marketing": ("投放预算、制作和服务费", "素材审核和投放排期"),
    "printing": ("印量、纸张和工艺", "打样确认和机台排期"),
    "finance": ("计费基数、费率和扣费节点", "申请受理和审核进度"),
    "trade": ("批量单价、包装和运费", "库存和生产排期"),
    "software": ("许可、开发和维护", "需求确认和测试排期"),
    "ai": ("用量、接口和超额费用", "接口审核和开通进度"),
    "it_services": ("覆盖时段和现场服务", "设备清单和工程师排班"),
    "hardware": ("型号、配件和调试", "库存和安装调试排期"),
    "gaming": ("版本和追加内容", "版本上架和账号开通状态"),
    "farming": ("入园人数和采摘重量", "果园开放和场次余量"),
    "livestock": ("净重、分装和冷链费用", "当天备货和冷链班次"),
    "machinery": ("设备配置和安装调试", "生产、试机和运输排期"),
    "food_making": ("打样、检测和生产批量", "试样确认和生产排期"),
    "textiles": ("克重、米数和染整", "布料库存和染整排期"),
    "construction": ("施工面积、材料和人工", "施工条件和班组排期"),
    "logistics": ("线路、计费重量和装卸", "揽收和中转班次"),
    "energy": ("装机容量和配套工程", "现场勘查和并网手续"),
    "automation": ("工位、接口和调试", "联调和现场验收排期"),
    "research": ("样本规模和分析工作量", "招募和数据收集安排"),
    "nonprofit": ("礼盒明细和配送费", "备货和寄送安排"),
    "community": ("课时、材料和参加人数", "活动日程和报名人数"),
    "environment": ("采样点、检测项目和上门费", "采样和实验室排期"),
    "association": ("会员类别和活动收费", "申请材料和审批进度"),
}


class Choice(NamedTuple):
    cue: str
    constraint: str
    check: str
    title: str
    recommendation: str
    changed: str
    boundary: str
    draft: str


_CHOICES = {
    "rush": Choice(
        r"插[单队單]|(?:老客|老顾客|熟客|大客|急单|加急|赶工).{0,32}(?:挤掉|耽误|延误|赶单|加急|挤占|排满|失约|来不及|排不开)|(?:排满|排不开).{0,24}(?:急单|加急)",
        "多付|多给|多出|加钱|加急费|加价|加班",
        "先查{capacity}。找到最后必须开工的时间，再问能不能简化要求。加钱也腾不出时间的环节才是瓶颈。",
        "先保住已经答应的交付",
        "先保已确认的订单。核对{capacity}，留出处理意外的时间。只接剩余时间能完成的部分，排不开就给另一个时间。",
        "加急费能补人工，补不了失约。再查一下{capacity}，多花这笔钱能提前哪一步？如果原单还是会晚，就别收加急费。",
        "要挤掉原单才能赶上，就不接这次加急。按{capacity}算出最早能兑现的时间，让老客自己决定要不要等。",
        "您这次赶时间，我不想先答应再耽误您。我会把能按时做到的部分和完整做完最早的时间分开告诉您，您看哪种合适。"),
    "scope": Choice(
        r"(?:临时|反复|又要|中途|临了|额外|一直).{0,18}(?:加项|加东西|加需求|改要求|改方案|改了|增项|多加).{0,20}(?:原价|不加钱|免费|白送|亏|算了|不变)|(?:原价|不加钱).{0,14}(?:加项|加需求|多做)",
        "已经做|都做了|做了一半|做了大半|开工了|一半了",
        "先看原单有没有包含这次追加的内容。核对{cost}，把双方已确认的、可以替换的、必须加钱的各写一行。",
        "把原约定和新要求分开",
        "先对最初确认的范围。原来答应的照做，新增部分按{cost}核差额，给两个选项，等对方选定再动手。",
        "先做双方已确认的部分，新增的先停一下。核对{capacity}，把已经发生的费用、改动后要多花的钱和时间一起说明。",
        "对方坚持总价不动，就对照{cost}找一处可替换的内容。写清换掉什么、加上什么，不同意就按原约定完成。",
        "原来定好的部分照旧。新加的内容我先跟您核一下，看看{cost}有没有能调整的地方。咱们确认好总价和时间再改。"),
    "volume": Choice(
        r"(?:大单|长期合作|批量|每月|以后常来|后面还有|以后都).{0,30}(?:底价|批发价|最低价|大客户价|让利|先降价|按量给)|(?:批发价|底价).{0,18}(?:没定|没签|没承诺|只买)",
        "试一单|试单|先试|只肯|先来一|只下|先下一单",
        "先核对{cost}，看数量增加能省下哪笔开销。让对方确认最小批量和结算时间，口头预测不要当保底。",
        "优惠跟实际成交量走",
        "别把口头的大单提前折进首单。先按这次确认的量核算{cost}，把以后达到什么数量、能省哪笔成本写成两档。",
        "对方只试一单，就按首单实际用量算。核对{cost}，只让出这次确实省下的部分，未来的量等兑现再谈。",
        "最低数量没定，就按单次合作谈。把{cost}按这一笔算清楚，别为没落实的后续订单囤货或留档。",
        "这次先按实际数量来，我把{cost}列给您核对。后面数量定下来，咱们再看哪些费用可以省。"),
    "credit": Choice(
        r"(?:赊账|赊帐|挂账|挂帐|先做后付|先拿后付|垫资|先交货后付款|拖款|账期).{0,22}(?:老客|熟客|接不接|咋办|风险|不敢|垫|欠|怎么|答应|应不应)|(?:老客|熟客|客户|对方).{0,22}(?:赊账|赊帐|挂账|挂帐|垫资|先做后付|先拿后付|拖款|账期)",
        "没结|没付|没还|还欠|欠着|拖着|未结|未付",
        "先查上一笔应收和最晚结算日。对照{cost}算出垫付金额，确认谁能批这笔额度。没人能确认就不放账。",
        "先控制还没收回的钱",
        "先查还有多少未结款。再按{cost}估算这次得垫多少钱。旧款没核清就别再垫，可以分段结清再往下做。",
        "先对账。按上次确认的{cost}核算应收，再减去实际到账的钱，写清还差多少、哪天补齐。旧款没到账前不追加垫付。",
        "结款日期定不下来，就暂停新增垫付。核对{capacity}，把已经答应的部分安排好，后续等付款条件确认再排。",
        "我把{cost}逐项列出来，咱们先对一下款项。您看能不能分段安排，每段做哪些、哪天结，咱们提前定好？"),
    "remedy": Choice(
        r"(?:要求|要我|让我|张口|逼我|非要|想要).{0,14}(?:赔双倍|双倍赔|全额赔|全退|全额退|退全款|免费重做|全款退).{0,20}(?:怎么|咋|该|损失|责任|合理|证据|处理)|(?:没查清|不明|没证据|没拍照).{0,14}(?:赔偿|全退|退全款)",
        "照片|没拍|没图|没留|没证据|证据丢|没记录",
        "先查第一次出现问题的时间。把当时约定、{capacity}和实际交付放在一起，区分原有问题和后续影响。",
        "先止损，再判断补救范围",
        "先处理还在扩大的损失。对照当时确认的{cost}和实际交付，把确定的问题与有争议的部分分开。先解决确定的部分，别急着认下全部责任。",
        "没有照片也能复核。顺着下单时间、双方消息和当时的记录还原经过，重点查{capacity}有没有临时变化。",
        "先核对当时确认的{cost}，再了解实际损失。对方不接受补救，就把有争议的部分交给能决定赔付的人复核，给顾客明确的答复时间。",
        "这次给您添麻烦了。我先核对当时的约定和实际交付，您提到的问题我会逐项查清，再把处理办法和时间告诉您。"),
    "promise": Choice(
        r"(?:同行|别家|别人|竞争对手).{0,24}(?:敢保|承诺|打包票|包效果|保证|保正|包结果).{0,28}(?:我|跟|丢单|抢单|也得|怎么办)|(?:非要|逼我|要我).{0,12}(?:打包票|包结果|保证效果|签保证)",
        "合同|书面|白纸黑字|写下来|落到纸上|签字",
        "先看承诺里哪一条能用记录证明。核对{capacity}，看能否赶上对方的截止时间，第三方决定的结果不要代为保证。",
        "能交付什么，写清楚再接",
        "别跟着承诺不可控的结果。先核对{capacity}，写清自己能做到的标准和没做到时的补救方式。再问对方最担心哪一步。",
        "对方要写进合同，就拿当时确认的{cost}逐项对照，写明能验收的内容、依据和各自要配合的条件。超出权限的条款交负责人审核。",
        "把{capacity}核实后的情况给对方看。对方仍坚持要你保证不可控的结果，就放弃这单，别把口头承诺写进合同。",
        "您担心达不到预期，我理解。我把{cost}写清楚，也会说明怎么验收、没做到约定时怎么处理。超出我能控制的部分，没法先跟您保证。"),
    "pilot": Choice(
        r"(?:免费|不付钱|不花钱|白做|先试).{0,20}(?:完整|全套|做一版|做完|全做|正式方案|试单).{0,24}(?:再付|再定|再决定|再买|白忙|接吗|答应|做吗|亏|怎么办)|(?:先做完|先出全套).{0,14}(?:满意|再付|再谈钱)",
        "看过|看了|案例不|不要案例|不看案例|没用|看不出|不够",
        "先确认试完谁来拍板、按什么标准验收。再对照{cost}找出一投入就收不回来的部分，试做范围到这里为止。",
        "用小范围验证，别先做完整单",
        "先问对方要验证哪一点。优先用获准展示的现成案例，确实要定制就按{cost}估算一次小范围试做，写明范围和费用。",
        "对方看过案例还是不放心，就从{cost}里挑一个最在意的点做验证。先约定谁来验、怎样算合格，再决定是否继续。",
        "不接受小范围验证，就停在演示这一步。按{cost}列正式报价，确认付费前不做整单。",
        "整套按您的要求做，需要先确认费用。我可以把{cost}分别列清楚，也可以先演示您最想验证的那一点。"),
    "hold": Choice(
        r"(?:留着|留货|占位|锁档|留档|留位|留名额|预留|留给).{0,30}(?:不付|没付|不交|没交|有人|现付|抢|又有|付款)|(?:不付|没付|没交|不交).{0,16}(?:留货|占位|锁档|预留|留着)",
        "口头|嘴上|说过|答应过|答应了|应下了",
        "先看最早的确认消息和保留期限。用{capacity}核对还剩多少可用量，再安排候补顺序。",
        "别把同一份资源答应两次",
        "先查有没有承诺过保留期限，并确认{capacity}。约定还有效就守约，没约定的先给明确回复期限，另一位只做候补。",
        "口头答应过也要守约。先核实约定的截止时间，再查{capacity}能不能另做安排。期限不明就先联系原客人确认。",
        "过了约定时间，先查有没有续留的消息。按原规则通知后再释放，核实{capacity}再答复候补顾客。",
        "我先核对之前约好的保留时间，再查一下{capacity}，看看现在还有哪些选择。我确认好了就回您。"),
    "retention": Choice(
        r"(?:老客|熟客|回头客|大客户).{0,34}(?:不来了|不再来|不回来了|流失|不续了|去别家|转去|不再买|失联|好久没来|要走了|回不来).{0,14}(?:挽回|送|补|追|找|跟|留|值|原因|办|优惠|折)",
        "上回|上次|体验|没处理|没解决|有意见",
        "先查最后一次消费、以往间隔和售后有没有结清。再确认对方是否愿意被联系，没得到许可就先不发。",
        "先找出流失原因",
        "先翻最后一笔记录，看有没有未解决的问题，再和以往购买间隔比较。还在正常周期就别催，出现体验问题先补救，别上来就送券。",
        "如果上次体验出了问题，先查当时的处理记录。需要补做的，确认{capacity}再约时间。只反馈处理结果，这次先不提续单。",
        "对方一直没回应就暂停主动跟进。保留未完成的服务记录，等有实质进展或对方主动联系再继续。",
        "上次那件事，如果还有没解决的地方，您随时告诉我，我会接着处理。您不用特意回复，我就先不打扰了。"),
    "margin": Choice(
        r"(?:毛利|利润|亏本|倒贴|不挣钱|不赚钱|亏钱|赔钱|亏了|白忙).{0,18}(?:还接|接不接|该不该接|划算|要接|值得|咋算|怎么谈|怎么接)|(?:这单|这笔|这活|另一单|新单|报价|实收).{0,45}(?:赚不赚|会不会亏|亏不亏|值不值得接|该不该接|划不划算|能挣多少|能赚多少|还剩多少|能剩多少)",
        "返工|加班|临时调|漏算|漏了|忘算",
        "先按{cost}核对费用，查漏项和重复计费。再看{capacity}，如果要挤掉另一单，把那一单能留下的钱也拿来比较。",
        "先算这笔单实际能留下多少",
        "先用预计实收减去接单新增的成本。对照{cost}逐项核对，单独列出要自己承担的部分。再看会不会挤掉本来能赚得更多的订单。未来可能的复购先不算收入。",
        "先核对{capacity}，算出这单多占了多少时间。把加班、返工的费用补进账里，已包含的别算两遍。没余量就缩小范围或改期。",
        "对方不肯改条件，先算这单能不能覆盖新增成本。盖不住就不按这个条件接。还有余量的话，再看{capacity}，比较留给另一单能多赚多少。",
        "我先把{cost}逐项列给您，您看看有没有需要调整的地方。咱们确认清楚，我再把总额算给您。"),
}


_BACK = re.compile(r"(?:说回|回到|接着聊|再说说|接着说|再问下|再问问|还是问).{0,6}(?:刚才|之前|前面|第一|上[一个]|最早|原来)")
_DRAFT = re.compile(r"怎么(?:跟|和|给).{0,8}(?:说|回)|怎么回|咋回|帮我回|回他一句|帮我写.{0,6}(?:回复|话术|消息)|怎么拒绝他|发给对方|给[我句].{0,6}(?:话术|一句|说法|回复)|直接发给|替我回|怎么开口")
_PRIVATE = re.compile(r"(?:不用|不必|先?别|不需要|不要|不想).{0,8}(?:怎么回|回复|回他|话术|给顾客|拟稿|帮我回|发给)|只(?:要|说|分析|想知道).{0,6}(?:判断|建议|风险|接不接)")
_OTHER = re.compile(r"做[一张个条份段]*.{0,5}(?:海报|视频|宣传图)|发圈|记住|提醒我|设.*待办|平台退款|积分|充值|开发票|咨询次数|不要再联系|别再联系|别打扰|不想被打扰|不再联系|不用联系|别联系")
_BOUNDARY = re.compile(r"底[线限]|拒绝|不肯改|不让步|不松口|不愿改|坚持原条件|非要这样|不接受|谈不拢|不答应|不愿意改|不肯让|不同意|到期了|过了时间|没回应|一直不回|不回我")
_CHECK = re.compile(r"漏掉|漏了啥|先查|先看哪|核实哪|先算哪|先对哪|从哪下手|先搞清|查清啥|先问清|从哪儿入手|忽略|最容易漏")
_NUMBERS = re.compile(r"(实收|报价|谈到|直接成本|成本|额外支出|加班费|额外成本|运费|材料费|让利)(?:是|算|改成|改为|降到|涨到|变成|才|要|共|就|约|了)?\s*(\d{1,7}(?:\.\d{1,2})?)(?:元|块|(?=$|[，,。？? 呢啊了]))")


def _amounts(query, previous):
    """Accept order totals only. Included expenses are already covered by 成本."""
    if re.search(r"每[件个次笔单]|单价|一共[一二三四五六七八九十0-9]+[件个]|[万千]元", query):
        return {}
    matches = list(_NUMBERS.finditer(query))
    if not matches:
        return {}
    amounts = dict(previous)
    included = False
    end = 0
    for match in matches:
        name, number = match.groups()
        name = {"谈到": "报价", "直接成本": "成本", "额外成本": "额外支出"}.get(name, name)
        prefix = query[end:match.start()]
        end = match.end()
        if name in ("实收", "报价", "成本", "让利") or re.search(r"另|不含|没含|不包括|未计|还要|额外", prefix):
            included = False
        elif re.search(r"已含|包含|包括|其中|含|算进", prefix):
            included = True
        if included:
            amounts.pop(name, None)
        else:
            amounts[name] = number
    return amounts


def resolve(query, industry, previous=None):
    """Keep the current and one previous order separate, even for two similar orders."""
    if not query or len(query) > 240 or _OTHER.search(query):
        return None
    last = (previous or {}).get("orderDecision") or {}
    if not isinstance(last, dict) or last.get("industry") != industry or last.get("topic") not in _CHOICES:
        last = {}
    active = last.get("topic")
    prior = last.get("prior") or {}
    opening = next((k for k, v in _CHOICES.items() if re.search(v.cue, query)), None)
    resume = bool(_BACK.search(query) and isinstance(prior, dict) and prior.get("topic") in _CHOICES)
    fresh = re.search("另一单|新单|另外一单|另一笔|另有一笔|还有一单|另一个客人|换个客户", query)
    if not opening and _NUMBERS.search(query) and (
        (fresh and active == "margin") or ((fresh or not active) and re.search(r"亏|算[一算下]|赚|剩|接不接|划算", query))
    ):
        opening = "margin"
    if fresh and not (opening or resume):
        return None
    key = prior["topic"] if resume else opening or active
    if not key:
        return None
    switching = resume or fresh or key != active
    current = prior if resume else ({} if switching else last)
    if switching:
        prior = {k: v for k, v in last.items() if k in ("topic", "figures", "stage", "condition")}
    figures = current.get("figures", {})
    private = _PRIVATE.search(query)
    if _DRAFT.search(query) and not private:
        stage = "draft"
    elif key == "margin" and (updates := _amounts(query, figures)):
        figures = updates
        stage = "calculate"
    elif key == "credit" and re.search(r"已结清|(?<!没)(?<!未)结清了|都付清|都还清|已经付清|没欠款|没有欠款", query):
        stage = "settled"
    elif opening and not resume and switching:
        stage = "recommendation"
    elif re.search(_CHOICES[key].constraint, query):
        stage = "changed"
    elif _BOUNDARY.search(query):
        stage = "boundary"
    elif _CHECK.search(query):
        stage = "check"
    elif private or resume or opening or re.fullmatch(r"(?:那|所以|没听懂|具体|然后|咋办|咋整|怎么办|啥意思|再说细点|能说直白点|呢|啊|点|[？?，, ])+", query):
        stage = "recommendation" if resume or current.get("stage") in ("check", "draft") else "check"
    else:
        return None
    state = dict(topic=key, prior=prior, industry=industry, stage=stage)
    if figures:
        state["figures"] = figures
    if stage in ("settled", "boundary"):
        state["condition"] = stage
    elif stage in ("draft", "check") and current.get("condition"):
        state["condition"] = current["condition"]
    return state


def advice(query, state):
    key, industry, stage = state["topic"], state["industry"], state["stage"]
    choice = _CHOICES[key]
    code = (find_industry(industry) or {}).get("id")
    cost, capacity = _FACTORS.get(code, ("约定的内容和费用", "现有安排"))
    if stage == "calculate":
        figures = {name: Decimal(n) for name, n in state["figures"].items()}
        revenue = figures.get("实收", figures.get("报价"))
        if revenue is None or "成本" not in figures:
            missing = "预计实收" if revenue is None else "这单的直接成本"
            text = f"还缺{missing}。先按{cost}列出要自己承担的费用，已计入成本的别重复扣。"
        else:
            expenses = [(k, v) for k, v in figures.items() if k not in ("实收", "报价") and not (k == "让利" and "实收" in figures)]
            balance = revenue - sum(v for _, v in expenses)
            formula = " − ".join([str(revenue)] + [f"{v}（{k}）" for k, v in expenses])
            result = f"剩 {balance} 元" if balance > 0 else f"差 {-balance} 元" if balance < 0 else "刚好持平"
            text = f"按这单已列金额，{formula}，{result}。"
            text += (f"再按{cost}查一遍遗漏的支出，看会不会挤掉更划算的订单。" if balance > 0
                     else "先别照这个条件接。试着缩小范围或改期，别指望下次复购来补。")
    elif stage == "settled":
        text = f"上一笔已经结清，这次单独评估。先按{cost}算出要垫的金额，核对谁能批、哪天收款。超出能承担的额度就分段结算。"
    elif stage == "draft" and key == "credit" and state.get("condition") == "settled":
        text = "上次的款项已经结清了。这次咱们先把每一步做什么、什么时候结款写清楚，再安排，您看行吗？"
    elif stage == "draft" and key == "rush" and state.get("condition") == "boundary":
        text = f"您要的这个时间我确实排不开。我再确认一下{capacity}，把最早能安排的时间发您，您看看还来得及吗？"
    elif key == "rush" and code == "bakery" and "蛋糕" in query and stage == "recommendation":
        text = "先保住已确认的蛋糕订单。从取货时间倒推冷却、裱花和配送，看看有没有现成胚。时间只够简款，就给老客选按时拿简款或改天做定制。"
    else:
        text = getattr(choice, stage).format(cost=cost, capacity=capacity)
    draft = stage == "draft"
    return dict(mode="sales_coach", source="business_skill", query=query, orderDecision=state,
                title="可以发给顾客的话" if draft else choice.title, sayDirectly=text, convertActions=[],
                businessAction={"kind": "order_decision", "internal": not draft, "scripts": []})
