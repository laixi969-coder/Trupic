"""Measure the reading groups once for framed and full-bleed poster layouts."""

import re

from .visual_review import LayoutOverflow
from .campaign import poster_footer


def grid_layout(size, ts, brand, copy, detail, mode, first, *, body="", logo=False, has_picture=True, group_offer=False, style=None, direction=None):
    w, h = size
    unit = min(size)
    margin = round(unit * (0.035 + 0.045 * style["calmArea"] if style else 0.05))
    wide = w > h
    framed = mode == "framed"
    split = round(w * (0.54 if first == "product" else 0.46))
    x = split if wide and not framed and has_picture else margin
    width = w - split - margin if wide and framed and has_picture else w - margin - x
    title = copy["title"]
    offer, terms = copy.get("offer"), copy.get("terms")
    # Bundle covers carry the complete merchant facts. Keep every non-duplicate clause.
    support = detail or re.split(r"[。！？]", copy.get("body", ""))[0]
    if body:
        displayed = {part.strip() for value in (brand, title, offer, terms, copy.get("cta"))
                     for part in re.split(r"[；;。]", value or "")}
        support = "；".join(part for part in re.split(r"[；;。]", body)
                           if part.strip() and part.strip() not in displayed)
    elif copy.get("writingSkill", {}).get("posterHeadings") or copy.get("engine") == "商家定稿":
        support = copy.get("posterDeck", copy.get("body", ""))
    elif offer:
        support = ""
    if support == terms:
        support = ""
    title_ratio = (0.21 if wide else 0.144) if first == "title" else 0.085
    title_size = round(unit * title_ratio)
    if ts.width(title.replace("\n", ""), title_size, "display") > width:
        title = re.sub(r"([，。！？：])(?=.)", r"\1\n", title, count=1)
    # The renderer keeps explicit lines and short headlines intact. Measure them
    # at their fitted width before reserving space for the photograph.
    if "\n" in title or len(title) <= 9:
        longest = max(ts.width(line, title_size, "display") for line in title.split("\n"))
        if longest > width - 3:
            title_size = max(7, int(title_size * (width - 4) / longest))
    # Each gap precedes its line. Price and conditions are read together.
    heading = (title, "display", title_size / unit, 0.021)
    price_size = .17 if first == "offer" else .064
    if group_offer and offer and len(offer) <= 12:
        # Keep a short product label and its price on one line.
        length = ts.width(offer, round(unit * price_size), "numeric")
        price_size *= min(1, (width - 6) / max(1, length))
    deal = [(offer, "numeric", price_size, 0.020),
            (terms, "body", 0.036, 0.009)]
    groups = [(brand, "body", 0.029, 0)]
    if logo:
        groups.insert(0, ("logo", "logo", 0.065, 0))
    if copy.get("writingSkill", {}).get("posterHeadings") and not group_offer:
        groups.extend([heading, (support, "body", 0.040, 0.015),
                       (poster_footer(copy, offer, terms), "body", 0.032, 0.018)])
    else:
        if first == "offer" and offer:
            groups.extend(deal)
            if copy["title"] != offer:
                groups.append(heading)
        else:
            groups.append(heading)
            groups.extend(deal)
        groups.extend([(support, "body", 0.036, 0.015), (copy.get("cta"), "display", 0.033, 0.027)])
    available = h - 2 * margin if wide or not has_picture else round(h * 0.55) - margin
    if group_offer and not wide:
        available = max(available, round(h * 0.66) - margin)

    def measure(scale):
        lines = []
        height = 0
        for value, role, ratio, spacing in groups:
            if not value:
                continue
            points = max(7, round(unit * ratio * scale))
            if group_offer and value in (offer, terms):
                # Reserve actual phone-readable type before fitting the other groups.
                points = max(points, round(w * (0.029 if value == offer else 0.022)))
            if role == "logo":
                block = points
            else:
                rows, ascent, descent, step = ts.measure(value, points, role, width - 3)
                block = max(4, ascent + descent + (len(rows) - 1) * step + 4)
            height += round(unit * spacing) if lines else 0
            lines.append((value, role, points, height, block))
            height += block
        return lines, height

    scale = 1.0
    lines, height = measure(scale)
    while height > available and scale > 0.22:
        scale *= 0.88
        lines, height = measure(scale)
    if height > available:
        raise LayoutOverflow("已确认的文字超出照片编排字区。")
    if wide or not has_picture:
        top = (h - height) // 2
        photo = (w - split + margin, margin, w - margin, h - margin) if framed else (0, 0, x - margin, h)
    elif framed:
        top = margin
        photo = (margin, top + height + margin, w - margin, h - margin)
    else:
        top = h - margin - height
        photo = (0, 0, w, top - margin)
    if (direction or style) and has_picture:
        l, t, r, b = photo
        edge = direction["textEdge"] if direction else style["quietX" if wide else "quietY"]
        if wide and edge == ("right" if framed else "left"):
            x, photo = w - x - width, (w - r, t, w - l, b)
        if not wide and edge == ("bottom" if framed else "top"):
            top, photo = h - top - height, (l, h - b, r, h - t)
        if direction:
            l, t, r, b = photo
            inset = (1 - direction["scale"]) / 2
            mx, my = round((r-l)*inset), round((b-t)*inset)
            photo = (l+mx, t+my, r-mx, b-my)
    entries = [
        (value, role, points, (x, top + y, x + width, top + y + block))
        for value, role, points, y, block in lines
    ]
    return photo, entries


