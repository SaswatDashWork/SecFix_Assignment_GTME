"""Task 2, step 4, dates: verify Claude's dates, write them in the kit's formats, frame the timeline.

Claude resolves each date phrase ("next Thursday … the 12th") to a real date in the brief.
This file never trusts that: every date is checked against the words it came from and a
calendar (weekday, day number, month, quarter, ISO week, year, time, and "after the call").
A date that fails becomes "[AE to confirm: …]", so a wrong date can't reach the customer.
The classic trap it catches: "next Thursday" said on Tue 3 March is NOT 5 March when Jana
adds "Thursday the 12th".

It also writes dates exactly like the kit examples and computes the timeline frame
(kickoff, preparation window, "kickoff needed by", deadline) that the writer lays the
3–5 milestones on; check_timeline_labels() then verifies the writer's month labels.

Pipeline:  extract → fields → THIS (dates) → company → write → checks → render

Input: the resolved fields from fields.resolve(), "today", the playbook.
Output: {"call_date", "today", "next_step": {date, time, long, short, status, problems},
         "deadline": {date, label, status, problems}, "frame": {...} | None}

Rules implemented: CLAUDE.md "dates.py (code, verify + format only)", "Two date formats per
language" (email long: "Wednesday, 18 March, 15:00" / "Dienstag, 24. März, um 11:00 Uhr";
one-pager short: "Wed, 18 March, 15:00" / "Di, 24. März, 11:00"), "timeline `when`: months or
ranges, never full dates", "Add 'kickoff needed by' only when it follows from the AE's statements".

LIVE CHANGES:
    Date wording / format        → WEEKDAYS, MONTHS, format_long(), format_short().
    Typical durations            → playbook.yaml `frameworks.<name>.typical_prep_months`.
    A new date pattern to check  → a regex below + a line in verify_date().
"""
import calendar
import datetime as dt
import math
import re

from followup.fields import marker

WEEKDAYS = {"en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
            "de": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]}
WEEKDAYS_SHORT = {"en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                  "de": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]}
MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August",
                 "September", "October", "November", "December"],
          "de": ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
                 "September", "Oktober", "November", "Dezember"]}
# Every spelling of a month we accept → its number ("Maerz" is how März is typed without umlauts).
MONTH_NUMBER = {name: i + 1 for names in MONTHS.values() for i, name in enumerate(names)} | {"Maerz": 3}
WEEKDAY_NUMBER = {name.lower(): i for names in WEEKDAYS.values() for i, name in enumerate(names)}

# --- Patterns used to check a date against its words (each with an example match) ------
MONTH_WORDS = "|".join(sorted(MONTH_NUMBER, key=len, reverse=True))
# Month names are matched case-sensitively, so the verb "may" or "march" isn't a month.
MONTH_RE = re.compile(rf"\b({MONTH_WORDS})\b")
# A weekday name, any case. "Thursday", "dienstag".
WEEKDAY_RE = re.compile(r"\b(" + "|".join(WEEKDAY_NUMBER) + r")\b", re.IGNORECASE)
# English ordinal day: "the 12th", "9th".
ORDINAL_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.IGNORECASE)
# German day with a dot: "den 17.", "11. März". Not "30.000" or "10.30" (a digit follows the dot).
DE_DAY_RE = re.compile(r"\b(\d{1,2})\.(?!\d)")
# A day right before a month name: "3 March", "24 März".
DAY_MONTH_RE = re.compile(rf"\b(\d{{1,2}})\.?\s+(?:{MONTH_WORDS})\b")
# A day right after an English month name: "March 12" (not "March 2026": 1–2 digits only).
MONTH_DAY_RE = re.compile(rf"\b(?:{MONTH_WORDS})\s+(\d{{1,2}})\b(?![:\d])")
# A quarter: "Q3", "end of Q3".
QUARTER_RE = re.compile(r"\bQ([1-4])\b", re.IGNORECASE)
# An ISO calendar week: "KW 14", "week 14".
WEEK_RE = re.compile(r"\b(?:KW|week)\s*(\d{1,2})\b", re.IGNORECASE)
# A year: "2026".
YEAR_RE = re.compile(r"\b(20\d{2})\b")
# A full ISO date: "2026-03-09".
ISO_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
# A time: "14:00", "9:00", "10 Uhr", "2 pm" → (hour, minute).
CLOCK_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
HOUR_RE = re.compile(r"\b(\d{1,2})\s*(uhr|pm|am)\b", re.IGNORECASE)
# Timeline labels: "April–June", "April-Juni" (en dash, em dash or hyphen).
RANGE_SPLIT = re.compile(r"\s*[–—-]\s*")
# Words allowed in front of a month in a timeline label: "End of June", "Ende Juni", "Mid April".
LABEL_PREFIX = re.compile(r"^(early|mid|end of|anfang|mitte|ende)\s+", re.IGNORECASE)


