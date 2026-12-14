"""Cheap batched triage (NEWS-PORT §9 step 4). OWNER: news builder.

One haiku call per 15 posts with the "is it news" half of extract-event.md (cached system prompt).
Deterministic rules on top of the model's verdicts:
  - RESULT is not news in the beta (the results lane is not built).
  - A rumour on a kind outside PERSON_KINDS + TEAM_KINDS is not news; a roster rumour becomes reported.
  - A confirmed claim from a non-official source becomes reported, unless a trusted reporter relays an
    OFFICIAL announcement (§4 gate 13), or the post quotes the story's own team, person or league account
    naming its subject: that is their own announcement, confirmed (round 2, draft 180).
  - A signal (or discovery) source stays a lead: its score is capped below draft_min_score unless the
    post relays a report (credits, a quoted post, an X status link or a news-site link; §4 gate 20).
"""
from __future__ import annotations

import json
import re
from typing import Any

from ._jsre import js
from ._text import has_word
from ._validate import (PERSON_KINDS, QUOTE_LINE, TEAM_KINDS, _NEWS_SITE, _OFFICIAL_RELAY, _X_STATUS, account_is_about,
                        clean_name, handle_of)
from .claude import ClaudeError, call_tool
from .prefilter import split_title
from .prompts import NEWS_CATEGORIES, TRIAGE_TOOL, triage_system
from . import splits
from .roster import find_person, find_team, resolve_subjects, team_names_of
from .types import DeskConfig, ErrorRow, RawItem, RosterIndex, SourceRec, SpendRow, Subject, Verdict

BATCH = 15
MAX_TOKENS = 4096
_CREDIT_CUE = js("\\b(according to|via|per|credits?|cr|h/t|hat tip|sources?|thanks to|reported by)\\s*:?\\s*(?:[^\\n]{0,40}?\\s)?@\\w{1,15}", "i")
_REPORTS_CUE = js("@\\w{1,15}\\s+(reports?|reported|says|claims|understands)\\b", "i")


def category_for(kind: str, suggested: str = "") -> str:
    if kind in PERSON_KINDS:
        return "roster"
    if suggested in NEWS_CATEGORIES and suggested != "roster":
        return suggested
    return {"STATEMENT": "official", "REPORT": "drama", "GAME_UPDATE": "update"}.get(kind, "other")


def relays_report(text: str) -> bool:
    return bool(QUOTE_LINE.search(text) or _X_STATUS.search(text) or _NEWS_SITE.search(text)
                or _CREDIT_CUE.search(text) or _REPORTS_CUE.search(text))


def _source_label(item: RawItem, src: SourceRec | None) -> str:
    if item.get("lane") == "x" and item.get("author"):
        return "@" + str(item["author"])
    return str((src or {}).get("handle") or item.get("author") or item.get("source_key") or "")


def post_payload(item: RawItem, src: SourceRec | None) -> dict[str, Any]:
    title, body = split_title(item)
    return {
        "key": item.get("key"),
        "source": _source_label(item, src),
        "source_tier": (src or {}).get("tier"),
        "speaker": (src or {}).get("speaker") or None,
        "speaker_team": (src or {}).get("speaker_team") or None,
        "published_at": item.get("posted_at") or None,
        "title": title or None,
        "post": body,
    }


# A result that sends a team to (or out of) a VCT event, or wins it a title, is news on this desk
# (13 Dec 2026: Xipto Esports and QT DIG∞ qualifying for VCT Pacific Kickoff were rejected as chatter).
# Going through to a stage inside an event (playoffs, a final) stays a match result for the results lane.
_VCT_EVENT = (r"(?:the\s+)?#?(?:vct\w*|valorant\s+champions|kick-?off|masters|champions|ascension|lcq|last\s+chance|"
              r"pacific|emea|americas|china)\b")
