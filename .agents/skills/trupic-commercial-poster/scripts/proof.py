"""Rebuild the gallery with the production compositor; optionally export a proof sheet."""

import argparse
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from server.creative import prepare
from server.copy_choices import recipe_draft
from server.design import GALLERY, choose_style
from server.formats import output_spec
from server.media import inspect_upload, render
from server.poster_recipes import RECIPES, apply_recipe
from server.prompt_agent import apply_poster_layout, optimize
from server.skill_library import attach
from server.typography import SANS


def sample(recipe, folder):
    key = recipe["id"]
    photo = GALLERY["photos"][key]
    profile = {"product": photo["subject"]}
    rule = {"id": "gallery", "name": "样张", "method": "moment"}
    plan = prepare(recipe["brief"], profile, [], rule, recipe.get("reference", ""))
    asset = None
    if recipe["style"] == "ipscene":
        uploaded = folder / "character"
        inspect_upload(ROOT / "server/scenes/gallery/style-ipscene.webp", uploaded)
        asset = uploaded / "original.png"
    apply_recipe(plan, recipe, asset, "")
    plan.update(kind="poster", output=output_spec("poster", "portrait"), lettering="auto",
                visualSource="photograph" if asset else "concept", layoutOverride=True, posterOutput="layered")
    plan["design"] = choose_style(plan, recipe["style"])
    attach(plan, "poster")
    spec = {"plan": plan, "kind": "poster", "asset": str(asset or "")}
    optimize(spec, infer=False)
    copy = recipe_draft(spec)
    apply_poster_layout(plan, copy)
    render(folder, plan, copy, "poster", asset, "portrait", 0)
    with Image.open(folder / "poster.png") as poster:
        return poster.convert("RGB")


def save_sheet(cards, path, columns):
    width, height, gap = 348, 464, 16
    rows = (len(cards) + columns - 1) // columns
    sheet = Image.new(
        "RGB", (gap + columns * (width + gap), gap + rows * (height + 58)), "#f5f3ed"
    )
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(SANS), 22)
    for i, (label, img) in enumerate(cards):
        x = gap + (i % columns) * (width + gap)
        y = gap + (i // columns) * (height + 58)
        sheet.paste(img.resize((width, height), Image.Resampling.LANCZOS), (x, y))
        draw.text((x, y + height + 8), label, font=font, fill="#252b24")
    sheet.save(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheets", type=Path, help="Directory for review sheets")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "public/designs")
    args = parser.parse_args()
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    visuals = out.parent / "visuals"
    visuals.mkdir(parents=True, exist_ok=True)
    cards = {}
    with tempfile.TemporaryDirectory() as work:
        for key, recipe in RECIPES.items():
            img = sample(recipe, Path(work) / key)
            name = Path(recipe["image"].partition("?")[0]).name
            folder = visuals if key.startswith("case-") else out
            img.resize((600, 800), Image.Resampling.LANCZOS).save(folder / name, quality=90, method=5)
            cards[key] = (GALLERY["photos"][key]["title"], img)
            if key.startswith("industry-") and out.resolve() == ROOT / "public/designs":
                native = ROOT / "miniprogram/images" / (key.removeprefix("industry-") + ".jpg")
                img.resize((390, 520), Image.Resampling.LANCZOS).save(native, quality=85, optimize=True)
                if key == "industry-tea":
                    img.resize((540, 720), Image.Resampling.LANCZOS).save(native.with_name("tea-hero.jpg"), quality=87, optimize=True)
    if args.sheets:
        args.sheets.mkdir(parents=True, exist_ok=True)
        save_sheet(list(cards.values()), args.sheets / "同款海报总览.jpg", 5)
        save_sheet([cards[k] for k in ("industry-tea", "industry-auto", "style-ipscene", "case-bakery")],
                   args.sheets / "新样张预览.jpg", 4)

if __name__ == "__main__":
    main()
