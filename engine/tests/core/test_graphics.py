"""desk/graphics.py: the 5:7 compact card (STATS / LEAF / TOP RATING 1.57) drawn on the photo the Mac helper
uploads, stored as the slot's image while the clean photo is kept. The licensed fonts are not in git, so these
tests draw with Pillow's own font; the layout, keys and versions are what is checked."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from desk import board, graphics, photojobs
from desk.drafts import get_draft
from desk.tick import Tick

from .test_results import lane_drafts, rdesk, tick  # noqa: F401 - fixtures


def photo(w: int = 1000, h: int = 1400, colour=(40, 90, 160)) -> bytes:
    im = Image.new("RGB", (w, h), colour)
    for y in range(0, h, 7):                      # some detail, so the JPEG is not trivially small
        im.paste((y % 255, 60, 200 - y % 200), (0, y, w, y + 2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def stand_in_fonts(monkeypatch):
    monkeypatch.setattr(graphics, "bundled_fonts", graphics.Fonts.stand_in)


def test_the_compact_card_is_5_by_7_and_small_enough():
    spec = {"kicker": "STATS", "subject": "LEAF", "verdict": "TOP RATING 1.57"}
    full, thumb = graphics.render(photo(), spec, graphics.Fonts.stand_in())
    a, b = Image.open(io.BytesIO(full)), Image.open(io.BytesIO(thumb))
    assert a.size == (1000, 1400) and a.format == "JPEG" and len(full) <= 240_000
    assert b.size == (360, 504) and len(thumb) <= 60_000
    # the type is drawn: the lower half differs from the same photo without a card
    plain = Image.open(io.BytesIO(photo())).convert("L").crop((0, 900, 1000, 1200))
    assert a.convert("L").crop((0, 900, 1000, 1200)).tobytes() != plain.tobytes()


def test_any_photo_shape_is_cropped_to_the_card():
    full, _ = graphics.render(photo(1600, 900), {"kicker": "MAP 1", "subject": "G2 ESPORTS",
                                                 "verdict": "TAKE HAVEN 13-4"}, graphics.Fonts.stand_in())
    assert Image.open(io.BytesIO(full)).size == (1000, 1400)


def test_the_chart_card_renders():
    spec = {"kind": "chart", "kicker": "RED BULL HOME GROUND", "title": "TOP RATING",
            "rows": [{"name": n, "value": v, "note": t} for n, v, t in
                     [("leaf", "1.57", "G2"), ("keiko", "1.39", "SEN"), ("trent", "1.36", "G2")]]}
    full, _ = graphics.render(photo(), spec, graphics.Fonts.stand_in())
    assert Image.open(io.BytesIO(full)).size == (1000, 1400)


def test_without_the_fonts_production_keeps_the_clean_photo(tmp_path):
    with pytest.raises(graphics.FontsMissing):
        graphics.Fonts.bundled(tmp_path)


def test_the_upload_draws_the_card_and_keeps_the_clean_photo(rdesk):
    tick(rdesk)
    d = lane_drafts(rdesk)[0]
    did, v = d["id"], d["photos"]["1"]["v"]
    clean = photo()
    assert photojobs.upload(rdesk, str(did), "1", "thumb", str(v), photo(360, 504))[0] == 200
    assert (get_draft(rdesk, did)["photos"]["1"].get("card") or {}) == {}     # waits for the full
    assert photojobs.upload(rdesk, str(did), "1", "full", str(v), clean)[0] == 200
    s = get_draft(rdesk, did)["photos"]["1"]
    assert s["card"]["v"] == v and s["keys"]["full"] == s["card"]["full"] and s["keys"]["thumb"] == s["card"]["thumb"]
    assert s["keys"]["photoFull"].endswith(f"1-{v}-full.jpg") and "card-full" in s["keys"]["full"]
    assert rdesk.images.get(s["keys"]["photoFull"])[0] == clean               # the clean photo is kept
    served, mime = board.image(rdesk, f"/board/img/{did}/1")[0]
    assert mime == "image/jpeg" and served != clean and Image.open(io.BytesIO(served)).size == (1000, 1400)
    # slot 2 is a clean photo: no card asked for, nothing drawn
    v2 = get_draft(rdesk, did)["photos"]["2"]["v"]
    two = photo(colour=(200, 40, 40))
    photojobs.upload(rdesk, str(did), "2", "full", str(v2), two)
    s2 = get_draft(rdesk, did)["photos"]["2"]
    assert "card" not in s2 and s2["keys"]["full"].endswith(f"2-{v2}-full.jpg")
    assert rdesk.images.get(s2["keys"]["full"])[0] == two
    # the helper sends the thumb again: the card's thumb stays the one served
    photojobs.upload(rdesk, str(did), "1", "thumb", str(v), photo(360, 504, (9, 9, 9)))
    s2 = get_draft(rdesk, did)["photos"]["1"]
    assert s2["keys"]["thumb"] == s["card"]["thumb"] and s2["keys"]["photoThumb"] != s2["keys"]["thumb"]


def test_new_words_redraw_on_the_next_tick(rdesk):
    tick(rdesk)
    d = lane_drafts(rdesk)[0]
    did, v = d["id"], d["photos"]["1"]["v"]
    photojobs.upload(rdesk, str(did), "1", "thumb", str(v), photo(360, 504))
    photojobs.upload(rdesk, str(did), "1", "full", str(v), photo())
    first = get_draft(rdesk, did)["photos"]["1"]["card"]

    def edit(doc):
        doc["cards"] = {**doc["cards"], "1": {**doc["cards"]["1"], "verdict": "TAKE THE SERIES 2-0"}}
        return doc

    from desk.drafts import mutate_draft
    mutate_draft(rdesk, did, edit)
    t = Tick(rdesk, rdesk.now())
    t.cards()
    again = get_draft(rdesk, did)["photos"]["1"]
    assert again["card"]["hash"] != first["hash"] and again["card"]["v"] == v
    assert again["keys"]["photoFull"] == get_draft(rdesk, did)["photos"]["1"]["keys"]["photoFull"]
    assert t.lanes.get("cards") == "Drew 1 card."
    t2 = Tick(rdesk, rdesk.now())
    t2.cards()
    assert "cards" not in t2.lanes                                           # nothing left to draw
