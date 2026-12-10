"""Tests for followup/write.py: the email and one-pager match the kit format; Claude is never called.

Rules proved (CLAUDE.md "Output must match the kit examples' format exactly", followup_brief.md):
- FORMAT REGRESSION: the kit's own facts (Kleefeld EN, Medivio DE) + the kit's own prose as Claude's
  mocked answer → our code assembles the kit's email and one-pager exactly (subject, greeting,
  headings, bullets, both date formats, markers, sign-off, JSON keys and labels)
- every promise to check is a marker in BOTH outputs; the price range is always an open question
- no promises → email part 4 dropped; no next step → its marker; German greeting never guesses Herr/Frau
- Claude only sees customer-safe facts: no internal item, no Task 1 note, no funding
- a rerun makes 0 calls; "Regenerate" (attempt 1) makes one; missing required fields → no call
"""
import datetime as dt
import json

import pytest

from common.config import PROJECT_ROOT, load_config, load_playbook
from followup import dates, fields, write
from followup.models import Draft, Extraction, OnePager
from tests.test_followup_extract import FakeClient, make_llm
from tests.test_followup_fields import COMPANIES, FIXTURES, brief, resolved

CFG = load_config()
PLAYBOOK = load_playbook()
EXAMPLES = PROJECT_ROOT / "data" / "followup_examples"
KLEEFELD_JSON = json.loads((PROJECT_ROOT / "data" / "onepager_template" / "example_kleefeld_data.json").read_text())

# The kit gives no company data for its two examples: these are read off the examples themselves.
# Medivio's short name is "Medivio" because that's what its example subject line uses.
KIT_COMPANIES = {
    "kleefeld": {"name": "Kleefeld Data GmbH", "short_name": "Kleefeld Data", "city": "Berlin", "employee_count": 42,
                 "industry": "Software", "logo": None, "source": "vendor",
                 "people": [{"name": "Lea Kleefeld", "title": "CTO", "email": "lea@kleefeld.example"},
                            {"name": "Felix Rauch", "title": "IT Manager", "email": "felix@kleefeld.example"}]},
    "medivio": {"name": "Medivio Systems AG", "short_name": "Medivio", "city": "Basel", "employee_count": 230,
                "industry": "Medical Devices", "logo": None, "source": "vendor",
                "people": [{"name": "Thomas Huber", "title": "Leiter IT", "email": "thomas.huber@medivio.example"}]},
}


def kit_case(name: str, today: dt.date) -> tuple:
    """Brief, resolved fields, dates and company for a kit example."""
    kit_brief = Extraction.model_validate_json((FIXTURES / f"extract_{name}.json").read_text())
    company = KIT_COMPANIES[name]
    res = fields.resolve(kit_brief, company, None, CFG)
    return kit_brief, res, dates.run(res, today, PLAYBOOK, CFG), company


def mocked_draft(name: str) -> dict:
    data = json.loads((FIXTURES / f"draft_{name}.json").read_text())
    return {k: v for k, v in data.items() if k != "_comment"}


def write_with(answer: dict, case: tuple, attempt: int = 0, llm: dict | None = None) -> tuple[dict, dict]:
    llm = llm or make_llm(FakeClient(answer))
    return write.run(*case, llm, CFG, PLAYBOOK, attempt=attempt), llm


def kit_email(path) -> tuple[str, str]:
    """(subject, body) of a kit example email, as written in the markdown file."""
    section = path.read_text().split("## Email")[1].split("## One-pager")[0].strip().splitlines()
    subject = section[0].split(":**", 1)[1].strip()               # "**Subject:** Kleefeld Data × …"
    return subject, "\n".join(section[1:]).strip()


# --- Format regression: our assembly == the kit examples --------------------------------------

def test_kleefeld_email_matches_the_kit_exactly() -> None:
    """EN: subject, "Hi Lea, hi Felix,", "What we heard:", long date, promise + marker, "Best,\\nLena"."""
    result, _ = write_with(mocked_draft("kleefeld"), kit_case("kleefeld", dt.date(2026, 3, 11)))
    subject, body = kit_email(EXAMPLES / "example_1_kleefeld_data.md")
    assert result["email"]["subject"] == subject
    assert result["email"]["body"] == body
    assert result["email"]["text"].startswith("To: Lea Kleefeld <lea@kleefeld.example>, Felix Rauch <felix@kleefeld.example>\n"
                                              "Subject: Kleefeld Data × Secfix: summary and next steps\n\n")
    assert result["problems"] == []


