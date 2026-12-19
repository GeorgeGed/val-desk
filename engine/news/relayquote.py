"""Relayed quotes (round 3, ROUND3 contract 6). OWNER: intake.

A quote that a trusted aggregator relays (setting trustedAggregators), or that a news account relays in its own X post
(intake phase 7, 19 Dec 2026; triage marks such a verdict `quote`), becomes a Quotes-tab card in the Quote Desk
format George posts (Brain notes quote-card-tight-format, quote-cut-never-worked, quote-card-player-flags):

    🎙️ LEV Lukxo 🇧🇷 on SEN's canezerra:

    "The team I most want to face is them, because I'm going to trash-talk this guy so much.

    Like, man, I hate this guy.

    I hate this guy."

    [@LevialorantBR, Dec 17]

- The post's own words (not the post it quotes) are cut into passages: each run of quoted paragraphs, with the
  speaker the post labels it with ("shaW: ...") or, unlabelled, the person the lead line introduces.
- The model only CHOOSES (George's quote rules: a model asked for a shape composes instead of copying): the
  speaker, one passage of theirs and a run of whole sentences in it, the byline topic, and the source the post
  names. The sentences are copied from the post, so every word is verbatim and no cut crosses a speaker turn.
- Byline: the roster's team code when the speaker plays or coaches for a team (streamers and free agents carry
  none), the handle (an all-lower-case handle title-cased, as George writes them), the roster's verified flag.
  A flag is never guessed: no roster flag holds the card.
- Source: the interview, stream or outlet the post credits, never the aggregator, and the date. None named: the
  account that published the words (the post it quotes, the post an aggregator retweeted, or a news account's own
  post); an aggregator's own post names none: "[Source, Dec 17]" and the card is held until George names it.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from ._resolve import is_relay
from .claude import ClaudeError, call_tool
from .roster import find_person, find_team
from .types import DeskConfig, ErrorRow, RawItem, RosterIndex, SpendRow, Verdict

QUOTE_MODEL = "claude-sonnet-5-5"
# Sonnet 5.5 thinks before it answers (383 of 500 tokens on the saadhak post of 17 Dec, so the answer was cut
# off three times in the round-3 replay); the cap only bounds what it may spend, and an answer uses ~150.
QUOTE_MAX_TOKENS = 1500
MIN_WORDS = 35            # George's cards run about 35-80 words (quote-card-tight-format)
MAX_WORDS = 80
SHORT_OK = 12             # a passage shorter than MIN_WORDS is used whole when it has this many
QUOTE_SCORE = 50          # as the Quote Desk's cards (desk/ingest.py)
TEAM_ROLES = {"player", "head coach", "coach", "assistant coach", "analyst", "igl", "in-game leader", "manager"}

_OPEN = "\"“"
_CLOSE = "\"”"
_QUOTED_POST = re.compile(r"\n\nQuoting @")
_LABEL = re.compile(r"^([A-Za-z0-9_.\-]{2,24})\s*:\s+(?=\S)")
_BREAK = re.compile(r"([.!?…]+)[\"”']?(\s+)(?=[\"“(\[]?[A-Z0-9À-ÖØ-Þ])")
_NOTE = re.compile(r"\[(?:unclear|inaudible|crosstalk|laughs?|\?+)\]", re.I)
_HANDLE = re.compile(r"@([A-Za-z0-9_]{1,15})")
_EMOJI = re.compile("[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF☀-➿️‍\U000E0020-\U000E007F]")
SOURCE_HOLD = "Name the interview or stream: the post does not say where the quote is from."
GAP_HOLD = "The relay marks a gap in these words ([unclear]): check the clip before posting."


# ── the post's passages ───────────────────────────────────────────────────────
def own_words(text: str) -> str:
    """The post's own words: everything before the "Quoting @..." block the X lane appends."""
    return _QUOTED_POST.split(text or "", maxsplit=1)[0]


def _close_at(body: str) -> int:
    """Index of the passage's closing quote mark in a paragraph that opens one at 0, or -1."""
    for i in range(len(body) - 1, 0, -1):
        if body[i] in _CLOSE:
            return i
    return -1


