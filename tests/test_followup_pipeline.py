"""Tests for followup/pipeline.py and the CLI (followup/__main__.py): the whole chain, end to end.

Nothing real is called: a fake Claude answers each prompt (reading / writing / leak review) from
the fixtures, and a fake vendor serves Brandtwerk's data. Rendering is real (headless browser).

Rules proved (brief + CLAUDE.md "Task 2 design"):
- the Brandtwerk golden case: one command → draft, every check green, only the 4 open markers block
- running it twice makes 0 Claude calls and 0 vendor calls
- unusable transcript → a plain message, no Claude call; missing required field → the AE form, no writer call
- a one-pager that overflows → one automatic "shorten" retry, with the measured problem as feedback
- Approve is blocked by open markers, and allowed with an override note (recorded in approval.json)
- the CLI prints files, checks and blockers, and exits 0 / 1 / 2
"""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from common import api_client
from common.config import PROJECT_ROOT, load_config, load_playbook
from followup import __main__ as cli
from followup import pipeline
from tests.test_followup_extract import make_llm
from tests.test_followup_fields import COMPANIES, FIXTURES
from tests.test_followup_write import BRANDTWERK_DRAFT

CFG = load_config()
PLAYBOOK = load_playbook()
TRANSCRIPT = (PROJECT_ROOT / "data" / "call_transcript.md").read_text()
EXTRACT = json.loads((FIXTURES / "extract_brandtwerk.json").read_text())


class FakeClaude:
    """Answers like Claude would, picking the answer by the prompt's first words. Counts calls."""

    def __init__(self, drafts: list[dict] | None = None) -> None:
        self.drafts = drafts or [BRANDTWERK_DRAFT]        # the writer's answers, in order
        self.calls: list[str] = []
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(count_tokens=lambda **kw: SimpleNamespace(input_tokens=6000))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs) -> SimpleNamespace:
        system = kwargs["system"][0]["text"]
        if system.startswith("You read the transcript"):
            kind, answer = "extract", EXTRACT
        elif system.startswith("You write the prose"):
            kind, answer = "write", self.drafts[min(self.calls.count("write"), len(self.drafts) - 1)]
        else:
            kind, answer = "leak_review", {"findings": []}
        self.calls.append(kind)
        self.requests.append(kwargs)
        usage = SimpleNamespace(input_tokens=6000, output_tokens=2000, cache_creation_input_tokens=0,
                                cache_read_input_tokens=0)
        content = [SimpleNamespace(type="text", text=json.dumps(answer))]
        return SimpleNamespace(content=content, stop_reason="end_turn", usage=usage)


def vendor_reply(status: int, body: dict) -> SimpleNamespace:
    return SimpleNamespace(status_code=status, headers={"X-Quota-Remaining": "5000"}, json=lambda: body, content=b"x")


@pytest.fixture
def env(tmp_path, monkeypatch) -> dict:
    """A vendor client with a temp database and a fake session; Claude on the same database."""
    monkeypatch.setenv("DATANEST_API_KEY", "dn_test_fake")
    monkeypatch.setattr(api_client.time, "sleep", lambda s: None)
    cfg = CFG | {"db_path": str(tmp_path / "test.sqlite"), "api": CFG["api"] | {"rate_per_second": 1000}}
    client = api_client.make_client(cfg)
    known = COMPANIES["brandtwerk-software.de"]
    vendor = {"id": "cmp_09001", "logo_url": None} | {k: known[k] for k in (
        "name", "domain", "city", "country_code", "employee_count", "industry", "founded_year", "certifications")}
    people = [{"first_name": p["name"].split()[0], "last_name": p["name"].split()[1], "title": p["title"],
               "email": p["email"], "email_status": "verified", "still_at_company": True} for p in known["people"]]
    routes = {("/v1/companies/lookup", (("domain", "brandtwerk-software.de"),)): vendor_reply(200, {"status": "ok", "company": vendor}),
              ("/v1/companies/cmp_09001/people", (("page", 1),)): vendor_reply(200, {"data": people, "next_page": None})}
    client["session"] = SimpleNamespace(get=lambda url, params, timeout: routes.get(
        (url.removeprefix(client["base_url"]), tuple(sorted(params.items()))), vendor_reply(404, {"detail": {"error": "not_found"}})))
    claude = FakeClaude()
    llm = make_llm(claude) | {"conn": client["conn"]}
    return {"client": client, "llm": llm, "claude": claude, "folder": tmp_path / "out"}


