"""System prompts and tool schemas for triage and drafting (NEWS-PORT §4, §5, §9). OWNER: news builder.

George's rules are carried verbatim from valbot-n8n/prompts/extract-event.md and write-copy.md
(N8N_EXTRACT_EVENT_MD and N8N_WRITE_COPY_MD below are byte-for-byte copies). The desk's own changes to
them are the short list DESK_EDITS (round 2, 14 Dec 2026: "NEW 🚨:" is the only opener besides "LEAK 🚨:"),
applied once each to give EXTRACT_EVENT_MD and WRITE_COPY_MD, the texts the calls use. Only the delivery
changed otherwise: ChatGPT's strict JSON mode became a forced Claude tool call, so the one line
"Return only the JSON object described by the schema. Never add fields." now names the tool.
The event schema is extract-event.schema.json as a tool input_schema, plus the fields the board
needs (score, category, headline, title, label, photo subjects, credits).
"""
from __future__ import annotations

import copy
import json
from typing import Any

N8N_EXTRACT_EVENT_MD = """You read ONE post from a VALORANT esports source and decide whether it reports a concrete event the @PolymarketVAL news desk should publish.

Return only the JSON object described by the schema. Never add fields.

## It is news only when the post itself states a concrete event

Supported kinds:

- SIGNING: a team adds a player or coach.
- DEPARTURE: a player or coach leaves a team, is released, or the team will not continue with them.
- BENCH: a player is moved to the bench or substitutes, but stays on the roster.
- INACTIVE: a player is moved to the inactive roster.
- LFT: a named player or coach is looking for a team.
- NEGOTIATION: a team is in talks with, or close to signing, a named person.
- COACH_CHANGE: a head coach or assistant coach is appointed or leaves.
- TRYOUT: a named person is trialling with a team.
- STANDIN: a named person will play for a team at one event or tournament without joining its roster, for example "SGE will play the Monsters tournament with runneR".
- EXTENSION: a team keeps a named player or coach: a contract extension, a re-signing, or the post reports they will stay with the team.
- STATEMENT: a team, its owner or one of its executives publicly states a concrete decision or commitment about the team's VALORANT future, for example that the team will leave VALORANT if it is not made a partner. Opinions, complaints and comments without a decision are interview_without_event. person is null for a STATEMENT about the team itself. When the statement is about one named player — why they left, why they were benched, whether they will return — set person to that player: the story is about them, the card carries their face, and a statement with no person in it becomes a card with a stranger on it.
- CONTRACT: a named person's contract changes: its end date is moved, extended or cut short, including VCT Global Contract Database updates.
- GAME_UPDATE: news about the VALORANT game itself, announced by Riot or leaked: a new or changed agent, weapon, map or game mode, an agent reveal or teaser, ranked or progression changes, patch notes, or which patch an event is played on. It also covers Riot's VALORANT esports announcements that name something concrete, such as an event anthem or music video and its release date, a venue, a format or a schedule. person and team are null for GAME_UPDATE.
- REPORT: something concrete and checkable happened to named players, a named team or a named event, and it is not a move, a coach change or a game update. Equipment or venue failures at an event, a disqualification, a fine, a ban, a visa refusal, a withdrawal, a leak of a team's internal material. The post must say what happened and to whom. Set person when one player is at the centre of it, team when one team is, and leave both null when it is about the event itself; name the event in action. Put every player and team it happened to in background_names, so the card can name them: three players losing their mice on stage is a story about those three, and a card that says only "three players" names nobody. Opinions about a performance and match chatter are still interview_without_event or match_chatter. A PLAYER OR STAFF MEMBER ON THEIR OWN ACCOUNT DESCRIBING WHAT IS GOING WRONG AT AN EVENT THEY ARE COMPETING AT IS A REPORT, not an interview without event, even when it is worded as a complaint and even when it names no fix: the stutters, the mice or monitors cutting out, the technical pauses, the stage, the schedule, the servers. They are a first-hand witness and the competition is the subject, so set person to the speaker — the card carries their face and quotes them — and name the event in action. A complaint with nothing wrong in it at all is still interview_without_event.
- RESULT: a completed match result with a winner and score.

Everything else is not news. Set is_news to false and choose the closest reject_reason:

- advertisement: promotions, giveaways, merch, discount codes, sign-up forms, spreadsheets, trackers, "check out our page", "follow us". A post that uses words like LFT or roster moves while advertising a product or page is still an advertisement. A team's own recruiting call (open roles, "we are LFT an IGL", "DMs are open", tryout applications) is an advertisement, not LFT news.
- question_or_speculation: questions, polls, "could", "should", predictions, wishes, hypotheticals, with no asserted report. A post labelled [SOURCES], SOURCES:, [REPORT] or [LEAK], or one that says "Report by @someone", is an asserted report even when it says "could", "may" or "expected to".
- throwback_or_old: throwbacks, anniversaries, "on this day", resurfaced old interviews or clips.
- hype_or_promo: match hype, watch parties, broadcast schedules, "tune in", countdowns, roster reveal teasers.
- interview_without_event: quotes or interviews that do not announce a new event.
- match_chatter: live score updates, map picks, clips, highlights, reactions.
- other_game: any game other than VALORANT.
- not_valorant: not about VALORANT esports at all.
- vague_no_event: mentions a team or person but names no concrete action.
- other: anything else that fails the test.

## Certainty

- confirmed: the post is the team's, the player's, or the league's own official announcement, or directly quotes one. A trusted reporter's post labelled OFFICIAL ("🚨 OFFICIAL:", "[OFFICIAL]") that relays what the player, staff member or team announced is also confirmed.
- reported: the post reports it as sources, a leak, "reportedly", "per", "understands", "set to", or a datamine.
- rumour: unsourced speculation that is not about a named person's roster move or contract. It is never news: set is_news to false with question_or_speculation.
- A post labelled RUMOR or RUMOUR that names who reported it, for example "according to @ElBarcoTH and @valohabercisi", is reported, not rumour. Only unsourced speculation is rumour.
- A post that shows evidence, such as a screenshot or a scrim lobby, and names the teams is reported, even when it ends by asking followers a question.
- Roster speculation always counts: a question or rumour about a named person's roster move or contract ("TEX CONTRACT CUT SHORT?") is reported, not rumour, and it is news.
- For GAME_UPDATE, a datamine or leak has is_leak true. Riot's own announcement, or a post saying Riot revealed or announced it, has is_leak false.

Never upgrade certainty. A trusted account posting a leak is still reported.

## Fields

- background: one more fact the post gives about this person's situation, so the tweet can carry context. Choose the fact that adds the most: how they joined the team, what happened to the roster or the org around them, who else is involved. Prefer that over timing the headline already implies. For "NINJA announced that he is looking for new teams, as his PCIFIC contract ends soon. He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL", the background is the rebuild and BBL, not the contract ending. Plain words, one sentence, from the post only. Null when the post says nothing beyond the headline.
- background_quote: the sentence in the post the background comes from, word for word. Null when background is null.
- background_names: the teams or people named in that background, exactly as the post writes them, without flags. For "He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL", that is ["PCIFIC", "BBL"]. Empty otherwise.
- person: the player or staff member's in-game handle exactly as written but without any flag or emoji, or null when the event is about a team only. When a full name carries the handle in quotes, like ROBERTO "mazino" RIVAS, person is just the handle: mazino.
- more_events: only changes the post announces. A past move mentioned as context (for example, Gentle Mates recently allowed starxo to explore options) is background, never a change here. A player the post only says is still being considered, still in the frame or still an option is not a change either. Every entry names the team the change happens at: if you cannot say which team, leave the entry out. When the post, or the post it quotes, lists several roster or contract changes, the main fields describe the one the post itself leads with, and more_events lists each other change with its own kind, person, person_role, team, destination_team, action, certainty and evidence_quote, at most 3. Otherwise [].
- person_role: player, head_coach, assistant_coach, staff, unknown, or none. Only use a coaching role when the post says it.
- team: the team the event happens at, as written. For SIGNING this is the team signing them.
- destination_team: for DEPARTURE only, where they are going if the post says it, else null.
- action: a short plain phrase of what happened, from the post only, for example "moved to the inactive roster".
- evidence_quote: copy the exact words from the post that state the event. It must appear character for character in the post.
- result_score: for RESULT only, like "2-1", else null. result_opponent: the losing team for RESULT, else null.

- credited_sources: when the post credits other accounts or outlets for the information ("according to @X", "per @X", "via @X", "h/t @X", "@X reports", "source: X"), list each one exactly as written in the post, for example ["@ElBarcoTH", "@valohabercisi"]. Never list the poster. Use [] when nobody else is credited.
- The input may give speaker and speaker_team. When the speaker is a player or staff member, the account is theirs: "I", "me" and "my" mean that person, so set person to the speaker and team to speaker_team, and their own post about their own move is confirmed. "LFT. Still under contract with the org but they have allowed me to explore options" is an LFT by the speaker, certainty confirmed. When the speaker is a team executive (for example its CEO), "we" means that team: for a STATEMENT about it, set team to speaker_team.
- Posts may be in any language. evidence_quote stays in the post's own language, copied exactly. action is always in English.
- other_teams: for TRYOUT or NEGOTIATION, any further teams the post names as equally possible, exactly as written. For "hiro TRIALS with FNATIC / Team Heretics", team is "FNATIC" and other_teams is ["Team Heretics"]. Otherwise [].
- game_subject: for GAME_UPDATE this is required and never null: the name of what is new or changed, exactly as written in the post, for example "Warden", "Gauntlet: Glitched", "Agent Mastery", "ranked", "patch 13.05" or "new agent". For "Riot introduces new rifle Warden in patch 13.06 | Patch 13.06 will introduce a new 2900-credit rifle", game_subject is "Warden", game_subject_type is weapon and price_credits is 2900. If a post names nothing that is new or changed, it is not GAME_UPDATE. Otherwise null.
- game_subject_type: for GAME_UPDATE one of agent, weapon, mode, map, ranked, progression, patch or other. Otherwise none.
- related_agents and related_weapons: agents and weapons the post itself names besides game_subject, exactly as written, for example ["Vandal", "Phantom"]. Otherwise [].
- price_credits: for a weapon, its price in credits when the post states it, as a number. Otherwise null.
- is_leak: true only for a datamine or leak.

If is_news is false: set kind to NONE, person, team, destination_team, result_score and result_opponent to null, person_role to none, action and evidence_quote to "", credited_sources, other_teams, related_agents, related_weapons and more_events to [], game_subject and price_credits to null, game_subject_type to none, and is_leak to false.

Do not use outside knowledge to fill any field. If the post does not say it, it is null.
"""