def passages(text: str) -> tuple[str, list[dict[str, Any]]]:
    """(lead line, passages). A passage = {"label": speaker label or None, "paras": [paragraph text]}: one
    run of quoted paragraphs, quote marks removed, words untouched."""
    own = own_words(text).strip()
    paras = [p.strip() for p in re.split(r"\n[ \t]*\n", own) if p.strip()]
    if not paras:
        return "", []
    lead = paras[0]
    first_open = next((i for i, ch in enumerate(lead) if ch in _OPEN), -1)
    if first_open > 0 and len(lead) - first_open > 30:          # 'aspas on X: "words..."' on one line
        paras = [lead[:first_open].strip(), lead[first_open:].strip()] + paras[1:]
        lead = paras[0]
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for p in paras[1:]:
        if cur is not None and cur["open"]:
            end = max(p.rfind(c) for c in _CLOSE)
            if end >= 0:
                cur["paras"].append(p[:end].strip())
                cur["open"] = False
            else:
                cur["paras"].append(p)
            continue
        label = None
        body = p
        m = _LABEL.match(p)
        if m:
            label, body = m.group(1), p[m.end():].strip()
        if body[:1] in _OPEN:
            end = _close_at(body)
            inner = body[1:end] if end > 0 else body[1:]
            cur = {"label": label, "paras": [inner.strip()], "open": end <= 0}
            out.append(cur)
        elif label and body.rstrip()[-1:] in _CLOSE:            # 'shaW: I know, I saw it."' (no opening mark)
            cur = {"label": label, "paras": [body.rstrip()[:-1].strip()], "open": False}
            out.append(cur)
        else:
            cur = None                                          # the aggregator's own line: "Is he right?"
    for ps in out:
        ps["paras"] = [x for x in ps["paras"] if x]
        ps.pop("open", None)
    return lead, [ps for ps in out if ps["paras"]]


def sentences(passage: dict[str, Any]) -> list[dict[str, Any]]:
    """The passage's sentences in order: {"text", "para"} (para = paragraph number, for nothing but display)."""
    out: list[dict[str, Any]] = []
    for n, para in enumerate(passage.get("paras") or []):
        start = 0
        for m in _BREAK.finditer(para):
            s = para[start:m.start(2)].strip()
            if s:
                out.append({"text": s, "para": n})
            start = m.end(2)
        tail = para[start:].strip()
        if tail:
            out.append({"text": tail, "para": n})
    return out


def words(s: str) -> int:
    return len(str(s or "").split())


def first_passage_words(text: str) -> str:
    _, ps = passages(text)
    return " ".join(ps[0]["paras"]) if ps else ""


def quote_key(item: RawItem, verdict: Verdict | None) -> str:
    """One key per quote, whoever relays it and however often: the person and the start of the first passage.
    RocketBullets posted lukxo on canezerra three times in 14 minutes (17 Dec); the three make one card."""
    person = re.sub(r"[^a-z0-9]", "", str((verdict or {}).get("person") or "").lower().lstrip("@"))
    start = re.sub(r"[^a-z0-9]", "", first_passage_words(item.get("text") or "").lower())[:120]
    if not start:
        start = re.sub(r"[^a-z0-9]", "", own_words(item.get("text") or "").lower())[:160]
    return "xquote:" + hashlib.sha1(f"{person}|{start}".encode("utf-8")).hexdigest()[:20]


# ── byline, source, date ──────────────────────────────────────────────────────
def display_handle(handle: str) -> str:
    """George title-cases a lower-case handle in the byline (Lukxo, Valyn); others stay as written (iiTzTimmy)."""
    h = str(handle or "").strip().lstrip("@")
    return h[:1].upper() + h[1:] if h and h == h.lower() else h


def speaker_row(name: str, idx: RosterIndex, body: str = "") -> dict[str, Any] | None:
    """The roster person the quote is by: by handle or alias (news/roster.py find_person), else by their X account
    (13 Dec: @hotspawnval's "trentFPS" is the roster's trent, twitter trentFPS, so his card held for a flag the
    roster has)."""
    person = find_person(name, idx, body)
    if person:
        return person
    h = str(name or "").strip().lstrip("@").lower()
    hits = [r for r in idx.get("people") or [] if h and str(r.get("twitter") or "").strip().lstrip("@").lower() == h]
    if len(hits) == 1:
        return hits[0]
    # a possessive the post wrote without its apostrophe (17 Dec, erafps: "Lukxos 🇧🇷 opinion on Canezerra" held as
    # "Lukxos is not in the roster")
    bare = re.sub(r"(?:['’]s|['’]|(?<=[a-z0-9])s)$", "", str(name or "").strip())
    return speaker_row(bare, idx, body) if bare and bare != str(name or "").strip() else None


