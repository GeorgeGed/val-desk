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
    Round 3: discovery posts (Reddit, the VLR forum) may draft while the setting discoveryDrafts is on.
  - Round 3: a Kickoff qualifier or LCQ series result from a news page or a team is the Results tab's while the
    qualifiers run (news/field.py, desk/results.py covers every series of the field): not a news card. A team
    qualifying for or going out of Kickoff stays news. A quote a trusted aggregator relays is a Quotes-tab draft
    (verdict "quote").
  - Board analysis, 18 Dec: official VCT figures and records (viewership peaks, prize pools, team counts,
    revenue) from Riot or VCT staff are news, signal sources included (official_figures); a pro player's or
    coach's own LFT or free-agent post is roster news, not an advertisement (own_lft).
"""
from __future__ import annotations

import json
import re
from typing import Any

from ._jsre import js
from ._text import has_word, norm_flags
from ._validate import (PERSON_KINDS, QUOTE_LINE, TEAM_KINDS, _NEWS_SITE, _OFFICIAL_RELAY, _X_STATUS, account_is_about,
                        clean_name, handle_of)
from .claude import ClaudeError, call_tool
from . import field as news_field
from .prefilter import GAME_CHANGERS_OUT, game_changers, gc_name, grievance, split_title
from .prompts import NEWS_CATEGORIES, TRIAGE_TOOL, triage_system
from . import splits
from .roster import find_person, find_team, raw_words, resolve_subjects, team_names_of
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


# Intake lane, round 3 (18 Dec 2026). The Kickoff qualifiers and LCQs are the VCT's only matches this off-season, and
# RocketBullets posts every series: "YFP DEFEAT LEONES ... THEY ARE IN GRAND FINALS", "LEONES DEFEAT ELEVATE ... LATAM
# NORTH IS GOING TO GRAND FINALS", "YFP DEFEAT ELEVATE". A series result is one while the qualifiers run
# (news/field.py) and it names a team still in contention and no partner team (partners play no qualifiers, so FUT's
# and BBL's TESFED Turkish Cup and T1's Red Bull Home Ground matches are not), or names the qualifier itself and a team
# of the field that is not a partner. One map ("9Z GLOBANT TAKE MAP 1 OF LATAM FINALS") is not a series.
# George, 18 Dec evening: these series get the Results card only (desk/results.py covers every qualifier and LCQ series
# of the field, contract 7), so a post that only reports one is not a news card. Qualifying for or going out of
# Kickoff ("9Z GLOBANT HAVE QUALIFIED FOR VCT AMERICAS KICKOFF"), rosters and drama at those events stay news.
_SERIES_RESULT = re.compile(
    r"\b(?:defeat(?:s|ed)?|beat(?:s|en)?|sweep(?:s|ing)?|swept|reverse[- ]sweep\w*|eliminat\w*|knocked\s+out|"
    r"advance[sd]?|(?:take|takes|took|win|wins|won)\s+the\s+series|(?:grand|upper|lower)\s+finals?|qualif\w*)\b", re.I)
_ONE_MAP = re.compile(r"\b(?:take|takes|took|win|wins|won|grab\w*|steal\w*)\s+map\s+[1-5]\b"
                      r"|\bmap\s+[1-5]\s+(?:of|to|goes)\b", re.I)
_WHOLE_SERIES = re.compile(r"\b(?:defeat\w*|beat(?:s|en)?|series|sweep\w*|swept)\b", re.I)
_QUALIFIER_NAMED = re.compile(r"\b(?:lcq|last\s+chance|qualifiers?|latam\s+(?:north\s+|south\s+)?finals?)\b", re.I)
RESULTS_TAB = "a qualifier series result: the Results tab posts it"


def qualifier_series(text: str, posted_at: Any = None) -> str:
    """The first team the post names (the winner, in a reporter's "YFP DEFEAT LEONES") when the post is a Kickoff
    qualifier or LCQ series result, while the qualifiers run; "" otherwise."""
    if not news_field.qualifiers_open(posted_at):
        return ""
    words = re.split(r"\n\nQuoting @", text or "")[0]
    if not _SERIES_RESULT.search(words):
        return ""
    if _ONE_MAP.search(words) and not _WHOLE_SERIES.search(words):
        return ""
    named = news_field.named_in(words)
    if not named or any(g == "partner" for _, g in named):
        return ""
    if any(g == "contention" for _, g in named) or _QUALIFIER_NAMED.search(words):
        return named[0][0]
    return ""


# Round 3: a quote a trusted aggregator relays (setting trustedAggregators) is a Quotes-tab draft (ROUND3 contract 6):
# saadhak on LEVIATÁN 2027 and lukxo on SEN canezerra were rejected as interview_without_event. The words must be
# in quote marks, in English and long enough to be a statement (12+ words); a non-English quote stays a news post.
_QUOTE_PASSAGE = re.compile(r"[\"“]([^\"”]{30,})[\"”]?")
QUOTE_MIN_WORDS = 12
QUOTE_SCORE = 50
# Intake phase 7 (19 Dec 2026): a news account's own X post (source tier trusted_report) that relays an interview quote
# is a Quotes-tab draft as well, not only the trusted aggregators'. Sheep Esports' nyshAA and Team Liquid's Berke (16
# Dec) were drafted as news STATEMENTs, and erafps' lukxo on canezerra (17 Dec) was rejected as
# interview_without_event. Only what triage calls a STATEMENT or nothing (kind NONE) is a quote card: a roster move, a
# game update, a report or a result that carries a quote stays a news card. The 16-18 Dec replay made RocketBullets'
# "Riot confirms Neon nerfs are coming in 2027" (GAME_UPDATE, a news card on 16 Dec) a held "🎙️ Riot on upcoming Neon
# nerfs" quote card: triage marks relayed_quote on Riot's own announcements too.
QUOTE_KINDS = ("STATEMENT", "NONE")
# A player's complaint about an event, its organiser or Riot is news (George, 1 Oct: player drama is caught by the
# desk itself). The prefilter lets it through (news/prefilter.py grievance); triage called @totallynotbalax's post on
# what LCQ prize money leaves players after costs "opinion" on 17 Dec, so a rejected one is a STATEMENT at this score.
GRIEVANCE_SCORE = 45


# Official VCT figures and records (George, 18 Dec: he posted Leo Faria's year-end figures himself, 10.2M peak
# viewers, 2,500+ teams and $390M shared with teams; #495, "Riot announced that Masters London set a VCT viewership
# record with 10.2 million peak viewers", stayed a lead at 35, and nandoshowww's post of the same article was rejected
# as a throwback). A viewership peak, a prize pool, a count of teams or players, or money shared or earned is news
# when Riot or VCT staff give it: the post (or the post it quotes) is a league account's own (official_accounts kind
# "league": Riot, the VCT leagues, Leo Faria, GinTomek), or it names Riot or VCT staff as its source. The figure is a
# sum or a count with its unit, never a bare number.
_AMOUNT = re.compile(
    r"(?:US\$|\$|€|£)\s?\d[\d.,]*\s*(?:k|m|bn|million|billion|thousand|milh(?:ão|ões)|millones?|milyon|milyar)?\b"
    r"|\b\d[\d.,]*\+?\s?(?:k|m|bn|million|billion|milh(?:ão|ões)|millones?|milyon|milyar)\b"
    r"|\b\d[\d.,]*\+?\s+(?:teams|players|viewers|people|registrations|equipes|jogadores|pessoas|espectadores)\b", re.I)
_FIGURE_TOPIC = re.compile(
    r"\b(?:peak|viewers(?:hip)?|audience|watch(?:ed)?\s+hours|hours\s+watched|prize\s+(?:pool|money)|registered|"
    r"registrations?|revenue|shared\s+with\s+(?:the\s+)?teams|digital\s+goods|record(?:[- ](?:breaking|setting))?|"
    r"audi[eê]ncia|espectadores|recorde|r[eé]cord|premia[cç][aã]o|inscri[cç](?:[aã]o|[oõ]es))\b", re.I)
_RIOT_NAME = (r"(?:riot(?:\s+games)?|leo\s+faria|@?lhfaria|@?gintomek|the\s+vct|vct|valorant\s+esports|"
              r"valorant\s+champions\s+tour)")
_GIVES = r"(?:announc\w*|reveal\w*|sa(?:id|ys)|shared|confirm\w*|publish\w*|anunci\w*|revel\w*|publicad\w*|divulg\w*)"
_FROM_RIOT = re.compile(rf"\b{_RIOT_NAME}\b[^\n]{{0,40}}?\b{_GIVES}\b"
                        rf"|\b(?:according\s+to|per|via|segundo|seg[uú]n|conforme|de\s+acordo\s+com)\b[^\n]{{0,40}}?"
                        rf"\b{_RIOT_NAME}\b", re.I)
OFFICIAL_FIGURES_SCORE = 50
FIGURES_REJECTS = ("other", "throwback_or_old", "vague_no_event", "hype_or_promo")


def official_figures(text: str, item: RawItem, official_accounts: dict[str, dict] | None) -> bool:
    """The post gives an official VCT figure or record that Riot or VCT staff gave (see _AMOUNT)."""
    if not (_AMOUNT.search(text or "") and _FIGURE_TOPIC.search(text or "")):
        return False
    accts = official_accounts or {}
    quoted = item.get("quoted") if isinstance(item.get("quoted"), dict) else {}
    for who in (item.get("author"), (quoted or {}).get("author")):
        acct = accts.get(str(who or "").lstrip("@").lower())
        if acct and acct.get("kind") == "league":
            return True
    return bool(_FROM_RIOT.search(text or ""))


# A pro player's or coach's own LFT or free-agent post is roster news (George, 18 Dec: notunked's "LFT F/A ... open for
# offers in any region", an Elevate coach's post that RocketBullets retweeted, was rejected as an advertisement for its
# contact details and references). The speaker is the source's own (a player's account) or the author of a trusted
# aggregator's retweet, writing in the first person; a team's or a league's recruiting call stays an advertisement.
_LFT_SELF = re.compile(
    r"^\W{0,4}(?:#?LFT|F/A|free\s+agent)\b"
    r"|\b(?:i\s*(?:'m|am)|im|i\s+will\s+be|i'll\s+be)\s+(?:(?:now|officially|currently|still)\s+)*(?:a\s+)?"
    r"(?:LFT|free\s+agent|F/A|looking\s+for\s+(?:a\s+)?(?:new\s+)?(?:team|home|org\w*|opportunit\w*))\b"
    r"|\b(?:agente\s+(?:livre|libre)|estou\s+livre|procurando\s+(?:um\s+)?(?:time|equipe)|buscando\s+equipo)\b",
    re.I | re.M)
_FIRST_PERSON = re.compile(r"\bI\b|\bI'(?:m|ve|ll)\b|\b(?:[Mm]y|[Mm]e|[Ii]m|[Ee]u|[Mm]eu|[Mm]inha|[Yy]o|[Mm]i)\b")
_RECRUITING = re.compile(r"\b(?:we\s*(?:'re|are)\s+(?:now\s+)?(?:LFT|looking\s+for)|LFT\s+(?:an?|one|two|1|2)\s+\w+|"
                         r"tryouts?\s+(?:are\s+)?open|apply\s+(?:now|here))\b", re.I)
LFT_SCORE = 45
LFT_REJECTS = ("advertisement", "hype_or_promo", "other", "vague_no_event")


def own_lft(text: str) -> bool:
    """The post's own words (not a post it quotes) say its writer is LFT or a free agent, in the first person."""
    own = re.split(r"\n\nQuoting @", text or "")[0]
    return bool(_LFT_SELF.search(own) and _FIRST_PERSON.search(own) and not _RECRUITING.search(own))


def via_aggregator(item: RawItem, aggregators: Any) -> str:
    """The aggregator (as configured) that posted or retweeted this item, or ""."""
    aggs = {str(a).strip().lstrip("@").lower(): str(a).strip().lstrip("@") for a in aggregators or [] if str(a).strip()}
    for who in (item.get("via_account"), item.get("author")):
        w = str(who or "").strip().lstrip("@").lower()
        if w and w in aggs:
            return aggs[w]
    return ""


def quote_relay(item: RawItem, aggregators: Any, src: SourceRec | None = None) -> str:
    """Who relays the quote: the trusted aggregator that posted or retweeted it, else the news account whose own X
    post it is (source tier trusted_report), else ""."""
    agg = via_aggregator(item, aggregators)
    if agg:
        return agg
    if (src or {}).get("tier") == "trusted_report" and item.get("lane") == "x" and not item.get("via_account"):
        return str(item.get("author") or "").lstrip("@")
    return ""


def relays_quote(item: RawItem, text: str, aggregators: Any, src: SourceRec | None = None) -> bool:
    if not quote_relay(item, aggregators, src):
        return False
    lang = str(item.get("lang") or "").lower()
    if lang and lang not in ("en", "und", "zxx", "qme", "qht"):
        return False
    own = re.split(r"\n\nQuoting @", text or "")[0]
    return any(len(m.group(1).split()) >= QUOTE_MIN_WORDS for m in _QUOTE_PASSAGE.finditer(own))


def headline_of(raw: dict[str, Any]) -> str:
    """The verdict's plain English sentence: no line breaks, at most 140 characters."""
    return re.sub(r"\s+", " ", str(raw.get("headline") or "")).strip()[:140]


_ENGLISH_LANGS = ("en", "und", "zxx", "qme", "qht", "")
_TRAILING_QUOTE = re.compile(r"\s*[:,\u2013\u2014-]?\s*[\"'\u201c\u2018\u00ab][^\"'\u201c\u201d\u2018\u2019\u00ab\u00bb]+[\"'\u201d\u2019\u00bb]\s*$")
_NON_LATIN = re.compile(r"[\u0400-\u04FF\u0590-\u06FF\u0E00-\u0E7F\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF\u3000-\u303F\uFF00-\uFFEF]")


def fallback_title(verdict: dict[str, Any] | None, item: RawItem, limit: int = 120) -> str:
    """A card title when the writer gave none (round 3: #393 Turkish, #405, #412 and #415 Portuguese, each the post's
    own first line): triage's English headline, else the post's first line when the post is English, else
    "Post by @author"."""
    head = headline_of(verdict or {})
    lang = str(item.get("lang") or "").lower()
    if head and lang not in _ENGLISH_LANGS:
        # triage keeps a quote in the post's language at the end of its English headline (#415, 16 Dec: "artzin says
        # he feels no pressure replacing erde at LOUD: 'Não me importa'"): the title drops it
        head = _TRAILING_QUOTE.sub("", head).strip() or head
    if head:
        return head[:limit]
    title, body = split_title(item)
    first = next((ln.strip() for ln in (title or body or "").splitlines() if ln.strip()), "")
    if first and lang in _ENGLISH_LANGS and not _NON_LATIN.search(first):
        return first[:limit]
    who = str(item.get("author") or "").strip()
    return (f"Post by @{who.lstrip('@')}" if who and item.get("lane") == "x" else f"Post by {who}" if who else "Post")[:limit]


def _is_run_of(small: list[str], big: list[str]) -> bool:
    return len(big) > len(small) and any(big[i:i + len(small)] == small for i in range(len(big) - len(small) + 1))


def full_team_name(name: Any, text: str, idx: RosterIndex) -> str | None:
    """The team as the post names it, when the model gave part of its name. 19 Dec, #540, #541 and #543:
    "ANY QUESTIONS GAMING 🇨🇳 HAVE QUALIFIED FOR VCT CN" came back from triage as team "Gaming", and the cards said
    "Gaming 🇨🇳 have reportedly qualified". A name the roster does not know becomes the roster team whose name or
    alias holds it as a run of words, when that is exactly one team and the post writes it in full. Any other name
    stays as it is: the main story and the other stories about its team keep one name, so they stay one card
    (news/splits.py group)."""
    n = clean_name(name)
    if not n or find_team(n, idx):
        return n
    words = raw_words(n)
    hits: dict[str, dict[str, Any]] = {}
    for t in idx.get("teams") or []:
        if any(_is_run_of(words, raw_words(full)) and has_word(text, full, norm_flags) for full in team_names_of(t)):
            hits[str(t.get("code") or t.get("name"))] = t
    return str(next(iter(hits.values())).get("name") or n) if len(hits) == 1 else n


def _full_names(raw: dict[str, Any], text: str, idx: RosterIndex) -> dict[str, Any]:
    """The model's verdict with every team it cut short written out (full_team_name): its team, its other
    stories' teams, and that team in its headline, unless the headline already names it in full."""
    out = dict(raw)
    team = clean_name(raw.get("team"))
    full = full_team_name(team, text, idx)
    if full != team:
        out["team"] = full
        head = str(raw.get("headline") or "")
        names = team_names_of(find_team(full, idx)) if full else []
        if team and full and not any(has_word(head, n, norm_flags) for n in names or [full]):
            out["headline"] = re.sub(r"(?<![^\W_])" + re.escape(team) + r"(?![^\W_])", lambda _: full, head,
                                     count=1, flags=re.I)
    if isinstance(raw.get("other_stories"), list):
        out["other_stories"] = [{**o, "team": full_team_name(o["team"], text, idx)}
                                if isinstance(o, dict) and o.get("team") else o for o in raw["other_stories"]]
    return out


def first_in_a_match(text: str) -> bool:
    """A post that presents a match as a first, a debut, a streak or a record, and is not a seed, a table, a
    qualification or a title (those are news for every team)."""
    t = text or ""
    return bool(_FIRST.search(t) and _MATCH.search(t) and not _SEEDS.search(t) and not _QUALIFY.search(t))


def famous_lineup(person: Any, team: Any, text: str, idx: RosterIndex, extra_teams: Any = (), when: Any = None) -> bool:
    """The story's team or person is famous (FAMOUS_TEAM_CODES, FAMOUS_PEOPLE, the setting famousTeams), or the post
    names a famous team or star (Xipto beating Paper Rex for the first time involves a famous lineup). Until the
    2027 qualifiers end, every team of the Kickoff field is famous too (ROUND3 contract 7, news/field.py)."""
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
    if news_field.qualifiers_open(when):
        home = str((prow or {}).get("team_code") or "")
        if (t and news_field.in_field(t, idx)) or (home and news_field.in_field(home, idx)) or news_field.named_in(body):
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
                   aggregator_news: bool = True, famous_teams: Any = (), *, discovery_drafts: bool = True,
                   aggregators: Any = ()) -> Verdict:
    """The model's verdict plus the deterministic rules."""
    title, body = split_title(item)
    text = "\n".join([title or "", body])
    raw = _full_names(raw, text, idx)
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
    winner = ""
    plain = kind in ("RESULT", "NONE") or not is_news or \
        (kind == "REPORT" and not clean_name(raw.get("person")) and raw.get("category") not in ("roster", "drama"))
    # Only what would draft (or reads as a match post) is folded; a complaint at the qualifiers is drama, which drafts
    # (17 Dec: notunked's "no efforts were made by the organizers" post on ELEVATE's LCQ gameday).
    if aggregator_news and tier in ("official", "trusted_report") and plain and not raw.get("other_stories") \
            and reject in ("none", "match_chatter") and not _QUALIFY.search(text) and not grievance(text):
        winner = qualifier_series(text, item.get("posted_at"))
    if winner:
        is_news, reject, kind = False, RESULTS_TAB, "NONE"
        notes.append(f"{winner}'s Kickoff qualifier or LCQ series: the Results tab's card")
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
    figures = tier != "stats" and certainty != "rumour" and official_figures(text, item, official_accounts)
    if figures and (is_news or reject in FIGURES_REJECTS):
        kind = "REPORT" if kind in ("NONE", "RESULT") else kind
        is_news, reject = True, "none"
        if str(raw.get("category") or "other") == "other":
            raw = {**raw, "category": "official"}
        if score < OFFICIAL_FIGURES_SCORE:
            score = OFFICIAL_FIGURES_SCORE
            notes.append("an official VCT figure or record from Riot or VCT staff: news")
    # Round 3: setting discoveryDrafts (default on) lets Reddit and the VLR forum draft. Every Reddit lead of 14-18
    # Dec scored exactly 39 under this cap, Fnatic's sale and Team Liquid's 2027 roster among them. Riot's own
    # figures are not capped: the post names Riot or VCT staff as their source (official_figures).
    capped = tier == "signal" or (tier == "discovery" and not discovery_drafts)
    if is_news and capped and not relays_report(text) and not figures and score >= min_score:
        score = max(0, min_score - 1)
        notes.append(f"{tier} source: a lead, not a source (score capped below {min_score})")
    if (aggregator_news and is_news and kind == "REPORT" and (raw.get("person") or raw.get("team"))
            and first_in_a_match(text)
            and not famous_lineup(raw.get("person"), raw.get("team"), text, idx, famous_teams,
                                  when=item.get("posted_at"))):
        is_news, reject = False, "match_chatter"
        notes.append("a first or a streak for a lineup that is not famous (George: only famous lineups)")
    if aggregator_news and is_news and kind == "REPORT" and table_only(text, raw):
        is_news, reject = False, "vague_no_event"
        notes.append("only says a table is out (the table is an image): nothing for a card to say")
    speaker = str((src or {}).get("speaker") or "")
    # A trusted aggregator's retweet speaks with its post's own author (17 Dec: RocketBullets retweeted notunked on
    # the organisers leaving him out of the LCQ LAN; the source row is RocketBullets', which names no speaker).
    retweeted = bool(item.get("via_account")) and bool(via_aggregator(item, aggregators))
    if not speaker and retweeted:
        speaker = str(item.get("author") or "").lstrip("@")
    acct = (official_accounts or {}).get(str(item.get("author") or "").lstrip("@").lower()) or {}
    if not is_news and speaker and reject in LFT_REJECTS and acct.get("kind") not in ("team", "league") \
            and own_lft(text):
        is_news, reject, kind = True, "none", "LFT"
        score = max(score, LFT_SCORE)
        who = item.get("author") if retweeted else (src or {}).get("speaker") or (src or {}).get("handle")
        raw = {**raw, "person": raw.get("person") or who or item.get("author"), "category": "roster"}
        notes.append("a player's or coach's own LFT post: roster news, not an advertisement")
    if not is_news and speaker and reject in ("question_or_speculation", "other", "interview_without_event",
                                              "hype_or_promo") and grievance(text):
        is_news, reject, kind = True, "none", "STATEMENT"
        score = max(score, GRIEVANCE_SCORE)
        who = item.get("author") if retweeted else (src or {}).get("handle")
        raw = {**raw, "person": raw.get("person") or who or item.get("author")}
        notes.append("a player's complaint about an event or Riot: news")
    # The model names the speaker only when it calls the post news (lukxo on canezerra, Ludwig on overtime: person
    # null, relayed_quote true); the quote writer picks the speaker itself, so the flag alone is enough.
    quote_news = is_news
    quote = bool(raw.get("relayed_quote")) and kind in QUOTE_KINDS and relays_quote(item, text, aggregators, src)
    if quote:
        is_news, reject, kind = True, "none", "STATEMENT"
        score = max(score, QUOTE_SCORE)
        notes.append(f"a quote @{quote_relay(item, aggregators, src)} relays: a Quotes-tab draft")
    # Game Changers is out (George, 14 and 18 Dec 2026), whatever the rules above made of the post: the prefilter
    # skips the posts that name it, and this also catches a post whose team the model calls a GC side ("MIBR GC").
    if game_changers(item, teams=[clean_name(raw.get("team"))]):
        if is_news:
            notes.append("a Game Changers story: the desk does not cover Game Changers")
        is_news, quote, reject = False, False, GAME_CHANGERS_OUT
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
                                 region=region) if is_news and not quote else []
    others = [o for o in others if not gc_name(str(o.get("team") or ""))]     # a GC side's story in the same post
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
        "region": region, "others": others, "reason": reason, "headline": headline_of(raw), "quote": quote,
        "quote_news": bool(quote and quote_news),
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
                                           famous_teams=cfg.get("famous_teams") or (),
                                           discovery_drafts=bool(cfg.get("discovery_drafts", True)),
                                           aggregators=cfg.get("trusted_aggregators") or ()))
    return verdicts, spend, errors
