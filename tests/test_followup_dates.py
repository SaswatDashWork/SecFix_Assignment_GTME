"""Tests for followup/dates.py: Claude's dates are verified, written like the kit, and framed.

Rules proved (CLAUDE.md "dates.py (code, verify + format only)", "Two date formats per language"):
- the trap: "next Thursday … the 12th" said on Tue 3 March is 12 March; 5 March fails
- a date on or before the call fails; weekday, day, month, quarter, KW, year and time are checked
- German phrases: "Dienstag, den 17., um 10 Uhr", "Ende September", "KW 14"
- formats: EN "Wednesday, 18 March, 15:00" / "Wed, 18 March, 15:00";
           DE "Dienstag, 24. März, um 11:00 Uhr" / "Di, 24. März, 11:00" (kit examples)
- timeline: "kickoff needed by" only from the AE's own duration; playbook fallback otherwise;
  labels are months or ranges, in order, ending by the deadline (both kit timelines pass)
- an unverifiable date becomes "[AE to confirm: …]"
"""
import datetime as dt

import pytest

from common.config import load_config, load_playbook
from followup import dates as D
from tests.test_followup_fields import resolved

CFG = load_config()
PLAYBOOK = load_playbook()
TUE_3_MARCH = dt.date(2026, 3, 3)


def when(date: str, phrase: str, quote: str = "", time: str | None = None) -> dict:
    return {"phrase": phrase, "date": date, "time": time, "turn": "T01", "quote": quote}


# --- verify_date ---------------------------------------------------------------------------

def test_brandtwerk_trap_12th_passes_5th_fails() -> None:
    """"next Thursday … Thursday the 12th" on Tue 3 March: 12 March, never 5 March."""
    phrase, quote = "next Thursday … Thursday the 12th, ten o'clock", "Thursday the 12th, ten o'clock works for me"
    assert D.verify_date(when("2026-03-12", phrase, quote, "10:00"), TUE_3_MARCH) == []
    problems = D.verify_date(when("2026-03-05", phrase, quote, "10:00"), TUE_3_MARCH)
    assert problems == ["the words say day 12, but 2026-03-05 is day 5"]


@pytest.mark.parametrize("value, problem", [
    (when("2026-03-11", "Thursday"), "is a Wednesday"),                 # wrong weekday
    (when("2026-03-02", "Monday"), "not after the call"),               # before the call
    (when("2026-03-03", "today"), "not after the call"),                # same day
    (when("2026-07-31", "end of June"), "month [6]"),                   # wrong month
    (when("2026-06-30", "end of Q3"), "Q3"),                            # wrong quarter
    (when("2026-04-06", "KW 14"), "week [14]"),                         # KW 15, not 14
    (when("2027-06-30", "June 2026"), "[2026]"),                        # wrong year
    (when("2026-03-12", "Thursday at 2 pm", time="10:00"), "14:00"),    # wrong time
    (when(None, "sometime soon"), "no date"),                           # Claude found no date
])
def test_verify_date_catches(value: dict, problem: str) -> None:
    """Each calendar check fails on a date that contradicts its own words."""
    problems = D.verify_date(value, TUE_3_MARCH)
    assert any(problem in p for p in problems), problems


@pytest.mark.parametrize("value, after", [
    (when("2026-03-17", "nächsten Dienstag … Dienstag, den 17., um 10 Uhr",
          "Dienstag, den 17., um 10 Uhr passt bei mir", "10:00"), dt.date(2026, 3, 11)),
    (when("2026-09-30", "bis Ende September", "und zwar bis Ende September"), dt.date(2026, 3, 11)),
    (when("2026-03-30", "in KW 14", "Wenn wir in KW 14 starten"), dt.date(2026, 3, 11)),
    (when("2026-09-30", "by the end of Q3"), TUE_3_MARCH),
    (when("2026-06-30", "by the end of June"), TUE_3_MARCH),
    (when("2026-03-18", "Wednesday the 18th at 15:00", time="15:00"), TUE_3_MARCH),
    (when("2026-03-12", "March 12"), TUE_3_MARCH),
])
def test_verify_date_accepts_correct_dates(value: dict, after: dt.date) -> None:
    """Correct English and German dates pass; "30.000 €"-style numbers aren't days."""
    assert D.verify_date(value, after) == []


def test_money_and_decimal_are_not_day_numbers() -> None:
    """"30.000 €" and "10.30" mustn't be read as "the 30th"."""
    assert D.day_numbers("rund 30.000 € und 10.30 Uhr") == set()


# --- formats -------------------------------------------------------------------------------

def test_kit_formats_english() -> None:
    """Kleefeld example: email "Wednesday, 18 March, 15:00", one-pager "Wed, 18 March, 15:00"."""
    day = dt.date(2026, 3, 18)
    assert D.format_long(day, "15:00", "en") == "Wednesday, 18 March, 15:00"
    assert D.format_short(day, "15:00", "en") == "Wed, 18 March, 15:00"


def test_kit_formats_german() -> None:
    """Medivio example: email "Dienstag, 24. März, um 11:00 Uhr", one-pager "Di, 24. März, 11:00"."""
    day = dt.date(2026, 3, 24)
    assert D.format_long(day, "11:00", "de") == "Dienstag, 24. März, um 11:00 Uhr"
    assert D.format_short(day, "11:00", "de") == "Di, 24. März, 11:00"
    assert D.format_long(day, None, "de") == "Dienstag, 24. März"


