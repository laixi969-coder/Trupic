"""Set a gallery poster against its photographic edges with the approved words."""

import re
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps, ImageStat

from .campaign import poster_footer
from .posters import SCENES, extend_edges, screen_ink
from .reference_style import readable_ink
from .poster_faces import ORNAMENTS, paired_lead
from .lettering import glyphs


def pixels(zone, size):
    return tuple(round(percent * size[i % 2] / 100) for i, percent in enumerate(zone[:4]))


def mounted_layout(direction, wide):
    # Text stays entirely on paper when the incoming photograph is unknown.
    if wide or direction in ("letter", "left", "right"):
        right = wide or direction in ("letter", "right")
        left, end = (5, 45) if right else (56, 95)
        picture = (49, 5, 97, 95) if right else (3, 5, 51, 95)
        align = "left" if right else "right"
        return picture, {
            "title": [[left, 10, end, 25, 106, align], [left, 27, end, 53, 145, align]],
            "body": [left, 55, end, 70, 40, align],
            "closing": [left, 74, end, 92, 45, align],
        }
    if direction == "top":
        return (4, 4, 96, 56), {
            "title": [[5, 59, 75, 69, 100, "left"], [18, 69, 95, 81, 125, "right"]],
            "body": [5, 83, 47, 96, 37, "left"],
            "closing": [51, 83, 95, 96, 42, "right"],
        }
    return (4, 32, 96, 78), {
        "title": [[6, 5, 89, 15, 96, "left"], [12, 16, 94, 29, 136, "right"]],
        "body": [6, 81, 49, 95, 38, "left"],
        "closing": [52, 81, 94, 95, 43, "right"],
    }


def place_photo(scene, photo, bounds):
    l, t, r, b = pixels(bounds, scene.size)
    placed = ImageOps.contain(photo, (r - l, b - t), Image.Resampling.LANCZOS)
    x, y = (l + r - placed.width) // 2, (t + b - placed.height) // 2
    scene.paste(placed, (x, y), placed.getchannel("A") if placed.mode == "RGBA" else None)
    return (x, y, x + placed.width, y + placed.height)


def split_heading(title, zones):
    if len(zones) == 2:
        parts = re.fullmatch(r"(.{1,28}?[，。！？、：,!?]|[^\n]+\n)(.+)", title, re.DOTALL)
        if parts and all(part.strip() for part in parts.groups()):
            return list(zip(parts.groups(), zones))
    # Keep a new unpunctuated title together in a single reading area.
    return [(title, max(zones, key=lambda zone: (zone[2] - zone[0]) * (zone[3] - zone[1])))]


def safe_zones(zones, protected=None):
    from .shot_detail import normalized_box
    if not isinstance(zones, list) or len(zones) != 4:
        return None
    occupied = [protected] if protected else []
    for ltrb in zones:
        if not normalized_box(ltrb):
            return None
        l, t, r, b = ltrb
        if r - l < .14 or b - t < .045:
            return None
        if any(l < rr and r > ll and t < bb and b > tt for ll, tt, rr, bb in occupied):
            return None
        occupied.append(ltrb)
    return zones