def run(env: dict, text: str = TRANSCRIPT, **kwargs) -> dict:
    return pipeline.run(text, "brandtwerk-software.de", CFG, PLAYBOOK, env["client"], env["llm"],
                        folder=env["folder"], **kwargs)


# --- Golden case + rerun ------------------------------------------------------------------------

def test_brandtwerk_end_to_end(env) -> None:
    """One call → a draft where every check is green and only the open markers block Approve."""
    state = run(env)
    assert state["stage"] == "draft" and state["message"] is None
    assert [c["name"] for c in state["checks"] if not c["ok"] and c["level"] == "error"] == []
    assert len(state["blocking"]) == 1 and state["blocking"][0].startswith("4 open markers")
    assert state["dated"]["today"] == dt.date(2026, 3, 4)                 # the day after the call
    assert state["written"]["email"]["to"][0] == "Jana Kessler <jana.kessler@brandtwerk-software.de>"
    assert (env["folder"] / "onepager.pdf").exists() and (env["folder"] / "email.eml").exists()
    assert env["claude"].calls == ["extract", "write", "leak_review"]


def test_rerun_makes_no_calls(env) -> None:
    """Brief: running it twice makes no unnecessary API or LLM calls."""
    first = run(env)
    vendor_calls = sum(env["client"]["calls"].values())
    second = run(env)
    assert env["claude"].calls == ["extract", "write", "leak_review"]      # nothing new
    assert sum(env["client"]["calls"].values()) == vendor_calls
    assert second["written"]["email"] == first["written"]["email"]


# --- Early stops -------------------------------------------------------------------------------

def test_unusable_transcript_stops_without_claude(env) -> None:
    state = run(env, text="Lena: Hi. Jana: Hi.")
    assert state["stage"] == "problem" and "short" in state["message"].lower()
    assert env["claude"].calls == []


def test_missing_required_field_shows_the_form(env) -> None:
    """Claude found no call date (e.g. a VTT export): the AE form, and the writer isn't called."""
    env["claude"].drafts = [BRANDTWERK_DRAFT]
    global EXTRACT
    original, EXTRACT = EXTRACT, EXTRACT | {"call_date": None}
    try:
        state = run(env)
        assert state["stage"] == "form" and "call date" in state["message"]
        assert "write" not in env["claude"].calls
        # The AE gives the date → Claude reads the call once more WITH the date, so phrases like
        # "Friday the 13th" or "end of Q3" can become real dates (found by the final check on the
        # VTT fixture: without this they all became markers). Then a draft.
        state = run(env, ae_input={"call_date": "2026-03-03"})
        assert state["stage"] == "draft" and env["claude"].calls.count("extract") == 2
        second_read = env["claude"].requests[[i for i, c in enumerate(env["claude"].calls) if c == "extract"][1]]
        assert "Facts confirmed by the AE" in second_read["messages"][0]["content"]
        assert "2026-03-03" in second_read["messages"][0]["content"]
        # Same input again → cached: no new reading call.
        run(env, ae_input={"call_date": "2026-03-03"})
        assert env["claude"].calls.count("extract") == 2
    finally:
        EXTRACT = original


# --- Automatic shorten retry ------------------------------------------------------------------

def test_overflow_triggers_one_shorten_retry(env) -> None:
    """Draft 1 is far too long for the page → the writer is asked once more, told what overflowed."""
    too_long = BRANDTWERK_DRAFT | {"steps": [s | {"text": s["text"] * 4} for s in BRANDTWERK_DRAFT["steps"]]}
    env["claude"].drafts = [too_long, BRANDTWERK_DRAFT]
    state = run(env)
    assert env["claude"].calls.count("write") == 2
    retry = env["claude"].requests[[i for i, c in enumerate(env["claude"].calls) if c == "write"][1]]
    assert "feedback on the last draft" in retry["messages"][0]["content"]
    assert "doesn't fit on one A4 page" in retry["messages"][0]["content"]
    fits = next(c for c in state["checks"] if c["name"] == "onepager_fits_the_page")
    assert fits["ok"] or fits["level"] == "warning"