def byline_for(person: dict[str, Any] | None, name: str, idx: RosterIndex) -> tuple[str, str, str]:
    """(byline name with team and flag, the handle, hold reason). 'LEV Lukxo 🇧🇷'; 'Saadhak 🇦🇷' (no team)."""
    handle = str((person or {}).get("handle") or name or "").strip().lstrip("@")
    shown = display_handle(handle)
    hold = ""
    team = ""
    if person:
        code = str(person.get("team_code") or "").strip()
        role = str(person.get("role") or "").strip().lower()
        status = str(person.get("squad_status") or "active").strip().lower()
        if code and role in TEAM_ROLES and status == "active" and find_team(code, idx):
            team = code
    flag = str((person or {}).get("flag") or "") if (person or {}).get("flag_verified") else ""
    if not person:
        hold = f"{shown} is not in the roster: add the flag (never guessed) before posting."
    elif not flag:
        hold = f"The roster has no verified flag for {shown}: add it before posting."
    parts = [p for p in (team, shown, flag) if p]
    return " ".join(parts), handle, hold


def month_day(when: Any) -> str:
    try:
        d = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    except ValueError:
        return ""
    d = d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return f"{d:%b} {d.day}"


def source_line(source: str, aggregators: list[str], item: RawItem) -> tuple[str, str]:
    """('[@valesportsbr, Dec 17]', hold reason). The date is the quoted post's when the relay quotes the clip,
    else the relay's own. The aggregator, or an account that only relays (news._resolve.RELAY_ACCOUNTS), is never the
    source."""
    quoted = item.get("quoted") or {}
    day = month_day(quoted.get("posted_at") if isinstance(quoted, dict) and quoted.get("posted_at")
                    else item.get("posted_at")) or month_day(datetime.now(timezone.utc).isoformat())
    src = re.sub(r"\s+", " ", _EMOJI.sub("", str(source or ""))).strip().strip("[]").strip()
    banned = {str(a).lower().lstrip("@") for a in aggregators or []} | {str(item.get("via_account") or "").lower()}
    if src.lower().lstrip("@") in banned - {""} or (src.startswith("@") and is_relay(src, aggregators)):
        src = ""
    # The post names none: the account that published the words is the source, that is the post it quotes, the post
    # an aggregator retweeted (RocketBullets retweeting @hotspawnval's trentFPS interview, 12 Dec), or a news
    # account's own post (Sheep Esports' Berke interview, 16 Dec). An aggregator's own post only relays: none.
    q_author = str(quoted.get("author") or "").lstrip("@") if isinstance(quoted, dict) else ""
    publisher = q_author or str(item.get("author") or "").lstrip("@")
    if not src and publisher and publisher.lower() not in banned and not is_relay(publisher, aggregators):
        src = "@" + publisher
    if not src:
        return f"[Source, {day}]", SOURCE_HOLD
    return f"[{src}, {day}]", ""


