"""Cheap rules before any model call (NEWS-PORT §3, code/prefilter.js, constants verbatim). OWNER: news builder."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ._jsre import js
from ._util import js_round, parse_when
from .types import RawItem, SourceRec

AD = js("\\b(follow us|follow for (more|updates)|sign ?up|register (now|here|today)|giveaway|giving away|enter to win|use (my |our )?code|discount|\\d+% off|merch|shop now|link in (bio|comments)|check (it|them|this|us) out|out now|just (dropped|released|launched)|now live on|subscribe (to|now)|join (our|the) discord|our (page|pages|site|website|spreadsheet|tracker|database|newsletter|app)|spreadsheet|tracker is (live|up)|lft (page|pages|database)|watch party|tickets? (are )?(on sale|available|out))\\b", "i")
THROWBACK = js("(#tbt\\b|\\b(throwback|on this day|years? ago today|anniversary|flashback|remember when)\\b)", "i")
HYPE = js("\\b(tune in|watch (it )?live|starting soon|who wins\\??|who will win|predictions?|pick'?ems?|countdown|roster reveal|reveal (is )?(coming|tomorrow|soon))\\b", "i")
OTHER_GAME = js("\\b(cs2|counter-?strike|cs:?go|league of legends|lck|lec|lpl|overwatch|apex legends|fortnite|rainbow six|r6 ?siege|deadlock|marvel rivals|dota ?2?|rocket league|trackmania|riftbound|teamfight tactics|call of duty|pubg|mobile legends|mlbb|wild rift|cblol|lcs|lta|pmgc|bgmi|free fire|honor of kings)\\b", "i")
# xall lane, 14 Dec 2026: the League of Legends leagues CBLOL, LCS and LTA, and PUBG Mobile's PMGC and BGMI, were
# missing. LEVIATÁN leaving the CBLOL (@maisesportsbr, 10 Dec) went to triage as a VALORANT departure, score 80.
# Intake lane, round 3 (18 Dec 2026): JDGaming's "【JDG LoL Roster Update】 Top Laner Xiaoxu ... extended his contract"
# went to triage as a VALORANT extension (score 60) and was drafted as #423. "LoL" is the game only in that spelling
# ("lol" and "LOL" are laughter), and laners, junglers and ADCs exist only in League of Legends.
OTHER_GAME_MORE = re.compile(r"\bLoL\b|\b(top|mid|bot|jungle|support)[ -]?laners?\b|\bjunglers?\b|\bADCs?\b|"
                             r"\b(hearthstone|legends of runeterra|2xko|tft)\b", re.I)
_LOL_CASED = re.compile(r"\bLoL\b")
# Round 3: Deadlock is a VALORANT agent as well as Valve's game. RocketBullets' "The LEAST picked agents at Champions
# 2026 ... Sentinel: Deadlock (0.6%), Veto (0.6%)" was skipped as another game.
_DEADLOCK = re.compile(r"\bdeadlock\b", re.I)
VALORANT_CONTEXT = re.compile(r"\b(agents?|sentinels?|initiators?|controllers?|duelists?|champions|masters|kickoff|"
                              r"gekko|killjoy|cypher|chamber|vyse|veto|tejo|clove|brimstone|viper|astra|harbor|"
                              r"jett|raze|reyna|neon|yoru|iso|waylay|sova|skye|fade|kay/?o|breach)\b", re.I)
# A post a trusted aggregator retweeted (news/x.py normalize_retweets) is fresh for newsMaxAgeHours from the retweet
# (George, 18 Dec; FNATIC's cyber-attack statement was 26 h old when RocketBullets retweeted it), but the post itself
# may be at most this old: the same-story check only sees the last 48 hours of cards (desk/newslane.py RECENT_HOURS),
# so an older story the desk carded at the time could come back as a new card, and aggregators also retweet
# throwbacks (a 2017 clip on 12 Dec).
RETWEET_ORIGINAL_MAX_HOURS = 48.0
# Game Changers is out again (George, 14 Dec 2026: "we dont need game changers"; confirmed 18 Dec, when it was 4 of
# the 9 held news cards). Only the circuit's own names count: "Game Changers" written as a name or in capitals,
# "VCT GC", "GC Championship", the #VCTGameChangers and #GameChangers tags, vlr.gg's event names (every one says
# "Game Changers": "Game Changers 2026: EMEA Cash Cup December", "VCT 2026: Game Changers EMEA: Cash Cup 10") and an
# organisation's GC side ("MIBR GC"), which Brazilian outlets also call its inclusive lineup (THESPIKEBR's "MIBR decide
# dispensar conir da lineup inclusiva", card 488, never says Game Changers). Never the phrase: "a game changer",
# "these buffs are game changers", and never "GCC" (Riot's MENA Challengers has a GCC split). The old pattern
# matched all of those.
GAME_CHANGERS = re.compile(r"(?<![a-z])Game ?Changers\b|\bGAME ?CHANGERS\b|(?i:\bvct ?gc\b)"
                           r"|\bGC (?:Championship|20\d\d)\b")
_GC_INCLUSIVE = re.compile(r"\b(?:line-?ups?|lines?|elencos?|times?|equipes?|equipos?|rosters?|plantel)"
                           r"\s+inclusiv[ao]s?\b|\binclusive\s+(?:rosters?|line-?ups?|squads?)\b", re.I)
GAME_CHANGERS_TAG = re.compile(r"#(?:vct)?gamechangers\b|#vctgc\b", re.I)
_GC_SIDE = re.compile(r"(?<![\w@#/])([A-Z0-9][\w.&'’-]*) GC\b")
_NOT_A_SIDE = {"the", "our", "my", "your", "his", "her", "their", "this", "that", "a", "team", "no", "vct", "in", "of"}
_QUOTED_HEAD = re.compile(r"^[A-Za-z0-9_]{1,15} on [^()\n]*\([^)\n]*\):\s*")
LEAD_KICKER = 40          # a first line this short ("Gameday! 🔥", "🚨 BREAKING") leads into the next one
GAME_CHANGERS_OUT = "a Game Changers story: not covered"
SELF_NEWS = js("\\b(lft|looking for (a |new )?team|free agent|exploring options|explore options|explore my options|contract|signed|signing|sign with|joining|joined|leaving|left the team|part(ing)? ways|parted ways|benched|inactive|stepping down|step down|retir\\w*|new team|next chapter|my time (at|with)|trial|tryout|loan|announce\\w*|officially|unveil\\w*|new era|new roster|our roster|line-?up|welcom\\w*|bem-vind\\w*|bienvenid\\w*|apresenta\\w*|nova line|novo time)\\b", "i")
# News lane calibration (docs/lanes/news.md, 13 Dec 2026). The n8n rules above stay verbatim; these widen them.
# A player's own move or future in other words: xavi8k's "Excited to play for the Kingdom. VIVA RRQ!" (12 Dec)
# and Saadhak's "não vou aposentar" were dropped as "player account, no roster news".
SELF_NEWS_MORE = js("\\b(excited to (play|represent|compete|join|be part)|(play|playing|compete|competing) for (the |my )?new|new journey|nova jornada|novo (projeto|desafio|clube)|nuevo (equipo|proyecto|reto|camino)|nueva etapa|aposent\\w*|agente (livre|libre)|procurando (time|equipe)|buscando equipo)\\b", "i")
# A tournament announcement is a report even when it ends with "Predictions?" or "Who wins?": the VCT Kickoff
# bracket reveals and the Pacific LCQ field (13 Dec) were dropped as hype or as a question without a report.
TOURNAMENT_CUE = js("\\b(qualif\\w*|eliminat\\w*|knocked out|brackets?|the draw|seed(s|ed|ing)?|schedule[sd]?|formats?|invit(ed|es|ation)\\w*|lcq|last chance|revealed|line-?ups?|first matches|match-?ups?|teams? (at|in|for)\\b)", "i")
SELF_MILESTONE = js("\\b(\\d{2,4}\\s?(k|m|thousand|million)\\s+(followers?|subs?|subscribers?|views?)|thank you .{0,30}\\b(followers?|subs?|support)\\b)", "i")
# Round 3: a player's complaint about money, travel or visas for an event, or about Riot itself, is player drama too
# (Brain note news-player-drama). @totallynotbalax, 16 Dec: "after riot preaching and financially rewarding teams and
# players for qualifying to cups ... some people think this 100k is acceptable when it isnt" (quoting @ariiii: "riot
# isn't even paying for bootcamp/travel/hotels for cup teams") was skipped as "player account, no roster news": the
# lists below had neither Riot on its own, the LCQ, the opens and cups, nor money and fairness words.
COMPETITION_MORE = js("\\b(riot|lcq|last chance|qualifiers?|the opens?|opens? (qualifiers?|teams?|system|circuit|bracket)|"
                      "cups?|challengers|ascension|prize( money| pool)?|prizepool|winnings|stipends?|revenue ?shar\\w*|"
                      "partner(ed|ship)? teams?|partnership|the league|the circuit|the format|the schedule|the system|"
                      "esports world cup|ewc|home ground)\\b", "i")
GRIEVANCE_MORE = js("\\b((is|are|was|were)n'?t (even )?(paying|paid)|not (even )?(paying|paid)|won'?t pay|unpaid|"
                    "never (got )?paid|underpaid|haven'?t been paid|out of (our|their|my) (own )?pockets?|can'?t afford|"
                    "cannot afford|barely (liv(e|ea)ble|enough|surviv\\w*)|liv(e|ea)ble wage|living wage|"
                    "after (taxes|costs)|(isn'?t|isnt|is not|not) (acceptable|ok(ay)?)|acceptable when (it|they) (isn'?t|isnt|aren'?t|is not)|does ?n'?t look good|"
                    "greed\\w*|scam\\w*|predatory|exploit\\w*|disgust\\w*|shameful|insult\\w*|"
                    "no communication|zero communication|ghost(ed|ing)|lied|lying|broke (their|the|its) promise|"
                    "visas? (issues?|problems?|denied|refused|rejected)|(denied|refused) (a |the |my |our )?visas?|"
                    "delayed payments?|late payments?|still waiting (for|on) (our|the|my) (money|payments?|prize))\\b", "i")
COMPETITION = js("\\b(riot ?games?|champions|masters|vct|kickoff|playoffs?|grand ?finals?|lan|tournament|the event|this event|the venue|the stage|on stage|servers?|production|broadcast|organis\\w+|organiz\\w+|admins?|referees?|officials?|desks?|booths?)\\b", "i")
GRIEVANCE = js("\\b(stutter\\w*|lag\\w*|desync|packet loss|frame ?drops?|fps drops?|crash\\w*|freez\\w*|frozen|unplayable|broken|bugged|bugs?|glitch\\w*|technical|tech issues?|pauses?|restart\\w*|monitors?|mouse|mice|peripherals?|keyboards?|unacceptable|embarrass\\w*|disgrace\\w*|disrespect\\w*|ridiculous|pathetic|scuffed|rigged|unfair|robbed|excuses?|a joke|fix (it|this|the)|every (single )?(event|year|time)|year after year|years in a row|still (not|isn'?t|hasn'?t|happening)|nothing has changed|worse|worst|fail\\w*|cost us)\\b", "i")
REPORT_CUE = js("\\b(sources?|reportedly|per |according to|understands|confirm\\w*|official\\w*|announce[sd]?|signs?|signed|joins?|joined|parts? ways|parted|leaves?|left|benched|inactive|released|lft|looking for (a )?team|trial|tryout|scrim|talks|negotiat|says|said|statement|delete[sd]?|retire\\w*|step(s|ped|ping)? (away|back|down)|nominat\\w*|unveil\\w*|will (be|run|allow)|oficial\\w*|segundo|de acordo com|conforme|según|anunci\\w*|contrat\\w*|assin\\w*|ficha\\w*|deixa|deja)", "i")
QUOTED = js("\"[^\"\\n]{0,500}\"|“[^”\\n]{0,500}”|«[^»\\n]{0,500}»", "g")
TRAILER = js("\\n\\s*(leia mais|leia também|saiba mais|veja também|lea m[aá]s|lee m[aá]s|read more|related|more on this)\\b[\\s\\S]*$", "i")
VALORANT_NAMED = js("\\b(valorant|vct)\\b", "i")
# X lane (xall, 14 Dec 2026). A prediction market is not a prediction: THESPIKE's two posts of 9 Dec on Riot's new
# code of conduct (players and staff may not leak roster moves or trade on prediction markets) were dropped as hype.
PREDICTION_MARKET = js("\\bprediction\\s+markets?\\b", "gi")
# A line that states a title, a debut, a record, a first, a streak or a seed is a report even when the post then asks
# its followers something: RocketBullets' "aspas + Wo0t will make their debut at Project Blender ... Will they be
# good?" and nandoshowww's "A LOUD não vencia a 100 Thieves em uma partida desde JULHO de 2024 ... Fim da zika?" (7-14
# Dec) were dropped as questions without a report. The question itself is still not news; triage reads the rest.
NOTABLE_CUE = js("\\b(champions?|crowned|won(?!['’]t)|wins|title|trophy|debut\\w*|records?|first[- ]ever|for the first time|"
                 "first (win|title|trophy|map|series|time)|streak|undefeated|unbeaten|standings|top seed|"
                 "\\d(st|nd|rd|th) seed|campe[aã]o|campe[oõ]es|campeones|t[ií]tulo|estreia|estreno|debuta\\w*|"
                 "recorde|r[eé]cord|invict\\w*|(since|desde|depuis|seit) (\\w+ ){0,3}(19|20)\\d\\d)\\b", "i")
# Round 3: "aspas claims LOUD 2022 would 3-0 LEVIATÁN 2027 ... Who wins?" (RocketBullets, 15 Dec) was skipped as hype:
# a claim someone made is reported speech, and so is a leak (the VLR forum's "GAM roster leaked": crazyguy showed the
# roster on stream). "roster reveal" alone stays hype: the team's teaser. A news page's series result before its question ("FUT DEFEAT ETERNAL
# FIRE ... Will they remain undefeated?") reaches triage, which decides whether the match is news.
REPORT_CUE_MORE = js("\\b(claims?|claimed|admits?|admitted|explains?|explained|reveals|leak(s|ed))\\b", "i")
SERIES_CUE = js("\\b(defeat(s|ed)?|beat(s|en)?|sweep(s|ing)?|swept|reverse[- ]sweep\\w*)\\b", "i")
_RT = js("^RT @\\w+")
_SENTENCES = js("(?<=[.!?])\\s+|\\n+")
_ENDS_WITH_Q = js("\\?\\s*$")
# Intake phase 7 (19 Dec 2026): a news account's statement that ends by asking its followers something goes on to
# triage. THESPIKEGG's "🚨 Agent buffs are on the horizon for 2027! Riot is looking to buff several Initiators,
# Sentinels and Controllers, with changes rolling out gradually throughout Act 1. Which agent needs a buff the most?"
# (16 Dec) was dropped as a question without a report, and so were Smurfistcom's "RESMİ: Team Liquid, VCT 2027
# kadrosunu duyurdu. Kadro hakkındaki düşünceleriniz neler?" and its post on Riot's 2.5 million bans (16-17 Dec): no
# report word in English. A statement is a sentence of STATEMENT_WORDS words or more before the closing question, and
# not a teaser ("Our 2027 VALORANT roster reveal is coming tomorrow. Who do you think signs?" stays out: HYPE).
STATEMENT_WORDS = 6
_WORD = re.compile(r"[^\W_][\w'’-]*")
_LINKS = re.compile(r"https?://\S+|@\w{1,15}")
_TAIL = re.compile(r"[^\w?]+$")
_QUOTE_AUTHOR = re.compile(r"\n\nQuoting @([A-Za-z0-9_]{1,15})")
_QUOTE_SPLIT = re.compile(r"\n\nQuoting @")
_URL_ONLY = re.compile(r"^https?://\S+$")


def grievance(text: str) -> bool:
    """The post names the competition, its organiser or Riot together with something wrong with it."""
    return bool((COMPETITION.search(text) or COMPETITION_MORE.search(text))
                and (GRIEVANCE.search(text) or GRIEVANCE_MORE.search(text)))


def other_game(text: str) -> bool:
    """The post is about another game and never names VALORANT or the VCT."""
    if VALORANT_NAMED.search(text):
        return False
    more = OTHER_GAME_MORE.search(text)
    if more and more.group(0).lower() == "lol" and not _LOL_CASED.search(text):
        more = None
    hits = [m.group(0) for m in OTHER_GAME.finditer(text)]
    if hits and all(_DEADLOCK.fullmatch(h) for h in hits) and VALORANT_CONTEXT.search(_DEADLOCK.sub(" ", text)):
        hits = []                                  # the agent, not the game
    return bool(hits or more)


def split_title(item: RawItem) -> tuple[str, str]:
    """(title, body). RSS items carry their headline in `title` and text = title + "\\n" + body."""
    text = str(item.get("text") or "")
    title = str(item.get("title") or "")
    if title and text.startswith(title):
        return title, text[len(title):].lstrip("\n")
    return title, text


def gc_name(s: str) -> bool:
    """The words name Game Changers or a GC side ("MIBR GC"), as a team name or a post's lead."""
    s = str(s or "")
    return bool(GAME_CHANGERS.search(s) or _GC_INCLUSIVE.search(s)) or \
        any(m.group(1).lower() not in _NOT_A_SIDE for m in _GC_SIDE.finditer(s))


