"""Four independent portrait compositions with editable type over full-bleed artwork."""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from .typography import Typesetter

ROOT = Path(__file__).parent
CATALOG = json.loads((ROOT / "data/portrait_templates.json").read_text())
SIZE = (900, 1200)
CREAM = "#fff1bf"
INK = "#111113"


class Poster:
    def __init__(self, plate, fields):
        self.image = plate
        self.fields = fields
        self.draw = ImageDraw.Draw(plate)
        self.types = Typesetter()

    def text(self, key, box, size, role="hunter-narrow-cn", color=INK, align="left"):
        self.types.draw(self.draw, self.fields[key], box, size, role, color, align)

    def strip(self, key, x, y, width, height, color, angle):
        tile = Image.new("RGBA", (width,height),color)
        self.types.draw(ImageDraw.Draw(tile), self.fields[key], (17,4,width-17,height-4),
                        height*.85,"hunter-narrow-cn",INK)
        tile = tile.rotate(angle,Image.Resampling.BICUBIC,expand=True)
        self.image.paste(tile,(x,y),tile)


def sticker(p):
    p.text("brand",(33,30,866,122),85,"display")
    p.draw.line((34,145,866,145),fill=INK,width=3)
    p.text("english",(35,159,850,222),54,"display")
    # A white die-cut silhouette follows the outline of the editable headline.
    mask = Image.new("L", (840,220))
    p.types.draw(ImageDraw.Draw(mask),p.fields["title"],(14,12,826,208),203,
                 "hunter-narrow-cn",255,"center")
    p.image.paste("white",(30,248),mask.filter(ImageFilter.MaxFilter(17)))
    p.image.paste(INK,(30,248),mask)
    p.strip("subtitle",30,808,795,114,"#88ff13",4)
    p.strip("detail",75,958,789,82,"#fffdf4",-3)
    p.draw.line((35,1137,864,1137),fill=INK,width=3)
    p.text("brand",(35,1143,860,1180),28,"display",align="right")


def coffee(p):
    p.text("brand",(35,25,862,77),38,"body",CREAM)
    p.draw.line((36,87,864,87),fill=CREAM,width=2)
    p.text("english",(25,95,875,337),232,"display",CREAM,"center")
    p.text("title",(52,610,848,752),132,"hunter-narrow-cn",CREAM,"center")
    p.text("subtitle",(60,754,840,827),66,"display",CREAM,"center")
    p.draw.rounded_rectangle((128,1006,772,1130),radius=62,fill=CREAM)
    p.text("detail",(155,1018,745,1115),70,"book-song","#643322","center")


def market(p):
    red = "#ce302a"
    p.text("english",(34,32,864,224),182,"grotesk",red)
    p.text("title",(45,265,319,674),116)
    p.text("subtitle",(647,320,864,510),52,align="right")
    p.draw.line((745,531,864,531), fill=INK,width=5)
    p.draw.rectangle((30,980,869,1167),outline="white",width=4)
    p.text("detail",(42,998,287,1145),83,"hunter-narrow-cn","white")
    p.text("brand",(531,1001,848,1142),64,"hunter-narrow-cn","white","right")


def pear(p):
    p.text("brand",(41,38,659,116),54)
    label = Image.new("RGBA",(525,52))
    p.types.draw(ImageDraw.Draw(label),p.fields["english"],(1,1,524,50),47,"display",INK)
    label = label.transpose(Image.Transpose.ROTATE_270)
    p.image.paste(label,(829,62),label)
    p.text("title",(45,195,738,644),125,"grotesk")
    p.text("subtitle",(49,650,555,748),81)
    p.draw.rectangle((0,1100,900,1200),fill="#efeee9")
    p.draw.line((46,1110,851,1110),fill=INK,width=3)
    p.text("detail",(46,1119,851,1183),42,"body")


LAYOUTS = {"club-sticker":sticker,"coffee-macro":coffee,"market-cut":market,"pear-manifesto":pear}


def render(key, values, photo=None):
    template = CATALOG[key]
    fields = {}
    for field,label,limit in template["fields"]:
        value = values.get(field,template[field])
        if not isinstance(value,str) or len(value)>limit:
            raise ValueError(f"{label}最多可用 {limit} 个字符。")
        fields[field] = value.strip()
    if not fields["title"]:
        raise ValueError("请填写主标题。")
    with Image.open(photo or ROOT / "scenes" / (key+".webp")) as source:
        plate = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), SIZE)
    LAYOUTS[key](Poster(plate,fields))
    return plate
