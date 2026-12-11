"""Tests for the AE review screen (followup/app.py) and pipeline.recheck().

Nothing real is called: the fake Claude and fake vendor from test_followup_pipeline.py answer, and the
files go to a temp folder. Streamlit's AppTest clicks through the real screen, headless.

Rules proved (brief + CLAUDE.md "Task 2 design", step 7):
- the AE's edits are checked again WITHOUT a new draft from the writer; answering a marker unblocks it
- "Keep as question" rewrites a marker in the customer wording (kit JSON style), then Check again
- the screen goes inputs → draft → blocked by markers → approved with an override note (approval.json)
- a missing required field shows the AE form instead of a draft
- an unexpected error shows a plain message, never a stack trace
"""
import datetime as dt

import pytest
from streamlit import delta_generator
from streamlit.testing.v1 import AppTest

from common import api_client
from common import llm as L
from common.config import PROJECT_ROOT, load_config, load_playbook
from followup import app, pipeline, render, write
from tests import test_followup_pipeline as pipeline_tests
from tests.test_followup_extract import make_llm
from tests.test_followup_pipeline import TRANSCRIPT, env, run  # noqa: F401  (env is a fixture)

CFG = load_config()
PLAYBOOK = load_playbook()
APP = str(PROJECT_ROOT / "followup" / "app.py")
WORDS = PLAYBOOK["email"]["en"]


# --- Pure helpers -------------------------------------------------------------------------------

def test_highlight_marks_every_marker() -> None:
    assert app.highlight("Jira [AE to confirm: Jira integration] and [AE to confirm: price range]") == (
        "Jira :orange-background[AE to confirm: Jira integration] and :orange-background[AE to confirm: price range]")
    assert app.highlight("Best,\nLena") == "Best,  \nLena"              # line breaks kept


def test_badge_shows_level() -> None:
    assert app.badge({"name": "email_length", "ok": True, "level": "error", "detail": "119 words"}) == \
        "✅ **email length**: 119 words"
    assert app.badge({"name": "x", "ok": False, "level": "warning", "detail": "full"}).startswith("⚠️")
    assert app.badge({"name": "x", "ok": False, "level": "error", "detail": "bad"}).startswith("❌")


def test_edited_written_rebuilds_the_email_text(env) -> None:
    """The edited To/Subject/body make a new email text in the kit layout; cleared questions are dropped."""
    written = run(env)["written"]
    new = app.edited_written(written, {"to": "Jana Kessler <jana@x.de>, Tobias Wendt <t@x.de>",
                                       "subject": "S", "body": "Hi"}, {"open_questions": ["Q1", " "]}, WORDS)
    assert new["email"]["to"] == ["Jana Kessler <jana@x.de>", "Tobias Wendt <t@x.de>"]
    assert new["email"]["text"] == "To: Jana Kessler <jana@x.de>, Tobias Wendt <t@x.de>\nSubject: S\n\nHi\n"
    assert new["onepager"]["open_questions"] == ["Q1"]
    assert written["email"]["subject"] != "S"                       # the original isn't changed


def test_email_text_matches_the_writer() -> None:
    """The same function builds the text file before and after the AE's edits."""
    assert write.email_text(["A <a@x.de>"], "Sub", "Body", WORDS) == "To: A <a@x.de>\nSubject: Sub\n\nBody\n"


# --- recheck --------------------------------------------------------------------------------------

def test_recheck_after_answering_a_marker(env) -> None:
    """Answering the Jira marker in both outputs leaves 3 markers; the writer isn't called again."""
    state = run(env)
    written = state["written"]
    body = written["email"]["body"].replace("[AE to confirm: Jira integration]", "")
    questions = [q for q in written["onepager"]["open_questions"] if "Jira" not in q]
    edited = app.edited_written(written, {"to": ", ".join(written["email"]["to"]),
                                          "subject": written["email"]["subject"], "body": body},
                                {"open_questions": questions}, WORDS)
    after = pipeline.recheck(state | {"written": edited}, CFG, PLAYBOOK, env["llm"])
    assert after["blocking"][-1].startswith("3 open markers")
    assert env["claude"].calls.count("write") == 1                  # no new draft
    assert "Jira" not in (env["folder"] / "email.txt").read_text().split("Best,")[0].split("check")[0]


# --- The screen, clicked through (AppTest) ----------------------------------------------------------

