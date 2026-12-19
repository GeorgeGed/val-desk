"""Result copy in George's verbs (copy4, 19 Dec 2026), counted from his own @PolymarketVAL result posts: a series
he writes in the past tense, "took down" (18 of 35 series lines since June; "They took down LOUD 🇧🇷 2-0"), a grand
final "took down ... 3-2 in the grand final" (12 Dec), a loss "lost 2-1 to", the higher score first, never "fell
to". A live map keeps the present tense his live map posts use ("LOUD take Split 13-7 and go 1-0 up on 100
Thieves", 6 Sep), and so does the deciding map's "take the series" (24 and 26 Sep). Plain past tense everywhere,
so no verb has to agree with a team name: his own posts write "Sentinels have" and "Masterclass has"."""
from __future__ import annotations

from desk import results


def series(a=("Sentinels", "us"), b=("G2 Esports", "us"), score=(2, 1), stage="Playoffs") -> dict:
    return {"teams": [{"name": a[0], "cc": a[1]}, {"name": b[0], "cc": b[1]}], "winner": 0, "series": list(score),
            "bo": 3, "stage": stage, "event": "Red Bull Home Ground 2026"}


def test_one_sides_series_in_his_words():
    assert results.series_result(2, 1, "G2 🇺🇸") == "took down G2 🇺🇸 2-1"
    assert results.series_result(0, 2, "G2 🇺🇸") == "lost 2-0 to G2 🇺🇸"          # the higher score first
    assert results.series_result(1, 1, "G2 🇺🇸") == "drew 1-1 with G2 🇺🇸"        # a Bo2 can end level


def test_no_verb_agrees_with_the_team(seed_idx):
    for name in ("Sentinels", "FNATIC"):                                     # "have" for one, "has" for the other
        doc = series(a=(name, "us"))
        copy = results.series_copy(doc, seed_idx)
        assert copy.startswith("NEW 🚨: ") and " took down G2 🇺🇸 2-1" in copy
        gf = results.series_copy({**doc, "stage": "Grand Final"}, seed_idx)
        assert " won Red Bull Home Ground 🏆\n\n" in gf and gf.endswith(" took down G2 🇺🇸 2-1 in the grand final")
        assert not any(w in copy + gf for w in (" has ", " have ", " take the series", " fell "))


def test_a_live_map_keeps_the_present_tense(seed_idx):
    doc = series()
    lotus = {"n": 1, "map": "Lotus", "scores": [13, 6], "winner": 0}
    assert results.map_copy(doc, lotus, seed_idx, deciding=False) == "NEW 🚨: Sentinels 🇺🇸 take Lotus 13-6 against G2 🇺🇸"
    assert results.map_copy(doc, lotus, seed_idx, deciding=True).endswith("\n\nSentinels take the series 2-1")
    assert results.series_card(doc, seed_idx)["verdict"] == "TAKE THE SERIES 2-1"             # the card is unchanged
