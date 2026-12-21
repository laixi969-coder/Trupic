"""Typeset a 16:9 bilingual retail guide on an original or merchant-supplied plate."""
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageOps
from .typography import Typesetter

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = json.loads((ROOT / "server/data/activity_guide.json").read_text())
SIZE = (1600, 900)


def render(values, photo=None, qr=None):
    fields = {}
    for key, label, limit in TEMPLATE["fields"]:
        value = values.get(key, TEMPLATE[key])
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"{label}最多可用 {limit} 个字符。")
        fields[key] = value.strip()
    if not fields["title"]:
        raise ValueError("请填写中文标题。")
    notes = [line.strip() for line in fields["notes"].splitlines() if line.strip()]
    if len(notes) > 4:
        raise ValueError("最多可填写四组分区注解。")
    if photo:
        with Image.open(photo) as source:
            plate = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), SIZE)
    else:
        plate = Image.new("RGB", SIZE, "#233360")
    # A continuous left-hand shade keeps white text legible on lighter uploaded photos.
    shade = Image.new("L", (1600, 1))
    shade.putdata([round(112 * max(0, 1-x/860)) for x in range(1600)])
    plate.paste((11, 17, 68), (0, 0, *SIZE), shade.resize(SIZE))
    canvas = ImageDraw.Draw(plate)
    types = Typesetter()
    cream = "#fff6df"

    def line(text, bounds, size, role="book-song", italic=False):
        if italic and text:
            x, y, r, b = bounds
            mask = Image.new("L", (r-x, b-y))
            inset = round(mask.height * .15)
            types.draw(ImageDraw.Draw(mask), text, (2, 0, mask.width-inset, mask.height), size, role, 255, vertical="top")
            mask = mask.transform(mask.size, Image.Transform.AFFINE, (1,.15,-inset,0,1,0), Image.Resampling.BICUBIC)
            plate.paste(cream, (x,y), mask)
        else:
            types.draw(canvas, text, bounds, size, role, cream, vertical="top")

    line(fields["brand"], (54,44,735,88), 28, "body")
    line(fields["english"], (46,140,615,375), 116, italic=True)
    line(fields["title"], (48,390,610,508), 86)
    line(fields["subtitle"], (52,531,560,636), 38)
    if qr:
        with Image.open(qr) as source:
            code = ImageOps.contain(source.convert("RGB"), (136,136), Image.Resampling.NEAREST)
        plate.paste("white", (54,675,210,831))
        plate.paste(code, (132-code.width//2,753-code.height//2))
    for n, (entry, (x,y)) in enumerate(zip(notes, [(1220,334),(648,393),(681,694),(1218,695)]), 1):
        zh, _, en = entry.replace("|","｜").partition("｜")
        if not zh.strip():
            raise ValueError("每组分区注解都需要中文名称。")
        # A feathered local shadow preserves the still life between captions.
        shadow = Image.new("L", (345,150))
        ImageDraw.Draw(shadow).ellipse((7,8,315,141),fill=140)
        plate.paste((13,20,55),(x-22,y-12),shadow.filter(ImageFilter.GaussianBlur(17)))
        canvas.ellipse((x,y,x+27,y+27), outline=cream,width=2)
        canvas.text((x+14,y+14),str(n),anchor="mm",font=next(types.runs(str(n),19,"numeric"))[1],fill=cream)
        line(zh.strip(),(x,y+34,x+322,y+96),52)
        line(en.strip(),(x+5,y+100,x+314,y+137),26,italic=True)
    return plate