# ── the model's choice ────────────────────────────────────────────────────────
QUOTE_SYSTEM = """You pick a quote card out of a post that relays what a VALORANT personality said. You CHOOSE; you never write, fix, translate or shorten the words: the card is built from the sentences you pick, copied as they are.

You get the post, and its quoted words cut into passages (P1, P2, ...) of numbered sentences. A passage is labelled with the person the post says spoke it; an unlabelled passage is the person the post's first line introduces.

Choose:
- speaker: the one person whose words the card carries, as the post writes their name or handle.
- passage: ONE passage of that speaker's. Never a passage labelled with someone else, never two passages: a card never crosses a speaker turn, and an answer without its question can say something else.
- first, last: a run of consecutive sentences of that passage (numbers, inclusive). The run holds the sharpest line: the clearest claim, opinion, reveal or burn, the line people would quote. Cut the run-up (filler such as "Makes sense.", "Look, let's be honest.", throat-clearing) and keep going past the sharp line while the thought goes on, so the card has its full context. Aim for 35 to 80 words; a shorter passage may be used whole. Never start on a sentence that only makes sense after the one before it, never stop mid-thought. Avoid sentences with transcriber notes such as [unclear] when another run works.
- topic: what the byline says the quote is about, completing "🎙️ <speaker> ...": "on whether LEVIATÁN 2027 will dominate the Americas", "on SEN's canezerra", "on overtime in VALORANT and CS2". The post's own framing, in English, at most 10 words, starting with "on", no flags, emoji or quote marks.
- source: only what the post itself names as where the words come from: the interview, podcast, stream, show or outlet ("via @valesportsbr" -> "@valesportsbr", "clip via @LevialorantBR" -> "@LevialorantBR", "on Plat Chat" -> "Plat Chat"). Never the account that relays it. "" when the post names none: never guess one.
- usable: false when no passage is a real statement by a VALORANT pro, coach, owner, Riot esports staff member or well-known VALORANT streamer about VALORANT or its esports scene (a joke exchange, a one-word answer, a non-VALORANT topic, words that are not English), with the reason."""

QUOTE_TOOL: dict[str, Any] = {
    "name": "choose_quote",
    "description": "The quote card's speaker, passage, sentence run, topic and source, chosen from the post.",
    "input_schema": {
        "type": "object",
        "properties": {
            "usable": {"type": "boolean"},
            "reason": {"type": "string", "description": "One short line: why this run, or why nothing is usable."},
            "speaker": {"type": "string"},
            "passage": {"type": "integer", "minimum": 1},
            "first": {"type": "integer", "minimum": 1},
            "last": {"type": "integer", "minimum": 1},
            "topic": {"type": "string"},
            "source": {"type": "string"},
        },
        "required": ["usable", "reason", "speaker", "passage", "first", "last", "topic", "source"],
    },
}


def prompt_for(item: RawItem, lead: str, ps: list[dict[str, Any]], lead_person: str) -> str:
    lines = [f"POST by @{item.get('author') or '?'}"
             + (f" (relayed by @{item['via_account']})" if item.get("via_account") else "")
             + f", posted {item.get('posted_at') or '?'}:", own_words(item.get("text") or "").strip(), ""]
    quoted = item.get("quoted")
    if isinstance(quoted, dict) and quoted.get("text"):
        lines += [f"IT QUOTES @{quoted.get('author') or '?'} ({quoted.get('posted_at') or '?'}):",
                  str(quoted.get("text"))[:600], ""]
    lines.append("PASSAGES:")
    for n, p in enumerate(ps, 1):
        who = f"labelled {p['label']}" if p.get("label") else f"unlabelled: the first line's person ({lead_person or lead[:80]})"
        lines.append(f"P{n} ({who})")
        for k, s in enumerate(sentences(p), 1):
            lines.append(f"  {k}. {s['text']}")
    return "\n".join(lines)


def _fit(sents: list[dict[str, Any]], first: int, last: int) -> tuple[int, int, list[str]]:
    """The model's run, kept inside the passage and, when it runs long, trimmed from the end at whole sentences
    while it stays at MIN_WORDS or more. Notes say what changed."""
    notes: list[str] = []
    n = len(sents)
    first = max(1, min(int(first), n))
    last = max(first, min(int(last), n))
    while last > first and sum(words(s["text"]) for s in sents[first - 1:last]) > MAX_WORDS \
            and sum(words(s["text"]) for s in sents[first - 1:last - 1]) >= MIN_WORDS:
        last -= 1
        notes.append(f"trimmed to sentence {last} (over {MAX_WORDS} words)")
    return first, last, notes[-1:]


def _same_name(a: str, b: str) -> bool:
    return re.sub(r"[^a-z0-9]", "", str(a or "").lower()) == re.sub(r"[^a-z0-9]", "", str(b or "").lower())


