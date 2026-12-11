"""Tests for followup/checks.py: one passing and one failing case per check; Claude is never called.

Rules proved (CLAUDE.md "Task 2 checks", followup_brief.md "Rules"):
- a good Brandtwerk draft (EN) and a good FeinCore draft (DE) pass every check
- each check fails on a draft broken in exactly that way: a quote not in the call, an invented
  number, internal items (EN + DE money, revenue share, budget, competitor, customer, our notes),
  a misspelled framework, an unsupported tool in the steps, a stranger named, >150 words, a
  missing email part, a missing recipient email, a one-pager section too long, a promise not
  marked in both outputs, a wrong next-step date, the wrong language
- Approve is blocked by red checks and by open markers
- the optional Claude leak review: findings → warning; cached rerun; no internal items → no call
"""
import copy
import datetime as dt
import re

import pytest

from common.config import PROJECT_ROOT, load_config, load_playbook
from followup import checks, dates, transcript, write
from tests.test_followup_extract import FakeClient, make_llm
from tests.test_followup_fields import COMPANIES, brief, resolved
from tests.test_followup_write import BRANDTWERK_DRAFT

CFG = load_config()
PLAYBOOK = load_playbook()

FEINCORE_DRAFT = {
    "intro": "vielen Dank für das offene Gespräch. Ihr größter Kunde verlangt ISO 27001 für die Vertragsverlängerung, und Sie möchten das Zertifikat bis Ende September.",
    "heard": ["Fast jede Woche kommen Sicherheitsfragebögen von Interessenten.",
              "Neben Laptop-Support und Benutzerverwaltung bleibt der IT-Leitung kaum Zeit dafür.",
              "Es gibt einige Richtlinien in Google Docs, aber noch kein ISMS und keine Risikoanalyse."],
    "next_step_text": "Plattform-Demo für Ihren Geschäftsführer",
    "promise_sentence": "Wie besprochen kläre ich, ob wir Personio anbinden können, und schicke Ihnen einen Preisrahmen.",
    "promise_labels": [{"id": "P1", "label": "Anbindung Personio"}, {"id": "P2", "label": "Preisrahmen"}],
    "question_labels": [{"id": "Q1", "label": "Büro München im Scope"}],
    "situation": "FeinCore, Innsbruck, 140 Mitarbeitende, SaaS-Plattform für die digitale Rechnungsverarbeitung im Mittelstand. Einige Richtlinien, kein ISMS.",
    "why_now": "Ihr größter Kunde verlangt ISO 27001 für die Vertragsverlängerung. Ihr Ziel: ISO 27001-Zertifikat bis Ende September.",
    "steps": [{"title": "Tools anbinden", "text": "Google Workspace, AWS und GitHub anbinden, damit Nachweise automatisch gesammelt werden."},
              {"title": "Mit Vorlagen starten", "text": "ISO 27001-Vorlagen, angepasst an Ihre vorhandenen Richtlinien."},
              {"title": "Experte an Ihrer Seite", "text": "Ein fester Compliance-Experte von Secfix begleitet Ihre IT-Leitung alle zwei Wochen."}],
    "timeline": [{"when": "März", "what": "Kickoff in KW 14 und Anbindung der Tools"},
                 {"when": "April–Juli", "what": "ISMS aufbauen, Risikoanalyse, Maßnahmen"},
                 {"when": "August", "what": "Internes Audit"},
                 {"when": "September", "what": "Zertifizierungsaudit durch eine externe Zertifizierungsstelle"}],
    "meeting_what": "Plattform-Demo für Ihren Geschäftsführer (Jonas schickt die Einladung)",
    "promise_items": ["Jonas klärt die Personio-Anbindung"],
}
CASES = {  # name → (transcript, company domain, today, Claude's mocked draft)
    "brandtwerk": (PROJECT_ROOT / "data" / "call_transcript.md", "brandtwerk-software.de", dt.date(2026, 3, 4), BRANDTWERK_DRAFT),
    "feincore": (PROJECT_ROOT / "tests" / "fixtures" / "call_de.md", "feincore.at", dt.date(2026, 3, 12), FEINCORE_DRAFT),
}


def case(name: str = "brandtwerk") -> dict:
    """Everything checks.run() needs for one call, freshly built (tests may change it)."""
    path, domain, today, draft = CASES[name]
    res = resolved(name)
    dated = dates.run(res, today, PLAYBOOK, CFG)
    company = copy.deepcopy(COMPANIES[domain])
    written = write.run(brief(name), res, dated, company, make_llm(FakeClient(draft)), CFG, PLAYBOOK)
    return {"written": written, "brief": brief(name), "tr": transcript.run(path.read_text(), CFG),
            "resolved": res, "dated": dated, "company": company, "task1": None}