def _lead(part: str, *, titled: bool = False) -> str:
    """The first paragraph of a post, and the next one when the first is only a kicker. Under a title (an article),
    the first paragraph of the body."""
    paras = [p.strip() for p in part.split("\n") if p.strip() and not _URL_ONLY.match(p.strip())]
    if not paras:
        return ""
    if not titled and len(paras[0]) < LEAD_KICKER and len(paras) > 1:
        return paras[0] + "\n" + paras[1]
    return paras[0]


def game_changers(item: RawItem, *, teams: Any = ()) -> bool:
    """A Game Changers story (GAME_CHANGERS above): its lead names the circuit or a GC side, it carries a Game
    Changers tag, or the story's team is a GC side. The lead is the title and first paragraph, or a post's first
    paragraph (and the quoted post's), because a post that names the circuit further down is about something else
    (18 Dec: nandoshowww compared LEONES's LCQ final with the Game Changers LCQ's in a second paragraph, and
    THESPIKE's Verno story listed "MIBR GC tem acordo..." under LEIA MAIS)."""
    title, body = split_title(item)
    body = TRAILER.sub("", body, count=1)
    own, _, quoted = body.partition("\n\nQuoting @")
    lead = "\n".join(x for x in (title, _lead(own, titled=bool(title)), _lead(_QUOTED_HEAD.sub("", quoted, count=1)))
                     if x)
    return bool(GAME_CHANGERS_TAG.search(f"{title}\n{body}") or gc_name(lead)
                or any(gc_name(str(t or "")) for t in teams or ()))