_QUALIFY = re.compile(
    r"\bqualif(?:y|ies|ied|ying|ication)\b[^.!?\n]{0,40}?\b(?:for|to|at)\s+" + _VCT_EVENT
    + r"|\b(?:eliminated\s+from|knocked\s+out\s+of|out\s+of|no\s+longer\s+qualify\s+for)\s+" + _VCT_EVENT
    + r"|\b(?:headed|heading|going|through|off|advance[sd]?|on\s+their\s+way)\s+(?:to|at)\s+" + _VCT_EVENT
    + r"|\b(?:secure[sd]?|book(?:s|ed)?|clinch(?:es|ed)?|earn(?:s|ed)?)\s+(?:a|their|the)\s+(?:spot|place|slot|ticket|berth)"
      r"\s+(?:at|in|for|to)\s+" + _VCT_EVENT
    + r"|\b(?:won|wins?|claim(?:s|ed)?|lift(?:s|ed)?)\s+the\s+(?:\w+\s+){0,3}?(?:title|trophy)\b|\bcrowned\b",
    re.I)


# xall lane (14 Dec 2026), with aggregatorNews on: standings, seeding and firsts the news pages post are news even when
# the model calls them a match result ("SENTINELS SECURE 1ST SEED AT RED BULL", "T1 AND TENZ HAVE WON A GAME" with
# "their first win together"). A plain win, loss or knock-out has none of these words and stays the results lane's.
# "Final group standings" alone is not on the list: a post whose words only say the table is out (the table is an
# image) made a card with nothing in it in the drafting replay.
_NOTABLE = re.compile(
    r"\b(?:\d(?:st|nd|rd|th)|first|second|third|fourth|top|#\d)\s+seed\b"
    r"|\b(?:won|wins|tops?|topped)\s+(?:the\s+|their\s+)?group\b"
    r"|\bfinish(?:es|ed|ing)?\s+(?:at\s+the\s+)?(?:top|first|1st)\s+(?:of|in)\b"
    r"|\bbye\s+(?:in|into|to)\b"
    r"|\bfirst\s+(?:win|victory|loss|defeat|game|match|series|map|title|trophy)\s+(?:together|with|for|as|since|of|ever)\b"
    r"|\bfor\s+the\s+first\s+time\b|\bfirst\s+time\s+(?:in|since)\b|\bdebut\w*|\b(?:win(?:ning)?|unbeaten)\s+(?:streak|run)\b"
    r"|\bunbeaten\b|\bundefeated\b|\brecord\b|\bha(?:ve|s)\s+(?:finally\s+)?won\s+(?:a|their\s+first)\s+(?:game|map|match|series)\b"
    r"|\bestrei\w*|\bestren\w*|\bprimeir[ao]\s+vit[oó]ria\b|\bprimera\s+victoria\b|\bpela\s+primeira\s+vez\b"
    r"|\bpor\s+primera\s+vez\b|\binvict\w*|\brecorde\b|\br[eé]cord\b",
    re.I)
# A post whose words only say a table is out, the table being an image: triage still called RocketBullets' "Final
# Group Standings of Red Bull Home Ground. Did any team surprise you?" news after being told it is not (14 Dec,
# re-run of the drafting replay), and the card said only that the standings "have reportedly been published".
_TABLE = re.compile(r"\b(?:standings|table|tabela|classifica[cç][aã]o|clasificaci[oó]n)\b|順位", re.I)
_LINKS_TAGS = re.compile(r"https?://\S+|[@#][\w.]+")
# Places or scores in the post's own words ("1st", "2位", "#3", "1. SEN", "3-1"): then the words carry the table.
_RANKING = re.compile(r"\b[1-9](?:st|nd|rd|th)\b|[1-9]位|#[1-9]\b|(?m:^\s*[1-9][.)]\s)|\b\d{1,2}\s*[-–:]\s*\d{1,2}\b")
TABLE_ONLY_WORDS = 15
TABLE_KINDS = ("REPORT", "GAME_UPDATE")      # a post about a table, a bracket or a draw: one card
# The one-card rule needs the post's own words to be a table, a bracket, a draw or a qualification list. A report that
# carries a second, unrelated team story ("G2 reportedly sold. LOUD reportedly drop their sponsor.") keeps both cards
# (merge review, 14 Dec 2026: George wants more news, not fewer).
_BRACKET = re.compile(
    r"\b(?:standings|table|bracket|seed(?:s|ed|ing)?|bye|groups?|group\s+stage|playoffs?|quarter-?finals?|"
    r"semi-?finals?|draw|eliminated|knocked\s+out|qualif\w*|lcq|last\s+chance|top\s+\d+|tabela|classifica\w*|"
    r"clasifica\w*|chaves?|grupos?|eliminad[ao]s?|cuartos|semifinal\w*|sorteio|sorteo)\b|順位|グループ|プレーオフ|トーナメント",
    re.I)