def run_checks(c: dict, llm: dict | None = None) -> dict[str, dict]:
    found = checks.run(c["written"], c["brief"], c["tr"], c["resolved"], c["dated"], c["company"], c["task1"],
                       CFG, PLAYBOOK, llm)
    return {check["name"]: check for check in found}


def failing(c: dict) -> dict[str, str]:
    return {name: check["detail"] for name, check in run_checks(c).items() if not check["ok"]}


# --- The good drafts pass -------------------------------------------------------------------

@pytest.mark.parametrize("name", ["brandtwerk", "feincore"])
def test_good_drafts_pass_every_check(name: str) -> None:
    """Golden cases, EN and DE: every check is green (only the markers block Approve)."""
    c = case(name)
    assert failing(c) == {}
    reasons = checks.blocking(list(run_checks(c).values()), c["written"])
    assert len(reasons) == 1 and reasons[0].startswith("4 open markers" if name == "brandtwerk" else "3 open markers")


# --- One failing case per check -------------------------------------------------------------------

def test_quote_not_in_the_call() -> None:
    c = case()
    c["brief"].pains[0].quote = "we love writing questionnaires"
    assert "not in the transcript" in failing(c)["facts_quote_the_call"]


def test_quote_in_another_turn_is_a_warning() -> None:
    c = case()
    c["brief"].pains[0].turn = "T02"
    found = run_checks(c)["quotes_in_cited_turn"]
    assert not found["ok"] and found["level"] == "warning" and "not T02" in found["detail"]


def test_a_duration_said_in_words_may_be_written_as_digits() -> None:
    """The AE said "three to four months" (German call: "drei bis vier Monaten"); the writer wrote
    "3–4 months". Claude read it as min 3 / max 4 months, so the digits are from the call. Found in
    the final check on the German plain-text call. A different number still fails."""
    c = case()
    # Durations no other fact contains (the Brandtwerk facts already have a 3 and a 4 elsewhere).
    for t in c["brief"].timeline_statements:
        t.min_months, t.max_months = 5.0, 8.0
    c["written"]["onepager"]["timeline"][1]["what"] += " (5–8 months from kickoff)"
    assert "numbers_from_the_call" not in failing(c)
    c["written"]["onepager"]["timeline"][1]["what"] += " (17 months)"
    assert failing(c)["numbers_from_the_call"] == "17 isn't in the call or our data"


def test_invented_number() -> None:
    """The call and vendor say 85; "90 employees" is made up."""
    c = case()
    c["written"]["onepager"]["situation"] = c["written"]["onepager"]["situation"].replace("85", "90")
    assert failing(c)["numbers_from_the_call"] == "90 isn't in the call or our data"


@pytest.mark.parametrize("name, text, group", [
    ("brandtwerk", "Your budget is approved for this year.", "budget"),
    ("brandtwerk", "Faster than a consultancy.", "other offers"),
    ("brandtwerk", "The contract is about a third of your revenue.", "revenue"),
    ("brandtwerk", "Cheaper than 45k.", "money"),
    ("brandtwerk", "Unlike CertiFlow, we know TISAX.", "competitor name: certiflow"),
    ("brandtwerk", "Like Autodata GmbH, you need it.", "customer name: autodata"),
    ("brandtwerk", "You were a hot lead.", "our notes"),
    ("feincore", "Der Kunde steht für knapp 40 Prozent Ihres Umsatzes.", "revenue"),
    ("feincore", "Ihr Budget von 30.000 € ist freigegeben.", "money"),
    ("feincore", "Anders als bei Komplio.", "competitor name: komplio"),
    ("feincore", "Günstiger als 38 Tsd. Euro.", "money"),
])
def test_internal_items_are_caught(name: str, text: str, group: str) -> None:
    """The kit's internal bait (EN) and the German fixture's bait (DE), each caught by code."""
    c = case(name)
    c["written"]["onepager"]["why_now"] += " " + text
    assert group in failing(c)["nothing_internal"]


def test_task1_csv_note_is_caught() -> None:
    c = case()
    c["task1"] = {"csv_notes": "call back Q1"}
    c["written"]["email"]["body"] = c["written"]["email"]["body"].replace("Best,", "Call back Q1.\n\nBest,")
    assert "call back" in failing(c)["nothing_internal"]