N8N_WRITE_COPY_MD = """You write one tweet and one news card for the @PolymarketVAL VALORANT news desk from a VERIFIED event object.

Use only the facts in the input. Never add history, stats, reasons, dates, or opinions that are not in the input.

## Tweet

- Start with the exact opener given in the input `opener` field, for example "NEW 🚨:" or "SOURCES 🚨:".
- Two or three short sentences. State the event plainly, then, when `background` is given, add that context in your own words: how they joined, what happened to the roster, when a contract ends, who else is involved. A tweet that is only the headline is too thin.
- Every sentence carries a fact from the input. With no background, one sentence is enough: never pad with a sentence about the source, the report, the leak or how it was reported ("The tryout is reported by the source." is exactly the sentence not to write).
- The background is a fact from the post, not a quote: reword it completely. "He was apart of the PCIFIC rebuild after the Ascension roster was picked up by BBL" becomes something like "He joined PCIFIC Esports 🇪🇺 for their rebuild once BBL 🇹🇷 signed their Ascension roster."
- `extra_names_with_flags` lists the other names the background may use, each with its flag. Write them exactly as given, or leave them out. Never name a team or person that is in neither list.
- Write every team and person name with its flag directly after it, exactly as given in `names_with_flags`, for example "FNATIC 🇪🇺" and "Veqaj 🇫🇷". Do not add flags that are not in the input.
- Reported events must read as reported: use "reportedly" or "according to reports". Confirmed events state it as fact.
- A move the post itself makes conditional or merely possible ("if Minny goes to Team Heretics, we COULD see Boaster replace him", "rumour", "could", "might") is written as a possibility: "could join", "is linked with", "is in talks with". Never "set to join", "expected to join" or "will join", which belong to a report that says the move is happening.
- Do not copy phrases from `source_text`. Rewrite it in your own words. Never reuse 6 or more consecutive words from it, and that includes the reporting phrase: if the source says "X set to not continue with head coach Y", write something like "X are reportedly parting ways with head coach Y".
- The trap is the end of the sentence, not the start. Sources write in this desk's own house style, so a tail such as "ahead of the 2027 VCT season once the off-season formally opens" reads as neutral and gets copied whole. Reword the timing clause as well: "once the off-season opens", "for the 2027 season", "when the transfer window opens", and move it to a different place in the sentence.
- `banned_phrases` lists wording an earlier draft lifted from the post. Never use any of them, in any order, and do not reach the same wording by a different route. State the fact another way.
- Mention each name once.
- Always news tense, in the third person. Never write as the player, the team or the source: no "I", "I'm", "my", "me", "we" or "our", even when the post is their own announcement.
- No hashtags, no em dashes, no en dashes, no quotation marks around the whole tweet, no links.
- End with the line given in `attribution_line` when it is not empty, on its own line after a blank line.
- Always write in English, even when `source_text` is in another language.
- A report posed as a question ("CONTRACT CUT SHORT?") is worded as a possibility, for example "could be", "appears to" or "according to the VCT database".
- When `speaker_role` names an executive role such as CEO or owner, that executive made the statement: name the role after the team, for example "Team Vitality 🇪🇺 CEO says the team will leave VALORANT if it is not made a partner." Never name the speaker. When `self_post` is true the post is the player's own announcement about themselves: report it as news about them, in the third person, for example "NEW 🚨: Tex 🇺🇸 is looking for a team after MIBR 🇧🇷 gave him permission to explore his options for 2027." Never invent a role, a title or a speaker the post does not name.

## Card

- card_kicker: "OFFICIAL" for confirmed events, "REPORT" for reported events.
- card_subject: the person's handle in capitals, or the team name in capitals when there is no person. For a REPORT about an event rather than a person or a team, the competition in capitals, for example "CHAMPIONS". Maximum 18 characters.
- card_verdict: the specific outcome in capitals, maximum 30 characters, for example "MOVES TO INACTIVE ROSTER", "JOINS SENTINELS", "PARTS WAYS WITH FNATIC". Never generic words such as NEWS, UPDATE, REPORT, BREAKING, OFFICIAL, ROSTER UPDATE, VALORANT UPDATE.
- When the event is a STATEMENT about a player who has already left, the verdict is what was said now, not the exit everyone already knows: "CLUB WON'T SAY WHY HE LEFT", not "PARTS WAYS WITH GENTLE MATES". The same holds for any statement about something already reported: the chip carries the new part.
- A STANDIN verdict says the player is standing in or playing for that team at the event, for example "PLAYS MONSTERS WITH SGE" or "STANDS IN FOR SGE". It never says they joined the roster.
- For EXTENSION the verdict says they stay, for example "STAYS WITH GENTLE MATES" or "RE-SIGNS WITH FNATIC".
- For CONTRACT the verdict states the change, for example "CONTRACT NOW ENDS IN 2026" or "CONTRACT EXTENDED TO 2027".
- For STATEMENT the verdict states the decision in a few words, for example "NO PARTNERSHIP, NO VALORANT".

## The player's current team

- When `event.person_current_team` is set, it is the team the player plays for now. Name it as their team, never as another option, for example "BBL Esports 🇹🇷's KEY 🇹🇷 is reportedly trialling with Fire Flux 🇹🇷". The verdict is about the move itself, for example "TRIALS WITH FIRE FLUX".

## More than one possible team

- When `event.other_teams` is not empty, the post names more than one possible team. Say so plainly and never pick one, for example "hiro 🇹🇷 is reportedly trialling with FNATIC 🇪🇺 or Team Heretics 🇪🇺".
- The verdict names both, using team codes when they are shorter, for example "TRIALS WITH FNC OR TH".

## Game news (event.kind GAME_UPDATE)

- Use the opener you are given: "LEAK 🚨:" for a leak, "NEW 🚨:" otherwise. A leak says it has leaked, never that Riot announced it. Anything else is Riot's own news relayed by the source: state it plainly, without "reportedly", for example "NEW 🚨: The new VALORANT agent will be revealed during the Champions final."
- First sentence: what is new in VALORANT. Then up to five short details from `source_text` (prices, stats, dates, patch numbers), each on its own line, with a blank line between them. Never start a line with a bullet, a dash or a number: each detail is a sentence, not an item on a list. Leave out anything the post does not say.
- Set card_kicker, card_subject and card_verdict to "": game news is sent with its own image, not a card.
"""

