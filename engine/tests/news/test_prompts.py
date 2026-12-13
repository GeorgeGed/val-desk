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
    assert prompts.EXTRACT_EVENT_MD == (N8N / "extract-event.md").read_text()
    assert prompts.WRITE_COPY_MD == (N8N / "write-copy.md").read_text()
    schema = json.loads((N8N / "extract-event.schema.json").read_text())["schema"]  # OpenAI json_schema wrapper
    assert prompts.EVENT_PROPERTIES == schema["properties"] and prompts.EVENT_REQUIRED == schema["required"]


def test_openers_and_house_rules_are_in_the_draft_prompt():
    for opener in ("NEW 🚨:", "SOURCES 🚨:", "LEAK 🚨:"):
        assert opener in prompts.DRAFT_SYSTEM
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
                                  "category", "score", "reason"}
    assert v["properties"]["score"]["minimum"] == 0 and v["properties"]["score"]["maximum"] == 100
    assert v["properties"]["category"]["enum"] == prompts.NEWS_CATEGORIES
    ok = {"verdicts": [{"key": "x:1", "is_news": True, "reject_reason": "none", "kind": "SIGNING", "certainty": "confirmed",
                        "person": "Boaster", "team": "FNATIC", "category": "roster", "score": 88, "reason": "signing"}]}
    jsonschema.validate(ok, prompts.TRIAGE_TOOL["input_schema"])
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"verdicts": [dict(ok["verdicts"][0], score=101)]}, prompts.TRIAGE_TOOL["input_schema"])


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