def test_kleefeld_onepager_matches_the_kit_json() -> None:
    """Every key of example_kleefeld_data.json, after the AE keeps the price marker as a question."""
    result, _ = write_with(mocked_draft("kleefeld"), kit_case("kleefeld", dt.date(2026, 3, 11)))
    onepager = result["onepager"]
    assert onepager["open_questions"] == ["[AE to confirm: price range]"]         # the draft keeps the marker
    onepager["open_questions"] = [write.keep_as_question(q, "Lena", "en", PLAYBOOK) for q in onepager["open_questions"]]
    expected = KLEEFELD_JSON | {"company_logo": None}                             # no logo file in our case
    assert onepager == OnePager.model_validate(expected).model_dump()


def test_medivio_email_matches_the_kit_exactly() -> None:
    """DE: "Betreff:", "Hallo Herr Huber,", "Was wir mitgenommen haben:", "am Dienstag, 24. März, um 11:00 Uhr",
    "Viele Grüße" without a comma."""
    result, _ = write_with(mocked_draft("medivio"), kit_case("medivio", dt.date(2026, 3, 18)))
    subject, body = kit_email(EXAMPLES / "example_2_medivio_systems.md")
    assert result["email"]["subject"] == subject
    assert result["email"]["body"] == body
    assert "\nBetreff: Medivio × Secfix: Zusammenfassung und nächste Schritte\n" in result["email"]["text"]


def test_medivio_onepager_matches_the_kit() -> None:
    """German labels, title parts, short date, open questions with the price range added."""
    result, _ = write_with(mocked_draft("medivio"), kit_case("medivio", dt.date(2026, 3, 18)))
    onepager = result["onepager"]
    labels = onepager["labels"]
    assert (labels["situation"], labels["why_now"], labels["how"], labels["timeline"], labels["next_steps"],
            labels["open_questions"], labels["by"]) == ("Ihre Ausgangslage", "Warum jetzt", "So kommen Sie ans Ziel",
                                                        "Zeitplan", "Nächste Schritte", "Offene Fragen", "bis")
    assert (onepager["company"], onepager["framework"], onepager["deadline"]) == (
        "Medivio Systems AG", "ISO 27001", "Ende September")
    assert onepager["next_steps"][0] == {"when": "Di, 24. März, 11:00",
                                         "what": "Termin mit der Geschäftsleitung (Jonas schickt die Einladung)"}
    assert onepager["next_steps"][1]["when"] == "Diese Woche"
    # Exactly the example's "Offene Fragen": the promise to check, then the price range nobody promised.
    assert onepager["open_questions"] == ["[AE to confirm: Anbindung eigenes Rechenzentrum]", "[AE to confirm: Preisrahmen]"]
    assert [m["when"] for m in onepager["timeline"]] == ["April", "April–Juli", "August", "September"]
    assert result["problems"] == []


# --- Brandtwerk golden case (with a made-up but valid Claude answer) ------------------------------

BRANDTWERK_DRAFT = {
    "intro": "thanks for the open conversation. Your biggest customer requires TISAX AL2 for the new framework contract, and you need it by the end of June.",
    "heard": ["Your biggest customer requires TISAX AL2 by the end of June.",
              "Security questionnaires take a lot of time; one took Tobias almost two weeks.",
              "Some policies from 2021 exist, but there is no risk register yet."],
    "next_step_text": "demo with your CEO Michael, deeper into the TISAX part",
    "promise_sentence": "As promised, I'll check the Jira integration, send you a price range and look for an automotive customer for a short reference call.",
    "promise_labels": [{"id": "P1", "label": "Jira integration"}, {"id": "P2", "label": "price range"},
                       {"id": "P3", "label": "automotive reference call"}],
    "question_labels": [{"id": "Q1", "label": "Scope: locations and prototype protection"}],
    "situation": "Brandtwerk Software, Ingolstadt, 85 employees, software for vehicle diagnostics and test benches. Some policies from 2021, no risk register.",
    "why_now": "Your biggest customer requires TISAX AL2 for the new framework contract. Your goal: TISAX AL2 by the end of June.",
    "steps": [{"title": "Connect your tools", "text": "Microsoft 365, Azure and Intune are connected, so evidence is collected automatically."},
              {"title": "Start from templates", "text": "TISAX policies as templates, building on your existing policies."},
              {"title": "Expert at your side", "text": "Your Secfix compliance expert runs check-ins every two weeks, so Tobias isn't alone."}],
    "timeline": [{"when": "March", "what": "Kickoff and tool connection"},
                 {"when": "April–May", "what": "Policies, risk assessment, VDA ISA self-assessment"},
                 {"when": "June", "what": "TISAX assessment (AL2) by an audit provider"}],
    "meeting_what": "Demo with your CEO Michael (Lena sends the invite)",
    "promise_items": ["Lena checks the Jira integration", "Lena looks for an automotive reference customer"],
}


