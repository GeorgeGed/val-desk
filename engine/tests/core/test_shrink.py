"""Every image crosses the connector small: quote photos and uploads are stored card-size with a thumb,
and anything big that was stored earlier is re-encoded on the way out."""
from __future__ import annotations

import base64
import io

from PIL import Image, ImageFilter

from desk import board, shrink
from desk.drafts import get_draft
from desk.ingest import ingest_quotes


def big_photo(w: int = 1500, h: int = 2100, quality: int = 97) -> bytes:
    """A photo-like JPEG well over the connector budget: blurred noise over a colour gradient."""
    noise = Image.effect_noise((w, h), 60).filter(ImageFilter.GaussianBlur(1.2))
    grad = Image.linear_gradient("L").resize((w, h))
    im = Image.merge("RGB", (noise, grad, Image.blend(noise, grad, 0.5)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def size_of(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_card_makes_a_small_full_and_thumb():
    raw = big_photo()
    assert len(raw) > 600 * 1024
    full, thumb = shrink.card(raw)
    assert len(full) <= shrink.FULL_MAX and len(thumb) <= shrink.THUMB_MAX
    assert size_of(full) == (1000, 1400) and size_of(thumb) == (360, 504)


def test_quote_photos_are_stored_card_size_with_a_thumb(desk):
    raw = big_photo()
    card = {"id": "c0ffee000001", "speaker": "tarik", "text": 'tarik on worlds:\n\n"We are so back, honestly so back"',
            "vod": "https://www.twitch.tv/videos/1", "at": 10, "date": "2026-12-13", "subjects": ["tarik"],
            "photos": [base64.b64encode(raw).decode(), base64.b64encode(raw).decode()]}
    status, out = ingest_quotes(desk, {"day": "2026-12-13", "cards": [card]})
    assert status == 200 and out["created"] == 1
    draft_id = out["drafts"]["c0ffee000001"]
    (full, mime), _ = board.image(desk, f"/board/img/{draft_id}/1")
    (thumb, _), _ = board.image(desk, f"/board/img/{draft_id}/1", {"s": "thumb"})
    assert mime == "image/jpeg" and len(full) <= shrink.FULL_MAX and size_of(thumb) == (360, 504)
    slot = get_draft(desk, draft_id)["photos"]["1"]
    assert slot["keys"]["thumb"] != slot["keys"]["full"]


def test_board_upload_gets_a_thumb(desk):
    status, out = ingest_quotes(desk, {"day": "2026-12-13", "cards": [{
        "id": "c0ffee000002", "speaker": "tarik", "text": 'tarik:\n\n"Another line that is long enough to count"',
        "vod": "", "at": 0, "date": "2026-12-13", "subjects": ["tarik"], "photos": []}]})
    draft_id = out["drafts"]["c0ffee000002"]
    got = board.post(desk, f"/board/draft/{draft_id}/photo/2",
                     {"base64": base64.b64encode(big_photo()).decode(), "mime": "image/jpeg"})
    assert got.get("ok") is True
    (thumb, _), _ = board.image(desk, f"/board/img/{draft_id}/2", {"s": "thumb"})
    (full, _), _ = board.image(desk, f"/board/img/{draft_id}/2")
    assert size_of(thumb) == (360, 504) and len(full) <= shrink.FULL_MAX


def test_big_stored_images_are_shrunk_on_the_way_out():
    raw = big_photo()
    out, mime = shrink.serve("q/old/1.jpg", raw, "image/jpeg")
    assert mime == "image/jpeg" and len(out) <= shrink.SERVE_MAX
    small = b"\xff\xd8\xff" + b"0" * 1000
    assert shrink.serve("q/small/1.jpg", small, "image/jpeg") == (small, "image/jpeg")