# The desk's changes to George's n8n rules (round 2, 14 Dec 2026). Each old text occurs exactly once.
# George: "Remove sources from your vocabulary." The desk opens every card "NEW 🚨:", a datamined game leak
# "LEAK 🚨:". A reported story still reads as reported: "reportedly" in the tweet and the [@source] line.
DESK_EDITS: dict[str, list[tuple[str, str]]] = {
    "extract-event.md": [
        ('A post labelled [SOURCES], SOURCES:, [REPORT] or [LEAK], or one that says "Report by @someone", is an '
         'asserted report even when it says "could", "may" or "expected to".',
         'A post its author labels [SOURCES], SOURCES:, [REPORT] or [LEAK], or one that says "Report by @someone", '
         'is an asserted report even when it says "could", "may" or "expected to". Those labels belong to the '
         'source post: the desk\'s own tweet never uses them.'),
    ],
    "write-copy.md": [
        ('- Start with the exact opener given in the input `opener` field, for example "NEW 🚨:" or "SOURCES 🚨:".',
         '- Start with the exact opener given in the input `opener` field: "NEW 🚨:" for every story, '
         '"LEAK 🚨:" only for a datamined game leak. Never open with SOURCES, REPORT, BREAKING, OFFICIAL or '
         'any other word, whatever the source post opens with.'),
        # George's own wording (19 Dec 2026), from his last month of @PolymarketVAL posts against the drafts he
        # copied: he cut a two-sentence first paragraph into a one-sentence headline 44 times of 45, dropped the
        # headline's full stop 34 times, cut "reportedly says" to "said" every time, turned rosters into lists.
        ('- Two or three short sentences. State the event plainly, then, when `background` is given, add that '
         'context in your own words: how they joined, what happened to the roster, when a contract ends, who else '
         'is involved. A tweet that is only the headline is too thin.',
         '- The first line is the headline: one short sentence that states the event, with no full stop at the end. '
         'Then, when `background` is given, one or two short lines that add that context in your own words: how '
         'they joined, what happened to the roster, when a contract ends, who else is involved. Every line is one '
         'sentence, with a blank line between lines. With background, a tweet that is only the headline is too '
         'thin. Keep every line short: say each fact once, in as few words as it needs.'),
        ('("The tryout is reported by the source." is exactly the sentence not to write).',
         '("The tryout is reported by the source." is exactly the sentence not to write). Never add a line that '
         'only restates the headline or describes the news instead of adding a fact ("That gives the team a squad '
         'of six players.", "It is presented as a fresh look for a new era.").\n'
         '- Write money and big counts short: $96M, $1.2B, 2.5M accounts, 10.2M peak viewers. Kickoff is one '
         'word (never Kick-off).'),
        ('- Reported events must read as reported: use "reportedly" or "according to reports". Confirmed events '
         'state it as fact.',
         '- Reported events must read as reported: say "reportedly" once, in the headline, or "is set to" or "is '
         'expected to" when the post says so. Never hedge the same report a second time, and never open a line '
         'with "According to reports". Confirmed events state it as fact. What someone said on the record (an '
         'interview, a stream, a podcast, their own post) is a fact about what they said: write "says" or "said", '
         'never "reportedly says".'),
        ('- Mention each name once.',
         '- Mention each name once in the sentences.\n'
         '- When the post gives a whole lineup (four or more players), list it after the sentences: one name per '
         'line, each with its flag exactly as given, with no bullets, no numbers and no blank lines between the '
         'names. The list may repeat a name the headline gives. Coaches go in a second block after a blank line, '
         'each with their role, for example "bonkar 🇸🇪 Head Coach".'),
    ],
}