# George, 14 Dec 2026: "only famous lineups". A match the post presents as a first, a debut, a streak or a record is
# news only for a famous team or star player: T1 with TenZ, Sacy's debut as T1's coach, LOUD's first win with its new
# roster. Kickoff brings dozens of new rosters' first wins, and the rest are match_chatter. Seeds, standings,
# qualifying and titles are not firsts: they stay news for every team. The setting famousTeams adds teams by name.
FAMOUS_TEAM_CODES = frozenset({"SEN", "LOUD", "100T", "NRG", "G2", "C9", "LEV", "FNC", "TH", "VIT", "KC", "NAVI", "TL",
                               "PRX", "DRX", "T1", "GEN", "ZETA", "EDG", "BLG", "FPX"})
FAMOUS_PEOPLE = frozenset({"tenz", "aspas", "demon1", "yay", "scream", "derke", "boaster", "chronicle", "less", "sacy",
                           "f0rsaken", "jinggg", "something", "alfajer", "zekken", "kingg", "saadhak", "nats", "asuna",
                           "zellsis", "mako", "buzz", "t3xture", "meteor"})
# Spellings safe to look for in a post's own words ("T1 AND TENZ HAVE WON A GAME"); "yay", "Less" and "something" are
# words too, so they count only as the story's person.
_STAR_WORDS = re.compile(r"\b(?:tenz|aspas|demon1|derke|boaster|sacy|f0rsaken|jinggg|alfajer|zekken|kingg|saadhak|"
                         r"zellsis|t3xture)\b", re.I)
_FIRST = re.compile(
    r"\bfirst\s+(?:win|victory|loss|defeat|game|match|series|map)\b|\bfor\s+the\s+first\s+time\b"
    r"|\bfirst\s+time\s+(?:in|since)\b|\bdebut\w*|\b(?:win(?:ning)?|unbeaten|losing)\s+(?:streak|run)\b|\bstreak\b"
    r"|\bunbeaten\b|\bundefeated\b|\brecord\b|\bha(?:ve|s)\s+(?:finally\s+)?won\s+(?:a|their\s+first)\s+(?:game|map|match|series)\b"
    r"|\bsince\s+(?:\w+\s+){0,2}(?:19|20)\d\d\b"
    r"|\bestrei\w*|\bestren\w*|\bprimeir[ao]\s+(?:vit[oó]ria|partida|mapa|jogo|s[eé]rie)\b|\bprimera\s+victoria\b"
    r"|\bpela\s+primeira\s+vez\b|\bpor\s+primera\s+vez\b|\binvict\w*|\brecorde\b|\br[eé]cord\b|\bracha\b"
    r"|\bdesde\s+(?:\w+\s+){0,2}(?:19|20)\d\d\b|\bpremi[eè]re\s+victoire\b|\bilk\s+(?:galibiyet|ma[cç])\w*"
    r"|初勝利|初白星|初戦|初陣|デビュー|連勝|連敗|첫\s*승|데뷔|연승",
    re.I)
_MATCH = re.compile(
    r"\b(?:won|wins?|winning|beat(?:s|en)?|defeat\w*|lost|loses?|losing|loss|victor\w*|sweep\w*|swept|maps?|series"
    r"|games?|match(?:es)?|venc\w*|vit[oó]ria|derrota\w*|partidas?|partidos?|jogos?|mapas?|gan[aóo]\w*|victoire|"
    r"d[eé]faite|galibiyet\w*|ma[cç])\b|\b\d{1,2}\s*[-–:]\s*\d{1,2}\b|勝利|白星|敗北|試合|勝ち|負け|撃破|승리|경기",
    re.I)
