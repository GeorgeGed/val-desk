"""prompts.py: George's n8n rules verbatim, adapted to forced tool calls."""
from __future__ import annotations

import json
import pathlib

import jsonschema
import pytest

from news import prompts

N8N = pathlib.Path("/Users/georgegeddes/valbot-n8n/prompts")


@pytest.mark.skipif(not N8N.exists(), reason="the n8n repo is not on this machine")
def test_rules_are_verbatim_from_the_n8n_prompts():
    assert prompts.N8N_EXTRACT_EVENT_MD == (N8N / "extract-event.md").read_text()
    assert prompts.N8N_WRITE_COPY_MD == (N8N / "write-copy.md").read_text()
    schema = json.loads((N8N / "extract-event.schema.json").read_text())["schema"]  # OpenAI json_schema wrapper
    assert prompts.EVENT_PROPERTIES == schema["properties"] and prompts.EVENT_REQUIRED == schema["required"]


def test_the_desk_changes_george_s_rules_only_by_its_listed_edits():
    for name, n8n, live in (("extract-event.md", prompts.N8N_EXTRACT_EVENT_MD, prompts.EXTRACT_EVENT_MD),
                            ("write-copy.md", prompts.N8N_WRITE_COPY_MD, prompts.WRITE_COPY_MD)):
        out = n8n
        for old, new in prompts.DESK_EDITS[name]:
            assert n8n.count(old) == 1
            out = out.replace(old, new)
        assert out == live and live != n8n


def test_openers_and_house_rules_are_in_the_draft_prompt():
    for opener in ("NEW 🚨:", "LEAK 🚨:"):
        assert opener in prompts.DRAFT_SYSTEM
    # Round 2: "Remove sources from your vocabulary." No prompt offers SOURCES as an opener any more.
    for system in (prompts.DRAFT_SYSTEM, prompts.TRIAGE_SYSTEM):
        assert "SOURCES 🚨" not in system
    assert "Never open with SOURCES" in prompts.DRAFT_SYSTEM
    assert "# Part 1: the event" in prompts.DRAFT_SYSTEM and "# Part 2: the tweet and the card" in prompts.DRAFT_SYSTEM
    assert prompts.WRITE_COPY_MD in prompts.DRAFT_SYSTEM
    assert prompts.JSON_LINE not in prompts.DRAFT_SYSTEM and prompts.JSON_LINE not in prompts.TRIAGE_SYSTEM
    assert "## Fields" not in prompts.TRIAGE_SYSTEM and prompts.NEWS_HALF.split("\n")[0] in prompts.TRIAGE_SYSTEM


def test_tool_schemas_are_valid_and_forced_by_name():
    for tool in (prompts.TRIAGE_TOOL, prompts.DRAFT_TOOL, prompts.REWRITE_TOOL, prompts.ALTS_TOOL):
        jsonschema.Draft202012Validator.check_schema(tool["input_schema"])
        assert set(tool) == {"name", "description", "input_schema"}
    assert prompts.TRIAGE_TOOL["name"] == "triage_posts" and prompts.DRAFT_TOOL["name"] == "draft_story"


def test_triage_verdict_fields():
    v = prompts.TRIAGE_VERDICT_SCHEMA
    assert set(v["required"]) == {"key", "is_news", "reject_reason", "kind", "certainty", "person", "team",
                                  "category", "region", "score", "other_stories", "reason", "headline", "relayed_quote"}
    assert v["properties"]["score"]["minimum"] == 0 and v["properties"]["score"]["maximum"] == 100
    assert v["properties"]["category"]["enum"] == prompts.NEWS_CATEGORIES
    ok = {"verdicts": [{"key": "x:1", "is_news": True, "reject_reason": "none", "kind": "SIGNING", "certainty": "confirmed",
                        "person": "pho", "team": "RRQ", "category": "roster", "region": None, "score": 88,
                        "other_stories": [{"kind": "SIGNING", "person": "autumn", "team": "RRQ", "region": None,
                                           "action": "joins from Global Esports", "new": False}],
                        "reason": "signing", "headline": "RRQ sign pho", "relayed_quote": False}]}
    jsonschema.validate(ok, prompts.TRIAGE_TOOL["input_schema"])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"verdicts": [dict(ok["verdicts"][0], score=101)]}, prompts.TRIAGE_TOOL["input_schema"])
    ten = [dict(ok["verdicts"][0]["other_stories"][0], person=f"p{i}") for i in range(10)]
    with pytest.raises(jsonschema.ValidationError):        # at most 9 more (one team's list is one card; 6 cards a post)
        jsonschema.validate({"verdicts": [dict(ok["verdicts"][0], other_stories=ten)]}, prompts.TRIAGE_TOOL["input_schema"])
    jsonschema.validate({"verdicts": [dict(ok["verdicts"][0], other_stories=ten[:9])]}, prompts.TRIAGE_TOOL["input_schema"])
    assert "RESULT" not in v["properties"]["other_stories"]["items"]["properties"]["kind"]["enum"]


def test_draft_tool_carries_the_event_fields_and_the_copy():
    props = prompts.DRAFT_TOOL["input_schema"]["properties"]
    for k in prompts.EVENT_PROPERTIES:
        assert k in props
    for k in ("tweet", "headline", "title", "label", "photo_subject", "second_subject", "credits",
              "card_kicker", "card_subject", "card_verdict"):
        assert k in props
    assert set(prompts.DRAFT_TOOL["input_schema"]["required"]) == set(props)
    assert props["label"]["enum"] == prompts.LABELS
    assert prompts.ALTS_TOOL["input_schema"]["properties"]["captions"]["minItems"] == 2