# --- Reading dates out of words ---------------------------------------------------

def day_numbers(text: str) -> set[int]:
    """Day-of-month numbers mentioned in a text.

    Example: day_numbers("Thursday the 12th, ten o'clock") -> {12}
             day_numbers("Dienstag, den 17., um 10 Uhr") -> {17}
             day_numbers("Tuesday, 3 March 2026, 14:00") -> {3}
    Called by: verify_date().
    """
    found = set()
    for pattern in (ORDINAL_RE, DE_DAY_RE, DAY_MONTH_RE, MONTH_DAY_RE):
        found |= {int(m) for m in pattern.findall(text) if 1 <= int(m) <= 31}
    return found


def times_in(text: str) -> set[str]:
    """Clock times mentioned in a text, as "HH:MM".

    Example: times_in("um 10 Uhr") -> {"10:00"} ; times_in("at 2 pm") -> {"14:00"}
             times_in("14:00–14:32 CET") -> {"14:00", "14:32"} ; times_in("ten o'clock") -> set()
    Edge cases: words ("ten o'clock") can't be checked, so they give nothing (no false alarm).
    Called by: verify_date().
    """
    found = {f"{int(h):02d}:{m}" for h, m in CLOCK_RE.findall(text)}
    for hour, word in HOUR_RE.findall(text):
        hour = int(hour) + (12 if word.lower() == "pm" and int(hour) < 12 else 0)
        found.add(f"{hour:02d}:00")
    return found


def verify_date(value: dict, after: dt.date | None) -> list[str]:
    """Check a date Claude resolved against the words it came from and a calendar.

    Args:
        value: a ResolvedDate as a dict: {"phrase", "date", "time", "turn", "quote"}.
        after: the date must be later than this (the call date), or None to skip.
    Returns:
        A list of problems in plain words; empty means the date is consistent.
    Example: verify_date({"phrase": "next Thursday … Thursday the 12th", "date": "2026-03-05", ...},
                         dt.date(2026, 3, 3))
             -> ["the words say day 12, but 2026-03-05 is day 5"]
    Edge cases: no date → ["no date"]; words that can't be checked ("ten o'clock") are skipped.
    Called by: run().
    """
    if not value.get("date"):
        return ["no date"]
    date = dt.date.fromisoformat(str(value["date"]))
    text = f"{value.get('phrase') or ''} {value.get('quote') or ''}"
    problems = []
    weekdays = {WEEKDAY_NUMBER[w.lower()] for w in WEEKDAY_RE.findall(text)}
    if weekdays and date.weekday() not in weekdays:
        problems.append(f"the words say {', '.join(WEEKDAYS['en'][w] for w in sorted(weekdays))}, "
                        f"but {date} is a {WEEKDAYS['en'][date.weekday()]}")
    days = day_numbers(text)
    if days and date.day not in days:
        problems.append(f"the words say day {', '.join(map(str, sorted(days)))}, but {date} is day {date.day}")
    quarters = {int(q) for q in QUARTER_RE.findall(text)}
    if quarters and (date.month - 1) // 3 + 1 not in quarters:
        problems.append(f"the words say Q{', Q'.join(map(str, sorted(quarters)))}, but {date} is not in it")
    months = {MONTH_NUMBER[m] for m in MONTH_RE.findall(text)}
    if months and not quarters and date.month not in months:
        problems.append(f"the words name month {sorted(months)}, but {date} is month {date.month}")
    weeks = {int(w) for w in WEEK_RE.findall(text)}
    if weeks and date.isocalendar().week not in weeks:
        problems.append(f"the words say week {sorted(weeks)}, but {date} is in week {date.isocalendar().week}")
    years = {int(y) for y in YEAR_RE.findall(text)}
    if years and date.year not in years:
        problems.append(f"the words say {sorted(years)}, but the date is in {date.year}")
    iso_dates = set(ISO_RE.findall(text))
    if iso_dates and str(date) not in iso_dates:
        problems.append(f"the words say {', '.join(sorted(iso_dates))}, but the date is {date}")
    times = times_in(text)
    if value.get("time") and times and value["time"] not in times:
        problems.append(f"the words say {', '.join(sorted(times))}, but the time is {value['time']}")
    if after and date <= after:
        problems.append(f"{date} is not after the call ({after})")
    return problems