# Standings, seeds and group wins are George's news for every team (the news-page rules), firsts or not.
_SEEDS = re.compile(r"\bseed(?:s|ed|ing)?\b|\bstandings\b|\bbye\b|\b(?:won|wins|tops?|topped)\s+(?:the\s+|their\s+)?group\b"
                    r"|\bfinish(?:es|ed|ing)?\s+(?:at\s+the\s+)?(?:top|first|1st)\b|順位|classifica\w*|clasificaci\w*", re.I)


def first_in_a_match(text: str) -> bool:
    """A post that presents a match as a first, a debut, a streak or a record, and is not a seed, a table, a
    qualification or a title (those are news for every team)."""
    t = text or ""
    return bool(_FIRST.search(t) and _MATCH.search(t) and not _SEEDS.search(t) and not _QUALIFY.search(t))


def famous_lineup(person: Any, team: Any, text: str, idx: RosterIndex, extra_teams: Any = ()) -> bool:
    """The story's team or person is famous (FAMOUS_TEAM_CODES, FAMOUS_PEOPLE, the setting famousTeams), or the post
    names a famous team or star (Xipto beating Paper Rex for the first time involves a famous lineup)."""
    extra = {str(x).strip().lower() for x in extra_teams or [] if str(x).strip()}
    p = str(person or "").strip().lstrip("@")
    t = str(team or "").strip()
    if p and p.lower() in FAMOUS_PEOPLE:
        return True
    prow = find_person(p, idx) if p else None
    if prow and str(prow.get("team_code") or "").upper() in FAMOUS_TEAM_CODES:
        return True
    trow = find_team(t, idx) if t else None
    if trow and str(trow.get("code") or "").upper() in FAMOUS_TEAM_CODES:
        return True
    names = {t.lower()} | ({n.lower() for n in team_names_of(trow)} if trow else set())
    if extra and names & extra:
        return True
    body = text or ""
    if _STAR_WORDS.search(body):
        return True
    for row in (idx or {}).get("teams") or []:
        code = str(row.get("code") or "").upper()
        if code not in FAMOUS_TEAM_CODES and str(row.get("name") or "").lower() not in extra:
            continue
        for n in team_names_of(row):
            n = str(n)
            flags = 0 if len(n) <= 4 else re.I      # "TH", "KC", "LOUD": as written; "Sentinels", "Paper Rex": any case
            if re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", body, flags):
                return True
    return False


def table_only(text: str, raw: dict[str, Any]) -> bool:
    """A REPORT naming no person, team or region whose few words only say a table is out."""
    if raw.get("person") or raw.get("team") or raw.get("region") or not _TABLE.search(text or ""):
        return False
    if _RANKING.search(text or ""):
        return False
    words = [w for w in _LINKS_TAGS.sub(" ", text or "").split() if re.search(r"\w", w)]
    return len(words) <= TABLE_ONLY_WORDS


def quotes_own_account(item: RawItem, kind: str, person: Any, team: Any,
                       official_accounts: dict[str, dict] | None) -> str:
    """The handle when the post quotes the story's own team, person or league account and the quoted post names
    the person or team; else "". (The drafting call checks the claim itself is in the quoted post.)"""
    quoted = item.get("quoted") if isinstance(item.get("quoted"), dict) else {}
    handle = str((quoted or {}).get("author") or "").lstrip("@")
    if not handle or not official_accounts or kind in ("GAME_UPDATE", "RESULT", "NONE"):
        return ""
    if handle.lower() == str(item.get("author") or "").lstrip("@").lower():
        return ""
    words = str((quoted or {}).get("text") or "")
    named = (bool(person) and has_word(words, str(person))) or (bool(team) and has_word(words, str(team)))
    acct = official_accounts.get(handle.lower())
    return handle if named and account_is_about(acct, handle, person=person, teams=[team]) else ""