@pytest.fixture
def screen(env, tmp_path, monkeypatch) -> dict:
    """The app with fake clients (opened inside the screen's thread) and files in a temp folder."""
    test_cfg = CFG | {"db_path": str(tmp_path / "test.sqlite"), "api": CFG["api"] | {"rate_per_second": 1000}}
    real_make_client = api_client.make_client

    def fake_client(cfg, refresh=False):
        client = real_make_client(test_cfg)                         # its own SQLite connection, same file
        client["session"] = env["client"]["session"]
        return client

    monkeypatch.setattr(api_client, "make_client", fake_client)
    monkeypatch.setattr(L, "make_llm", lambda cfg, conn, name: make_llm(env["claude"]) | {"conn": conn})
    monkeypatch.setattr(render, "OUTPUT_DIR", tmp_path / "out")
    # Streamlit prints a one-time "use streamlit run" warning outside a server; finding out how it was
    # started scans every loaded module's source file (minutes here). Mark it as already shown.
    monkeypatch.setattr(delta_generator, "_use_warning_has_been_displayed", True)
    return env


def start(text: str = TRANSCRIPT) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.sidebar.text_area[0].input(text)
    at.sidebar.text_input[0].input("brandtwerk-software.de")
    at.run()                                                        # typing reruns the script (enables the button)
    at.sidebar.button[0].click()
    at.run()
    return at


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def test_screen_draft_blocked_then_approved_with_note(screen, tmp_path) -> None:
    """Inputs → draft (blocked by 4 markers) → Approve without note refused → with note approved."""
    at = start()
    assert not at.exception
    state = at.session_state["state"]
    assert state["stage"] == "draft"
    assert "4 open markers" in at.warning[0].value
    assert any("email length" in m.value for m in at.markdown)

    button(at, "Approve").click()
    at.run()
    assert at.session_state["state"]["stage"] == "draft"
    assert "Approve is blocked" in at.session_state["state"]["message"]

    next(t for t in at.text_input if t.label.startswith("Override")).input("Markers checked with Lena")
    button(at, "Approve").click()
    at.run()
    assert at.session_state["state"]["stage"] == "approved"
    assert (tmp_path / "out" / "brandtwerk-software" / "approved" / "approval.json").exists()
    assert screen["claude"].calls.count("write") == 1               # approving never rewrites


def test_screen_keep_as_question_and_check_again(screen) -> None:
    """Keep the scope marker (one-pager only) as a question, Check again → one marker fewer.

    (The price-range marker is also in the email's promise sentence, so it would still be open.)
    """
    at = start()
    keep = [b for b in at.button if b.label == "Keep as question"]
    scope = next(i for i, t in enumerate(t for t in at.text_input if t.label.startswith("Open question"))
                 if "Scope" in t.value)
    keep[scope].click()
    at.run()
    assert "Scope: locations and prototype protection (Lena)" in [t.value for t in at.text_input]
    button(at, "Check again").click()
    at.run()
    assert at.session_state["state"]["blocking"][-1].startswith("3 open markers")


def test_screen_form_for_a_missing_call_date(screen, monkeypatch) -> None:
    """Claude found no call date → the AE form (no draft); the AE picks the date → the draft."""
    monkeypatch.setattr(pipeline_tests, "EXTRACT", pipeline_tests.EXTRACT | {"call_date": None})
    at = start()
    assert at.session_state["state"]["stage"] == "form" and "call date" in at.info[0].value
    assert "write" not in screen["claude"].calls
    at.date_input[0].set_value(dt.date(2026, 3, 3))
    button(at, "Write the draft").click()
    at.run()
    assert at.session_state["state"]["stage"] == "draft"
    assert screen["claude"].calls.count("extract") == 2             # read again with the AE's date (dates resolve)


def test_screen_plain_error_on_a_crash(screen, monkeypatch) -> None:
    """Something unexpected breaks → a plain message with the log file, never a stack trace."""
    monkeypatch.setattr(pipeline, "run", lambda *a, **k: 1 / 0)
    at = start()
    assert not at.exception
    assert "Something went wrong" in at.error[0].value and "followup_logs" in at.error[0].value


def test_screen_missing_claude_key_says_what_to_fix(screen, monkeypatch) -> None:
    """Found by Dash: with an empty Claude key the AE saw the generic error. Now the message says
    what's wrong and who fixes it (no stack trace, nothing sent)."""
    def no_key(*a, **k):
        raise TypeError('"Could not resolve authentication method. Expected one of api_key, …"')
    monkeypatch.setattr(pipeline, "run", no_key)
    at = start()
    assert not at.exception
    assert "Claude key is missing" in at.error[0].value and "ANTHROPIC_API_KEY" in at.error[0].value
