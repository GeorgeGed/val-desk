"""Intake phase 7: a news account's own post relaying an interview quote is a Quotes-tab card through the tick, with
the news account as its viaAccount and, when the post names no other source, its source (desk/relayquotes.py)."""
from __future__ import annotations

from desk.store import DRAFTS
from desk.tick import run_tick
from tests.core.test_relayed_quotes import QUOTE_VERDICT, _quote_calls

BERKE = ("Team Liquid's manager Berke 🇹🇷 addresses the organization's offseason decisions:\n\n\"We didn't bring Kimmie "
         "(Kicks) 🇪🇪 back because we ran out of options. When he finished his tryouts with us, he needed to give MDR "
         "an answer. The last thing we wanted was for him to miss out on an opportunity becase of us\"")
CHOICE = {"usable": True, "reason": "why Kicks left", "speaker": "Berke", "passage": 1, "first": 1, "last": 3,
          "topic": "on Kicks", "source": ""}


def test_a_news_accounts_quote_is_a_quotes_card_it_is_credited_on(desk, fake, monkeypatch):
    calls = _quote_calls(monkeypatch, CHOICE)
    fake.x_items = [fake.item(1, BERKE, author="Sheep_VALORANT", source_key="x:Sheep_VALORANT",
                              posted_at="2026-12-13T11:50:00.000Z")]
    fake.verdicts["x:1"] = {**QUOTE_VERDICT, "person": None, "headline": "Team Liquid's Berke on Kicks",
                            "subjects": [], "quote_news": True}
    out = run_tick(desk)
    assert out["drafted"] == 1 and len(calls) == 1 and fake.calls["write_draft"] == []
    [d] = [d for d in desk.store.query(DRAFTS) if d.get("lane") == "quotes"]
    assert (d["via"], d["viaAccount"], d["category"]) == ("xquote", "Sheep_VALORANT", "quote")
    assert d["caption"].startswith("🎙️ Berke on Kicks:\n\n\"We didn't bring Kimmie (Kicks)")
    assert d["caption"].endswith("\n\n[@Sheep_VALORANT, Dec 13]")
    assert [s["who"] for s in d["sources"]] == ["Sheep_VALORANT"]