def finish_verdict(raw: dict[str, Any], item: RawItem, src: SourceRec | None, idx: RosterIndex,
                   min_score: int, official_accounts: dict[str, dict] | None = None,
                   aggregator_news: bool = True, famous_teams: Any = ()) -> Verdict:
    """The model's verdict plus the deterministic rules."""
    title, body = split_title(item)
    text = "\n".join([title or "", body])
    tier = (src or {}).get("tier")
    kind = str(raw.get("kind") or "NONE")
    certainty = str(raw.get("certainty") or "reported")
    is_news = bool(raw.get("is_news"))
    reject = str(raw.get("reject_reason") or ("none" if is_news else "other"))
    reason = str(raw.get("reason") or "").strip()
    rumor = False
    try:
        score = int(round(float(raw.get("score") or 0)))
    except (TypeError, ValueError):
        score = 0
    notes: list[str] = []
    if is_news and kind == "NONE":
        is_news, reject = False, "vague_no_event"
    if is_news and kind == "RESULT" and _QUALIFY.search(text):
        kind = "REPORT"            # going through to (or out of) a VCT event, or a title: news (docs/lanes/news.md)
        notes.append("qualification or title: a report, not a plain result")
    if is_news and kind == "RESULT" and aggregator_news and _NOTABLE.search(text):
        kind = "REPORT"            # standings, seeding or a first (setting aggregatorNews)
        notes.append("standings, seeding or a first: a report, not a plain result")
    if is_news and kind == "RESULT":
        is_news, reject = False, "match_chatter"
        notes.append("match results are the results lane's")
    if is_news and tier == "stats":
        is_news, reject = False, "other"
        notes.append("stats posts are the stats lane's")
    if certainty == "rumour":
        if kind not in PERSON_KINDS + TEAM_KINDS:
            if is_news:
                notes.append("rumour, not a report")
            is_news, reject = False, "question_or_speculation"
        else:
            certainty, rumor = "reported", True
    own = ""
    if not rumor and certainty in ("reported", "confirmed") and tier != "official":
        own = quotes_own_account(item, kind, handle_of(clean_name(raw.get("person"))), clean_name(raw.get("team")),
                                 official_accounts)
        if own:
            certainty = "confirmed"
            notes.append(f"quotes @{own}'s own announcement: confirmed")
    if certainty == "confirmed" and tier != "official" and not own:
        relay = (tier == "trusted_report" and kind != "GAME_UPDATE"
                 and bool(_OFFICIAL_RELAY.search(re.split(r"\n\nQuoting @", text)[0])))
        if not relay:
            certainty = "reported"
    if is_news and tier in ("signal", "discovery") and not relays_report(text) and score >= min_score:
        score = max(0, min_score - 1)
        notes.append(f"{tier} source: a lead, not a source (score capped below {min_score})")
    if (aggregator_news and is_news and kind == "REPORT" and (raw.get("person") or raw.get("team"))
            and first_in_a_match(text)
            and not famous_lineup(raw.get("person"), raw.get("team"), text, idx, famous_teams)):
        is_news, reject = False, "match_chatter"
        notes.append("a first or a streak for a lineup that is not famous (George: only famous lineups)")
    if aggregator_news and is_news and kind == "REPORT" and table_only(text, raw):
        is_news, reject = False, "vague_no_event"
        notes.append("only says a table is out (the table is an image): nothing for a card to say")
    if not is_news:
        kind = "NONE" if kind not in KIND_KEEP_ON_REJECT else kind
        score = min(score, 19)
        if reject == "none":
            reject = "other"
    else:
        reject = "none"
    score = max(0, min(100, score))
    wanted: list[Subject] = []
    person = handle_of(clean_name(raw.get("person")))
    team = clean_name(raw.get("team"))
    if person:
        wanted.append({"kind": "person", "name": str(person)})
    if team:
        wanted.append({"kind": "team", "name": str(team)})
    subjects = resolve_subjects(wanted, idx, post_text=text) if wanted else []
    region = splits.region_of(raw.get("region"), text)
    others = splits.clean_others(raw.get("other_stories"), text=text, person=person, team=team,
                                 region=region) if is_news else []
    if aggregator_news and kind in TABLE_KINDS and _BRACKET.search(text):
        # One standings, bracket, seeding or qualification post is one card, however many teams it names. 14 Dec
        # replays: Hotspawn's "the group stage has concluded" made six cards, one per team through, and nandoshowww's
        # "LOUD face ENVY in the RBHG playoffs" six, five of them for the teams knocked out. A region's own
        # announcement (team null) and a story about a person still get cards of their own.
        others = [o for o in others if not (o["kind"] in TABLE_KINDS and o.get("team") and not o.get("person"))]
    for o in others:
        asked: list[Subject] = ([{"kind": "person", "name": str(o["person"])}] if o.get("person") else []) + \
                               ([{"kind": "team", "name": str(o["team"])}] if o.get("team") else [])
        o["subjects"] = resolve_subjects(asked, idx, post_text=text) if asked else []
    if notes:
        reason = (reason + " " if reason else "") + "(" + "; ".join(notes) + ")"
    return {
        "key": str(item.get("key")), "is_news": is_news, "reject_reason": reject,
        "category": category_for(kind, str(raw.get("category") or "")) if is_news else "other",
        "kind": kind, "certainty": certainty, "rumor": rumor, "score": score, "subjects": subjects,
        "region": region, "others": others, "reason": reason,
    }