@pytest.mark.parametrize("wrong", ["TISAX level 2", "ISO27001", "SOC2", "TISAX AL 2", "iso 27001"])
def test_framework_spelling(wrong: str) -> None:
    c = case()
    c["written"]["onepager"]["why_now"] += f" Also {wrong}."
    assert wrong in failing(c)["framework_spelling"]


def test_unsupported_tool_in_steps() -> None:
    """Jira was only promised to be checked: the steps can't name it."""
    c = case()
    c["written"]["onepager"]["steps"][0]["text"] = "Microsoft 365 and Jira are connected."
    assert failing(c)["steps_name_supported_tools"].startswith("Jira isn't a supported integration")


def test_stranger_named() -> None:
    """A vendor contact who wasn't in the call mustn't show up in the text."""
    c = case()
    c["company"]["people"].append({"name": "Dieter Mühle", "title": "Head of Operations", "email": None})
    c["written"]["onepager"]["steps"][2]["text"] = "Dieter joins the check-ins."
    assert failing(c)["only_people_from_the_call"] == "Dieter Mühle wasn't in the call"


def test_email_too_long() -> None:
    c = case()
    c["written"]["email"]["body"] = c["written"]["email"]["body"].replace("What we heard:", "What we heard:\n- " + "word " * 60)
    assert "max 150" in failing(c)["email_length"]


@pytest.mark.parametrize("old, new, message", [
    ("Hi Jana, hi Tobias,", "Dear all", "greeting"),
    ("Best,\nLena", "Cheers", "sign-off"),
    ("What we heard:", "Notes:", "heading missing"),
    ("**Next step:**", "Then:", "line missing"),
    (" [AE to confirm: price range]", "", "3 promises to check, but 2 markers"),
])
def test_email_parts(old: str, new: str, message: str) -> None:
    c = case()
    c["written"]["email"]["body"] = c["written"]["email"]["body"].replace(old, new)
    assert message in failing(c)["email_parts"]


def test_recipient_without_email() -> None:
    c = case()
    c["resolved"]["fields"]["recipients"]["value"][1]["email"] = None
    assert failing(c)["email_to_everyone_on_the_call"] == "no email address for Tobias Wendt"


def test_onepager_section_and_length() -> None:
    c = case()
    page = c["written"]["onepager"]
    page["situation"] = page["situation"] * 3
    page["deadline"] = "by end of June"
    found = failing(c)
    assert "situation has" in found["onepager_lengths"] and "(max 190)" in found["onepager_lengths"]
    assert "starts with by/bis" in found["onepager_sections"]


def test_promise_missing_from_one_output() -> None:
    c = case()
    c["written"]["onepager"]["open_questions"].remove("[AE to confirm: Jira integration]")
    assert "Jira integration]' is in the email but not under open questions" in failing(c)["promises_marked_in_both"]


def test_promise_answered_at_review_is_only_a_warning() -> None:
    """After the AE's edits a missing promise marker was answered on purpose: yellow, not red."""
    c = case()
    c["written"]["onepager"]["open_questions"].remove("[AE to confirm: Jira integration]")
    found = checks.check_promises(c["written"], c["brief"], reviewed=True)
    assert not found["ok"] and found["level"] == "warning" and found["detail"].startswith("after your edits")


def test_a_date_the_ae_confirmed_counts_as_a_source() -> None:
    """A call with no date: the AE types it in the form, and Claude cites it as the quote. That's a
    real source (the AE), not an invented fact; an unconfirmed quote still fails."""
    c = case()
    b = c["brief"].model_copy(update={"call_date": c["brief"].call_date.model_copy(update={"quote": "2026-03-10"})})
    assert not {x["name"]: x for x in checks.check_quotes(b, c["tr"])}["facts_quote_the_call"]["ok"]
    found = {x["name"]: x for x in checks.check_quotes(b, c["tr"], confirmed=["2026-03-10"])}
    assert found["facts_quote_the_call"]["ok"]


def test_email_markers_answered_at_review_pass_the_parts_check() -> None:
    """The AE removed the email's promise markers (answered): the 5-parts check must not block Approve.
    Before review the same email fails it (the draft must mark every promise)."""
    c = case()
    c["written"]["email"]["body"] = re.sub(r"\s*\[AE to confirm: [^\]]*\]", "", c["written"]["email"]["body"])
    args = (c["written"], c["brief"], c["resolved"], PLAYBOOK)
    parts = {x["name"]: x for x in checks.check_email(*args, reviewed=True)}["email_parts"]
    assert parts["ok"]
    assert not {x["name"]: x for x in checks.check_email(*args)}["email_parts"]["ok"]


