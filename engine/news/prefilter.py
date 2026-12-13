"""Cheap rules before any model call (NEWS-PORT §3, code/prefilter.js, constants verbatim). OWNER: news builder."""
from __future__ import annotations

import re
from datetime import datetime

from ._jsre import js
from ._util import js_round, parse_when
from .types import RawItem, SourceRec

AD = js("\\b(follow us|follow for (more|updates)|sign ?up|register (now|here|today)|giveaway|giving away|enter to win|use (my |our )?code|discount|\\d+% off|merch|shop now|link in (bio|comments)|check (it|them|this|us) out|out now|just (dropped|released|launched)|now live on|subscribe (to|now)|join (our|the) discord|our (page|pages|site|website|spreadsheet|tracker|database|newsletter|app)|spreadsheet|tracker is (live|up)|lft (page|pages|database)|watch party|tickets? (are )?(on sale|available|out))\\b", "i")
THROWBACK = js("(#tbt\\b|\\b(throwback|on this day|years? ago today|anniversary|flashback|remember when)\\b)", "i")
HYPE = js("\\b(tune in|watch (it )?live|starting soon|who wins\\??|who will win|predictions?|pick'?ems?|countdown|roster reveal|reveal (is )?(coming|tomorrow|soon))\\b", "i")
OTHER_GAME = js("\\b(cs2|counter-?strike|cs:?go|league of legends|lck|lec|lpl|overwatch|apex legends|fortnite|rainbow six|r6 ?siege|deadlock|marvel rivals|dota ?2?|rocket league|trackmania|riftbound|teamfight tactics|call of duty|pubg|mobile legends|mlbb|wild rift)\\b", "i")
GAME_CHANGERS = js("(#vctgamechangers|\\bgame ?changers?\\b|\\bgcc?\\b)", "i")
SELF_NEWS = js("\\b(lft|looking for (a |new )?team|free agent|exploring options|explore options|explore my options|contract|signed|signing|sign with|joining|joined|leaving|left the team|part(ing)? ways|parted ways|benched|inactive|stepping down|step down|retir\\w*|new team|next chapter|my time (at|with)|trial|tryout|loan|announce\\w*|officially|unveil\\w*|new era|new roster|our roster|line-?up|welcom\\w*|bem-vind\\w*|bienvenid\\w*|apresenta\\w*|nova line|novo time)\\b", "i")
SELF_MILESTONE = js("\\b(\\d{2,4}\\s?(k|m|thousand|million)\\s+(followers?|subs?|subscribers?|views?)|thank you .{0,30}\\b(followers?|subs?|support)\\b)", "i")
COMPETITION = js("\\b(riot ?games?|champions|masters|vct|kickoff|playoffs?|grand ?finals?|lan|tournament|the event|this event|the venue|the stage|on stage|servers?|production|broadcast|organis\\w+|organiz\\w+|admins?|referees?|officials?|desks?|booths?)\\b", "i")
GRIEVANCE = js("\\b(stutter\\w*|lag\\w*|desync|packet loss|frame ?drops?|fps drops?|crash\\w*|freez\\w*|frozen|unplayable|broken|bugged|bugs?|glitch\\w*|technical|tech issues?|pauses?|restart\\w*|monitors?|mouse|mice|peripherals?|keyboards?|unacceptable|embarrass\\w*|disgrace\\w*|disrespect\\w*|ridiculous|pathetic|scuffed|rigged|unfair|robbed|excuses?|a joke|fix (it|this|the)|every (single )?(event|year|time)|year after year|years in a row|still (not|isn'?t|hasn'?t|happening)|nothing has changed|worse|worst|fail\\w*|cost us)\\b", "i")
REPORT_CUE = js("\\b(sources?|reportedly|per |according to|understands|confirm\\w*|official\\w*|announce[sd]?|signs?|signed|joins?|joined|parts? ways|parted|leaves?|left|benched|inactive|released|lft|looking for (a )?team|trial|tryout|scrim|talks|negotiat|says|said|statement|delete[sd]?|retire\\w*|step(s|ped|ping)? (away|back|down)|nominat\\w*|unveil\\w*|will (be|run|allow)|oficial\\w*|segundo|de acordo com|conforme|según|anunci\\w*|contrat\\w*|assin\\w*|ficha\\w*|deixa|deja)", "i")
QUOTED = js("\"[^\"\\n]{0,500}\"|“[^”\\n]{0,500}”|«[^»\\n]{0,500}»", "g")
TRAILER = js("\\n\\s*(leia mais|leia também|saiba mais|veja também|lea m[aá]s|lee m[aá]s|read more|related|more on this)\\b[\\s\\S]*$", "i")
VALORANT_NAMED = js("\\b(valorant|vct)\\b", "i")
_RT = js("^RT @\\w+")
_SENTENCES = js("(?<=[.!?])\\s+|\\n+")
_ENDS_WITH_Q = js("\\?\\s*$")
_QUOTE_AUTHOR = re.compile(r"\n\nQuoting @([A-Za-z0-9_]{1,15})")


def grievance(text: str) -> bool:
    return bool(COMPETITION.search(text) and GRIEVANCE.search(text))


def split_title(item: RawItem) -> tuple[str, str]:
    """(title, body). RSS items carry their headline in `title` and text = title + "\\n" + body."""
    text = str(item.get("text") or "")
    title = str(item.get("title") or "")
    if title and text.startswith(title):
        return title, text[len(title):].lstrip("\n")
    return title, text


def prefilter(item: RawItem, *, now: datetime, blocked: list[str], source: SourceRec | None,
              max_age_hours: float = 24.0, attempts: int = 0, preset_event: bool = False,
              exclude_game_changers: bool = True) -> tuple[bool, str]:
    """(keep, reason). reason is shown on the board for skipped items ("" when kept)."""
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
        if posted:
            age_hours = (now - posted).total_seconds() / 3600
            if age_hours > max_age_hours:
                return False, f"stale: {js_round(age_hours)}h old"
    speaker = src.get("speaker")
    own_grievance = bool(speaker) and grievance(text)
    if (not preset_event and speaker and src.get("tier") == "official" and not SELF_NEWS.search(text)
            and not SELF_MILESTONE.search(text) and not own_grievance):
        return False, "player account, no roster news"
    if OTHER_GAME.search(text) and not VALORANT_NAMED.search(text):
        return False, "other game"
    if exclude_game_changers and GAME_CHANGERS.search(text):
        return False, "Game Changers excluded"
    if AD.search(text):
        return False, "advertisement or promotion"
    if THROWBACK.search(text):
        return False, "throwback or old content"
    if HYPE.search(text) and not REPORT_CUE.search(text):
        return False, "hype or promo"
    own_words = QUOTED.sub(" ", TRAILER.sub("", body, count=1))
    if "?" in own_words:
        sentences = [x.strip() for x in _SENTENCES.split(own_words) if x and x.strip()]
        asserted = own_grievance or any(REPORT_CUE.search(x) and not _ENDS_WITH_Q.search(x) for x in sentences)
        if not asserted:
            return False, "question without a report"
    return True, ""