KIND_KEEP_ON_REJECT = {"RESULT"}


def triage_items(api_key: str, items: list[RawItem], *, idx: RosterIndex, cfg: DeskConfig,
                 sources: dict[str, SourceRec], batch_size: int = BATCH) -> tuple[list[Verdict], list[SpendRow], list[ErrorRow]]:
    """Up to 15 items per Claude call. Items it could not judge get no verdict (and an error row)."""
    verdicts: list[Verdict] = []
    spend: list[SpendRow] = []
    errors: list[ErrorRow] = []
    if not items:
        return verdicts, spend, errors
    model = cfg.get("triage_model") or "claude-haiku-5-5"
    wide = bool(cfg.get("aggregator_news", True))
    system = triage_system(wide)
    min_score = int(cfg.get("draft_min_score") if cfg.get("draft_min_score") is not None else 40)
    cap = float(cfg.get("cap_usd") or 0)
    spent = float(cfg.get("spent_today") or 0)
    batch_size = max(1, min(int(batch_size or BATCH), BATCH))
    for start in range(0, len(items), batch_size):
        batch = items[start:start + batch_size]
        if cap and spent >= cap:
            errors.append({"source": "claude", "error": f"daily Claude cap reached (${cap:.2f}); "
                                                         f"{len(items) - start} posts left for later"})
            break
        posts = [post_payload(it, sources.get(str(it.get("source_key") or ""))) for it in batch]
        user = json.dumps({"posts": posts}, ensure_ascii=False)
        try:
            out, meta = call_tool(api_key, model=model, system=system, user=user, tool=TRIAGE_TOOL,
                                  max_tokens=MAX_TOKENS)
        except ClaudeError as e:
            meta = getattr(e, "meta", None)
            if meta:
                spend.append({"purpose": "triage", "usd": meta["usd"], "n": len(batch)})
                spent += meta["usd"]
            errors.append({"source": "claude", "error": f"triage of {len(batch)} posts failed: {e}"})
            continue
        spend.append({"purpose": "triage", "usd": meta["usd"], "n": len(batch)})
        spent += meta["usd"]
        by_key: dict[str, dict[str, Any]] = {}
        for v in out.get("verdicts") or []:
            if isinstance(v, dict) and v.get("key") is not None:
                by_key.setdefault(str(v["key"]), v)
        for it in batch:
            raw = by_key.get(str(it.get("key")))
            if raw is None:
                errors.append({"source": "claude", "error": f"triage gave no verdict for {it.get('key')}"})
                continue
            verdicts.append(finish_verdict(raw, it, sources.get(str(it.get("source_key") or "")), idx, min_score,
                                           cfg.get("official_accounts") or None, aggregator_news=wide,
                                           famous_teams=cfg.get("famous_teams") or ()))
    return verdicts, spend, errors