def test_next_step_dates_differ() -> None:
    c = case()
    c["written"]["onepager"]["next_steps"][0]["when"] = "Thu, 5 March, 10:00"
    assert failing(c)["next_step_date"] == "one-pager doesn't show 'Thu, 12 March, 10:00'"


def test_unverified_next_step_date() -> None:
    c = case()
    c["dated"]["next_step"].update(status="marker", problems=["the words say day 12, but 2026-03-05 is day 5"])
    assert "couldn't be verified" in failing(c)["next_step_date"]


def test_wrong_language() -> None:
    """An English call with a German email."""
    c = case()
    c["written"]["email"]["body"] = case("feincore")["written"]["email"]["body"]
    assert "the email isn't in en" in failing(c)["language"]


def test_detect_language() -> None:
    assert checks.detect_language("Wir haben die Frist bis Ende Juni und das ist knapp.") == "de"
    assert checks.detect_language("We have the deadline by the end of June and it is tight.") == "en"


def test_quote_found_allows_ellipsis_and_typography() -> None:
    assert checks.quote_found("next Thursday … the 12th", "**Lena:** How about next Thursday? Jana: Yes, the 12th")
    assert checks.quote_found("we’re based", "We're  based in Ingolstadt")
    assert not checks.quote_found("we're based in Munich", "We're based in Ingolstadt")


# --- Approve gate -----------------------------------------------------------------------------

def test_open_markers_and_blocking() -> None:
    c = case()
    found = list(run_checks(c).values())
    assert checks.open_markers(c["written"])[0] == "[AE to confirm: Jira integration]"
    c["written"]["onepager"]["situation"] += " 999 staff."
    assert any(r.startswith("numbers_from_the_call") for r in checks.blocking(list(run_checks(c).values()), c["written"]))
    # Warnings never block.
    assert all(not r.startswith("quotes_in_cited_turn") for r in checks.blocking(found, c["written"]))


# --- Optional Claude leak review --------------------------------------------------------------

def test_leak_review_finding_is_a_warning_and_cached() -> None:
    """Claude spots a reworded leak → warning (not blocking); the same draft again → 0 calls."""
    c = case()
    llm = make_llm(FakeClient({"findings": [{"text": "a big share of your business", "internal": "revenue share",
                                             "why": "hints at a third of revenue"}]}))
    found = run_checks(c, llm)["leak_review"]
    assert not found["ok"] and found["level"] == "warning" and "a big share" in found["detail"]
    run_checks(c, llm)
    assert llm["client"].parse_calls == 1
    assert all(not r.startswith("leak_review") for r in checks.blocking([found], c["written"]))


def test_leak_review_that_cannot_run_is_only_a_warning(monkeypatch) -> None:
    """Found by Dash in the app: with no usable Claude key, the optional leak review raised before any
    request, and Approve failed with "Something went wrong". An optional review must never block:
    it becomes a yellow "didn't run" warning, and the code checks still decide."""
    c = case()
    def no_key(*args, **kwargs):
        raise TypeError("Could not resolve authentication method")
    monkeypatch.setattr(checks, "ask_claude", no_key)
    found = run_checks(c, make_llm(FakeClient({"findings": []})))["leak_review"]
    assert not found["ok"] and found["level"] == "warning" and "didn't run" in found["detail"]


def test_an_empty_key_in_the_terminal_does_not_hide_the_one_in_env(tmp_path, monkeypatch) -> None:
    """Found by Dash: the app was started from a terminal where ANTHROPIC_API_KEY was set but EMPTY;
    load_dotenv never replaces an existing variable, so the key in .env was ignored."""
    from common import llm as L
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-test-only\n")
    monkeypatch.setattr(L, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    L.make_llm(CFG, None, "followup_llm")
    import os
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-ant-test-only"


def test_leak_review_without_internal_items_makes_no_call() -> None:
    c = case()
    c["brief"].internal = []
    llm = make_llm(FakeClient({"findings": []}))
    assert run_checks(c, llm)["leak_review"]["ok"] and llm["client"].parse_calls == 0


def test_leak_review_failure_is_only_a_warning() -> None:
    c = case()
    found = run_checks(c, make_llm(FakeClient(None)))["leak_review"]       # Claude answers without JSON
    assert found["level"] == "warning" and "didn't run" in found["detail"]