def prefilter(item: RawItem, *, now: datetime, blocked: list[str], source: SourceRec | None,
              max_age_hours: float = 24.0, attempts: int = 0, preset_event: bool = False,
              exclude_game_changers: bool = True) -> tuple[bool, str]:
    """(keep, reason). reason is shown on the board for skipped items ("" when kept).

    Game Changers is out (George, 14 and 18 Dec 2026: "we dont need game changers"; it was in for round 2), so
    exclude_game_changers is on unless a caller turns it off."""
    src = source or {}
    title, raw_body = split_title(item)
    body = raw_body.strip()
    text = "\n".join([title or "", body])
    if not body and not title:
        return False, "empty post"
    blocked_set = {str(h).lower().lstrip("@").strip() for h in blocked or [] if str(h).strip()}
    author = str(item.get("author") or "").lower().lstrip("@")
    if author and author in blocked_set:
        return False, f"@{item.get('author')} is a blocked account"
    qa = ((item.get("quoted") or {}).get("author") or "")
    m = _QUOTE_AUTHOR.search(body)
    quoted_author = str(qa or (m.group(1) if m else "")).lower().lstrip("@")
    if quoted_author and quoted_author in blocked_set:
        return False, f"the claim comes from @{qa or m.group(1)}, a blocked account"  # type: ignore[union-attr]
    if _RT.search(body) or item.get("is_retweet"):
        return False, "retweet"
    if not attempts and item.get("posted_at"):
        posted = parse_when(item.get("posted_at"))
        retweeted = parse_when(item.get("retweeted_at")) if item.get("via_account") and item.get("retweeted_at") else None
        if posted and retweeted:
            original_hours = (now - posted).total_seconds() / 3600
            if original_hours > RETWEET_ORIGINAL_MAX_HOURS:
                return False, (f"stale: the post @{item.get('via_account')} retweeted is {js_round(original_hours)}h old "
                               f"(a retweet's post may be up to {RETWEET_ORIGINAL_MAX_HOURS:g}h old)")
            posted = retweeted
        if posted:
            age_hours = (now - posted).total_seconds() / 3600
            if age_hours > max_age_hours:
                return False, f"stale: {js_round(age_hours)}h old" + (" since the retweet" if retweeted else "")
    speaker = src.get("speaker")
    own_grievance = bool(speaker) and grievance(text)
    # A player's post a trusted aggregator retweeted (news/x.py normalize_retweets) goes on to triage: the retweet
    # is the aggregator saying it is news.
    relayed = bool(item.get("via_account"))
    if (not preset_event and not relayed and speaker and src.get("tier") == "official" and not SELF_NEWS.search(text)
            and not SELF_NEWS_MORE.search(text) and not SELF_MILESTONE.search(text) and not own_grievance):
        return False, "player account, no roster news"
    if other_game(text):
        return False, "other game"
    if exclude_game_changers and game_changers(item):
        return False, GAME_CHANGERS_OUT
    if AD.search(text):
        return False, "advertisement or promotion"
    if THROWBACK.search(text):
        return False, "throwback or old content"
    if HYPE.search(PREDICTION_MARKET.sub(" ", text)) and not REPORT_CUE.search(text) and not TOURNAMENT_CUE.search(text) \
            and not REPORT_CUE_MORE.search(text):
        return False, "hype or promo"
    # The poster's own words only: a question inside the post it quotes is not the poster's question
    # (RocketBullets' Rob Moore post of 13 Dec quoted its own "Q: Is Sentinels 2027 expensive?").
    mine = _QUOTE_SPLIT.split(body, maxsplit=1)[0]
    own_words = QUOTED.sub(" ", TRAILER.sub("", mine, count=1))
    if "?" in own_words:
        sentences = [x.strip() for x in _SENTENCES.split(own_words) if x and x.strip()]
        reporter = src.get("tier") in ("trusted_report",) or relayed
        asserted = own_grievance or any((REPORT_CUE.search(x) or TOURNAMENT_CUE.search(x) or NOTABLE_CUE.search(x)
                                         or REPORT_CUE_MORE.search(x) or (reporter and SERIES_CUE.search(x)))
                                        and not _ENDS_WITH_Q.search(x) for x in sentences)
        if not asserted and not (_quotes_someone(mine) or _list_then_question(own_words)
                                 or (reporter and statement_then_question(sentences))):
            return False, "question without a report"
    return True, ""


def statement_then_question(sentences: list[str]) -> bool:
    """The poster states something (a sentence of STATEMENT_WORDS words or more) and ends by asking a question."""
    said = [_TAIL.sub("", s) for s in (_LINKS.sub(" ", x).strip() for x in sentences) if _WORD.search(s)]
    if len(said) < 2 or not said[-1].endswith("?"):
        return False
    return any(not s.endswith("?") and len(_WORD.findall(s)) >= STATEMENT_WORDS and not HYPE.search(s)
               for s in said[:-1])


def _quotes_someone(text: str) -> bool:
    """Words in quotation marks long enough to be a statement (an interview answer), not a nickname."""
    return any(len(m.group(0)) >= 40 for m in QUOTED.finditer(text))


def _list_then_question(own_words: str) -> bool:
    """A report laid out as lines (teams, players, matchups) that ends by asking followers something."""
    lines = [ln.strip() for ln in own_words.splitlines() if ln.strip() and not _URL_ONLY.match(ln.strip())]
    first_q = next((i for i, ln in enumerate(lines) if "?" in ln), None)
    return first_q is not None and first_q >= 3