def build_card(choice: dict[str, Any], *, item: RawItem, verdict: Verdict | None, lead: str,
               ps: list[dict[str, Any]], idx: RosterIndex, aggregators: list[str]) -> dict[str, Any]:
    """The card from the model's choice: {"ok", "reason", "caption", "byline", "handle", "hold", "words", ...}."""
    if not choice.get("usable"):
        return {"ok": False, "reason": "not a usable quote: " + str(choice.get("reason") or "")[:200]}
    k = int(choice.get("passage") or 0)
    if not 1 <= k <= len(ps):
        return {"ok": False, "reason": f"the choice names passage P{k}, which the post does not have"}
    p = ps[k - 1]
    speaker = str(choice.get("speaker") or "").strip().lstrip("@") or str((verdict or {}).get("person") or "")
    if p.get("label") and not _same_name(p["label"], speaker):
        person_l = speaker_row(p["label"], idx)
        person_s = speaker_row(speaker, idx)
        if not (person_l and person_s and person_l.get("handle") == person_s.get("handle")):
            return {"ok": False, "reason": f"P{k} is {p['label']}'s, not {speaker}'s: a card never crosses a speaker turn"}
    sents = sentences(p)
    first, last, notes = _fit(sents, int(choice.get("first") or 1), int(choice.get("last") or len(sents)))
    picked = [s["text"] for s in sents[first - 1:last]]
    n = sum(words(s) for s in picked)
    if n < SHORT_OK:
        return {"ok": False, "reason": f"the quote is {n} words: too short to stand as a card"}
    if n < MIN_WORDS and sum(words(s["text"]) for s in sents) >= MIN_WORDS:
        notes.append(f"a {n}-word run of a longer passage")
    person = speaker_row(speaker, idx, own_words(item.get("text") or ""))
    name, handle, hold = byline_for(person, speaker, idx)
    topic = re.sub(r"\s+", " ", _EMOJI.sub("", str(choice.get("topic") or ""))).strip().strip(":").strip()
    topic = topic.replace('"', "").replace("“", "").replace("”", "")
    if topic and not topic.lower().startswith("on "):
        topic = "on " + topic
    src, src_hold = source_line(str(choice.get("source") or ""), aggregators, item)
    holds = [h for h in (hold, src_hold) if h]
    if any(_NOTE.search(s) for s in picked):
        holds.append(GAP_HOLD)
    body = "\n\n".join(picked)
    caption = f"🎙️ {name}{(' ' + topic) if topic else ''}:\n\n\"{body}\"\n\n{src}"
    return {"ok": True, "reason": str(choice.get("reason") or "")[:200], "caption": caption,
            "byline": f"{name}{(' ' + topic) if topic else ''}", "handle": handle, "person": person,
            "hold": " ".join(holds), "words": n, "sentences": [first, last], "passage": k, "notes": notes,
            "source": src, "topic": topic}


def write_relayed_quote(api_key: str, item: RawItem, verdict: Verdict | None, *, idx: RosterIndex,
                        cfg: DeskConfig) -> tuple[dict[str, Any], list[SpendRow], list[ErrorRow]]:
    """(card, spend, errors) for one relayed-quote post. card["ok"] False carries the reason nothing was made."""
    spend: list[SpendRow] = []
    errors: list[ErrorRow] = []
    lead, ps = passages(item.get("text") or "")
    if not ps:
        return {"ok": False, "reason": "no quoted words in the post"}, spend, errors
    aggregators = list(cfg.get("trusted_aggregators") or [])
    cap = float(cfg.get("cap_usd") or 0)
    if cap and float(cfg.get("spent_today") or 0) >= cap:
        return {"ok": False, "reason": "daily Claude cap reached", "retry": True}, spend, \
            [{"source": "claude", "error": f"daily Claude cap reached (${cap:.2f})"}]
    user = prompt_for(item, lead, ps, str((verdict or {}).get("person") or ""))
    model = str(cfg.get("draft_model") or QUOTE_MODEL)
    try:
        choice, meta = call_tool(api_key, model=model, system=QUOTE_SYSTEM, user=user, tool=QUOTE_TOOL, max_tokens=QUOTE_MAX_TOKENS)
    except ClaudeError as e:
        meta = getattr(e, "meta", None)
        if meta:
            spend.append({"purpose": "quote", "usd": meta["usd"], "n": 1})
        errors.append({"source": "claude", "error": f"quote: {e}"})
        return {"ok": False, "reason": f"quote call failed: {e}", "retry": True}, spend, errors
    spend.append({"purpose": "quote", "usd": meta["usd"], "n": 1})
    card = build_card(choice or {}, item=item, verdict=verdict, lead=lead, ps=ps, idx=idx, aggregators=aggregators)
    card["choice"] = {k: (choice or {}).get(k) for k in ("speaker", "passage", "first", "last", "topic", "source")}
    return card, spend, errors


