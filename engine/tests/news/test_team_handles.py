"""A post that names a team only by its X handle names it when the handle is the team's name with a common word
around it (GG, VAL, Valorant, Esports, Official, Team). Draft 523 (19 Dec 2026), VALO2ASIA's award card quoted
with "Team: @NovaEsportsTeam", was held as "team Nova Esports is not named in the post". A handle that only shares
a word with the team is never the team: "Nova" is Nova Esports' roster alias, and @NovaGG is not Nova Esports."""
from __future__ import annotations

from news._resolve import resolve
from news._text import handle_names
from news._validate import team_named
from news.roster import build_roster_index

TEAMS = [{"code": "NOVA", "name": "Nova Esports", "aliases": ["Nova"], "flag": "🇭🇰"},     # as in data/roster_teams.json
         {"code": "SEN", "name": "Sentinels", "aliases": ["Sen"], "flag": "🇺🇸"}]

NOVA_523 = ("Well deserved I'm so excited to see what he does for 2027\n\nQuoting @VALO2ASIA on 2026-12-18: 🏆 #12 CN "
            "VALORANT Player of 2026 🏆\n\nMikhail \"swagzor\" Vanyushin (@swagzorrr)\nTeam: @NovaEsportsTeam\n\n"
            "VALO2ASIA Awards 2026 | Celebrating the best of CN")


def test_a_handle_is_the_name_with_common_words_around_it():
    for handle, name in [("NovaEsportsTeam", "Nova Esports"), ("TeamNovaEsports", "Nova Esports"),
                         ("Nova_Esports_Team", "Nova Esports"), ("NovaEsports", "Nova Esports"),
                         ("LOUDgg", "LOUD"), ("SentinelsVAL", "Sentinels"), ("ValorantSentinels", "Sentinels"),
                         ("OfficialFUT", "FUT"), ("KRUesports", "KRÜ Esports"), ("LEVIATANgg", "LEVIATÁN")]:
        assert handle_names(handle, name), (handle, name)
    for handle, name in [("NovaGG", "Nova Esports"), ("EsportsNova", "Nova Esports"),
                         ("NovaEsportsFans", "Nova Esports"), ("TheSentinels", "Sentinels"), ("FUTbol", "FUT"),
                         ("URgg", "UR"), ("LOUD", "LOUD")]:                   # a short name alone, as before
        assert not handle_names(handle, name), (handle, name)
    assert not handle_names("NovaGG", "Nova", affixes=False)                # an alias is matched whole


def roster():
    return build_roster_index([{"handle": "swagzor", "flag": "🇷🇺", "flag_verified": True, "team_code": "NOVA"}],
                              [dict(t) for t in TEAMS])


def resolved(body: str, team: str, idx):
    ev = {"is_news": True, "kind": "REPORT", "team": team, "action": "award", "certainty": "reported",
          "evidence_quote": "Team"}
    return resolve(ev, body=body, idx=idx, certainty="reported", tier=None, lane="x", source_key="x:VCTCNPosting",
                   author="VCTCNPosting", speaker_team=None, credited=["VALO2ASIA"], background_names=[])


def test_draft_523_names_nova_esports_by_its_handle():
    idx = roster()
    out = resolved(NOVA_523, "Nova Esports", idx)
    assert out["reason"] is None and out["resolved"]["team"]["name"] == "Nova Esports"
    assert resolved(NOVA_523.replace("@NovaEsportsTeam", "@TeamNovaEsports"), "Nova", idx)["reason"] is None
    # a handle that only shares a word with the team, even its one-word alias, is not the team
    for other in ("@NovaGG", "@NovaEsportsFans", "@EsportsNova"):
        out = resolved(NOVA_523.replace("@NovaEsportsTeam", other), "Nova Esports", idx)
        assert out["reason"] == "team Nova Esports is not named in the post", other


def test_the_event_gate_reads_the_handle_too():
    # check_event's own gate, for a team whose account the desk's official accounts do not list
    assert team_named(NOVA_523, "Nova Esports", {})
    assert not team_named(NOVA_523.replace("@NovaEsportsTeam", "@NovaEsportsFans"), "Nova Esports", {})


G2_287 = "🥈 @sato_pequeno termina como vice-campeão do Red Bull Home Ground 2026 com a @G2VALORANT https://t.co/x"


def test_an_account_the_desk_gives_the_team_names_it():
    """Draft 287 (THESPIKEBR): "com a @G2VALORANT". check_event took the handle from the desk's own accounts table
    (official_accounts), but resolve's roster gate did not read the table and held it as "team G2 Esports is not
    named in the post". A handle with the team's short name ("G2" + VALORANT) can't be told from one that only
    shares a word (@NovaGG) by spelling, so the table decides."""
    idx = build_roster_index([{"handle": "sato", "flag": "🇧🇷", "flag_verified": True, "team_code": "G2"}],
                             [{"code": "G2", "name": "G2 Esports", "aliases": ["G2"], "flag": "🇺🇸"},
                              *[dict(t) for t in TEAMS]])
    ev = {"is_news": True, "kind": "REPORT", "team": "G2 Esports", "person": "sato", "action": "runner-up",
          "certainty": "reported", "evidence_quote": "vice-campeão"}
    table = {"g2valorant": {"kind": "team", "team": "G2", "person": None, "names": ["G2", "G2 Esports"]},
             "novagg": {"kind": "person", "team": "NOVA", "person": "someone", "names": []}}

    def run(body, accounts):
        return resolve(dict(ev), body=body, idx=idx, certainty="reported", tier=None, lane="x",
                       source_key="x:THESPIKEBR", author="THESPIKEBR", speaker_team=None, credited=[],
                       background_names=[], official_accounts=accounts)["reason"]

    assert run(G2_287, None) == "team G2 Esports is not named in the post"          # as before, with no table
    assert run(G2_287, table) is None
    nova = {**ev, "team": "Nova Esports", "person": None}
    assert resolve(nova, body="Congrats @NovaGG", idx=idx, certainty="reported", tier=None, lane="x",
                   source_key="x:a", author="a", speaker_team=None, credited=[], background_names=[],
                   official_accounts=table)["reason"] == "team Nova Esports is not named in the post"   # a person's account
