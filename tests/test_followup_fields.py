"""Tests for followup/fields.py: every field gets a value + source, and a gap goes to the right level.

Rules proved (CLAUDE.md "Missing data: three levels"):
- required missing → AE form (VTT call: no call date); generic speaker labels → the AE confirms
- important missing → "[AE to confirm: …]" in the call's language (minimal call: deadline, next step)
- optional missing → left out with a note; no AE timeline → playbook + warning
- order: AE input → transcript → our data; transcript beats vendor with "vendor says X"
- never guessed: a first name matches a vendor contact only when it's unique
Inputs: the hand-written briefs (tests/fixtures/extract_*.json, quotes checked in
test_followup_extract.py) and vendor values copied into tests/fixtures/companies.json.
"""
import copy
import json

import pytest
import yaml

from common.config import PROJECT_ROOT, load_config
from followup import fields as F
from followup.models import Extraction

CFG = load_config()
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"
COMPANIES = json.loads((FIXTURES / "companies.json").read_text())
# brief fixture → (company domain, expected-results file)
CASES = {"brandtwerk": ("brandtwerk-software.de", None), "feincore": ("feincore.at", "call_de.yaml"),
         "vtt": ("kesselwave.ch", "call_vtt.yaml"), "speakers": ("netforgesolutions.cloud", "call_speakers.yaml"),
         "minimal": ("klarflow.at", "call_minimal.yaml")}


def brief(name: str) -> Extraction:
    return Extraction.model_validate_json((FIXTURES / f"extract_{name}.json").read_text())


def resolved(name: str, ae_input: dict | None = None, cfg: dict = CFG) -> dict:
    return F.resolve(brief(name), COMPANIES[CASES[name][0]], ae_input, cfg)


def expected(name: str) -> dict:
    return yaml.safe_load((FIXTURES / "expected" / CASES[name][1]).read_text())["expected"]


# --- Golden cases -----------------------------------------------------------------------

def test_brandtwerk_is_complete() -> None:
    """The kit call: nothing for the AE to fill in, recipients with vendor emails, no warnings."""
    result = resolved("brandtwerk")
    fields = result["fields"]
    assert F.required_missing(result) == []
    assert fields["framework"]["value"] == "TISAX AL2" and fields["framework"]["source"] == "T06"
    assert fields["ae"]["value"] == {"name": "Lena Vogt", "email": "lena@secfix.example"}
    assert [(r["name"], r["email"]) for r in fields["recipients"]["value"]] == [
        ("Dr. Jana Kessler", "jana.kessler@brandtwerk-software.de"), ("Tobias Wendt", "tobias.wendt@brandtwerk-software.de")]
    assert fields["employees"]["note"] is None                # 85 said, vendor 85: no conflict
    assert fields["logo"]["status"] == "omitted"              # no logo → company name shown
    assert result["warnings"] == []


def test_feincore_transcript_beats_vendor_with_a_note() -> None:
    """"rund 140" in the call vs vendor 134: the transcript wins, the AE sees the vendor value."""
    fields = resolved("feincore")["fields"]
    assert fields["employees"]["value"] == "rund 140 Leute"
    assert fields["employees"]["note"] == "vendor says 134"
    assert resolved("feincore")["language"] == "de"
    assert [r["name"] for r in fields["recipients"]["value"]] == expected("feincore")["recipients"]


def test_vtt_without_date_needs_the_ae_form() -> None:
    """No date anywhere in the VTT export → call_date is required from the AE (expected yaml)."""
    result = resolved("vtt")
    assert F.required_missing(result) == expected("vtt")["required_missing"]
    assert [r["email"] for r in result["fields"]["recipients"]["value"]] == [
        "amueller@kesselwave.ch", "leigenwillig@kesselwave.ch"]


def test_ae_input_fills_the_gap_and_is_marked_as_ae() -> None:
    """Once the AE enters the call date, nothing is missing and the source says "AE"."""
    result = resolved("vtt", {"call_date": "2026-03-10"})
    assert F.required_missing(result) == []
    assert result["fields"]["call_date"] == {"value": "2026-03-10", "source": "AE", "status": "ok",
                                             "level": "required", "note": None}


def test_generic_speakers_need_confirmation_and_names_come_from_the_vendor() -> None:
    """Speaker 1/2/3: Claude proposes Torben + Irmtrud; the vendor adds last names + emails;
    the AE must confirm before writing."""
    result = resolved("speakers")
    recipients = result["fields"]["recipients"]
    assert [r["name"] for r in recipients["value"]] == expected("speakers")["recipients"]
    assert recipients["status"] == "form" and "who is who" in recipients["note"]
    assert F.required_missing(resolved("speakers", {"speakers_confirmed": True})) == []