# ── one card per clip (intake phase 8) ────────────────────────────────────────
# erafps relayed lukxo on canezerra at 22:32 UTC on 17 Dec ("Dude, I hate this guy. Congrats to the team that put him
# in pro play.", original clip from @LevialorantBR); RocketBullets relayed a longer excerpt of the same clip 42 minutes
# later, and the desk made two cards of one clip. A relay joins the card of its clip instead: the same speaker within
# JOIN_HOURS, and the same clip post or video, or SAME_WORDS words in a row that both excerpts have (two relays
# translate one clip in their own words, but not every word: "I hate this guy. Congrats to the team that put him in"
# is in both). The card keeps the excerpt the quote rules prefer (better()).
JOIN_HOURS = 24
SAME_WORDS = 8
_STATUS_ID = re.compile(r"https?://(?:www\.)?(?:x|twitter)\.com/(?:i/(?:web/)?|[A-Za-z0-9_]{1,15}/)status/(\d+)", re.I)
_VIDEO_ID = re.compile(r"/(?:amplify_video_thumb|ext_tw_video_thumb|tweet_video_thumb)/(\d+)/")
_TOKEN = re.compile(r"[a-z0-9]+")
_SEGMENT_CHARS = 800        # one passage's words (about 140) as the comparison keeps them


def word_run(text: Any) -> str:
    """An excerpt's words for comparing two relays: lower case, apostrophes dropped (I'm and Im are one word)."""
    return " ".join(_TOKEN.findall(str(text or "").lower().replace("'", "").replace("’", "")))[:_SEGMENT_CHARS]


def longest_run(a: str, b: str) -> int:
    """The most words in a row two excerpts (word_run) share."""
    xs, ys = a.split(), b.split()
    best, prev = 0, [0] * (len(ys) + 1)
    for x in xs:
        cur = [0] * (len(ys) + 1)
        for j, y in enumerate(ys, 1):
            if x == y:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def clip_refs(item: RawItem) -> list[str]:
    """What names the clip a post relays: the post, the post it quotes and the X posts it links ("x:<id>"), and the
    videos it carries ("v:<media id>": a video reshared from another post keeps its id)."""
    quoted = item.get("quoted") if isinstance(item.get("quoted"), dict) else {}
    ids = [m.group(1) for u in (item.get("url"), quoted.get("url")) if (m := _STATUS_ID.search(str(u or "")))]
    ids += _STATUS_ID.findall(own_words(item.get("text") or ""))
    refs = [f"x:{i}" for i in ids]
    refs += [f"v:{m.group(1)}" for u in item.get("media") or [] if (m := _VIDEO_ID.search(str(u or "")))]
    return list(dict.fromkeys(refs))


def speaker_key(name: Any, idx: RosterIndex, body: str = "") -> str:
    """One key per speaker: the roster handle when the roster knows them ("Lukxos" is lukxo), else the name."""
    person = speaker_row(str(name), idx, body) if str(name or "").strip() else None
    return re.sub(r"[^a-z0-9]", "", str((person or {}).get("handle") or name or "").lower())


def _relays(item: RawItem) -> list[str]:
    names = (str(item.get(k) or "").lstrip("@").lower() for k in ("author", "via_account"))
    return [h for h in dict.fromkeys(names) if h]


def post_entry(item: RawItem, verdict: Verdict | None, *, idx: RosterIndex) -> dict[str, Any]:
    """What a relay shows before its card is written: the speaker triage names, the clip, the words of that
    speaker's passages and `bound`, the most words a card of it could have (its longest such passage)."""
    own = own_words(item.get("text") or "")
    speaker = speaker_key((verdict or {}).get("person"), idx, own)
    _, ps = passages(item.get("text") or "")
    mine = [" ".join(p["paras"]) for p in ps if not p.get("label") or speaker_key(p["label"], idx, own) == speaker]
    return {"speaker": speaker, "refs": clip_refs(item), "words": [word_run(p) for p in mine][:3],
            "bound": max((words(p) for p in mine), default=0), "by": _relays(item),
            "post": str(item.get("posted_at") or "")}