# --- Writing dates like the kit examples ----------------------------------------------

def format_long(date: dt.date, time: str | None, language: str) -> str:
    """The email's date: weekday and month written out.

    Example: format_long(date(2026, 3, 18), "15:00", "en") -> "Wednesday, 18 March, 15:00"
             format_long(date(2026, 3, 24), "11:00", "de") -> "Dienstag, 24. März, um 11:00 Uhr"
    Called by: run().
    """
    if language == "de":
        text = f"{WEEKDAYS['de'][date.weekday()]}, {date.day}. {MONTHS['de'][date.month - 1]}"
        return f"{text}, um {time} Uhr" if time else text
    text = f"{WEEKDAYS['en'][date.weekday()]}, {date.day} {MONTHS['en'][date.month - 1]}"
    return f"{text}, {time}" if time else text


def format_short(date: dt.date, time: str | None, language: str) -> str:
    """The one-pager's next-step date: short weekday.

    Example: format_short(date(2026, 3, 18), "15:00", "en") -> "Wed, 18 March, 15:00"
             format_short(date(2026, 3, 24), "11:00", "de") -> "Di, 24. März, 11:00"
    Called by: run().
    """
    day = f"{date.day}." if language == "de" else str(date.day)
    text = f"{WEEKDAYS_SHORT[language][date.weekday()]}, {day} {MONTHS[language][date.month - 1]}"
    return f"{text}, {time}" if time else text


# --- Timeline frame and label check --------------------------------------------------------

def add_months(date: dt.date, months: int) -> dt.date:
    """Move a date by whole months, keeping "end of month" at the end of the month.

    Example: add_months(date(2026, 6, 30), -4) -> date(2026, 2, 28) ; add_months(date(2026, 3, 30), 5)
             -> date(2026, 8, 30)
    Called by: timeline_frame().
    """
    index = date.year * 12 + date.month - 1 + months      # months since year 0, so we can add
    year, month = divmod(index, 12)
    last_day = calendar.monthrange(year, month + 1)[1]   # 28–31
    return dt.date(year, month + 1, min(date.day, last_day))


def deadline_label(date: dt.date, phrase: str, language: str) -> str:
    """The timeline's last label: the quarter if the call named one, else the month.

    Example: deadline_label(date(2026, 9, 30), "by the end of Q3", "en") -> "End of Q3"
             deadline_label(date(2026, 9, 30), "bis Ende September", "de") -> "September"
    Called by: timeline_frame().
    """
    if QUARTER_RE.search(phrase):
        quarter = (date.month - 1) // 3 + 1
        return f"Ende Q{quarter}" if language == "de" else f"End of Q{quarter}"
    return MONTHS[language][date.month - 1]