def brandtwerk_case() -> tuple:
    res = resolved("brandtwerk")
    return brief("brandtwerk"), res, dates.run(res, dt.date(2026, 3, 4), PLAYBOOK, CFG), COMPANIES["brandtwerk-software.de"]


def test_brandtwerk_email() -> None:
    """To Jana and Tobias (not Michael); Thu 12 March 10:00; the three markers; signed Lena."""
    result, _ = write_with(BRANDTWERK_DRAFT, brandtwerk_case())
    email = result["email"]
    assert email["to"] == ["Jana Kessler <jana.kessler@brandtwerk-software.de>",
                           "Tobias Wendt <tobias.wendt@brandtwerk-software.de>"]
    assert email["subject"] == "Brandtwerk Software × Secfix: summary and next steps"
    assert email["body"].startswith("Hi Jana, hi Tobias,\n\nthanks")
    assert "on Thursday, 12 March, 10:00.\n" in email["body"]
    assert ("reference call. [AE to confirm: Jira integration] [AE to confirm: price range] "
            "[AE to confirm: automotive reference call]\n\nBest,\nLena") in email["body"]


def test_brandtwerk_onepager() -> None:
    """Title parts, main contact Jana (CTO > Head of IT), every promise also under open questions."""
    onepager = write_with(BRANDTWERK_DRAFT, brandtwerk_case())[0]["onepager"]
    assert (onepager["company"], onepager["framework"], onepager["deadline"]) == (
        "Brandtwerk Software GmbH", "TISAX AL2", "end of June")
    assert onepager["contact_first_name"] == "Jana"
    assert onepager["next_steps"][0] == {"when": "Thu, 12 March, 10:00",
                                         "what": "Demo with your CEO Michael (Lena sends the invite)"}
    assert onepager["open_questions"] == [
        "[AE to confirm: Jira integration]", "[AE to confirm: price range]",
        "[AE to confirm: automotive reference call]", "[AE to confirm: Scope: locations and prototype protection]"]


def test_claude_sees_no_internal_items() -> None:
    """The facts hold no budget, € amount, revenue share, competitor, Task 1 score or funding."""
    result, llm = write_with(BRANDTWERK_DRAFT, brandtwerk_case())
    sent = llm["client"].last_args["messages"][0]["content"]
    for item in brief("brandtwerk").internal:
        assert item.quote not in sent
    for word in ("45", "€", "CertiFlow", "budget", "revenue", "third", "6000000", "score"):
        assert word.lower() not in sent.lower(), word


def test_stack_split_for_the_steps() -> None:
    """Only supported tools may be named in the steps; Jira, Entra ID and Confluence are not on the list."""
    facts = write_with(BRANDTWERK_DRAFT, brandtwerk_case())[0]["facts"]
    assert facts["stack_supported"] == ["Microsoft 365", "Azure", "Intune"]
    assert facts["stack_not_supported"] == ["Entra ID", "Jira", "Confluence"]
    assert facts["timeline_frame"]["kickoff_needed_by"] == "2026-03-30" and facts["timeline_frame"]["tight"] is True


# --- Gaps -------------------------------------------------------------------------------

MINIMAL_DRAFT = BRANDTWERK_DRAFT | {
    "next_step_text": None, "promise_sentence": None, "promise_labels": [], "question_labels": [],
    "meeting_what": None, "promise_items": [],
    "timeline": [{"when": "March", "what": "Kickoff"}, {"when": "April–June", "what": "Policies"},
                 {"when": "July", "what": "Audit"}]}


def minimal_case() -> tuple:
    res = resolved("minimal")
    return brief("minimal"), res, dates.run(res, dt.date(2026, 3, 6), PLAYBOOK, CFG), COMPANIES["klarflow.at"]


def test_minimal_call_drops_part_4_and_marks_gaps() -> None:
    """No promises → no promise paragraph; no next step → its marker; price range still asked; deadline marker in the title."""
    result, _ = write_with(MINIMAL_DRAFT, minimal_case())
    body = result["email"]["body"]
    assert "**Next step:** [AE to confirm: next step date and time]\n\nBest,\nMirella" not in body   # signed by the AE
    assert "**Next step:** [AE to confirm: next step date and time]\n\nBest," in body
    onepager = result["onepager"]
    assert onepager["deadline"] == "[AE to confirm: deadline]"
    assert onepager["next_steps"] == [{"when": "[AE to confirm: next step date and time]", "what": "Next step to agree"}]
    assert onepager["open_questions"] == ["[AE to confirm: price range]"]