def sale_layout(size, ts, copy, brand, first, aspect, *, repair=False):
    """Fit the actual headline, deal and conditions around an uncropped original.

    Try a full-width image and a two-column masthead. Keep the larger subject
    among the layouts that can print every line at phone size.
    """
    w, h = size
    unit = min(size)
    margin = round(unit * .046)
    gap = round(unit * .016)
    width = w - 2 * margin
    title, offer, terms = copy["title"], copy["offer"], copy["terms"]
    if not title or not terms or title == offer:
        return None
    if any(copy.get(k) for k in ("body", "posterDeck", "cta")):
        return None
    if w > h or not .66 <= aspect <= 1.8:
        return None

    def line(value, role, limit, ratio, rows=1):
        points = round(unit * ratio)
        floor = round(unit * (.055 if role != "body" else .03))
        while points >= floor:
            lines, asc, desc, step = ts.measure(value, points, role, limit - 4)
            if len(lines) <= rows and all(ts.line_width(runs, points, role) <= limit - 4 for runs, _, _ in lines):
                return value, role, points, asc + desc + (len(lines) - 1) * step + 5
            points -= max(1, round(unit * .003))

    def place(row, left, top, span):
        return (*row[:3], (left, top, left + span, top + row[3]))

    priority = first == "offer"
    price = line(offer, "numeric", width, .125 if priority else .078)
    conditions = line(terms, "body", width, .041, 2)
    if not price or not conditions:
        return None
    price_top = h - margin - price[3] - gap - conditions[3]
    footer = [place(price, margin, price_top, width),
              place(conditions, margin, price_top + price[3] + gap, width)]
    candidates = []
    name = line(brand, "body", width, .034) if brand else None
    if brand and not name:
        return None
    heading = line(title, "display", width, .074 if priority else .096, 2)
    if heading:
        title_top = price_top - heading[3] - gap * 2
        height = title_top - margin - (name[3] + gap if name else 0)
        pw = min(w, round(height * aspect))
        ph = round(pw / aspect)
        if pw >= w * .59:
            x = (w - pw) // 2
            y = (height - ph) // 2
            lines = [place(heading, margin, title_top, width), *footer]
            if name:
                lines.insert(0, place(name, margin, height + margin, width))
            candidates.append((pw, (x, y, x + pw, y + ph), lines))

    # A square cover can use the side of the photograph for a short two-line title.
    side = price_top - margin
    pw = min(round(side * aspect), round(w * .67))
    ph = round(pw / aspect)
    span = w - pw - margin * 2
    if pw >= w * .54 and len(title) <= 12 and "\n" not in title:
        text = re.sub(r"([，。！？])(?=.)", r"\1\n", title, count=1)
        if "\n" not in text and len(text) >= 6:
            split = (len(text) + 1) // 2
            text = text[:split] + "\n" + text[split:]
        heading = line(text, "display", span, .099, 2)
        name = line(brand, "body", span, .033, 2) if brand else None
        if heading and (name or not brand):
            height = heading[3] + (name[3] + 2 * gap if name else 0)
            if height < ph - margin:
                y = (side - ph) // 2
                left, top = pw + margin, (side - height) // 2
                lines = [place(heading, left, top + height - heading[3], span), *footer]
                if name:
                    lines.insert(0, place(name, left, top, span))
                candidates.append((pw, (0, y, pw, y + ph), lines))
    if candidates:
        _, photo, lines = sorted(candidates, key=lambda c: c[0], reverse=not repair)[0]
        return photo, lines