# --- timeline frame + labels -------------------------------------------------------------------

def test_add_months_keeps_month_end() -> None:
    assert D.add_months(dt.date(2026, 6, 30), -4) == dt.date(2026, 2, 28)
    assert D.add_months(dt.date(2026, 11, 15), 3) == dt.date(2027, 2, 15)


@pytest.mark.parametrize("label, months", [
    ("March", (3, 3)), ("April–June", (4, 6)), ("April–Juli", (4, 7)), ("End of Q3", (9, 9)),
    ("Ende September", (9, 9)), ("Mitte April", (4, 4)), ("18 March", None), ("Next week", None)])
def test_label_months(label: str, months: tuple | None) -> None:
    """Months, ranges and quarters are labels; full dates and vague words aren't."""
    assert D.label_months(label) == months


def test_kit_timelines_pass_the_label_check() -> None:
    """Both kit timelines (Kleefeld EN, Medivio DE) pass, so the check matches the kit style."""
    kleefeld = D.timeline_frame(dt.date(2026, 3, 4), {"date": "2026-09-30", "phrase": "end of Q3"}, [], [3, 4], "en")
    items = [{"when": w} for w in ["March", "April–June", "July", "End of Q3"]]
    assert D.check_timeline_labels(items, kleefeld) == []
    medivio = D.timeline_frame(dt.date(2026, 3, 18), {"date": "2026-09-30", "phrase": "September"}, [], [3, 4], "de")
    items = [{"when": w} for w in ["April", "April–Juli", "August", "September"]]
    assert D.check_timeline_labels(items, medivio) == []


def test_timeline_labels_failures() -> None:
    """Out of order, past the deadline, a full date and too few items are all reported."""
    frame = D.timeline_frame(dt.date(2026, 3, 4), {"date": "2026-06-30", "phrase": "end of June"}, [], [3, 4], "en")
    problems = D.check_timeline_labels([{"when": "July"}, {"when": "March"}, {"when": "12 May"}], frame)
    assert "'July' is after the deadline (June)" in problems
    assert "'March' comes before 'July'" in problems
    assert "'12 May' is not a month or a range of months" in problems
    assert "the timeline has 2 items (3–5 expected)" in D.check_timeline_labels([{"when": "March"}] * 2, frame)


# --- run() on the fixture calls ------------------------------------------------------------------

def test_brandtwerk_run() -> None:
    """Golden case: Thu 12 March 10:00, deadline June, kickoff needed by 30 March, tight."""
    result = D.run(resolved("brandtwerk"), dt.date(2026, 3, 4), PLAYBOOK, CFG)
    assert result["next_step"]["long"] == "Thursday, 12 March, 10:00"
    assert result["next_step"]["short"] == "Thu, 12 March, 10:00"
    assert result["deadline"]["date"] == dt.date(2026, 6, 30)
    frame = result["frame"]
    assert frame["prep_months"] == (3, 4) and frame["prep_source"] == "T23"
    assert frame["kickoff_needed_by"] == dt.date(2026, 3, 30)
    assert frame["deadline_label"] == "June" and frame["tight"] is True


def test_feincore_run_german() -> None:
    """German call: Dienstag 17. März, KW 14 kickoff (30 March), 4–5 months, Ende September."""
    result = D.run(resolved("feincore"), dt.date(2026, 3, 12), PLAYBOOK, CFG)
    assert result["next_step"]["long"] == "Dienstag, 17. März, um 10:00 Uhr"
    assert result["next_step"]["short"] == "Di, 17. März, 10:00"
    frame = result["frame"]
    assert frame["kickoff"] == dt.date(2026, 3, 30) and frame["kickoff_source"] == "T20"
    assert frame["ready_latest"] == dt.date(2026, 8, 30)
    assert frame["deadline_label"] == "September" and frame["tight"] is False


def test_minimal_run_uses_markers_and_playbook() -> None:
    """No next step, no deadline, no AE duration: markers + playbook months, no "kickoff needed by"."""
    result = D.run(resolved("minimal"), dt.date(2026, 3, 6), PLAYBOOK, CFG)
    assert result["next_step"]["status"] == "marker"
    assert result["next_step"]["long"].startswith("[AE to confirm:")
    assert result["deadline"]["status"] == "marker"
    frame = result["frame"]
    assert frame["prep_source"] == "playbook"
    assert frame["prep_months"] == tuple(PLAYBOOK["frameworks"]["ISO 27001"]["typical_prep_months"])
    assert frame["kickoff_needed_by"] is None and frame["deadline"] is None


def test_wrong_next_step_date_becomes_marker() -> None:
    """If Claude had picked 5 March for "Thursday the 12th", the AE gets a marker, not a wrong date."""
    res = resolved("brandtwerk")
    res["fields"]["next_step"]["value"]["when"]["date"] = "2026-03-05"
    result = D.run(res, dt.date(2026, 3, 4), PLAYBOOK, CFG)
    assert result["next_step"]["status"] == "marker"
    assert result["next_step"]["long"] == "[AE to confirm: next step date and time]"
    assert result["next_step"]["problems"] == ["the words say day 12, but 2026-03-05 is day 5"]