def measure_surface(photo, surface=None, protected=None, asset=None):
    """Find quiet photographic areas near the two details without covering their centers."""
    import numpy as np
    grey = np.asarray(photo.convert("L").resize((90, 90), Image.Resampling.BOX), dtype=float)
    subject = None
    if asset and asset.name in ("original.png", "subject.png") and asset.with_name("subject.png").is_file():
        with Image.open(asset.with_name("subject.png")) as cut:
            if cut.size == photo.size and "A" in cut.getbands():
                subject = np.asarray(cut.getchannel("A").resize((90,90), Image.Resampling.BOX)) > 80
    def clear(bounds):
        if subject is None:
            return True
        l,t,r,b = (round(v*90) for v in bounds)
        return subject[t:b,l:r].mean() < .025
    dy, dx = np.gradient(grey)
    detail = abs(dy) + abs(dx)
    def center(top, bottom):
        patch = detail[top:bottom]
        y, x = np.indices(patch.shape)
        weight = patch + .1
        return [round(float((x*weight).sum()/weight.sum()/90), 3),
                round(float(((y+top)*weight).sum()/weight.sum()/90), 3)]
    reading = dict(surface or {"first": center(12, 45), "second": center(46, 80),
                               "relation": "依据原片上下两处轮廓密集的位置，在邻近的低纹理背景排字。"})
    approved = safe_zones(reading.get("zones"), protected)
    if approved and all(clear(z) for z in approved) and all(abs((z[1]+z[3])/2-point[1]) < .30
                        for z,point in zip(approved, (reading["first"], reading["second"]))):
        return reading
    reading.pop("zones", None)
    occupied = [protected] if protected else []
    occupied += [[max(0,x-.055),max(0,y-.04),min(1,x+.055),min(1,y+.04)]
                 for x,y in (reading["first"], reading["second"])]
    zones = []
    for preferred, height, target in ((.34,.13,reading["first"]), (.42,.17,reading["second"]),
                                      (.32,.09,(.18,.08)), (.48,.10,(.68,.88))):
        options = []
        for width in (preferred, preferred*.8, preferred*.62):
            for y in np.arange(.025, .985-height, .035):
                for x in np.arange(.025, .985-width, .035):
                    r,b = x+width,y+height
                    if not clear((x,y,r,b)):
                        continue
                    if any(x < rr+.008 and r > ll-.008 and y < bb+.008 and b > tt-.008 for ll,tt,rr,bb in occupied):
                        continue
                    patch = grey[int(y*90):int(b*90), int(x*90):int(r*90)]
                    edges = detail[int(y*90):int(b*90), int(x*90):int(r*90)]
                    distance = abs(x+width/2-target[0]) + 3.8*abs(y+height/2-target[1])
                    dy_from_detail = abs(y+height/2-target[1])
                    cost = (np.percentile(edges, 85) + patch.std()*.14 + distance*19
                            + max(0,dy_from_detail-.16)*120 + (preferred-width)*40)
                    options.append((cost, [round(float(v),3) for v in (x,y,r,b)]))
        if not options:
            return reading
        _, best = min(options)
        occupied.append(best)
        zones.append(best)
    reading["zones"] = zones
    return reading


def anchored_scene(photo, size, surface, layout, protect_photo=False):
    # Keep the photograph intact. Extend its edge light into the title margin and
    # align the two text groups to the measured heights of the pictured details.
    first, second = surface["first"], surface["second"]
    if surface.get("zones") and not protect_photo:
        fitted = ImageOps.contain(photo, size, Image.Resampling.LANCZOS)
        x, y = (size[0] - fitted.width)//2, (size[1] - fitted.height)//2
        box = (x, y, x + fitted.width, y + fitted.height)
        rgb = photo.convert("RGB")
        if photo.mode == "RGBA":
            rgb = Image.new("RGB", photo.size, "#f6efe3")
            rgb.paste(photo, mask=photo.getchannel("A"))
        scene = extend_edges(rgb, size, box)
        def zone(index, scale, align):
            bounds = [100 * (box[i % 2] + v * fitted.size[i % 2]) / size[i % 2]
                      for i, v in enumerate(surface["zones"][index])]
            return [*bounds, scale, align]
        return scene, {**layout, "title": [zone(0, 98, "left"), zone(1, 135, "left")],
                       "body": zone(2, 37, "left"), "closing": zone(3, 41, "left")}, box
    left = second[0] < 0.5
    picture = (36, 0, 100, 85) if left else (0, 0, 64, 85)
    scene = Image.new("RGB", size, "#f6efde")
    box = place_photo(scene, photo, picture)
    if photo.mode == "RGB":
        scene = extend_edges(photo, size, box)
    lo, hi, align = (3, 35, "right") if left else (65, 97, "left")
    def height(point):
        return 100 * (box[1] + point[1] * (box[3] - box[1])) / size[1]
    small = max(3, min(63, height(first) - 6))
    large = max(3, min(60, height(second) - 9))
    if small < large + 20 and large < small + 13:
        if small <= large:
            small = max(3, min(small, large - 15))
            large = max(large, small + 15)
        else:
            large = max(3, min(large, small - 22))
            small = max(small, large + 22)
    return scene, {**layout, "title": [[lo, small, hi, small + 13, 96, align],
                                       [lo, large, hi, large + 20, 146, align]],
                   "body": [4, 87, 44, 98, 39, "left"], "closing": [48, 87, 96, 98, 44, "right"]}, box