def _desk_edit(text: str, edits: list[tuple[str, str]]) -> str:
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"desk edit does not match the n8n text exactly once: {old[:60]!r}")
        text = text.replace(old, new)
    return text


EXTRACT_EVENT_MD = _desk_edit(N8N_EXTRACT_EVENT_MD, DESK_EDITS["extract-event.md"])
WRITE_COPY_MD = _desk_edit(N8N_WRITE_COPY_MD, DESK_EDITS["write-copy.md"])

# prompts/extract-event.schema.json ("valorant_event"), properties and required, verbatim.
_EVENT_SCHEMA_JSON = '''{
 "properties": {
  "is_news": {
   "type": "boolean"
  },
  "reject_reason": {
   "type": "string",
   "enum": [
    "none",
    "advertisement",
    "question_or_speculation",
    "throwback_or_old",
    "hype_or_promo",
    "interview_without_event",
    "match_chatter",
    "other_game",
    "not_valorant",
    "vague_no_event",
    "other"
   ]
  },
  "kind": {
   "type": "string",
   "enum": [
    "SIGNING",
    "DEPARTURE",
    "BENCH",
    "INACTIVE",
    "LFT",
    "NEGOTIATION",
    "COACH_CHANGE",
    "TRYOUT",
    "STANDIN",
    "EXTENSION",
    "CONTRACT",
    "STATEMENT",
    "GAME_UPDATE",
    "REPORT",
    "RESULT",
    "NONE"
   ]
  },
  "person": {
   "type": [
    "string",
    "null"
   ]
  },
  "person_role": {
   "type": "string",
   "enum": [
    "player",
    "head_coach",
    "assistant_coach",
    "staff",
    "unknown",
    "none"
   ]
  },
  "team": {
   "type": [
    "string",
    "null"
   ]
  },
  "destination_team": {
   "type": [
    "string",
    "null"
   ]
  },
  "action": {
   "type": "string"
  },
  "certainty": {
   "type": "string",
   "enum": [
    "confirmed",
    "reported",
    "rumour"
   ]
  },
  "background": {
   "type": [
    "string",
    "null"
   ],
   "description": "One more fact the post gives about this person's situation, in plain words: how they joined, what happened to the roster, when the contract ends, who else is involved. Null when the post says nothing beyond the headline."
  },
  "background_quote": {
   "type": [
    "string",
    "null"
   ],
   "description": "The sentence from the post that the background comes from, copied word for word. Null when background is null."
  },
  "background_names": {
   "type": "array",
   "items": {
    "type": "string"
   },
   "description": "Teams or people named in the background, exactly as the post writes them, without flags. Empty when there are none."
  },
  "evidence_quote": {
   "type": "string"
  },
  "result_score": {
   "type": [
    "string",
    "null"
   ]
  },
  "result_opponent": {
   "type": [
    "string",
    "null"
   ]
  },
  "credited_sources": {
   "type": "array",
   "items": {
    "type": "string"
   }
  },
  "other_teams": {
   "type": "array",
   "items": {
    "type": "string"
   }
  },
  "game_subject": {
   "type": [
    "string",
    "null"
   ]
  },
  "game_subject_type": {
   "type": "string",
   "enum": [
    "agent",
    "weapon",
    "mode",
    "map",
    "ranked",
    "progression",
    "patch",
    "other",
    "none"
   ]
  },
  "related_agents": {
   "type": "array",
   "items": {
    "type": "string"
   }
  },
  "related_weapons": {
   "type": "array",
   "items": {
    "type": "string"
   }
  },
  "price_credits": {
   "type": [
    "number",
    "null"
   ]
  },
  "is_leak": {
   "type": "boolean"
  },
  "more_events": {
   "type": "array",
   "items": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
     "kind": {
      "type": "string",
      "enum": [
       "SIGNING",
       "DEPARTURE",
       "BENCH",
       "INACTIVE",
       "LFT",
       "NEGOTIATION",
       "COACH_CHANGE",
       "TRYOUT",
       "STANDIN",
       "EXTENSION",
       "CONTRACT"
      ]
     },
     "person": {
      "type": [
       "string",
       "null"
      ]
     },
     "person_role": {
      "type": "string",
      "enum": [
       "player",
       "head_coach",
       "assistant_coach",
       "staff",
       "unknown",
       "none"
      ]
     },
     "team": {
      "type": [
       "string",
       "null"
      ]
     },
     "destination_team": {
      "type": [
       "string",
       "null"
      ]
     },
     "action": {
      "type": "string"
     },
     "certainty": {
      "type": "string",
      "enum": [
       "confirmed",
       "reported",
       "rumour"
      ]
     },
     "evidence_quote": {
      "type": "string"
     }
    },
    "required": [
     "kind",
     "person",
     "person_role",
     "team",
     "destination_team",
     "action",
     "certainty",
     "evidence_quote"
    ]
   }
  }
 },
 "required": [
  "is_news",
  "reject_reason",
  "kind",
  "person",
  "person_role",
  "team",
  "destination_team",
  "action",
  "certainty",
  "evidence_quote",
  "background",
  "background_quote",
  "background_names",
  "result_score",
  "result_opponent",
  "credited_sources",
  "other_teams",
  "game_subject",
  "game_subject_type",
  "related_agents",
  "related_weapons",
  "price_credits",
  "is_leak",
  "more_events"
 ]
}'''
_EVENT_SCHEMA = json.loads(_EVENT_SCHEMA_JSON)
EVENT_PROPERTIES: dict[str, Any] = _EVENT_SCHEMA["properties"]
EVENT_REQUIRED: list[str] = _EVENT_SCHEMA["required"]