def test_german_greeting_never_guesses_a_gender() -> None:
    """FeinCore: the call said "Frau Kroker" but never addressed Leni Rosemann formally → full name + a note."""
    line, note = write.greeting([{"name": "Elsa Kroker"}, {"name": "Leni Rosemann"}], ["Frau Kroker"], "de",
                                PLAYBOOK["email"]["de"])
    assert line == "Hallo Frau Kroker, hallo Leni Rosemann,"
    assert "Leni Rosemann" in note


def test_missing_required_fields_make_no_call() -> None:
    """VTT call without a call date: the AE fills the form first; Claude isn't asked."""
    res = resolved("vtt")
    case = (brief("vtt"), res, None, COMPANIES["kesselwave.ch"])
    result, llm = write_with(BRANDTWERK_DRAFT, case)
    assert result["problem"].startswith("Please fill in the missing details first: call date")
    assert llm["client"].parse_calls == 0


# --- Cache, regenerate, failures ------------------------------------------------------------------

def test_rerun_is_cached_and_regenerate_asks_again() -> None:
    first, llm = write_with(BRANDTWERK_DRAFT, brandtwerk_case())
    again, _ = write_with(BRANDTWERK_DRAFT, brandtwerk_case(), llm=llm)
    assert again["cached"] and again["email"] == first["email"] and llm["client"].parse_calls == 1
    write_with(BRANDTWERK_DRAFT, brandtwerk_case(), attempt=1, llm=llm)
    assert llm["client"].parse_calls == 2


def test_invalid_answer_gives_a_plain_message() -> None:
    """Two steps instead of three → rejected, nothing assembled, nothing cached."""
    bad = BRANDTWERK_DRAFT | {"steps": BRANDTWERK_DRAFT["steps"][:2]}
    result, llm = write_with(bad, brandtwerk_case())
    assert result["email"] is None and "wasn't in the expected format" in result["problem"]
    assert llm["conn"].execute("SELECT count(*) FROM api_cache").fetchone()[0] == 0


def test_bad_timeline_labels_are_reported() -> None:
    """A full date or a month after the deadline shows up for the AE."""
    bad = BRANDTWERK_DRAFT | {"timeline": [{"when": "12 March", "what": "Kickoff"}, {"when": "April", "what": "x"},
                                           {"when": "August", "what": "Assessment"}]}
    problems = write_with(bad, brandtwerk_case())[0]["problems"]
    assert "Timeline: '12 March' is not a month or a range of months" in problems
    assert "Timeline: 'August' is after the deadline (June)" in problems


def test_missing_marker_label_falls_back_to_the_call_words() -> None:
    draft = BRANDTWERK_DRAFT | {"promise_labels": BRANDTWERK_DRAFT["promise_labels"][1:]}
    result = write_with(draft, brandtwerk_case())[0]
    assert "[AE to confirm: Check whether Secfix integrates with Jira]" in result["email"]["body"]
    assert "No marker label from Claude for P1: the call's words are used." in result["problems"]


# --- Small helpers -----------------------------------------------------------------------------

@pytest.mark.parametrize("marker, ae, language, expected", [
    ("[AE to confirm: price range]", "Lena", "en", "Price range for your scope (Lena)"),
    ("[AE to confirm: Preisrahmen]", "Jonas", "de", "Preisrahmen für Ihren Scope (Jonas)"),
    ("[AE to confirm: Anbindung eigenes Rechenzentrum]", "Jonas", "de", "Anbindung eigenes Rechenzentrum (Jonas)"),
])
def test_keep_as_question(marker: str, ae: str, language: str, expected: str) -> None:
    assert write.keep_as_question(marker, ae, language, PLAYBOOK) == expected


def test_match_tools_aliases() -> None:
    assert write.match_tools(["M365", "Office 365", "aws", "Jamf"], PLAYBOOK["integrations"]) == (
        ["Microsoft 365", "AWS"], ["Jamf"])


def test_load_instructions_uses_the_example_in_the_call_language() -> None:
    assert "Medivio" in write.load_instructions("de") and "Kleefeld" not in write.load_instructions("de")
    assert "Kleefeld" in write.load_instructions("en")


def test_kit_json_validates_as_onepager() -> None:
    """Our OnePager model accepts the kit's own example JSON unchanged (the contract with render.py)."""
    assert OnePager.model_validate(KLEEFELD_JSON).company_short == "Kleefeld Data"
