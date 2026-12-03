"""Tests for declarative JSON portrait poster engine and reference-to-JSON reverse pipeline."""
import base64
import io
from pathlib import Path

from PIL import Image

from server import app as server_app
from server import portrait_templates, poster_reverse


def test_all_nine_json_templates_render_and_support_themes():
    catalog = portrait_templates.public_catalog()
    assert len(catalog) >= 9
    for key in (
        "club-sticker",
        "coffee-macro",
        "market-cut",
        "pear-manifesto",
        "neon-exhibit",
        "duck-release",
        "duotone-story",
        "swiss-spec",
        "editorial-frame",
    ):
        assert key in catalog
        assert catalog[key]["schema"]["version"] == 1
        assert len(catalog[key]["themes"]) >= 3
        im = portrait_templates.render(key, {})
        assert im.size == portrait_templates.SIZE

    # Theme switching produces visibly distinct output
    default_img = portrait_templates.render("neon-exhibit", {"theme": "default"})
    alt_img = portrait_templates.render("neon-exhibit", {"theme": "signal-orange"})
    assert default_img.tobytes() != alt_img.tobytes()


def test_reverse_poster_produces_runnable_json(tmp_path):
    ref = tmp_path / "neon_ref.png"
    im = Image.new("RGB", (300, 400), "#FFFFFF")
    # Paint a bright neon green border to trigger the framed exhibition archetype
    for x in range(300):
        for y in range(16):
            im.putpixel((x, y), (0, 255, 56))
            im.putpixel((x, 399 - y), (0, 255, 56))
    for y in range(400):
        for x in range(16):
            im.putpixel((x, y), (0, 255, 56))
            im.putpixel((299 - x, y), (0, 255, 56))
    im.save(ref)

    res = poster_reverse.reverse_poster(ref)
    assert res["baseId"] == "neon-exhibit"
    assert res["template"]["version"] == 1
    assert "tokens" in res and "accent" in res["analysis"]
    rendered = portrait_templates.render_spec(res["template"], {})
    assert rendered.size == portrait_templates.SIZE


def test_portrait_api_catalog_theme_and_reverse(tmp_path):
    client = server_app.app.test_client()
    r = client.get("/api/portrait-templates")
    assert r.status_code == 200
    data = r.get_json()
    assert "neon-exhibit" in data
    assert "swiss-spec" in data
    assert len(data["neon-exhibit"]["themes"]) >= 3

    # Render with theme via API
    r2 = client.post("/api/portrait-templates/swiss-spec", json={"title": "APEX-01", "theme": "obsidian-gold"})
    assert r2.status_code == 200
    raw = base64.b64decode(r2.get_json()["png"])
    with Image.open(io.BytesIO(raw)) as out:
        assert out.size == portrait_templates.SIZE

    # Upload a reference image and reverse it into a JSON poster via API
    buf = io.BytesIO()
    Image.new("RGB", (240, 320), "#1410C8").save(buf, format="PNG")
    buf.seek(0)
    up = client.post("/api/assets", data={"image": (buf, "ref.png")}, content_type="multipart/form-data")
    assert up.status_code == 200
    asset_id = up.get_json()["id"]

    rev = client.post("/api/portrait-templates/reverse", json={"reference": asset_id})
    assert rev.status_code == 200
    payload = rev.get_json()
    assert payload["baseId"] == "duotone-story"
    assert payload["template"]["version"] == 1
    assert len(base64.b64decode(payload["png"])) > 1000


def test_appetite_guardrail_protects_food_color():
    import numpy as np
    bakery = Path("server/scenes/bakery.webp")
    # Even on neon-exhibit (which defaults to bw_contrast), food copy must keep warm appetizing color
    im = portrait_templates.render("neon-exhibit", {
        "english": "AUTUMN BAKERY POP-UP",
        "title": "黄油与麦香",
    }, photo=bakery)
    # Sample center of the photo frame (48, 326, 852, 1020) and verify non-grey chroma
    crop = np.asarray(im.crop((200, 520, 700, 860)), dtype=np.int16)
    chroma = (crop.max(axis=2) - crop.min(axis=2)).mean()
    assert chroma > 18, f"Expected appetizing color chroma, got greyscale {chroma}"


def test_write_template_copy_skill_api():
    client = server_app.app.test_client()
    r = client.post(
        "/api/portrait-templates/duck-release/write-copy",
        json={"brief": "宇治抹茶拿铁上新，第二杯半价，周末门店同步"},
    )
    assert r.status_code == 200
    payload = r.get_json()
    assert payload["skill"]["name"] == "hiccai-wenan"
    fields = payload["fields"]
    assert fields["title"] and fields["tag1"]
    # Generated fields must render cleanly with zero validation error
    im = portrait_templates.render("duck-release", fields)
    assert im.size == portrait_templates.SIZE