def timeline_frame(today: dt.date, deadline: dict | None, statements: list[dict] | None,
                   typical_months: list[float], language: str) -> dict:
    """The anchors the writer builds the 3–5 timeline milestones on.

    Args:
        today: the day the follow-up is written (call date + 1 by default).
        deadline: {"date": verified date or None, "phrase": as said}, or None.
        statements: the AE's timeline statements from the brief (or None → playbook).
        typical_months: [min, max] from playbook.yaml, used when the AE gave no duration.
        language: "en" or "de".
    Returns:
        {"today", "kickoff", "kickoff_source", "prep_months", "prep_source", "ready_earliest",
         "ready_latest", "deadline", "deadline_label", "kickoff_needed_by", "tight"}
    Example: Brandtwerk (today 4 March, deadline 30 June, "three to four months from the kickoff")
             -> kickoff 2026-03-04, prep (3, 4) from "T23", kickoff_needed_by 2026-03-30, tight True
    Edge cases: an AE start point ("if we start in KW 14") becomes the kickoff; "kickoff needed
        by" only when the duration came from the AE (CLAUDE.md), never from the playbook.
    Called by: run().
    """
    statements = statements or []
    starts = [s["starts"] for s in statements if s.get("starts") and s["starts"].get("date")]
    kickoff = dt.date.fromisoformat(str(starts[0]["date"])) if starts else today
    kickoff_source = starts[0]["turn"] if starts else "today"
    durations = [s for s in statements if s.get("max_months")]
    if durations:
        prep = (durations[0]["min_months"] or durations[0]["max_months"], durations[0]["max_months"])
        prep_source = durations[0]["turn"]
    else:
        prep, prep_source = tuple(typical_months), "playbook"
    # math.ceil: "3.5 months" counts as 4 whole months (the safe side for a deadline).
    low, high = math.ceil(prep[0]), math.ceil(prep[1])
    end = dt.date.fromisoformat(str(deadline["date"])) if deadline and deadline.get("date") else None
    return {
        "today": today, "kickoff": kickoff, "kickoff_source": kickoff_source,
        "prep_months": prep, "prep_source": prep_source,
        "ready_earliest": add_months(kickoff, low), "ready_latest": add_months(kickoff, high),
        "deadline": end,
        "deadline_label": deadline_label(end, deadline.get("phrase") or "", language) if end else None,
        # The latest start that still fits the AE's shortest estimate.
        "kickoff_needed_by": add_months(end, -low) if end and prep_source != "playbook" else None,
        # Tight: starting today, the AE's longest estimate ends after the deadline.
        "tight": bool(end and add_months(today, high) > end),
    }


def label_months(label: str) -> tuple[int, int] | None:
    """The first and last month a timeline label covers.

    Example: label_months("April–June") -> (4, 6) ; label_months("End of Q3") -> (9, 9)
             label_months("Ende September") -> (9, 9) ; label_months("18 March") -> None (a full date)
    Edge cases: anything that isn't a month, a range of months or a quarter → None.
    Called by: check_timeline_labels().
    """
    text = label.strip()
    quarter = QUARTER_RE.search(text)
    if quarter and LABEL_PREFIX.sub("", text).upper().startswith("Q"):
        last = int(quarter.group(1)) * 3
        return last, last
    months = []
    for part in RANGE_SPLIT.split(text):
        word = LABEL_PREFIX.sub("", part.strip())
        word = word[:1].upper() + word[1:]                          # "april" → "April"
        if word not in MONTH_NUMBER:
            return None
        months.append(MONTH_NUMBER[word])
    return (months[0], months[-1]) if 1 <= len(months) <= 2 else None