def test_minimal_call_gets_markers_omissions_and_warnings() -> None:
    """No deadline / next step → markers; no stack → left out; no AE timeline → playbook; no promises."""
    result = resolved("minimal")
    fields, exp = result["fields"], expected("minimal")
    for field in exp["markers_for"]:
        assert fields[field] == {"value": F.marker(field, "en", CFG), "source": "marker", "status": "marker",
                                 "level": "important", "note": fields[field]["note"]}
    assert fields["deadline"]["value"] == "[AE to confirm: deadline]"
    for field in exp["omitted_with_note"]:
        assert fields[field]["status"] == "omitted" and fields[field]["note"]
    assert fields["timeline"]["source"] == exp["timeline_source"]
    assert F.required_missing(result) == []
    assert len(result["warnings"]) == 2          # no promises, typical timeline (pain + trigger + state = 3 things heard)


# --- Rules one by one ---------------------------------------------------------------------

def test_marker_is_in_the_calls_language() -> None:
    """German call → German words inside the marker (as in the Medivio example)."""
    data = brief("minimal").model_dump(mode="json") | {"language": "de"}
    fields = F.resolve(Extraction.model_validate(data), COMPANIES["klarflow.at"], None, CFG)["fields"]
    assert fields["deadline"]["value"] == "[AE to confirm: Frist]"


def test_levels_come_from_config() -> None:
    """Moving "stack" from optional to important in config.yaml turns its gap into a marker."""
    cfg = copy.deepcopy(CFG)
    cfg["followup"]["fields"]["optional"].remove("stack")
    cfg["followup"]["fields"]["important"].append("stack")
    assert resolved("minimal", cfg=cfg)["fields"]["stack"]["value"] == "[AE to confirm: stack]"


def test_unknown_ae_goes_to_the_form() -> None:
    """An AE not in the directory has no email → the AE picks themselves; their pick adds the email."""
    data = brief("brandtwerk").model_dump(mode="json")
    data["ae"]["name"] = "Max Muster"
    result = F.resolve(Extraction.model_validate(data), COMPANIES["brandtwerk-software.de"], None, CFG)
    assert F.required_missing(result) == ["ae"] and "Max Muster" in result["fields"]["ae"]["note"]
    fixed = F.resolve(Extraction.model_validate(data), COMPANIES["brandtwerk-software.de"], {"ae": "Jonas Hartmann"}, CFG)
    assert fixed["fields"]["ae"]["value"] == {"name": "Jonas Hartmann", "email": "jonas@secfix.example"}


def test_recipient_without_email_goes_to_the_form() -> None:
    """No vendor email for an attendee → the AE adds it (we never guess an address)."""
    company = copy.deepcopy(COMPANIES["brandtwerk-software.de"])
    company["people"] = [p for p in company["people"] if p["name"] != "Tobias Wendt"]
    result = F.resolve(brief("brandtwerk"), company, None, CFG)
    assert F.required_missing(result) == ["recipients"]
    assert "Tobias Wendt" in result["fields"]["recipients"]["note"]


def test_no_company_yet_uses_the_transcript_only() -> None:
    """Before the AE picks a company: transcript values still work, recipients wait for emails."""
    fields = F.resolve(brief("brandtwerk"), None, None, CFG)["fields"]
    assert fields["employees"]["value"] == "around 85 people" and fields["location"]["value"] == "Ingolstadt"
    assert fields["recipients"]["status"] == "form"


def test_vendor_fills_what_the_call_didnt_say() -> None:
    """The call never gave a location or headcount → the vendor's value, labelled as vendor data."""
    data = brief("brandtwerk").model_dump(mode="json") | {"location": None, "employees": None}
    fields = F.resolve(Extraction.model_validate(data), COMPANIES["brandtwerk-software.de"], None, CFG)["fields"]
    assert (fields["location"]["value"], fields["location"]["source"]) == ("Ingolstadt", "task1.city")
    assert (fields["employees"]["value"], fields["employees"]["source"]) == (85, "task1.employee_count")


@pytest.mark.parametrize("name, people, expected_name", [
    ("Dr. Jana Kessler", [{"name": "Jana Kessler"}], "Jana Kessler"),          # title stripped
    ("Augusta Mueller", [{"name": "Augusta Müller"}], "Augusta Müller"),       # umlaut spelling
    ("Torben", [{"name": "Torben Jähn"}, {"name": "Nadin Stoll"}], "Torben Jähn"),   # unique first name
    ("Anna", [{"name": "Anna Berg"}, {"name": "Anna Koch"}], None),             # two Annas: no guess
    ("Paul Weber", [{"name": "Jana Kessler"}], None),
])
def test_match_person(name: str, people: list[dict], expected_name: str | None) -> None:
    found = F.match_person(name, people)
    assert (found["name"] if found else None) == expected_name


def test_data_used_rows() -> None:
    """The app's panel: one row per field with a readable value and its source."""
    rows = {row["field"]: row for row in F.data_used_rows(resolved("brandtwerk"))}
    assert rows["deadline"]["value"] == "by the end of June (2026-06-30)" and rows["deadline"]["source"] == "T06"
    assert rows["recipients"]["value"].startswith("Dr. Jana Kessler <jana.kessler@")
    assert rows["timeline"]["status"] == "ok"