JSON_LINE = "Return only the JSON object described by the schema. Never add fields."
NEWS_HALF, _FIELDS = EXTRACT_EVENT_MD.split("## Fields", 1)
FIELDS_HALF = "## Fields" + _FIELDS

KINDS = EVENT_PROPERTIES["kind"]["enum"]
REJECT_REASONS = EVENT_PROPERTIES["reject_reason"]["enum"]
CERTAINTIES = EVENT_PROPERTIES["certainty"]["enum"]
NEWS_CATEGORIES = ["roster", "official", "drama", "update", "other", "market"]
LABELS = ["OFFICIAL", "REPORT", "LEAK", "RUMOR", "BREAKING", ""]

# ---------------------------------------------------------------- triage (haiku, batches of 15)

TRIAGE_TOOL_NAME = "triage_posts"

TRIAGE_RULES = """## This call: triage

You receive up to 15 posts at once, as a JSON list. Every post has a `key`, its `source`, `source_tier`, `speaker`, `speaker_team`, `published_at`, `title` and `post`. Judge each post on its own with the rules above and return exactly one verdict per key, never inventing a key.

For each verdict:
- key: the post's key, copied exactly.
- is_news, reject_reason, kind, certainty: as defined above. When is_news is false, kind is NONE. When is_news is true, reject_reason is none.
- person: the player or staff member's in-game handle exactly as written but without any flag or emoji, or null when the event is about a team only. When a full name carries the handle in quotes, like ROBERTO "mazino" RIVAS, person is just the handle: mazino.
- team: the team the event happens at, as written, without any flag or emoji. For SIGNING this is the team signing them. Null when the post names no team.
- category: roster for SIGNING, DEPARTURE, BENCH, INACTIVE, LFT, NEGOTIATION, COACH_CHANGE, TRYOUT, STANDIN, EXTENSION and CONTRACT; official for a STATEMENT or another concrete announcement by a team, Riot or a league; drama for a REPORT (failures at an event, a disqualification, a fine, a ban, a leak of a team's internal material, players complaining about the competition); update for GAME_UPDATE; market for a post about prediction markets or odds; other for anything else.
- region: for news about one VCT region (a bracket, schedule, qualifier or field for Americas, EMEA, Pacific or China), that region in lower case: americas, emea, pacific or china. Null otherwise.
- score: 0 to 100, how much the desk should post it now. This desk wants as much real news as it can get, so any real news scores 40 or more. 85 to 100: a confirmed or well-sourced roster move, or game news, about a VCT partner team or a star player. 60 to 84: a solid report or a concrete event about a known team or player, a VCT bracket, draw or schedule, a Challengers roster move. 40 to 59: real but minor news: a lesser-known team or player, an Ascension move, a smaller event. 20 to 39: too thin to post, for example a vague hint with no event. A post that is not news scores below 20.
- other_stories: when the post announces more than one separate piece of news, the main fields describe the one it leads with and other_stories lists each other one, at most 9, each with its own kind, person, team, region, a short English action, and new. List each person in a list of signings, departures or other roster moves as an entry with their team ("RRQ welcome autumn, xavi8k and Faded": the main fields are autumn, and xavi8k and Faded are two entries with team RRQ), and the same announcement for several VCT regions when the post gives each region's own details (one entry per region, person and team null). The desk writes one card per team and per region: one team's moves become one card however many people they name, and moves by different teams get a card each. new is true when the post presents that change as news now, and false when it only lists a change made earlier as context. When a post lists earlier changes around one new announcement, the main fields describe that announcement: "All 4 RRQ changes: autumn (from GE), xavi8k (from GE), Faded (from EG), pho (from EG)" quoting RRQ's post welcoming pho is the pho story, and autumn, xavi8k and Faded are other_stories with new false. Never separate stories: the players of a team's current or full roster, background facts, the teams inside one bracket or one list of qualified teams, or a round-up that gives no detail per region. [] when the post carries one story, and always [] when is_news is false.
- reason: one short plain sentence in English saying why.
- headline: one plain English sentence of at most 100 characters saying what the post says, for every post, news or not, whatever language the post is written in. No flags, no emoji, no opener. "LOUD's artzin says he feels no pressure replacing erde", "JD Gaming extend top laner Xiaoxu's League of Legends contract".
- relayed_quote: true when the post relays, in quote marks and in English, at least one full sentence that a named pro player, coach, team owner or executive, Riot esports staff member or well-known VALORANT streamer said in an interview, a podcast, a stream or a press conference, and the post is not that person's own. person is then the person quoted (the one who says the most when several speak), never the account that posted it. False for a person's own post, a fan's or the poster's own words, a paraphrase with no quote marks, and comms from inside a match.
""" + """
## This desk also counts these as news

The rules above are strict. On this desk the following are news too: they are never match_chatter, hype_or_promo, vague_no_event, interview_without_event, throwback_or_old or question_or_speculation.

- Roster moves anywhere in VALORANT esports, at VCT partner teams, Challengers and Ascension teams alike, for players, coaches, analysts, managers and other staff: signings, departures, benchings, inactive moves, trials, free agency and LFT, contract news, and rumours from known reporters. A team's own post announcing its signing is confirmed. Score 70 to 100 for VCT partner teams and stars, 55 to 80 for Challengers and Ascension.
- Qualifying and going out: a named team qualifies for, or is knocked out of, a VCT event (Kickoff, Masters, Champions, a Last Chance Qualifier, Ascension), a qualifier or Challengers final decides who goes through, or a team wins a tournament title. kind REPORT, team = that team, category official. A league's or team's own post is confirmed; a reporter stating it is reported. Score 60 to 80, higher for partner teams, famous teams and home-soil or underdog stories. A trusted reporter's post such as "Xipto Esports are heading to VCT Pacific Kickoff after taking down Sharper 3-0" is a REPORT scored 60 or more.
- Tournament and league announcements: a bracket, a draw, groups, seeding or first-round matchups, a schedule with dates, a format, a venue, a qualifier, the teams taking part, invited teams or a Last Chance Qualifier field, a league partnership, for a VCT event or a notable event (Red Bull Home Ground, Sen City Classic, Esports World Cup, Radiant Invitational and the like). kind GAME_UPDATE when Riot or a VCT league account posts it, else REPORT with team null. Score 60 to 80 for VCT events, 45 to 65 for other events. A post that lists the teams or matchups is news even when it ends with "Predictions?", "Who wins?" or "Who else do you want to see?".
- Game news: a patch, an agent, a map, a mode, a ranked or progression change, an esports-relevant change to the game, a notable bundle, skin line or VCT capsule the post names. kind GAME_UPDATE. Score 60 to 90.
- Drama: players, coaches or teams complaining about the competition, its organisers, the servers, the stage or the schedule, public disputes between teams, players and organisations, fines, bans and disqualifications. kind REPORT, person = the speaker when one person speaks. Score 55 to 85.
- Records, milestones and awards: a player or team sets a record or a first, reaches a career milestone, or wins a season award (IGL of the Year, Rookie of the Year, MVP of the season, a hall of fame). kind REPORT, person or team = who it is about. Score 45 to 70. One match's stat line, a map MVP or a leaderboard is still match_chatter.
- Organisation business: a sponsor or partner deal, an investment, a sale, a rebrand, an organisation entering or leaving VALORANT or closing its team. kind STATEMENT when the organisation itself states the decision, else REPORT; team = the organisation. Score 50 to 80.
- Statements: a player, coach, owner or executive says something concrete about money, salaries, buyouts, contracts, their roster, their future or retirement, another team, or how the competition is run. For example a CEO saying what the roster cost, or a player saying he will not retire. A player's own post counts in any language and even when it starts from someone else's news: "FalleN ganhou o 3er major dele com 35 anos, eu não vou aposentar agora não" (Portuguese: FalleN won his third major at 35, I am not retiring now) is the poster stating his future. kind STATEMENT, person = the speaker when one person speaks (the poster for his own post), team = their team. Score 55 to 75 by how known the speaker is and how sharp the claim is.
- A player or coach saying they are LFT or a free agent, even in two words ("LFT c0m"), is LFT news.
- Tickets and venues for a VCT or notable event: ticket sales opening, a sell-out, prices, extra tickets, a venue or a venue change ("All tickets for VCT Americas Kickoff sold out in seven minutes"). kind GAME_UPDATE when Riot or a VCT league posts it, else REPORT with team null. Score 50 to 70.
- Roster reveals: a player, coach or team revealing a roster, including one that was planned and never played ("valyn reveals the full LYON roster before they left VALORANT"), even when the post ends with "How good is this roster?". kind REPORT, team = that team. Score 50 to 70.
- A star player's or famous lineup's debut or first match for a new team, at any event ("FUT have won their debut match with aspas"), is a REPORT about that team or person. Score 50 to 65.
- A pro player's, coach's or executive's claim about teams, players or the competition that a news page reports, even in its own words without quote marks ("aspas claims LOUD 2022 would 3-0 LEVIATÁN 2027", then a lineup comparison and "Who wins?"), is a STATEMENT with person = the one who made the claim. Score 45 to 65.
- Event and season numbers: statistics over a whole event, a season or a career that the post's own words give ("The least picked agents at Champions 2026: Gekko 0%, Breach 0.6%", "G2 have won the most Americas titles"). kind REPORT, team or person = who it is about, null for an event-wide table. Score 40 to 60.

Still not news on this desk, because other lanes post them: single map or series scores and live score updates, a team beating or sweeping another, reaching or losing a playoff, semifinal or grand final inside an event (at any event, Red Bull Home Ground and other off-season events included), clutches, aces, multikills, highlights, map or match MVPs, player-of-the-match graphics, one match's or one day's stat leaderboard, and player rankings. Use match_chatter. Only qualifying for or going out of a whole VCT event, or winning a title, is news. Post-match feelings ("we played badly, we will learn") are match_chatter too.

Never news: Game Changers. A story about a Game Changers team, player, staff member, event or result (G2 Gozen, a team's GC side, the Game Changers Championship) is not news here: is_news false, reject_reason other. A story about any other team or event that only mentions Game Changers in passing is judged as usual.

Never news: questions and polls with nothing new in them, memes and jokes, fan art and fan edits, giveaways, merch and other ads, watch parties, "tune in" and countdown posts, and match-day hype with no news in it.
"""