def compose(size, plan, copy, asset, background, types, artist=None, *, repair=False):
    recipe = plan["posterRecipe"]
    layout = recipe["typesetting"]
    face = plan.get("design", {}).get("titleFace") or recipe["titleFace"]
    position = recipe.get("typePosition")
    direction = position or layout["mount"]
    photo_path = asset or background
    if not photo_path and plan.get("scenePhoto"):
        photo_path = SCENES / (plan["scenePhoto"] + ".webp")
    photo = None
    if photo_path:
        with Image.open(photo_path) as source:
            photo = ImageOps.exif_transpose(source).convert("RGBA" if "A" in source.getbands() else "RGB")
    elif plan.get("posterStudy") != "pixel-paper":
        raise ValueError("请提供商品照片或选择含底图的样张。")
    stock = not asset and not background and plan.get("scenePhoto") == "gallery/" + recipe["id"]
    # A gallery plate is framed for 3:4. A different product or aspect ratio gets a
    # separate photo region so that the attested original remains fully visible.
    portrait = 0.69 <= size[0] / size[1] <= 0.84
    unsuitable_column = any(
        zone[5] == "column" and not re.fullmatch(r"[\u3400-\u9fff，。！？、：]{1,17}", phrase)
        for phrase, zone in split_heading(copy["title"], layout["title"])
    )
    ample_copy = len(copy.get("body", "")) + len(copy.get("terms", "")) > 115 or len(copy["title"]) > 35
    mounted = bool(position) or not stock or not portrait or unsuitable_column or ample_copy
    box = None
    surface = ((plan.get("sourceReview") or {}).get("surface") if asset
               else recipe.get("surface") if stock else None)
    study = plan.get("posterStudy")
    if asset and not position and not background and not (plan.get("brandKit") or {}).get("logo") and (surface or plan.get("artTitleModel") or study == "portrait"):
        surface = measure_surface(photo, surface, plan.get("identityRegion"), asset)
    if study == "portrait" and not plan.get("identityRegion"):
        from .visual_studies import portrait_light
        photo = portrait_light(photo)
    if (plan.get("brandKit") or {}).get("logo"):
        surface = None
    if study == "pixel-paper":
        from .pixel_paper import compose as pixel_collage
        scene, layout, box = pixel_collage(size, plan, photo, position)
    elif (plan.get("brandKit") or {}).get("logo") and not position:
        # Leave an actual logo area above the intact image and the approved typography.
        scene = Image.new("RGB", size, "#f7f1e7")
        box = place_photo(scene, photo, (4, 16, 96, 62))
        layout = {**layout, "title": [[23, 2, 94, 14, 96, "right"], [4, 64, 96, 81, 135, "left"]],
                  "body": [4, 84, 47, 97, 38, "left"], "closing": [51, 84, 96, 97, 42, "right"]}
    elif study in ("zine", "duotone") and not position and not ample_copy:
        from .visual_studies import print_layout
        scene, layout, box = print_layout(study, photo, size, surface, (plan.get("brandKit") or {}).get("color"))
    elif (asset and (mount := layout.get("merchantFrame")) and portrait and not artist and not study
          and not position and not ample_copy and not unsuitable_column and not background):
        if photo.height > 1.15 * photo.width and mount.get("portrait"):
            mount = {**mount, **mount["portrait"]}
        scene = Image.new("RGB", size, mount["paper"])
        # Add subtle editorial hairline framing outside the intact photograph bounds.
        box = place_photo(scene, photo, mount["box"])
        frame_draw = ImageDraw.Draw(scene)
        bx0, by0, bx1, by1 = box
        hairline = readable_ink(scene.getpixel((0, 0)), [recipe["titleInk"], "#20221e", "#fff8ec"])
        if bx0 > 2 and by0 > 2 and bx1 < size[0] - 2 and by1 < size[1] - 2:
            # Blend hairline softly with paper so it reads as refined print craft, not a heavy border.
            from PIL import ImageColor
            p_rgb = scene.getpixel((0, 0))
            h_rgb = ImageColor.getrgb(hairline)
            soft = tuple(round(p_rgb[i] * 0.78 + h_rgb[i] * 0.22) for i in range(3))
            frame_draw.rectangle((bx0 - 1, by0 - 1, bx1, by1), outline=soft, width=1)
        layout = {**layout, "title": mount.get("title", layout["title"]),
                  "body": mount["body"], "closing": mount["closing"]}
    elif size[0] == size[1] and not position and not artist and not study and not ample_copy:
        # Reframe the original photograph, never the flattened portrait poster.
        # Keep the entire image in its own column, including merchant-marked details.
        picture, layout = mounted_layout("left" if (plan.get("photoFeatures") or {}).get("quietX") == "right" else "right", False)
        tint = photo.convert("RGB").resize((1, 1), Image.Resampling.BOX)
        paper = Image.blend(Image.new("RGB", (1, 1), "#fffaf1"), tint, .12).getpixel((0, 0))
        scene = Image.new("RGB", size, paper)
        box = place_photo(scene, photo, picture)
    elif surface and not position and not ample_copy and not background:
        scene, layout, box = anchored_scene(photo, size, surface, layout, protect_photo=bool(asset and (repair or plan.get("identityRegion"))))
    elif not mounted and (frame := layout.get("photoFrame")):
        scene = Image.new("RGB", size, frame["paper"])
        l, t, r, b = pixels(frame["box"], size)
        inset = ImageOps.fit(
            photo.convert("RGB"), (r - l, b - t), Image.Resampling.LANCZOS, centering=frame["center"]
        )
        scene.paste(inset, (l, t))
    elif mounted:
        quiet = (plan.get("photoFeatures") or {}).get("quietX") if asset and not position else None
        if quiet and direction != "letter":
            direction = "right" if quiet == "left" else "left"
        picture, adapted = mounted_layout(direction, size[0] > size[1] and not position and not quiet)
        if direction == "letter" and size[0] <= size[1] and not ample_copy:
            picture = (43, 30, 99, 93)
        else:
            layout = adapted
        sample = photo.convert("RGB").resize((1, 1), Image.Resampling.BOX)
        paper = Image.blend(Image.new("RGB", (1, 1), "#faf5e9"), sample, 0.10).getpixel((0, 0))
        if direction == "letter":
            paper = photo.getpixel((0, 0)) if photo.mode == "RGB" else (255, 255, 255)
        scene = Image.new("RGB", size, paper)
        box = place_photo(scene, photo, picture)
    else:
        fitted = ImageOps.contain(photo.convert("RGB"), size, Image.Resampling.LANCZOS)
        x, y = (size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2
        scene = extend_edges(fitted, size, (x, y, x + fitted.width, y + fitted.height))
        if recipe["style"] in ("screenprint", "riso"):
            tones = (
                {"ink": "#20274b", "paper": "#ffe6c3", "accent": "#e48a53"}
                if recipe["style"] == "screenprint"
                else {"ink": "#2a4696", "paper": "#fbefdd", "accent": "#ed6341"}
            )
            scene = screen_ink(scene, tones)

    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    preference = recipe["titleInk"]

    def ink(bounds):
        sample = scene.crop(bounds).resize((16, 16), Image.Resampling.BOX)
        if surface:
            from .reference_style import luminance
            candidates = [preference, "#131410", "#fffdf7"]
            def contrast(color):
                from PIL import ImageColor
                fg = luminance(ImageColor.getrgb(color))
                values = sorted((max(bg, fg)+.05)/(min(bg, fg)+.05) for bg in backgrounds)
                return values[len(values)//4]
            backgrounds = [luminance(sample.getpixel((x, y))) for y in range(sample.height) for x in range(sample.width)]
            return max(candidates, key=contrast)
        return readable_ink(ImageStat.Stat(sample).median, [preference, "#20221e", "#fff8ec"])

    def draw_text(value, zone, role):
        if not value:
            return
        x, y, r, b = pixels(zone, size)
        size_px = zone[4] * min(size) / 1080
        align = zone[5]
        if align == "column":
            # Latin words, model names and prices always keep their reading direction.
            if re.fullmatch(r"[\u3400-\u9fff，。！？、：]{1,17}", value):
                return types.draw_upright(draw, value, (x, y, r, b), size_px, role, ink)
            align = "left"
        if role in (face, lead) and (surface or artist or study == "pixel-paper" or size[0] == size[1] or (asset and layout.get("merchantFrame"))) and len(value) <= 10 and "\n" not in value:
            width = types.width(value, round(size_px), role)
            if width > r-x:
                size_px = max(.032*min(size), (r-x-2)*size_px/width)
        types.draw(draw, value, (x, y, r, b), size_px, role, ink, align, "top")

    parts = split_heading(copy["title"], layout["title"])
    lead = paired_lead(plan, face) if len(parts) == 2 else None
    artwork = artist.paint(scene, parts, face, ink, repair=repair) if artist else None
    if artwork is None:
        for index, (phrase, zone) in enumerate(parts):
            if index == 0 and face in ORNAMENTS and plan.get("lettering") != "off":
                # Give the initial its own space in the title area, including on vertical layouts.
                zone = list(zone)
                left, top, right, bottom = pixels(zone, size)
                side = min((right-left)//5, (bottom-top)//2, round(zone[4]*min(size)/1080))
                if side >= 8:
                    mark = glyphs(ORNAMENTS[face], side, types, face, False)
                    if mark is not None:
                        mark.thumbnail((side, side), Image.Resampling.LANCZOS)
                        overlay.paste(ink((left, top, left+side, top+side)), (left, top), mark)
                        axis = 1 if zone[5] == "column" else 0
                        zone[axis] += 110 * side / size[axis]
            draw_text(phrase, zone, lead if index == 0 and lead else face)
    else:
        overlay.alpha_composite(artwork)
    if artist and artwork is None:
        artist.layer = overlay.copy()
    elif artist and types.audit_text is not None:
        types.audit_text.extend(artist.samples)
    body = copy.get("posterDeck", copy.get("body")) or ""
    name = plan.get("brandKit", {}).get("name") or plan.get("profile", {}).get("name", "")
    body_text = "\n".join(dict.fromkeys(filter(None, (name, body))))
    draw_text(body_text, layout["body"], "body")
    foot = poster_footer(copy, copy.get("offer"), copy.get("terms"))
    action = poster_footer(copy)
    if copy.get("offer") and action and foot != action and foot.endswith(" · " + action):
        deal = foot[: -(len(action) + 3)]
        x, y, r, b, size_pt, align = layout["closing"]
        split = y + (b - y) * 0.52
        draw_text(deal, [x, y, r, split, size_pt * 1.12, align], "numeric")
        draw_text(action, [x, split + 0.4, r, b, size_pt, align], "body")
    else:
        draw_text(foot, layout["closing"], "body")
    return scene, overlay, box


@lru_cache(maxsize=72)
def sample_preview(recipe_id, face):
    from .poster_recipes import RECIPES
    from .typography import Typesetter

    recipe = RECIPES[recipe_id]
    plan = {"posterRecipe": recipe, "scenePhoto": "gallery/" + recipe_id, "design": {"titleFace": face}, "titleTypeface": face}
    copy = {"title": recipe["sampleTitle"], "body": "", "cta": recipe["sampleClosing"]}
    asset = SCENES / "gallery" / (recipe_id + ".webp") if recipe["style"] == "ipscene" else None
    plate, overlay, _ = compose((540, 720), plan, copy, asset, None, Typesetter())
    plate.paste(overlay, mask=overlay.getchannel("A"))
    out = BytesIO()
    plate.save(out, format="WEBP", quality=89)
    return out.getvalue()
