"""Locally drawn artwork. Never substitute a catalogue product for a merchant photo."""
import re


# Match objects and observable steps before category words like “干燥” or “价格”.
_DRAWINGS = (
    (r"茶匙|取茶勺|茶勺", "spoon"),
    (r"称.{0,3}(?:粉|豆)|(?:粉|豆).{0,3}称重", "coffee-scale"),
    (r"称重|秤重|过秤|称量|计重|去皮重|净重|电子秤", "scale"),
    (r"蛋糕|慕斯|切件", "cake"),
    (r"火锅(?!底料|锅具)|涮肉|毛肚", "hotpot"),
    (r"鲜橙|橙子|脐橙|柑橘", "orange"),
    (r"可颂|牛角包", "croissant"),
    (r"计时|时长|预约时间|取货时间|几点|等待时间|多长时间|分钟|小时", "timer"),
    (r"服装|衣服|试穿|衬衫|领口|面料|衣物|洗标|袖长|肩宽|胸围|尺码", "fabric"),
    (r"拍摄|相机|镜头|摄影|拍照|拍下|焦距|曝光", "camera"),
    (r"手机|短信|微信|小程序|打电话|来电|线上预约", "phone"),
    (r"咖啡|手冲|滤杯|萃取", "coffee"),
    (r"花束|鲜花|花店|花材|花艺|花瓶|插花", "bloom"),
)


def drawing(text):
    return next((key for regex, key in _DRAWINGS if re.search(regex, text)), None)


UPLOAD_MESSAGE = "请上传商品或门店原图。可以保留原图，也可以确认抠图后再制作。"


def needs_original(spec):
    """Use a verified source for photo-led work. Text notices need no product."""
    plan = spec["plan"]
    if spec["kind"] == "copy" or spec.get("asset") or plan.get("shotClips") or plan.get("knowledgeVisual"):
        return False
    if plan.get("posterOutput") == "model" or plan.get("posterStudy") == "pixel-paper":
        return False
    if plan.get("posterRecipe"):
        return True
    brief = plan.get("original", "")
    if re.search("纯文字|文字版|只排字|纯排版|无图|不配图|不要图|不放图|不放照片|配方|通知|公告|营业时间|价目表|招聘", brief):
        return False
    return bool(re.search(
        r"主图|商品图|产品图|实物图|实拍图|实拍照|商品照|产品照|用原图|抠图|展示(?:商品|实物|产品)|"
        r"(?:商品|产品|新品|单品|蛋糕|手冲咖啡|可颂|面包|拿铁|火锅|茶叶|花束|鲜花|服装|橙汁|饮品|果篮|护肤品)"
        r".{0,8}(?:海报|宣传图|宣传片|推广图|广告图|主视觉|带货视频|商品视频)", brief
    ))