# xall lane, 14 Dec 2026 (George: "we need twitter accounts like rocketbullets"). A 7-day replay of the news pages'
# posts through triage dropped the interview quotes they relay (starxo on joining Mandatory, Rob Moore on G2's
# roster cost: interview_without_event), standings and seeding ("SENTINELS SECURE 1ST SEED AT RED BULL") and firsts
# ("T1 AND TENZ HAVE WON A GAME": match_chatter). Setting aggregatorNews (default on) adds these rules.
AGGREGATOR_RULES = """## Posts from news pages: also news

News pages such as RocketBullets, Sheep Esports and Hotspawn post three more kinds of news. On this desk they are news, and these rules win over "Still not news" and over interview_without_event above:

- Relayed quotes: a news page or reporter quoting what a pro player, coach, team owner, executive or Riot's VALORANT esports staff said in an interview, a podcast, a stream or a press conference is judged as if that person had posted it. When the quote is concrete about money, salaries, contracts, why they joined or left a team, their roster, their future, another team or how VCT is run, it is a STATEMENT with person = the person quoted (never the news page) and team = their team. Score 50 to 75. "Rob Moore says Sentinels' roster costs substantially less than G2's", "[EXCLUSIVE] starxo explains why he chose to join Mandatory: ..." and "Romanilly celebrates keeping tkzin and DaviH despite offers from other teams" are STATEMENTs. Still interview_without_event: a link to an interview with no quote in the post ("We sat down with T1, full interview below"), a quote only about how a match felt, comms from inside a match, and a fan's, caster's or creator's own opinion.
- Standings and seeding: a team tops its group, secures a seed or a bye, or the post's own words give the final standings of a group stage, a league or a qualifier (who finished where), at any event, Red Bull Home Ground included. kind REPORT, team = the team the post leads with, or null for a whole table. Score 45 to 65. The whole post is one story: other_stories stays [], never one entry per team in the table. "SENTINELS SECURE 1ST SEED AT RED BULL ... They will receive a BYE in Playoffs" and "The group stage has concluded, with Sentinels and Fnatic finishing at the top of their groups" are news even when they end with a question. A post whose words only say the standings are out, the table being an image ("Final Group Standings of Red Bull Home Ground. Did any team surprise you?"), is not news (other): a card would have nothing to say.
- Firsts and streaks: a post that presents a match as a first, a debut, the end of a long run, a streak or a record for a star player, a famous lineup or its coach: "T1 AND TENZ HAVE WON A GAME" (their first win together), "Sacy's debut as T1's coach ends in defeat", "LOUD beat 100 Thieves for the first time in over two years", an unbeaten run. kind REPORT, person or team = who it is about. Score 45 to 65. A win, a loss or a sweep the post does not present as one of these is still match_chatter, and so is one player's stat line. Firsts and streaks count only for a famous lineup: a star player or one of the best-known teams (T1, Sentinels, LOUD, Fnatic, Paper Rex, G2, DRX and the like). A first, a debut or a streak for any other team is match_chatter.
"""

