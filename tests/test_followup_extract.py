"""Tests for followup/extract.py and followup/models.py. Claude is never called: a fake client
returns the hand-written briefs in tests/fixtures/extract_*.json.

Rules proved (CLAUDE.md "Task 2 design" step 3, "Single pass only", "a rerun makes 0 calls",
"error messages for a non-technical AE"):
- the request holds the header, the numbered turns and the AE's facts; the instructions are cached
- a valid answer becomes the brief and is cached; the same input again makes 0 calls
- too long → plain message and no call; cut-off / refused / invalid / API errors → plain message,
  nothing cached, never a partial brief
- framework names only in the exact spellings; the fixtures quote the transcript word for word
"""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from common import db
from common.config import PROJECT_ROOT, load_config
from followup import extract, transcript
from followup.models import Extraction

CFG = load_config()
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
CASES = {"brandtwerk": PROJECT_ROOT / "data" / "call_transcript.md", "feincore": FIXTURES / "call_de.md",
         "minimal": FIXTURES / "call_minimal.md", "vtt": FIXTURES / "call_vtt.vtt",
         "speakers": FIXTURES / "call_speakers.txt"}


def brief_json(name: str) -> dict:
    """The hand-written Claude answer for one test call."""
    return json.loads((FIXTURES / f"extract_{name}.json").read_text())


class FakeClient:
    """Stands in for anthropic.Anthropic: counts calls and returns what the test sets."""

    def __init__(self, answer: dict | None = None, stop_reason: str = "end_turn", tokens: int = 6000,
                 error: Exception | None = None) -> None:
        self.answer, self.stop_reason, self.tokens, self.error = answer, stop_reason, tokens, error
        self.count_calls, self.parse_calls, self.last_args = 0, 0, None
        self.messages = SimpleNamespace(count_tokens=self.count_tokens)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def count_tokens(self, **kwargs) -> SimpleNamespace:
        self.count_calls += 1
        if self.error:
            raise self.error
        return SimpleNamespace(input_tokens=self.tokens)

    def create(self, **kwargs) -> SimpleNamespace:
        self.parse_calls += 1
        self.last_args = kwargs
        usage = SimpleNamespace(input_tokens=self.tokens, output_tokens=3000,
                                cache_creation_input_tokens=0, cache_read_input_tokens=0)
        # Like the real API: a thinking block, then the answer as text (no answer → "not JSON").
        text = json.dumps(self.answer) if self.answer else "Sorry, here is no JSON."
        content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
        return SimpleNamespace(content=content, stop_reason=self.stop_reason, usage=usage)


def make_llm(client: FakeClient) -> dict:
    """The same dict common.llm.make_llm builds, with the fake client and an in-memory cache."""
    conn = sqlite3.connect(":memory:")
    conn.execute(db.CREATE_CACHE_TABLE)
    from collections import Counter
    return {"settings": CFG["followup_llm"], "client": client, "conn": conn,
            "counts": Counter(), "cost": 0.0, "stopped": False}


def normalized(name: str) -> dict:
    return transcript.run(CASES[name].read_text(), CFG)


def api_error(cls: type, status: int, message: str = "error") -> Exception:
    """Build a real anthropic error object (the SDK needs a request/response to create one)."""
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    if cls is anthropic.APIConnectionError:
        return cls(request=request)
    return cls(message, response=httpx2.Response(status, request=request), body=None)


# --- The fixtures themselves: nothing invented --------------------------------

def all_sourced(brief: dict) -> list[dict]:
    """Every dict in the brief that has a turn + quote (walks nested lists/dicts)."""
    found = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if "turn" in value and "quote" in value:
                found.append(value)
            for inner in value.values():
                walk(inner)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)
    walk(brief)
    return found


@pytest.mark.parametrize("name", CASES)
def test_fixture_quotes_are_in_the_cited_turn(name: str) -> None:
    """Each quote in the mock Claude answers is copied word for word from the turn it cites
    (or the header): proves the test data invents nothing (the same check checks.py will run)."""
    tr = normalized(name)
    # Claude sees "[T07] Tobias: text", so a quote may include the speaker label.
    turns = {t["id"]: f"{t['speaker']}: {t['text']}" if t["speaker"] else t["text"] for t in tr["turns"]}
    items = all_sourced(brief_json(name))
    assert len(items) > 5
    for item in items:
        source = tr["header"] if item["turn"] == "header" else turns[item["turn"]]
        assert item["quote"] in source, (item["turn"], item["quote"])


def test_framework_spelling_is_enforced() -> None:
    """Only "ISO 27001", "TISAX AL2", "SOC 2" are valid (followup_brief.md)."""
    data = brief_json("brandtwerk")
    data["framework"]["name"] = "TISAX Level 2"
    with pytest.raises(ValidationError):
        Extraction.model_validate(data)


# --- The request ----------------------------------------------------------------