def quote_body(caption: Any) -> str:
    """The quote of a card's caption: between the byline and the source line."""
    parts = str(caption or "").split("\n\n")
    return "\n\n".join(parts[1:-1]) if len(parts) > 2 else str(caption or "")


def source_of(caption: Any) -> str:
    """A card's source line ("[@LevialorantBR, Dec 17]"), the caption's last line."""
    last = str(caption or "").rstrip().rsplit("\n", 1)[-1].strip()
    return last if last.startswith("[") and last.endswith("]") else ""


def named(source: Any) -> bool:
    """The source line names where the words are from (not "[Source, Dec 17]")."""
    return bool(source) and not str(source).startswith("[Source,")


def with_source(caption: str, source: str) -> str:
    """The caption with another source line."""
    return str(caption).rstrip().rsplit("\n\n", 1)[0] + "\n\n" + source if source_of(caption) else str(caption)


def drop_hold(hold: Any, part: str) -> str:
    return " ".join(str(hold or "").replace(part, " ").split())


def card_entry(card: dict[str, Any], item: RawItem, *, idx: RosterIndex) -> dict[str, Any]:
    """The same for a written card (build_card): the speaker it names, its passage's words, its length, gap and
    source, and its byline and quote for the same-story check."""
    _, ps = passages(item.get("text") or "")
    k = int(card.get("passage") or 0)
    passage = " ".join(ps[k - 1]["paras"]) if 1 <= k <= len(ps) else ""
    return {"speaker": speaker_key(card.get("handle"), idx), "refs": clip_refs(item),
            "words": [word_run(passage)] if passage else [], "n": int(card.get("words") or 0),
            "gap": GAP_HOLD in str(card.get("hold") or ""), "src": str(card.get("source") or ""),
            "by": _relays(item), "post": str(item.get("posted_at") or ""),
            "title": str(card.get("byline") or "")[:140], "text": quote_body(card.get("caption"))[:240]}


def _at(when: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(when or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def near(new: dict[str, Any], card: dict[str, Any]) -> bool:
    """The same speaker, posted within JOIN_HOURS of the card's latest relay."""
    a, b = _at(new.get("post")), _at(card.get("post"))
    return (bool(new.get("speaker")) and new.get("speaker") == card.get("speaker") and a is not None and b is not None
            and abs((a - b).total_seconds()) <= JOIN_HOURS * 3600)


def same_clip(new: dict[str, Any], card: dict[str, Any], *, words_only: bool = False) -> str:
    """Why a relay is the clip a card already has, or "" when nothing shows it: the same speaker within JOIN_HOURS,
    and the same clip post or video, or SAME_WORDS words in a row of the same excerpt. words_only: before the card
    is written the speaker is triage's guess, so only the words count (a clip can carry two speakers)."""
    if not near(new, card):
        return ""
    shared = [] if words_only else [r for r in new.get("refs") or [] if r in set(card.get("refs") or [])]
    if shared:
        return "the same video" if shared[0].startswith("v:") else "the same clip post"
    run = max((longest_run(a, b) for a in new.get("words") or [] for b in card.get("words") or []), default=0)
    return f"the same words, {run} in a row" if run >= SAME_WORDS else ""


def rank(entry: dict[str, Any]) -> tuple[bool, bool, int]:
    """The quote rules' order: 35-80 words first (a shorter card is a fallback), then no gap in the words, then
    the longer quote up to 80 words. The source is not in it: two relays of one clip share the one that names it."""
    n = int(entry.get("n") or 0)
    return n >= MIN_WORDS, not entry.get("gap"), min(n, MAX_WORDS)


def better(new: dict[str, Any], card: dict[str, Any]) -> bool:
    return rank(new) > rank(card)


def may_beat(probe: dict[str, Any], card: dict[str, Any]) -> bool:
    """Whether writing a relay's card could beat the clip's card: never when its longest passage is under SHORT_OK
    words, nor when the card is 35-80 words with no gap and a source and the passage is no longer than its quote."""
    bound = int(probe.get("bound") or 0)
    if bound < SHORT_OK:
        return False
    whole, clean, n = rank(card)
    return not (whole and clean and named(card.get("src")) and min(bound, MAX_WORDS) <= n)