TRIAGE_SYSTEM_NARROW = NEWS_HALF.replace(
    JSON_LINE,
    f"Answer only by calling the {TRIAGE_TOOL_NAME} tool, with one verdict for every post in the input. Never add fields.",
).rstrip() + "\n\n" + TRIAGE_RULES
TRIAGE_SYSTEM = TRIAGE_SYSTEM_NARROW.rstrip() + "\n\n" + AGGREGATOR_RULES


def triage_system(aggregator_news: bool = True) -> str:
    """The triage prompt: with the news-page rules (setting aggregatorNews, default on) or without them."""
    return TRIAGE_SYSTEM if aggregator_news else TRIAGE_SYSTEM_NARROW


REGIONS = ["americas", "emea", "pacific", "china"]
# One more story in the same post (round 2: "make them into different tweets"): it becomes its own card.
OTHER_STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "enum": [k for k in EVENT_PROPERTIES["kind"]["enum"] if k not in ("NONE", "RESULT")]},
        "person": {"type": ["string", "null"]},
        "team": {"type": ["string", "null"]},
        "region": {"type": ["string", "null"], "enum": REGIONS + [None]},
        "action": {"type": "string"},
        "new": {"type": "boolean"},
    },
    "required": ["kind", "person", "team", "region", "action", "new"],
}

TRIAGE_VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "key": {"type": "string"},
        "is_news": {"type": "boolean"},
        "reject_reason": copy.deepcopy(EVENT_PROPERTIES["reject_reason"]),
        "kind": copy.deepcopy(EVENT_PROPERTIES["kind"]),
        "certainty": copy.deepcopy(EVENT_PROPERTIES["certainty"]),
        "person": {"type": ["string", "null"]},
        "team": {"type": ["string", "null"]},
        "category": {"type": "string", "enum": NEWS_CATEGORIES},
        "region": {"type": ["string", "null"], "enum": REGIONS + [None]},
        "score": {"type": "integer", "minimum": 0, "maximum": 100},
        "other_stories": {"type": "array", "maxItems": 9, "items": OTHER_STORY_SCHEMA},
        "reason": {"type": "string"},
        "headline": {"type": "string"},
        "relayed_quote": {"type": "boolean"},
    },
    "required": ["key", "is_news", "reject_reason", "kind", "certainty", "person", "team", "category", "region",
                 "score", "other_stories", "reason", "headline", "relayed_quote"],
}

TRIAGE_TOOL: dict[str, Any] = {
    "name": TRIAGE_TOOL_NAME,
    "description": "Record one verdict for every post in the batch, keyed by the post's key.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {"verdicts": {"type": "array", "items": TRIAGE_VERDICT_SCHEMA}},
        "required": ["verdicts"],
    },
}

# ---------------------------------------------------------------- drafting (sonnet, one call + at most one rewrite)

DRAFT_TOOL_NAME = "draft_story"
REWRITE_TOOL_NAME = "rewrite_copy"
ALTS_TOOL_NAME = "alternative_captions"