def test_request_has_header_turns_and_cached_instructions() -> None:
    """Claude gets the header and the numbered turns; the instructions are marked for caching."""
    client = FakeClient(brief_json("brandtwerk"))
    extract.run(normalized("brandtwerk"), make_llm(client))
    args = client.last_args
    user = args["messages"][0]["content"]
    assert "Tuesday, 3 March 2026" in user and "[T34] Jana: Thursday the 12th" in user
    assert args["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert args["system"][0]["text"] == extract.load_instructions()
    assert '"next_step"' in args["system"][0]["text"]          # the answer schema is in the prompt
    assert args["model"] == CFG["followup_llm"]["model"]


def test_ae_facts_are_sent_and_change_the_cache_key() -> None:
    """Facts the AE confirmed (e.g. the call date) go into the message, and give a fresh answer."""
    client = FakeClient(brief_json("brandtwerk"))
    llm = make_llm(client)
    extract.run(normalized("brandtwerk"), llm)
    extract.run(normalized("brandtwerk"), llm, ae_input={"call_date": "2026-03-03"})
    assert client.parse_calls == 2
    assert '"call_date": "2026-03-03"' in client.last_args["messages"][0]["content"]


# --- Answers ----------------------------------------------------------------------

@pytest.mark.parametrize("name", CASES)
def test_valid_answer_then_cached_rerun_makes_zero_calls(name: str) -> None:
    """First run: one count + one call, brief returned. Second run: 0 calls, same brief."""
    client = FakeClient(brief_json(name))
    llm = make_llm(client)
    first = extract.run(normalized(name), llm)
    assert first["problem"] is None and first["cached"] is False
    assert (client.count_calls, client.parse_calls) == (1, 1)
    second = extract.run(normalized(name), llm)
    assert (client.count_calls, client.parse_calls) == (1, 1)          # nothing new
    assert second["cached"] is True and second["brief"] == first["brief"]


def test_brandtwerk_brief_content() -> None:
    """Spot check of the golden case: TISAX AL2, 12 March 10:00, three check-type promises."""
    brief = extract.run(normalized("brandtwerk"), make_llm(FakeClient(brief_json("brandtwerk"))))["brief"]
    assert brief.framework.name == "TISAX AL2"
    assert str(brief.next_step.when.date) == "2026-03-12" and brief.next_step.when.time == "10:00"
    assert sorted(p.kind for p in brief.promises if p.kind != "send_material") == ["integration", "price", "reference"]
    assert {i.kind for i in brief.internal} == {"revenue_share", "money", "competitor", "budget"}


def test_too_long_stops_before_the_call() -> None:
    """Over followup_llm.single_pass_max_tokens → plain message, no paid call, nothing cached."""
    client = FakeClient(brief_json("brandtwerk"), tokens=CFG["followup_llm"]["single_pass_max_tokens"] + 1)
    result = extract.run(normalized("brandtwerk"), make_llm(client))
    assert result["brief"] is None and result["problem"].startswith("This transcript is too long")
    assert client.parse_calls == 0


def test_invalid_json_fields_are_rejected() -> None:
    """JSON that doesn't match the schema (e.g. a misspelt framework) is rejected, not half-used."""
    data = brief_json("brandtwerk")
    data["framework"]["name"] = "TISAX"
    result = extract.run(normalized("brandtwerk"), make_llm(FakeClient(data)))
    assert result["brief"] is None and "expected format" in result["problem"]


@pytest.mark.parametrize("stop_reason, message", [
    ("max_tokens", "cut off"), ("refusal", "declined"), ("end_turn", "expected format")])
def test_bad_answers_give_a_message_and_are_not_cached(stop_reason: str, message: str) -> None:
    """A cut-off, refused or unparseable answer is never used and never cached (next run retries)."""
    answer = None if stop_reason == "end_turn" else brief_json("brandtwerk")
    client = FakeClient(answer, stop_reason=stop_reason)
    llm = make_llm(client)
    result = extract.run(normalized("brandtwerk"), llm)
    assert result["brief"] is None and message in result["problem"]
    extract.run(normalized("brandtwerk"), llm)
    assert client.parse_calls == 2                                     # tried again, nothing cached


@pytest.mark.parametrize("error, message", [
    (api_error(anthropic.AuthenticationError, 401), "isn't set up"),
    (api_error(anthropic.BadRequestError, 400, "credit balance too low"), "couldn't take this request"),
    (api_error(anthropic.APIConnectionError, 0), "didn't answer"),
])
def test_api_errors_give_a_plain_message(error: Exception, message: str) -> None:
    """Errors become AE-readable messages, never a crash or a stack trace."""
    result = extract.run(normalized("brandtwerk"), make_llm(FakeClient(error=error)))
    assert result["brief"] is None and message in result["problem"]


def test_unusable_transcript_makes_no_call() -> None:
    """An empty/short transcript stops before Claude (transcript.py's message is passed on)."""
    client = FakeClient(brief_json("brandtwerk"))
    result = extract.run(transcript.run("", CFG), make_llm(client))
    assert result["problem"].startswith("The transcript is empty")
    assert client.count_calls == 0


def test_not_a_sales_call_keeps_the_brief_but_warns() -> None:
    """Claude says it's not a sales call → message for the AE (with the reason), brief kept for the app."""
    data = brief_json("brandtwerk") | {"is_sales_call": False, "not_sales_reason": "internal team meeting"}
    result = extract.run(normalized("brandtwerk"), make_llm(FakeClient(data)))
    assert result["brief"] is not None
    assert "internal team meeting" in result["problem"]