def check_timeline_labels(items: list[dict], frame: dict) -> list[str]:
    """Check the writer's timeline: 3–5 items, months or ranges only, in order, today → deadline.

    Args:
        items: [{"when": "April–June", "what": "…"}].
        frame: from timeline_frame().
    Returns:
        Problems in plain words; empty means OK.
    Example: check_timeline_labels([{"when": "July"}, {"when": "March"}, {"when": "June"}], brandtwerk_frame)
             -> ["'March' comes before 'July'", "'July' is after the deadline (June)"]
    Edge cases: months are counted from today's month, so a plan running into next year works.
    Called by: followup/checks.py, followup/write.py.
    """
    problems = []
    if not 3 <= len(items) <= 5:
        problems.append(f"the timeline has {len(items)} items (3–5 expected)")
    today = frame["today"]
    # Month index from today's month: March → 0, April → 1, … February next year → 11.
    position = lambda month: (month - today.month) % 12
    last_allowed = position(frame["deadline"].month) if frame["deadline"] else 11
    previous = None
    for item in items:
        months = label_months(item["when"])
        if months is None:
            problems.append(f"'{item['when']}' is not a month or a range of months")
            continue
        start, end = position(months[0]), position(months[1])
        if end < start:
            problems.append(f"'{item['when']}' runs backwards")
        if previous and start < previous[1]:
            problems.append(f"'{item['when']}' comes before '{previous[0]}'")
        if end > last_allowed:
            problems.append(f"'{item['when']}' is after the deadline ({frame['deadline_label']})")
        previous = (item["when"], start)
    return problems


# --- Entry point ------------------------------------------------------------------------

def run(resolved: dict, today: dt.date, playbook: dict, cfg: dict) -> dict:
    """Verify the call's dates, format them for the email and one-pager, and frame the timeline.

    Args:
        resolved: from fields.resolve() (uses call_date, next_step, deadline, timeline, framework).
        today: the day the follow-up is written.
        playbook: playbook.yaml (typical durations).
        cfg: the config (marker wording).
    Returns:
        {"call_date", "today", "next_step", "deadline", "frame"}; an unverifiable date carries
        the field's "[AE to confirm: …]" marker instead of a formatted date.
    Example: run(brandtwerk_resolved, date(2026, 3, 4), playbook, cfg)["next_step"]["long"]
             -> "Thursday, 12 March, 10:00"
    Called by: followup/pipeline.py, followup/app.py.
    """
    fields, language = resolved["fields"], resolved["language"]
    call_date = dt.date.fromisoformat(fields["call_date"]["value"]) if fields["call_date"]["value"] else None

    # Next step: verified date → both formats; otherwise the marker.
    step = fields["next_step"]["value"]
    when = step.get("when") if isinstance(step, dict) else None
    problems = verify_date(when, call_date) if when else ["no next step date"]
    if not problems:
        date = dt.date.fromisoformat(str(when["date"]))
        next_step = {"date": date, "time": when.get("time"), "status": "ok", "problems": [],
                     "long": format_long(date, when.get("time"), language),
                     "short": format_short(date, when.get("time"), language)}
    else:
        text = marker("next_step", language, cfg)
        next_step = {"date": None, "time": None, "status": "marker", "problems": problems, "long": text, "short": text}

    # Deadline: the phrase stays as said (title: "by end of June"); the date must verify.
    value = fields["deadline"]["value"]
    if isinstance(value, dict):
        problems = verify_date(value, call_date)
        deadline = {"date": None if problems else dt.date.fromisoformat(str(value["date"])),
                    "phrase": value["phrase"], "status": "marker" if problems else "ok", "problems": problems}
    else:
        deadline = {"date": None, "phrase": value, "status": "marker", "problems": ["no deadline"]}

    # Only verified start points from the AE count.
    # A start point that fails verification is dropped (the kickoff falls back to today).
    statements = [s | ({"starts": None} if s.get("starts") and verify_date(s["starts"], call_date) else {})
                  for s in fields["timeline"]["value"] or []]
    framework = fields["framework"]["value"]
    typical = playbook["frameworks"][framework]["typical_prep_months"] if framework else [3, 4]
    frame = timeline_frame(today, {"date": deadline["date"], "phrase": deadline["phrase"] or ""},
                           statements, typical, language)
    return {"call_date": call_date, "today": today, "next_step": next_step, "deadline": deadline, "frame": frame}