DRAFT_BRIDGE = """# How the two parts fit together in this call

- You do both jobs in one answer: Part 1 reads the post into the event fields, Part 2 writes the tweet and the card from that event.
- The input gives the source post (`post`, `title`, `source`, `source_tier`, `speaker`, `speaker_team`, `published_at`) and the copy inputs the desk worked out from its roster before the call: `opener`, `names_with_flags`, `attribution_line`, `extra_names_with_flags`, `speaker_role`, `self_post`, `banned_phrases`. It may also give `triage` (an earlier quick read of the post), `focus` (the one story to write when the post carries several), `editor_note` (what the editor wants changed) and `previous` (the draft being redone).
- Part 2's VERIFIED event object is your own Part 1 answer, its `background` is your own background field, and its `source_text` is the post.
- The desk's triage also counts these as news, so Part 1 must not reject them: a team qualifying for or knocked out of a VCT event, or winning a tournament title, is a REPORT about that team (never RESULT or match_chatter); a bracket, draw, schedule, format, venue, list of teams or Last Chance Qualifier field is a GAME_UPDATE when Riot or a VCT league posts it, else a REPORT about the event with team null; a concrete statement by a player, coach, owner or executive about money, contracts, buyouts, their roster, their future or retirement is a STATEMENT with person = the speaker. A roster move at a Challengers or Ascension team is as much news as one at a partner team. A notable bundle, skin line or VCT capsule is a GAME_UPDATE with game_subject = its name. A record, a milestone or a season award (IGL of the Year, Rookie of the Year) is a REPORT about the player or team. A sponsor deal, an investment, a sale, a rebrand, or an organisation entering or leaving VALORANT is a STATEMENT when the organisation states it, else a REPORT about it. Posts from news pages count too: an interview, podcast, stream or press-conference quote a news page relays is the speaker's STATEMENT (person = the person quoted, never the page) when it is concrete as above; a team topping its group, securing a seed or a bye, or a post of final standings, is a REPORT about that team (team null for a whole table); a match the post presents as a first, a debut, a streak or a record (T1 and TenZ's first win together, a coach's debut, a star's first match for a new team) is a REPORT about that team or person. Ticket sales, a sell-out or a venue for an event is a REPORT about the event (GAME_UPDATE when Riot or a league posts it); a roster reveal, even of a roster that never played, is a REPORT about that team; numbers over a whole event or season (agent pick rates at Champions) are a REPORT. These are never RESULT. Any other match result inside an event (a win, a sweep, reaching or losing a semifinal or final, at any event) is a RESULT.
- A pro player's or staff member's own post saying what is wrong with how Riot, a league or an event organiser treats players (prize money or pay after costs, travel, hotels, bootcamps, visas, schedules, servers, conditions) is a REPORT about that person (person = the speaker, action = what they say is wrong, naming the event or Riot), never interview_without_event or question_or_speculation, even when it is worded as an opinion or a hope. A post that quotes a report and adds the player's own reaction to it reports both. A complaint that names nothing wrong is still not news.
- `focus`, when given: the post carries more than one story and the desk makes one card per story. This call writes only the story in `focus` (its kind, person, team or region, and what happened). Part 1's main fields describe that story, more_events is [], and the tweet, the card, the title and the headline are about that story alone. Never mention the post's other stories: they get cards of their own.
- Never name Reddit, a subreddit (r/...), the VLR forum or "a forum post" in the tweet, the card, the title or the headline, even when the post came from there: the desk credits the source the post links, through `attribution_line`, or nobody.
- `source_role` "relay", when given: the post is from an account that passes on what teams, Riot, leagues and reporters announced, and it is never the story's source (its credit is never given). When it passes on news that is public and done (a team's own announcement, a result, a qualification, an award, a record, a published schedule or draw), write that news as fact, without "reportedly". When it passes on a reporter's scoop, put the reporter it names in credited_sources and word the tweet as reported.
- Use the given `opener` and `attribution_line` exactly. When your event names someone missing from `names_with_flags`, write that name exactly as the post writes it, with the flag only if the post writes one beside it; the desk adds flags from its roster and never guesses one.
- `editor_note`, when given, is the editor's instruction for this draft: follow it within the rules above. `previous` is the earlier draft; do not repeat what the note asks to change.

# The extra fields

- tweet: the tweet from Part 2.
- card_kicker, card_subject, card_verdict: the card from Part 2 ("" for GAME_UPDATE).
- title: the board's heading for the story, at most 60 characters, plain English, no flags, no emoji, no opener, for example "Fnatic sign Boaster" or "Veqaj moved to FNATIC's inactive roster". Always in English, even when the post is in another language, and even when Part 1 finds no news in the post: then say in English what the post is about.
- headline: one plain English sentence of at most 120 characters that says the news (or, when Part 1 finds none, what the post says), no flags, no emoji, no opener.
- label: OFFICIAL for confirmed news, REPORT for reported news, LEAK for a game leak, RUMOR when the post itself is labelled RUMOR or RUMOUR.
- photo_subject: who the first image should show: the person's handle as the roster writes it, else the team's name. For a REPORT about an event with no person or team, the most central player named in background_names. "" for GAME_UPDATE.
- second_subject: who the second image should show: for a person story, the team the event happens at (or the person's current team); otherwise a second named player or team; "" when there is none.
- credits: the X handles, without @, of the accounts the post credits for the information (credited_sources), or [] when it credits nobody. Never the poster.
"""

DRAFT_SYSTEM = (
    "You write the @PolymarketVAL VALORANT news desk's post for ONE source post: first the event the post states, "
    f"then the tweet and the news card for it. Answer only by calling the {DRAFT_TOOL_NAME} tool. Never add fields.\n\n"
    "# Part 1: the event\n\n"
    + EXTRACT_EVENT_MD.replace(JSON_LINE, "Fill the event fields of the tool with your reading of the post. Never add fields.").rstrip()
    + "\n\n# Part 2: the tweet and the card\n\n"
    + WRITE_COPY_MD.rstrip()
    + "\n\n" + DRAFT_BRIDGE
)

_COPY_PROPERTIES: dict[str, Any] = {
    "tweet": {"type": "string"},
    "card_kicker": {"type": "string", "enum": ["OFFICIAL", "REPORT", ""]},
    "card_subject": {"type": "string"},
    "card_verdict": {"type": "string"},
}
_BOARD_PROPERTIES: dict[str, Any] = {
    "headline": {"type": "string"},
    "title": {"type": "string"},
    "label": {"type": "string", "enum": LABELS},
    "photo_subject": {"type": "string"},
    "second_subject": {"type": "string"},
    "credits": {"type": "array", "items": {"type": "string"}},
}

DRAFT_TOOL: dict[str, Any] = {
    "name": DRAFT_TOOL_NAME,
    "description": "The event the post states (Part 1), then the tweet, the card and the board fields (Part 2).",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {**copy.deepcopy(EVENT_PROPERTIES), **_COPY_PROPERTIES, **_BOARD_PROPERTIES},
        "required": list(EVENT_REQUIRED) + list(_COPY_PROPERTIES) + list(_BOARD_PROPERTIES),
    },
}

REWRITE_TOOL: dict[str, Any] = {
    "name": REWRITE_TOOL_NAME,
    "description": "The corrected tweet and card for the same event.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {**copy.deepcopy(_COPY_PROPERTIES), "headline": {"type": "string"}, "title": {"type": "string"}},
        "required": list(_COPY_PROPERTIES) + ["headline", "title"],
    },
}

REWRITE_INSTRUCTIONS = """This is a rewrite. The event is settled: it is in `event` and must not change. Write the tweet and the card again from the inputs, following every rule of Part 2. The previous tweet is in `previous_tweet`; the desk's checks found the problems listed in `problems`, and every one of them must be gone. Never use any phrase in `banned_phrases`."""

ALTS_TOOL: dict[str, Any] = {
    "name": ALTS_TOOL_NAME,
    "description": "Two alternative tweets for the same story.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {"captions": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2}},
        "required": ["captions"],
    },
}

ALTS_INSTRUCTIONS = """Write two alternative tweets for the same story, following every rule of Part 2: same opener, same names with the same flags, same attribution line at the end, same facts, nothing added. Each must read differently from `current_tweet` and from each other: change the sentence shape and the order of the facts, not just a word or two."""
