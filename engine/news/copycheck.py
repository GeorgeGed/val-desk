"""validate-copy's checks in order (NEWS-PORT §5). OWNER: news builder.

Automatic fixes (safe, noted): bullets become their own lines (withoutBullets), a flag that no
roster row, no background name and no flag written in the post gave is stripped (the live "copy flies
<flag>" rule; George: strip it, never drop the story), and a retired opener ("SOURCES 🚨:" and the like)
becomes "NEW 🚨:" (round 2). Everything else is a hard problem that the one rewrite must fix. Unlike n8n, every failing check is listed (in check order), so the rewrite sees all.

George's house style (19 Dec 2026, from his @PolymarketVAL posts against the drafts he copied) is applied
the same way, by house_style: one sentence per line with a blank line between, no full stop on the headline,
a lineup kept as one tight block of names, "reportedly" said once (never on a confirmed story, never as
"reportedly says" on a statement), money and counts short ($96M), "Kickoff", and the credit line the desk
worked out (removed, replaced or added at the end).
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from ._jsre import js, js_escape, js_len
from ._resolve import RETIRED_OPENER, attribution_for, is_relay, opener_for, with_opener
from ._text import ANY_FLAG, norm_copy
from .types import RosterIndex, Subject

GENERIC = ["NEWS", "UPDATE", "REPORT", "BREAKING", "OFFICIAL", "SOURCES", "ROSTER UPDATE", "VALORANT UPDATE",
           "VALORANT NEWS", "ROSTER NEWS", "ANNOUNCEMENT"]
VERDICT_WORDS = {
    "SIGNING": js("\\b(JOIN|JOINS|SIGN|SIGNS|SIGNED|ADDS|ADDED|TRADE|TRADES|TRADED)\\b"),
    "DEPARTURE": js("\\b(LEAVE|LEAVES|LEFT|PART|PARTS|PARTED|PARTING|EXIT|EXITS|RELEASED|DEPART|DEPARTS|DEPARTED|DEPARTING|SPLIT|SPLITS|NOT CONTINUING|STEPS? AWAY|STEPPING AWAY|STEPPED AWAY|STEPS? BACK|HIATUS|RETIRE|RETIRES|RETIRED|RETIRING|RETIREMENT)\\b"),
    "BENCH": js("\\bBENCH"),
    "INACTIVE": js("\\bINACTIVE\\b"),
    "LFT": js("\\b(LFT|LOOKING|FREE AGEN[A-Z]*|OPEN TO|OPTIONS|EXPLOR[A-Z]*|PURSU[A-Z]*|AVAILABLE|SEARCH[A-Z]*|SEEK[A-Z]*|HUNT[A-Z]*|OFFER[A-Z]*|NEW TEAM|NEXT TEAM|ON THE MARKET)\\b"),
    "NEGOTIATION": js("\\b(TALKS|NEGOTIAT\\w*|CLOSE TO|NEAR|NEARING|IN TALKS|RUMOU?RED|LINKED|TARGET\\w*|COULD|MIGHT|POSSIBLE|AGREE\\w*|VERBAL|DEAL|TERMS|(?:SET|EXPECTED|TIPPED|LIKELY) TO JOIN)\\b"),
    "COACH_CHANGE": js("\\b(COACH|HEAD COACH|ASSISTANT|APPOINTED|NAMED|JOINS|LEAVES|PARTS|STEPS DOWN)\\b"),
    "TRYOUT": js("\\b(TRIAL\\w*|TRYOUT\\w*|TESTING)\\b"),
    "STANDIN": js("\\b(STAND-?INS?|STANDS? IN|STANDING IN|SUB\\w*|FILLS? IN|FILLING IN|PLAYS?|PLAYING|TO PLAY|WITH)\\b"),
    "EXTENSION": js("\\b(STAY|STAYS|STAYING|REMAIN|REMAINS|EXTEND|EXTENDS|EXTENDED|EXTENSION|RE-SIGN|RE-SIGNS|RE-SIGNED|RENEW|RENEWS|RENEWED|RETAIN|RETAINS|RETAINED|KEEP|KEEPS)\\b"),
    "CONTRACT": js("\\b(CONTRACT|EXTEND\\w*|EXTENSION|SHORTEN\\w*|CUT\\w*|ENDS?|ENDING|EXPIR\\w*|UNTIL|THROUGH|RE-SIGN\\w*|20\\d\\d)\\b"),
}
ROLE_WORDS = ["head coach", "assistant coach", "coach", "player", "igl"]
EXEC_ROLES = js("\\b(ceo|owner|co-owner|general manager|gm|director|president|chairman)\\b", "i")
_DASH = re.compile("[–—]")
_LINK = js("https?:\\/\\/", "i")
_WRAPPER = js("@\\w+\\s+(reports?|posted|says|writes)\\s*:", "i")
_HEDGED = js("\\b(reportedly|according to reports|reports say|sources say|rumou?red|allegedly)\\b", "i")


def hedged(text: str) -> bool:
    """The copy words its claim as a report ("reportedly", "according to reports", ...)."""
    return bool(_HEDGED.search(str(text or "")))
_REPORTED_WORDS = js("\\b(reportedly|set to|according to reports|reports say|are expected to|is expected to|leak|leaks|leaked|datamined|could|may|might|appears to|seems to|according to the vct database|database shows)\\b", "i")
_IF = js("\\bif\\b", "i")
_MAYBE = js("\\b(could|might|may)\\b", "i")
_SPECULATIVE = js("\\b(potentially|speculat\\w*)\\b", "i")
_FIRM_MOVE = js("\\b(set to (join|sign)|expected to (join|sign)|tipped to (join|sign)|likely to (join|sign)|will (join|sign)|joins|signs with|has joined)\\b", "i")
_FIRM_VERDICT = js("\\b(?:SET|EXPECTED|TIPPED|LIKELY) TO (JOIN|SIGN)\\b")
_TRAILING_FLAGS = js("\\s*[\\u{1F1E6}-\\u{1F1FF}\\s]+$", "u")
_FIRST_PERSON = js("(?:^|[^\\p{L}\\p{N}'’])(I|I['’]m|I['’]ve|I['’]ll|I['’]d|[Mm]e|[Mm]y|[Mm]ine|[Mm]yself|[Ww]e|[Ww]e['’]re|[Ww]e['’]ve|[Ww]e['’]ll|[Oo]ur|[Oo]urs|us)(?=$|[^\\p{L}\\p{N}'’])", "u")
_BULLET = re.compile("^\\s*[•‣◦⁃∙*]\\s*")
_DASH_BULLET = re.compile(r"^\s*-\s+")
_LIST_RUN = 3          # this many name lines in a row, with no blank line between them, are one lineup block


def is_name_line(line: str) -> bool:
    """A lineup entry as George writes them: "Derke 🇫🇮", "🇵🇱 kamo", "JoshRT 🇺🇸 Head Coach",
    "Gentle Mates 🇫🇷 BEAT BBL 🇹🇷" (a flag, at most four words, no sentence punctuation at the end)."""
    s = str(line or "").strip()
    if not s or len(s) > 48 or not ANY_FLAG.search(s) or s[-1] in ".!?:;," or s.startswith(("[", "NEW 🚨", "LEAK 🚨")):
        return False
    return 1 <= len(ANY_FLAG.sub(" ", s).split()) <= 4


def without_bullets(tweet: str, keep_lists: bool = False) -> str:
    """Every line without its bullet, a blank line between lines. keep_lists: a lineup (three or more name lines
    in a row with no blank line between them) stays one block, one name per line, as George posts rosters, and so
    does the staff block after it ("Sunshine 🇨🇳 Head Coach" / "ED101 🇨🇳 Staff")."""
    lines = [_DASH_BULLET.sub("", _BULLET.sub("", ln, count=1), count=1).rstrip() for ln in str(tweet or "").split("\n")]
    tight = [False] * len(lines)
    if keep_lists:
        i, lineup = 0, False
        while i < len(lines):
            j = i
            while j < len(lines) and is_name_line(lines[j]):
                j += 1
            if j - i >= _LIST_RUN or (lineup and j - i >= 2):
                lineup = True
                for k in range(i + 1, j):
                    tight[k] = True          # no blank line before it: it follows a name of the same block
            i = max(j, i + 1)
    out: list[str] = []
    for n, line in enumerate(lines):
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            continue
        if out and out[-1] != "" and not tight[n]:
            out.append("")
        out.append(line)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


# ── house style ─────────────────────────────────────────────────────────────
SOURCE_LINE = re.compile(r"^\[[^\[\]\n]+\]$")              # page/src/core.js SOURCE_LINE: the credit line
_QUOTED = re.compile("\"[^\"\\n]*\"|“[^”\\n]*”")
# A sentence ends at . ! or ? (and any closing quote) before a space and a capital, a digit or an opening quote.
_SENTENCE_END = re.compile("([.!?]+)([\"”’)]*)(\\s+)(?=[\"“A-Z0-9À-ÖØ-Þ])")
_ABBREV = re.compile(r"(?:\b(?:[Vv]s|Mrs?|Ms|Dr|St|Jr|Sr|No|Inc|Ltd|Co|Corp|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
                     r"|approx|etc|e\.g|i\.e|U\.S|U\.K)|(?:^|[\s(])[A-Z])$")
# What someone said on the record is a fact about what they said: "says", never "reportedly says" (George,
# 15-16 Dec: cortezia, tkzin, Sacy). Only these verbs: "reportedly told teammates" or "reportedly wants" is hearsay.
_REPORTEDLY_SAYS = re.compile(r"\breportedly\s+(says|said|explains|explained|adds|added|admits|admitted|reveals|revealed|"
                              r"claims|claimed)\b", re.I)
_KICK_OFF = re.compile(r"\bKick-[Oo]ff\b")
_MONEY = re.compile(r"([$£€]?\d+(?:\.\d+)?)\s+(million|billion)\b", re.I)
# Words that make a relay account's post a report rather than a relayed fact (a team's announcement, a result,
# a qualification, an award): with any of them, or a question in its first line ("TEX CONTRACT CUT SHORT?"), the
# copy must still read as reported. The question a relay ends on ("Thoughts?") asks the reader, not the news.
_POST_REPORTING = js("\\b(sources?|reportedly|reports?|reported|reporting|per|understands?|according to|set to|expected to|"
                     "rumou?rs?|rumou?red|leak\\w*|datamin\\w*|could|might|may|talks|verbal\\w*|negotiat\\w*|close to|"
                     "nearing|linked|insiders?|allegedly|hearing|tipped|likely|possibl\\w*|potential\\w*|speculat\\w*)\\b", "i")
# Words that make a statement hearsay rather than something said on the record.
_POST_HEARSAY = js("\\b(sources?|reportedly|allegedly|rumou?rs?|rumou?red|insiders?|understands?|hearing|leak\\w*|"
                   "behind closed doors|privately)\\b", "i")


_OTHER_POSTS = re.compile(r"\n\n(?:Quoting @|Later post by @)")


def own_words(text: str) -> str:
    """The poster's own words: a quoted post or a later post added to the item is someone else's."""
    return _OTHER_POSTS.split(str(text or ""))[0]


def post_reports(text: str) -> bool:
    """The post itself words its news as a report (see _POST_REPORTING)."""
    first = next((ln for ln in str(text or "").split("\n") if ln.strip()), "")
    return bool(_POST_REPORTING.search(str(text or ""))) or "?" in first


def sentences(line: str) -> list[str]:
    """One line cut into its sentences. Never inside quotation marks, after "...", or after an abbreviation
    such as "vs." or an initial; a sentence that starts lower case (a handle) stays with the one before."""
    spans = [m.span() for m in _QUOTED.finditer(line)]
    out: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(line):
        punct, cut = m.group(1), m.end(2)
        if punct.startswith(".."):
            continue
        if any(s < cut < e for s, e in spans):
            continue
        if punct == "." and _ABBREV.search(line[start:m.start(1)]):
            continue
        piece = line[start:cut].strip()
        if piece:
            out.append(piece)
        start = m.end()
    rest = line[start:].strip()
    if rest:
        out.append(rest)
    return out or [line.strip()]


def house_style(tweet: str, *, attribution_line: str, on_record: bool) -> tuple[str, list[str]]:
    """George's layout and wording on a draft (the automatic part; the prompt asks for the rest). Returns the
    text and notes on the changes he would want to know about (credits and hedges, not the layout)."""
    notes: list[str] = []
    text = str(tweet or "")
    if on_record:
        text, n = _REPORTEDLY_SAYS.subn(lambda m: m.group(1), text)
        if n:
            notes.append('"reportedly" cut before what was said on the record')
    text = _KICK_OFF.sub("Kickoff", text)
    text = _MONEY.sub(lambda m: m.group(1) + ("M" if m.group(2).lower() == "million" else "B"), text)

    body: list[str] = []
    for ln in text.split("\n"):
        s = ln.strip()
        if attribution_line and s != attribution_line and s.endswith(" " + attribution_line):
            s = s[: -len(attribution_line)].rstrip()        # the credit goes on a line of its own, at the end
        if not s or SOURCE_LINE.match(s) or is_name_line(s):
            body.append(s)
        else:
            body.extend(sentences(s))
    filled = [i for i, ln in enumerate(body) if ln]
    last = body[filled[-1]] if filled else ""
    if last and SOURCE_LINE.match(last) and last != attribution_line:
        del body[filled[-1]]
        notes.append(f"credit line {last} removed" if not attribution_line
                     else f"credit line {last} replaced by {attribution_line}")
    if attribution_line:
        filled = [ln for ln in body if ln]
        if not filled or filled[-1] != attribution_line or filled.count(attribution_line) > 1:
            body = [ln for ln in body if ln != attribution_line] + ["", attribution_line]
    rows = without_bullets("\n".join(body), keep_lists=True).split("\n")
    head = rows[0] if rows else ""
    if (head.endswith(".") and not head.endswith("..") and not SOURCE_LINE.match(head)
            and not _ABBREV.search(head[:-1])):
        rows[0] = head[:-1].rstrip()                      # the headline has no full stop
    return "\n".join(rows), notes


def first_person_word(tweet: str) -> str | None:
    text = re.sub("\"[^\"]*\"|“[^”]*”", " ", str(tweet or ""))
    m = _FIRST_PERSON.search(text)
    return m.group(1) if m else None


def _name_of(nf: str) -> str:
    return _TRAILING_FLAGS.sub("", nf, count=1).strip()


def prose_runs(text: str, cut_terms: list[str]) -> list[list[str]]:
    t = norm_copy(text)
    for term in cut_terms:
        t = js("(^| )" + js_escape(term) + "(?= |$)", "gu").sub(lambda m: m.group(1) + "\n", t)
    runs: list[list[str]] = []
    for part in t.split("\n"):
        ws = [w for w in part.split(" ") if w]
        if ws:
            runs.append(ws)
    return runs


def grams(runs: list[list[str]], n: int) -> dict[str, None]:
    out: dict[str, None] = {}
    for w in runs:
        for i in range(0, len(w) - n + 1):
            out.setdefault(" ".join(w[i:i + n]), None)
    return out


def strip_stray_flags(text: str, allowed: set[str]) -> tuple[str, list[str]]:
    removed: list[str] = []

    def repl(m: re.Match[str]) -> str:
        flag = m.group(0).strip()
        if flag in allowed:
            return m.group(0)
        removed.append(flag)
        return ""

    out = re.sub(f"[  ]?(?:{ANY_FLAG.pattern})", repl, text)
    return out, removed


def default_names(subjects: list[Subject]) -> list[str]:
    teams = [s for s in subjects or [] if s.get("kind") == "team" and s.get("flag")]
    people = [s for s in subjects or [] if s.get("kind") == "person" and s.get("flag")]
    out: list[str] = []
    for s in teams[:1] + people + teams[1:]:
        nf = f"{s.get('name')} {s.get('flag')}"
        if nf not in out:
            out.append(nf)
    return out


def check_copy(caption: str, *, idx: RosterIndex, subjects: list[Subject], certainty: str, kind: str,
               credits: list[str], poster: str, post_text: str, account_handle: str,
               opener: str | None = None, names_with_flags: list[str] | None = None,
               attribution_line: str | None = None, extra_names_with_flags: list[str] | None = None,
               event: dict[str, Any] | None = None, resolved: dict[str, Any] | None = None,
               background_names: list[str] | None = None, speaker: str = "", title: str = "",
               tier: str | None = None, lane: str | None = "x", source_key: str | None = None,
               aggregators: Iterable[str] | None = None
               ) -> tuple[str, list[str], list[str]]:
    """(text after safe automatic fixes, notes on what was fixed, hard problems a rewrite must fix)."""
    ev = dict(event or {})
    kind = kind or ev.get("kind") or ""
    is_leak = bool(ev.get("is_leak"))
    credited = [c if str(c).startswith("@") else "@" + str(c) for c in credits or [] if c]
    if opener is None:
        opener = opener_for(kind, certainty, is_leak)
    if names_with_flags is None:
        names_with_flags = default_names(subjects)
    if attribution_line is None:
        attribution_line = attribution_for(certainty=certainty, tier=tier, credited=credited, lane=lane,
                                           source_key=source_key, author=poster, kind=kind, is_leak=is_leak,
                                           aggregators=aggregators)
    extras = list(extra_names_with_flags or [])
    notes: list[str] = []
    problems: list[str] = []
    source_words = "\n".join(t for t in (title or "", post_text or "") if t.strip())
    # A relay account passing on a fact (a team's own announcement, a result, a qualification, an award) and
    # what someone said on the record are written as fact: George cut "reportedly" from both (AQG, kozzy, Sacy).
    relay_fact = (is_relay(poster, aggregators) and not [c for c in credited if not is_relay(c, aggregators)]
                  and not post_reports(source_words))
    # Only the poster's own words decide it: cortezia's interview (draft 310) quoted an older post where he was
    # "rumored" to join LOUD; George posted "cortezia said".
    on_record = kind == "STATEMENT" and not _POST_HEARSAY.search("\n".join([title or "", own_words(post_text)]))

    fixed = without_bullets(caption, keep_lists=True)
    if any(_BULLET.match(ln) or _DASH_BULLET.match(ln) for ln in str(caption or "").split("\n")):
        notes.append("bullets removed: each detail on its own line")
    allowed = {f for nf in names_with_flags + extras for f in ANY_FLAG.findall(nf)}
    allowed |= set(ANY_FLAG.findall(post_text or "")) | set(ANY_FLAG.findall(title or ""))
    fixed, removed = strip_stray_flags(fixed, allowed)
    if removed:
        notes.append("stripped " + " ".join(removed) + ": no roster row or post gave that flag")
    retired = RETIRED_OPENER.match(fixed.lstrip())
    if retired and opener == "NEW 🚨:":
        fixed = with_opener(fixed.lstrip(), opener)
        notes.append(f'opener "{retired.group(0).strip()}" replaced by "{opener}"')
    fixed, style_notes = house_style(fixed, attribution_line=attribution_line, on_record=on_record)
    notes += style_notes
    tweet = fixed.strip()

    _ = idx  # names come in resolved; the index is kept in the signature for callers without them
    # 1-7
    if not tweet.startswith(opener):
        problems.append(f'copy must start with "{opener}"')
    for nf in names_with_flags:
        if nf not in tweet:
            problems.append(f'copy is missing "{nf}"')
    if _DASH.search(tweet):
        problems.append("copy contains an en or em dash")
    if _LINK.search(tweet):
        problems.append("copy contains a link")
    if _WRAPPER.search(tweet):
        problems.append("copy is a source wrapper, not original copy")
    named_role = EXEC_ROLES.search(tweet)
    if named_role and not EXEC_ROLES.search(" ".join([post_text or "", title or "", speaker or ""])):
        problems.append(f"copy names a {named_role.group(0).lower()} the post does not mention")
    if js_len(tweet) > 600:
        problems.append("copy is longer than 600 characters")
    if account_handle and re.search(r"@" + re.escape(account_handle.lstrip("@")) + r"\b", tweet, re.I):
        problems.append(f"copy tags the desk's own account @{account_handle.lstrip('@')}")
    # 8
    fp = first_person_word(tweet)
    if fp:
        problems.append(f'copy is written in the first person: "{fp}"')
    # 9-12
    game_announcement = kind == "GAME_UPDATE" and not is_leak
    if (certainty == "reported" and not game_announcement and not relay_fact and not on_record
            and not _REPORTED_WORDS.search(tweet)):
        problems.append("reported story is worded as confirmed")
    headline = next((ln for ln in tweet.split("\n") if ln.strip()), "")
    if certainty == "confirmed" and _HEDGED.search(headline):
        # Draft 180 (14 Dec 2026): RRQ's own announcement went out "reportedly" (round 2: confirmed is fact).
        # A later line may still hedge a part the announcement does not confirm: George kept crazyguy's
        # confirmed exit with "is reportedly joining GAM Esports" (25 Nov).
        problems.append("confirmed story is worded as reported")
    evidence = " ".join([str(ev.get("evidence_quote") or ""), str(ev.get("action") or "")])
    conditional = bool(_IF.search(evidence) or _MAYBE.search(evidence) or _SPECULATIVE.search(evidence))
    if conditional and _FIRM_MOVE.search(tweet):
        problems.append("the post makes the move conditional, so the copy may not state it as agreed")
    if attribution_line and not tweet.endswith(attribution_line):
        problems.append("attribution line missing at the end")
    for nf in extras:
        name = _name_of(nf)
        if name and name in tweet and nf not in tweet:
            problems.append(f'"{name}" is missing its flag')
    # 13-14
    r = resolved or {}
    bg_names = background_names if background_names is not None else (ev.get("background_names") or [])
    person_s = [s for s in subjects or [] if s.get("kind") == "person"]
    team_s = [s for s in subjects or [] if s.get("kind") == "team"]
    terms: list[Any] = [opener, poster, ev.get("person"), ev.get("team"), ev.get("destination_team"),
                        ev.get("game_subject"), *credited]
    for t in r.get("other_teams") or []:
        terms += [t.get("name"), t.get("code")]
    terms += [_name_of(nf) for nf in extras]
    terms += list(bg_names)
    terms += [(r.get("person") or {}).get("handle"), (r.get("team") or {}).get("name"), (r.get("team") or {}).get("code"),
              (r.get("destination") or {}).get("name"), (r.get("destination") or {}).get("code")]
    for s in person_s + team_s:
        terms += [s.get("name"), s.get("handle"), s.get("team_code") if s.get("kind") == "team" else None]
    terms += ROLE_WORDS
    normed = [norm_copy(t) for t in terms if t]
    cut_terms = sorted(dict.fromkeys(t for t in normed if t), key=len, reverse=True)
    src_runs = prose_runs(" ".join([title or "", post_text or ""]), cut_terms)
    lines = tweet.split("\n")
    lead = next((i for i, ln in enumerate(lines) if ln.strip()), -1)
    prose_tweet = ("\n".join(ln for i, ln in enumerate(lines) if i <= lead or (attribution_line and attribution_line in ln))
                   if kind == "GAME_UPDATE" else tweet)
    tweet_runs = prose_runs(prose_tweet, cut_terms)
    src8 = grams(src_runs, 8)
    hit8 = next((g for g in grams(tweet_runs, 8) if g in src8), None)
    if hit8:
        problems.append(f'copy repeats a phrase from the post: "{hit8}"')
    src4 = grams(src_runs, 4)
    prose = copied = 0
    lifted: list[str] = []
    for w in tweet_runs:
        hit = [False] * len(w)
        for i in range(0, len(w) - 3):
            g = " ".join(w[i:i + 4])
            if g not in src4:
                continue
            for j in range(i, i + 4):
                hit[j] = True
            if len(lifted) < 3:
                lifted.append(g)
        prose += len(w)
        copied += sum(hit)
    if copied >= 8 and prose and copied / prose >= 0.6:
        problems.append('copy is a close paraphrase of the post: "' + '", "'.join(lifted) + '"')
    return fixed, notes, problems


def check_card(kicker: str, subject: str, verdict: str, *, certainty: str, kind: str, expected_subject: str = "",
               evidence: str = "") -> list[str]:
    """Checks 15-17 (card kicker, subject and verdict). The beta board renders no card, so draft.py
    reports these as notes only."""
    if kind == "GAME_UPDATE":
        return []
    out: list[str] = []
    if str(kicker or "") != ("OFFICIAL" if certainty == "confirmed" else "REPORT"):
        out.append("card kicker does not match certainty")
    s = str(subject or "").strip()
    exp = str(expected_subject or "").upper()
    if not s or s != s.upper() or len(s) > 18:
        out.append("card subject must be capitals and at most 18 characters")
    elif exp and s != exp:
        out.append(f"card subject must be {exp}")
    v = str(verdict or "").strip()
    if not v or v != v.upper() or len(v) > 30:
        out.append("card verdict must be capitals and at most 30 characters")
        return out
    if v in GENERIC or "@" in v:
        out.append("card verdict is generic")
        return out
    words = VERDICT_WORDS.get(kind)
    if words and not words.search(v):
        out.append(f"card verdict does not describe a {kind.lower()} event")
    conditional = bool(_IF.search(evidence) or _MAYBE.search(evidence) or _SPECULATIVE.search(evidence))
    if conditional and _FIRM_VERDICT.search(v):
        out.append("card verdict states a conditional move as agreed")
    return out
