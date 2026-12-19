"""validate-event.js: the checks on an extracted event (NEWS-PORT §4 gates 1-23), in order.

check_event(...) returns a dict:
  outcome "continue" | "reject" | "hold", reason
  event (cleaned), certainty, certainty_note, credited_sources, source_handle, source_url,
  background, background_names, more_events, own_text, quote (author, date, url) or None
In val-desk a reject or hold never drops the post: the draft goes to the held column with the reason.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ._jsre import js, js_escape
from ._text import handle_names, has_word, norm_event, post_handles

PERSON_KINDS = ["SIGNING", "DEPARTURE", "BENCH", "INACTIVE", "LFT", "NEGOTIATION", "COACH_CHANGE", "TRYOUT",
                "STANDIN", "EXTENSION", "CONTRACT"]
TEAM_KINDS = ["SIGNING", "DEPARTURE", "BENCH", "INACTIVE", "NEGOTIATION", "COACH_CHANGE", "TRYOUT", "STANDIN",
              "EXTENSION", "STATEMENT"]

DISBELIEF = js("|".join([
    "\\bif\\b[^.\\n]{0,80}\\b(?:is|was|were)\\s+(?:real|true)\\b",
    "\\bi(?:'|’)?ll\\s+(?:eat|tattoo|shave|walk|move|quit|retire|streak)\\b",
    "\\b(?:lmao|lmfao|rofl|hahaha+|jajaja+|k{4,})\\b",
    "\\b(?:no way|not happening|never happening|yeah right|as if|in my dreams)\\b",
    "\\b(?:fake|parody|satire|shitpost|troll(?:ing)?|clickbait|bait)\\b",
    "\\b(?:i doubt|doubt it|duvido|mentira|zoeira|brincadeira|es mentira)\\b",
    "\\bcap\\b|🧢|😂|🤣|🤡|💀",
]), "iu")
REACTION_LEAD = js("\\b(if (?:the |this )?(?:leak|report|rumou?r)?\\s*(?:is )?true|i wouldn'?t be surprised|imo\\b|i think|are they cooked|are \\w+ cooked|honestly)\\b", "i")
STATUS_LINE = js("\\b(allowed to explore|exploring options|explore options|trial(?:l)?ing|made a deal|free agent|benched|stepping down|on the bench|seeking|looking for)\\b", "i")
PAST_CONTEXT = js("\\b(recently|previously|earlier (this|last)|back in|last (month|year|week)|already|had (been|already)|has since|was (allowed|benched|released|moved|dropped)|were (allowed|benched|released|moved))\\b", "i")

_CLEAN = js("[\\u{1F1E6}-\\u{1F1FF}\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}\\u{FE0F}\\u{200D}]", "gu")
_HANDLE_IN_QUOTES = re.compile("[\"“”]([^\"“”]{2,24})[\"“”]")
QUOTE_LINE = js("\\n\\nQuoting @(\\w{1,15})(?: on (\\d{4}-\\d{2}-\\d{2}))?(?: \\((https:\\/\\/x\\.com\\/\\w{1,15}\\/status\\/\\d+)\\))?:")
_RETIRE = js("\\b(retir\\w*|step(s|ped|ping)? (away|back)|hiatus)\\b", "i")
_ANNOUNCED = js("\\[official\\]|\\bofficial\\s*:|\\b(riot|valorant)\\b[^.\\n]{0,40}\\b(introduc\\w*|reveal\\w*|announc\\w*|confirm\\w*|unveil\\w*|launch\\w*)|\\b(teaser|patch notes|dev updates?|dev diary)\\b", "i")
_LEAKED = js("\\b(leak\\w*|datamin\\w*)\\b", "i")
# A line that opens with an official marker, "[OFFICIAL]" or "OFFICIAL:", in the languages the news accounts post in
# (intake phase 8, 19 Dec 2026). Until then only English counted, so nandoshowww's "🚨OFICIAL: AS 12 EQUIPES QUE VÃO
# DISPUTAR O KICKOFF AMERICAS 2027" and Smurfistcom's "🐴 RESMİ: Team Liquid, VCT 2027 kadrosunu duyurdu." (16 Dec)
# read as reports ("Team Liquid have reportedly unveiled their roster"). OFICIAL is Spanish and Portuguese, OFFICIEL
# French, RESMİ Turkish. Turkish writes RESMİ, RESMI, Resmi or resmî: Python's case-insensitive match takes İ, I, i and
# ı as one letter (JavaScript's would not), and the circumflex and a decomposed dot (NFD: I + U+0307) are spelled out.
OFFICIAL_MARKERS = ("OFFICIAL", "OFICIAL", "OFFICIEL", "RESM[İIıiÎî][\\u0302\\u0307]?")
_OFFICIAL_WORD = "(?:" + "|".join(OFFICIAL_MARKERS) + ")"
_OFFICIAL_RELAY = js("(^|\\n)[^\\p{L}\\p{N}\\n]{0,6}(\\[" + _OFFICIAL_WORD + "\\]|" + _OFFICIAL_WORD + "\\s*:)", "iu")
_LIQUIPEDIA_REF = js("^https?:\\/\\/(?:www\\.)?(?:x|twitter)\\.com\\/([A-Za-z0-9_]{1,15})\\/status\\/\\d+")
_X_STATUS = js("https?:\\/\\/(?:www\\.)?(?:x|twitter)\\.com\\/[A-Za-z0-9_]{1,15}\\/status\\/\\d+", "i")
_NEWS_SITE = js("https?:\\/\\/(?:www\\.)?(?:vlr\\.gg\\/\\d|dotesports|sheepesports|thespike|dexerto|hltv)\\b", "i")
_CREDIT_HANDLE = re.compile(r"^@?([A-Za-z0-9_]{1,15})\Z")
_OWN_SUFFIX = re.compile(r"(gg|val|valorant|official|oficial|of|esports|team)\Z")
_FLAG_PAIRS = js("[\\u{1F1E6}-\\u{1F1FF}]", "gu")
_NOT_LN = js("[^\\p{L}\\p{N}]", "gu")


def clean_name(s: Any) -> str | None:
    if s is None:
        return None
    t = re.sub(r"\s+", " ", _CLEAN.sub("", str(s))).strip()
    return t or None


def handle_of(s: Any) -> Any:
    if s is None:
        return s
    m = _HANDLE_IN_QUOTES.search(str(s))
    return m.group(1).strip() if m else s


def _no_flags(x: Any) -> str:
    return re.sub(r"\s+", " ", _FLAG_PAIRS.sub("", norm_event(x))).strip()


def _flat(x: Any) -> str:
    return _NOT_LN.sub("", norm_event(x or ""))


def own_handle(handle: Any, name: Any) -> bool:
    """@XiptoEsports is Xipto Esports' own handle, @FNATICval FNATIC's (gate 18's rule)."""
    a, b = _flat(handle), _flat(name)
    return len(b) >= 3 and (a == b or _OWN_SUFFIX.sub("", a, count=1) == b)


def account_is_about(acct: dict[str, Any] | None, handle: Any, *, person: Any, teams: list[Any]) -> bool:
    """The account speaks for the story: a league or Riot account for any story, a team's account for a story
    at that team, a player's or staff member's account for their own move."""
    if not acct:
        return False
    kind = acct.get("kind")
    if kind == "league":
        return True

    def same(names: list[Any], x: Any) -> bool:
        fx = _flat(x)
        return len(fx) >= 2 and (any(_flat(n) == fx for n in names if n) or own_handle(handle, x))

    if kind == "team":
        return any(t and same([acct.get("team"), *(acct.get("names") or [])], t) for t in teams)
    if kind == "person":
        return bool(person) and same([acct.get("person"), *(acct.get("names") or [])], person)
    return False


def own_announcement(ev: dict[str, Any], text: str, q: dict[str, Any] | None, *, author: str | None,
                     official_accounts: dict[str, dict] | None) -> bool:
    """The claim is in the quoted post, and the quoted account is the story's own: the team's, the person's
    (their own move) or a league's. Draft 180 (13-14 Dec 2026): RRQ's "Please welcome Mike "pho" Panza as RRQ
    VALORANT's new Assistant Coach for 2027", quoted by @RocketBullets, went out as "reportedly" twice."""
    if not q or not official_accounts or norm_event(q["author"]) == norm_event(author or ""):
        return False
    if ev.get("kind") in ("GAME_UPDATE", "RESULT", "NONE"):
        return False
    evid = norm_event(ev.get("evidence_quote") or "")
    if not evid or evid not in norm_event(text[q["index"]:]):
        return False
    acct = official_accounts.get(str(q["author"]).lower())
    return account_is_about(acct, q["author"], person=ev.get("person"),
                            teams=[ev.get("team"), ev.get("destination_team")])


def find_quote(body: str) -> dict[str, Any] | None:
    m = QUOTE_LINE.search(body or "")
    if not m:
        return None
    return {"author": m.group(1), "date": m.group(2), "url": m.group(3), "index": m.start()}


def team_named(text: str, team: Any, official_accounts: dict[str, dict] | None = None) -> bool:
    """The post names the team: as the writer wrote it, else by another of its names (its code or an alias, from
    the team's entry in official_accounts) or its own X account. 18 Dec 2026: "Can you imagine a world with SEN
    marteen?" (462: held, and George posted it by hand), "TL snatch victory ... move on to the Semi Final!" (490)
    and "Team: @EDG_Edward (now @TraceEsports_)" (480) were held as "team is not named in the post". A handle that is
    the team's name with a common word around it names it too: "Team: @NovaEsportsTeam" (523, 19 Dec)."""
    if has_word(text, team):
        return True
    handles = post_handles(text)
    if any(handle_names(h, team) for h in handles):
        return True
    want = norm_event(team)
    for handle, acct in (official_accounts or {}).items():
        names = [str(n) for n in (acct or {}).get("names") or [] if n]
        if (acct or {}).get("kind") != "team" or not want or want not in {norm_event(n) for n in names}:
            continue
        if any(len(n) >= 2 and has_word(text, n) for n in names):
            return True
        if re.search(r"@" + re.escape(str(handle)) + r"(?!\w)", text, re.I):
            return True
    return False


def check_event(ev_in: dict[str, Any], *, title: str, body: str, tier: str | None, author: str | None,
                lane: str | None, url: str | None, speaker: str | None, speaker_team: str | None,
                posted_at: str | None, now: datetime, blocked: list[str] | None = None,
                known_handles: list[str] | None = None, quoted_post_max_age_days: float = 7,
                official_accounts: dict[str, dict] | None = None) -> dict[str, Any]:
    """official_accounts (desk/newslane.py): accounts whose own post is an announcement (teams, staff, players,
    leagues). A post that quotes the story's own team, person or league for its claim is confirmed (round 2)."""
    ev = dict(ev_in or {})
    out: dict[str, Any] = {"outcome": "continue", "reason": None, "event": ev, "certainty": ev.get("certainty"),
                           "certainty_note": None, "credited_sources": [], "source_handle": None, "source_url": None,
                           "background": None, "background_names": [], "more_events": [], "quote": None}

    def gate(outcome: str, reason: str) -> dict[str, Any]:
        out["outcome"], out["reason"] = outcome, reason
        return out

    for k in ("person", "team", "destination_team", "game_subject"):
        ev[k] = clean_name(ev.get(k))
    ev["person"] = handle_of(ev.get("person"))
    text = "\n".join([title or "", body or ""])

    # 1-3
    if not ev.get("is_news"):
        return gate("reject", "not news: " + (ev.get("reject_reason") or "unspecified"))
    kind = ev.get("kind")
    if kind == "NONE":
        return gate("reject", "not news: no event kind")
    if kind == "RESULT":
        return gate("reject", "a match result: the Results tab posts these")
    if kind == "REPORT" and not ev.get("person") and not ev.get("team") and not str(ev.get("action") or "").strip():
        return gate("reject", "report without anyone or anything it happened to")
    if ev.get("certainty") == "rumour":
        if kind not in PERSON_KINDS + TEAM_KINDS:
            return gate("reject", "rumour, not a report")
        ev["certainty"] = "reported"
        out["rumour"] = True
    # 4-10
    if not ev.get("evidence_quote") or norm_event(ev["evidence_quote"]) not in norm_event(text):
        return gate("reject", "evidence quote does not appear in the post")
    if kind in PERSON_KINDS and not ev.get("person"):
        return gate("reject", "no named person for a person event")
    self_post = bool(speaker) and bool(ev.get("person")) and norm_event(speaker) == norm_event(ev["person"])
    if ev.get("person") and not has_word(text, ev["person"]) and not self_post:
        return gate("reject", "person is not named in the post")
    teamless = bool(ev.get("person")) and (kind == "STATEMENT" or (
        kind == "DEPARTURE" and bool(_RETIRE.search(str(ev.get("evidence_quote") or "") + " " + text))))
    if kind in TEAM_KINDS and not ev.get("team") and not teamless:
        return gate("reject", "no team named for this event")
    speaker_statement = kind == "STATEMENT" and bool(speaker_team)
    self_team = bool(speaker_team)
    if ev.get("team") and not team_named(text, ev["team"], official_accounts) and not speaker_statement \
            and not self_team:
        return gate("reject", "team is not named in the post")
    if kind == "COACH_CHANGE" and ev.get("person_role") not in ("head_coach", "assistant_coach", "staff"):
        return gate("reject", "coach change without a stated coaching role")
    if kind == "GAME_UPDATE" and (not ev.get("game_subject") or norm_event(ev["game_subject"]) not in norm_event(text)):
        return gate("reject", "game news subject is not named in the post")
    # 11-12
    others: list[str] = []
    for t in ev.get("other_teams") if isinstance(ev.get("other_teams"), list) else []:
        name = clean_name(t)
        if (name and has_word(text, name) and norm_event(name) != norm_event(ev.get("team"))
                and not any(norm_event(x) == norm_event(name) for x in others)):
            others.append(name)
    ev["other_teams"] = others[:2] if kind in ("TRYOUT", "NEGOTIATION") else []
    ev["is_leak"] = kind == "GAME_UPDATE" and ev.get("is_leak") is True
    announced = tier == "official" or bool(_ANNOUNCED.search(text))
    leaked = bool(_LEAKED.search(text))
    if kind == "GAME_UPDATE" and announced != leaked:
        ev["is_leak"] = leaked
    if lane == "liquipedia":
        ref = _LIQUIPEDIA_REF.search(str(url or ""))
        if ref:
            out["source_handle"], out["source_url"] = ref.group(1), url
    # 13
    official_relay = (tier == "trusted_report" and kind != "GAME_UPDATE" and ev.get("certainty") in ("reported", "confirmed")
                      and bool(_OFFICIAL_RELAY.search(re.split(r"\n\nQuoting @", text)[0])))
    certainty = "confirmed" if official_relay else ev.get("certainty")
    if official_relay:
        out["certainty_note"] = "official announcement relayed by a trusted reporter"
    if certainty == "confirmed" and tier != "official" and not official_relay:
        certainty = "reported"
        out["certainty_note"] = "downgraded to reported: source is not an official account"
    q = find_quote(text)
    if (tier != "official" and not out.get("rumour") and certainty in ("reported", "confirmed")
            and own_announcement(ev, text, q, author=author, official_accounts=official_accounts)):
        certainty = "confirmed"
        out["certainty_note"] = f"@{q['author']}'s own announcement, quoted by @{author}"  # type: ignore[index]
    out["certainty"] = certainty
    # 14-16
    out["quote"] = q
    own_text = text[: q["index"]] if q else text
    out["own_text"] = own_text
    blocked_set = {norm_event(h).lstrip("@") for h in (blocked or []) if norm_event(h)}

    def is_blocked(h: Any) -> bool:
        return bool(h) and norm_event(h).lstrip("@") in blocked_set

    if is_blocked(author):
        return gate("reject", f"@{author} is a blocked account")
    if q and is_blocked(q["author"]):
        return gate("reject", f"the claim comes from @{q['author']}, a blocked account")
    if q and q["date"]:
        quoted_on = datetime.strptime(q["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        from ._util import parse_when

        posted = parse_when(posted_at) or now
        age_days = (posted - quoted_on).total_seconds() / 86400
        max_age = max(1.0, float(quoted_post_max_age_days or 7))
        evid = norm_event(ev.get("evidence_quote") or "")
        in_quoted = bool(evid) and evid not in norm_event(text[: q["index"]]) and evid in norm_event(text[q["index"]:])
        if age_days > max_age and in_quoted:
            return gate("reject", f"the claim is only in a post from {q['date']}, {round(age_days)} days before this quote-tweet")
    # 17
    credited: list[str] = []
    ntext = norm_event(text)
    for c in ev.get("credited_sources") if isinstance(ev.get("credited_sources"), list) else []:
        m = _CREDIT_HANDLE.match(str(c or "").strip())
        if not m:
            continue
        handle = m.group(1)
        name = "@" + handle
        if norm_event(handle) not in ntext:
            continue
        if author and norm_event(handle) == norm_event(author):
            continue
        quoted = bool(q) and norm_event(q["author"]) == norm_event(handle)
        h = js_escape(norm_event(handle))
        credits_rx = js("\\b(according to|via|per|credits?|cr|h/t|hat tip|sources?|thanks to|reported by)\\s*:?\\s*(?:[^\\n]{0,40}?\\s)?@?" + h, "i")
        reports_rx = js("@?" + h + "\\s+(reports?|reported|says|claims|understands)\\b", "i")
        if not quoted and not credits_rx.search(ntext) and not reports_rx.search(ntext):
            continue
        if not any(norm_event(x) == norm_event(name) for x in credited):
            credited.append(name)
    # 18
    evidence = norm_event(ev.get("evidence_quote") or "")
    if (q and evidence and evidence not in norm_event(own_text) and evidence in norm_event(text[q["index"]:])
            and norm_event(q["author"]) != norm_event(author or "")):
        doubt = DISBELIEF.search(norm_event(own_text))
        if doubt:
            return gate("reject", f'the poster doubts the quoted claim rather than reporting it: "{doubt.group(0).strip()[:40]}"')
        known = {norm_event(h).lstrip("@") for h in (known_handles or []) if h}

        def own(name: Any) -> bool:
            a = _NOT_LN.sub("", norm_event(q["author"]))
            b = _NOT_LN.sub("", norm_event(name))
            return len(b) >= 3 and (a == b or _OWN_SUFFIX.sub("", a, count=1) == b)

        own_account = any(n and own(n) for n in (ev.get("team"), ev.get("destination_team"), ev.get("person")))
        if known and norm_event(q["author"]) not in known and not own_account:
            return gate("hold", f"the claim comes only from @{q['author']}, which is not a source the desk knows")
        qh = "@" + q["author"]
        credited = [c for c in credited if norm_event(c) != norm_event(qh)]
        credited.insert(0, qh)
        out["source_handle"] = q["author"]
        out["source_url"] = q["url"] or None
    # 19
    out["credited_sources"] = credited[:3]
    # 20
    if kind in PERSON_KINDS and tier in ("discovery", "signal"):
        relays = (bool(out["credited_sources"]) or bool(out["source_handle"]) or bool(_X_STATUS.search(text))
                  or bool(_NEWS_SITE.search(text)))
        if not relays:
            return gate("reject", "community post originates this claim instead of relaying a report")
    # 21
    bg_quote = str(ev.get("background_quote") if ev.get("background_quote") is not None else "").strip()
    bg_ok = bool(ev.get("background") and len(bg_quote) > 12 and _no_flags(bg_quote) in _no_flags(text))
    out["background"] = str(ev["background"]).strip()[:300] if bg_ok else None
    if bg_ok:
        names: list[str] = []
        for n in ev.get("background_names") if isinstance(ev.get("background_names"), list) else []:
            c = clean_name(n)
            if c and has_word(text, c) and c not in names:
                names.append(c)
        out["background_names"] = names[: 5 if kind == "REPORT" else 3]
    # 22
    status_lines = [ln.strip() for ln in re.split(r"\n+", own_text)
                    if ln.strip() and len(ln.strip()) < 120 and STATUS_LINE.search(ln.strip())]
    is_recap = bool(q) and bool(REACTION_LEAD.search(own_text)) and len(status_lines) >= 2

    def in_recap(quote: Any) -> bool:
        qq = _no_flags(str(quote or ""))
        return bool(qq) and any(_no_flags(line) in qq or qq in _no_flags(line) for line in status_lines)

    if is_recap and in_recap(ev.get("evidence_quote")):
        return gate("reject", "the post comments on a quoted report and lists known situations as context; "
                              "the recap is not the news")
    # 23
    main_person = norm_event(ev.get("person") or "")

    def is_background_change(child: dict[str, Any]) -> bool:
        cq = str((child or {}).get("evidence_quote") or "").strip()
        if not cq:
            return True
        if bg_quote and norm_event(cq) == norm_event(bg_quote):
            return True
        if is_recap and in_recap(cq):
            return True
        return bool(PAST_CONTEXT.search(cq))

    kids: list[dict[str, Any]] = []
    for x in ev.get("more_events") if isinstance(ev.get("more_events"), list) else []:
        if not isinstance(x, dict) or is_background_change(x):
            continue
        y = dict(x)
        y["person"] = handle_of(clean_name(x.get("person")))
        y["team"] = clean_name(x.get("team"))
        y["destination_team"] = clean_name(x.get("destination_team"))
        if not (y["person"] and norm_event(y["person"]) != main_person and y.get("kind") in PERSON_KINDS
                and (y["team"] or y["destination_team"]) and has_word(text, y["person"]) and y.get("evidence_quote")
                and norm_event(y["evidence_quote"]) in norm_event(text)):
            continue
        base = {"is_news": True, "reject_reason": "none", "other_teams": [], "game_subject": None,
                "game_subject_type": "none", "related_agents": [], "related_weapons": [], "price_credits": None,
                "is_leak": False, "result_score": None, "result_opponent": None,
                "credited_sources": ev.get("credited_sources") or []}
        base.update(y)
        base["certainty"] = "reported" if y.get("certainty") == "rumour" else y.get("certainty")
        base["more_events"] = []
        kids.append(base)
    out["more_events"] = kids[:3]
    out["self_post"] = self_post
    return out