# --- Approve ------------------------------------------------------------------------------------

def test_approve_is_blocked_by_markers_then_allowed_with_a_note(env) -> None:
    state = run(env)
    blocked = pipeline.approve(state)
    assert blocked["stage"] == "draft" and blocked["message"].startswith("Approve is blocked: 4 open markers")
    approved = pipeline.approve(state, "Markers kept: Lena answers them in the demo")
    assert approved["stage"] == "approved"
    record = json.loads((env["folder"] / "approved" / "approval.json").read_text())
    assert record["ae"]["name"] == "Lena Vogt" and record["override_note"].startswith("Markers kept")
    assert record["overridden"][0].startswith("4 open markers")


def test_a_new_draft_never_touches_the_approved_files(env) -> None:
    """Approve copies the final files into approved/. A later draft (rerun, Regenerate) writes only
    the draft files, so what was approved and sent stays exactly as it was."""
    approved = pipeline.approve(run(env), "test")
    pdf = env["folder"] / "approved" / "onepager.pdf"
    before = pdf.read_bytes()
    assert approved["stage"] == "approved" and (env["folder"] / "approved" / "email.txt").exists()
    run(env)                                   # a rerun writes a new draft
    assert pdf.read_bytes() == before


def test_a_too_long_line_also_triggers_the_shorten_retry(env) -> None:
    """Found in the final check (VTT call): a 109-character next step (max 75) reached the AE as red.
    A red length check now gets the same one automatic rewrite as an overflowing page."""
    too_long = BRANDTWERK_DRAFT | {"promise_items": ["Lena checks with the product team whether evidence can be "
                                                     "exported in the retail group's questionnaire format"]}
    env["claude"].drafts = [too_long, BRANDTWERK_DRAFT]
    run(env)
    assert env["claude"].calls.count("write") == 2
    retry = env["claude"].requests[[i for i, c in enumerate(env["claude"].calls) if c == "write"][1]]
    assert "characters (max" in retry["messages"][0]["content"]


def test_layout_feedback_only_for_red() -> None:
    assert pipeline.layout_feedback([{"ok": False, "level": "warning", "detail": "page is full"}]) is None
    assert "57 px" in pipeline.layout_feedback([{"ok": False, "level": "error", "detail": "57 px taller"}])


# --- CLI ----------------------------------------------------------------------------------------

def test_cli_prints_the_result(env, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli.api_client, "make_client", lambda cfg: env["client"])
    monkeypatch.setattr(cli.L, "make_llm", lambda cfg, conn, section: env["llm"])
    monkeypatch.setattr(cli, "setup_logging", lambda folder: PROJECT_ROOT / "output" / "x.log")
    monkeypatch.setattr(pipeline.render, "OUTPUT_DIR", env["folder"])
    code = cli.main(["--transcript", str(PROJECT_ROOT / "data" / "call_transcript.md"),
                     "--company", "brandtwerk-software.de", "--approve"])
    out = capsys.readouterr().out
    assert code == 0 and "== DRAFT ==" in out and "Approve is blocked" in out
    assert "OK   next_step_date: Thursday, 12 March, 10:00" in out


def test_cli_form_exit_code(env, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli.api_client, "make_client", lambda cfg: env["client"])
    monkeypatch.setattr(cli.L, "make_llm", lambda cfg, conn, section: env["llm"])
    monkeypatch.setattr(cli, "setup_logging", lambda folder: PROJECT_ROOT / "output" / "x.log")
    global EXTRACT
    original, EXTRACT = EXTRACT, EXTRACT | {"call_date": None}
    try:
        code = cli.main(["--transcript", str(PROJECT_ROOT / "data" / "call_transcript.md"), "--company", "brandtwerk-software.de"])
    finally:
        EXTRACT = original
    assert code == 2 and "call date" in capsys.readouterr().out


def test_ae_input_from_options() -> None:
    args = cli.parse_args(["--transcript", "t.md", "--call-date", "2026-03-10", "--ae", "Lena Vogt"])
    assert cli.ae_input(args) == {"call_date": "2026-03-10", "ae": "Lena Vogt"}
    assert cli.ae_input(cli.parse_args(["--transcript", "t.md"])) is None
