"""Task 2, step 3, fields: decide the value, source and status of every field the writer needs.

Claude's brief says what was in the call. This step adds our data (Task 1 / vendor) and the
AE's own input, in a fixed order, and decides what happens to anything still missing:

    order:   AE input (a deliberate entry or correction) → transcript → our data → by level
    levels (config.yaml followup.fields):
        required   → status "form":    the AE fills it in; the writer waits
        important  → status "marker":  "[AE to confirm: …]"; Approve stays blocked
        optional   → status "omitted": left out, with a note
    The timeline is special: with no AE statement it falls back to the playbook's typical
    duration (status "playbook", with a warning), which is Secfix's content, not a customer fact.

Nothing is ever guessed. Every field records its source ("T04", "header", "vendor.city", "AE",
"marker", "playbook"), shown in the app's "Data used" panel.

Pipeline:  transcript → extract → THIS (fields) → dates → write → checks → render

Input: the brief (models.Extraction), the company dict from company.py (or None), the AE's
    input dict (or None), the config.
    company dict keys used: name, city, employee_count, logo, people [{name, title, email}], source.
Output: {"language": "en"|"de", "fields": {name: {value, source, status, level, note}},
         "warnings": [plain sentences for the AE]}

Rules implemented: CLAUDE.md "Missing data: three levels", "Never fill a gap by guessing",
"Conflicts: the transcript wins and the app shows 'vendor says X'", "No promises → email part 4
dropped", "Timeline with no AE statement", "Generic speaker labels: the AE confirms".
ASSUMPTION (README): an AE entry overrides the transcript (the form is pre-filled from the
transcript, so a different value is a deliberate correction).

LIVE CHANGES:
    Make a field required / a marker / optional → config.yaml `followup.fields`.
    Marker wording per language                 → config.yaml `followup.marker_labels`.
    Add an AE                                   → config.yaml `followup.ae_directory`.
"""
import re

from followup.models import Extraction
from gtm.contacts import UMLAUTS

# Titles in front of a name: "Dr. Jana Kessler" → "Jana Kessler". Matches "Dr. ", "Prof ", "Frau ".
HONORIFICS = re.compile(r"\b(dr|prof|herr|frau|mr|mrs|ms)\.?\s+", re.IGNORECASE)
# The first whole number in a text: "around 85 people" → "85", "rund 140 Leute" → "140".
NUMBER = re.compile(r"\d+")


# --- Small helpers ------------------------------------------------------------------

def name_key(name: str) -> str:
    """Make a person's name comparable across the call and the vendor data.

    Example: name_key("Dr. Jana Kessler") -> "jana kessler" ; name_key("Augusta Müller") -> "augusta mueller"
    Called by: match_person(), find_ae().
    """
    key = HONORIFICS.sub("", name).lower()
    for umlaut, plain in UMLAUTS:             # ä → ae, so "Müller" and "Mueller" match
        key = key.replace(umlaut, plain)
    return " ".join(key.split())


def match_person(name: str, people: list[dict]) -> dict | None:
    """Find a call attendee in a list of people (vendor contacts or the AE directory).

    Args:
        name: the name as said or written in the call.
        people: dicts with at least "name".
    Returns:
        The matching person, or None.
    Example: match_person("Dr. Jana Kessler", [{"name": "Jana Kessler", ...}]) -> {"name": "Jana Kessler", ...}
             match_person("Torben", [{"name": "Torben Jähn"}, ...]) -> {"name": "Torben Jähn"} (only Torben)
    Edge cases: a first name alone matches only if exactly one person has it (never a guess
        between two); no match → None.
    Called by: resolve_recipients(), find_ae().
    """
    key = name_key(name)
    for person in people:
        if name_key(person["name"]) == key:
            return person
    # Only a first name in the call ("I'm Torben"): accept it when it's unambiguous.
    if " " not in key:
        same_first = [p for p in people if name_key(p["name"]).split()[0] == key]
        if len(same_first) == 1:
            return same_first[0]
    return None


def number_in(text: str | None) -> int | None:
    """The first whole number in a text, or None.

    Example: number_in("around 85 people") -> 85 ; number_in("rund 140 Leute") -> 140 ; number_in(None) -> None
    Called by: resolve().
    """
    match = NUMBER.search(text or "")
    return int(match.group(0)) if match else None


def level_of(field: str, cfg: dict) -> str:
    """Which level a field has in config.yaml (required / important / optional).

    Example: level_of("deadline", cfg) -> "important"
    Edge cases: a field in no list → "optional" (safest: never blocks, never invents).
    Called by: entry().
    """
    for level in ("required", "important", "optional"):
        if field in cfg["followup"]["fields"][level]:
            return level
    return "optional"


def confirm(label: str) -> str:
    """The one marker format (followup_brief.md): "[AE to confirm: <label>]".

    Example: confirm("Jira integration") -> "[AE to confirm: Jira integration]"
    Called by: marker(), followup/write.py.
    """
    return f"[AE to confirm: {label}]"


def marker(field: str, language: str, cfg: dict) -> str:
    """The "[AE to confirm: …]" text for a missing important field, in the call's language.

    Example: marker("deadline", "de", cfg) -> "[AE to confirm: Frist]"
    Edge cases: a field with no configured label uses its own name.
    Called by: entry().
    """
    label = cfg["followup"]["marker_labels"].get(field, {}).get(language, field.replace("_", " "))
    return confirm(label)


def entry(field: str, value: object, source: str | None, language: str, cfg: dict,
          note: str | None = None) -> dict:
    """Build one field's record; a missing value is handled by the field's level.

    Args:
        field: the field name, e.g. "deadline".
        value: the value found, or None / [] when nothing was found.
        source: where it came from ("T06", "vendor.city", "AE", …).
        language: "en" or "de" (for the marker text).
        cfg: the config.
        note: shown to the AE (a conflict, why it's missing).
    Returns:
        {"value", "source", "status", "level", "note"}; status "ok", "form", "marker" or "omitted".
    Example: entry("deadline", None, None, "en", cfg)
             -> {"value": "[AE to confirm: deadline]", "source": "marker", "status": "marker", ...}
    Called by: resolve().
    """
    level = level_of(field, cfg)
    if value not in (None, [], ""):
        return {"value": value, "source": source, "status": "ok", "level": level, "note": note}
    if level == "required":
        return {"value": None, "source": None, "status": "form", "level": level,
                "note": note or "Not found in the call or our data: please fill it in."}
    if level == "important":
        return {"value": marker(field, language, cfg), "source": "marker", "status": "marker", "level": level,
                "note": note or "Not in the call or our data: confirm it before sending."}
    return {"value": None, "source": None, "status": "omitted", "level": level,
            "note": note or "Not in the call or our data: left out."}


def find_ae(name: str | None, cfg: dict) -> dict | None:
    """Look the AE up in the AE directory (the call gives the name, the directory the email).

    Example: find_ae("Lena Vogt", cfg) -> {"name": "Lena Vogt", "email": "lena@secfix.example"}
    Edge cases: unknown name or None → None (the AE picks themselves in the form).
    Called by: resolve().
    """
    return match_person(name, cfg["followup"]["ae_directory"]) if name else None


def resolve_recipients(brief: Extraction, company: dict | None) -> tuple[list[dict], str | None]:
    """Everyone on the customer side of the call, with the email from the vendor people list.

    Args:
        brief: the call brief.
        company: the company dict (uses "people"), or None.
    Returns:
        (recipients [{name, title, email, source}], note for the AE or None).
    Example: Brandtwerk → [{"name": "Dr. Jana Kessler", "title": "CTO",
                            "email": "jana.kessler@brandtwerk-software.de", "source": "header + vendor.people"}, ...]
    Edge cases: a first name only in the call → the vendor's full name (unique match only);
        no email found → email None and a note (the AE types it in).
    Called by: resolve().
    """
    people = company["people"] if company else []
    recipients, missing = [], []
    for attendee in brief.attendees:
        person = match_person(attendee.name, people)
        # Keep the name as said in the call ("Dr. Jana Kessler"), unless the call only gave a first name.
        name = person["name"] if person and " " not in attendee.name.strip() else attendee.name
        email = person["email"] if person else None
        if not email:
            missing.append(name)
        recipients.append({"name": name, "title": attendee.title or (person or {}).get("title"),
                           "email": email,
                           "source": attendee.turn + (f" + {company['source']}.people" if person else "")})
    note = f"No email found for: {', '.join(missing)}. Please add it." if missing else None
    return recipients, note


def display(value: object) -> str:
    """Short text for the "Data used" panel.

    Example: display(["Azure", "Intune"]) -> "Azure; Intune" ; display({"phrase": "end of June", "date": "2026-06-30"})
             -> "end of June (2026-06-30)"
    Called by: data_used_rows().
    """
    if isinstance(value, list):
        return "; ".join(display(v) for v in value)
    if isinstance(value, dict):
        if "phrase" in value:                                  # a ResolvedDate
            return f"{value['phrase']} ({value.get('date') or 'date unknown'})"
        if "when" in value and "what" in value:                # the next step
            return f"{value['what']}: {display(value['when']) if value['when'] else 'no date'}"
        if "email" in value:                                   # a person
            return f"{value['name']} <{value['email'] or 'email missing'}>"
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    return "" if value is None else str(value)


# --- Entry point and helpers for the app ---------------------------------------------

def resolve(brief: Extraction, company: dict | None, ae_input: dict | None, cfg: dict) -> dict:
    """Resolve every field the writer needs, with its source and status.

    Args:
        brief: from extract.run().
        company: from company.run() (None if the AE hasn't picked one yet).
        ae_input: what the AE entered in the form, e.g. {"call_date": "2026-03-10"}, or None.
        cfg: the config.
    Returns:
        {"language", "fields": {name: record}, "warnings": [...]}.
    Example: resolve(brandtwerk_brief, brandtwerk_company, None, cfg)["fields"]["framework"]
             -> {"value": "TISAX AL2", "source": "T06", "status": "ok", "level": "required", "note": None}
    Called by: followup/pipeline.py, followup/app.py.
    """
    ae_input = ae_input or {}
    src = company["source"] if company else None
    language = ae_input.get("language") or brief.language
    found: dict[str, tuple] = {}            # field → (value, source, note)

    # Required: the AE form asks for anything missing here.
    found["call_date"] = ((str(brief.call_date.date), brief.call_date.turn, None)
                          if brief.call_date and brief.call_date.date else (None, None, None))
    found["language"] = (brief.language, "transcript", None)
    ae = find_ae(brief.ae.name if brief.ae else None, cfg)
    ae_note = (f"'{brief.ae.name}' isn't in the AE directory (config.yaml): pick the AE."
               if brief.ae and not ae else None)
    found["ae"] = (ae, brief.ae.turn if ae else None, ae_note)
    if brief.company:
        found["company"] = (brief.company.text, brief.company.turn, None)
    else:
        found["company"] = (company["name"] if company else None, f"{src}.name" if company else None, None)
    recipients, recipient_note = resolve_recipients(brief, company)
    found["recipients"] = (recipients, "transcript", recipient_note)
    found["framework"] = ((brief.framework.name, brief.framework.turn, None)
                          if brief.framework else (None, None, None))

    # Important: a marker when missing.
    found["deadline"] = ((brief.deadline.model_dump(mode="json"), brief.deadline.turn, None)
                         if brief.deadline else (None, None, None))
    found["next_step"] = ((brief.next_step.model_dump(mode="json"), brief.next_step.turn, None)
                          if brief.next_step else (None, None, None))
    # Location / employees: the transcript first (newest, first-hand), then the vendor.
    vendor_city = company.get("city") if company else None
    if brief.location:
        note = (f"vendor says {vendor_city}" if vendor_city and vendor_city.lower() not in brief.location.text.lower()
                else None)
        found["location"] = (brief.location.text, brief.location.turn, note)
    else:
        found["location"] = (vendor_city, f"{src}.city" if vendor_city else None, None)
    vendor_count = company.get("employee_count") if company else None
    if brief.employees:
        said = number_in(brief.employees.text)
        note = f"vendor says {vendor_count}" if vendor_count and said and said != vendor_count else None
        found["employees"] = (brief.employees.text, brief.employees.turn, note)
    else:
        found["employees"] = (vendor_count, f"{src}.employee_count" if vendor_count else None, None)

    # Optional: left out when missing.
    found["stack"] = ([s.text for s in brief.stack], "transcript", None)
    found["later_frameworks"] = ([f.name for f in brief.later_frameworks], "transcript", None)
    found["decision_maker"] = ((brief.decision_maker.text, brief.decision_maker.turn, None)
                               if brief.decision_maker else (None, None, None))
    logo = company.get("logo") if company else None
    found["logo"] = (logo, f"{src}.logo_url" if logo else None,
                     None if logo else "No working logo from the vendor: the company name is shown instead.")
    found["pains"] = ([p.text for p in brief.pains], "transcript", None)
    found["goals"] = ([g.text for g in brief.goals], "transcript", None)
    found["timeline"] = ([t.model_dump(mode="json") for t in brief.timeline_statements], "transcript", None)

    # Build the records. An AE entry wins: the form is pre-filled, so a change is deliberate.
    fields = {}
    for field, (value, source, note) in found.items():
        if field in ae_input and ae_input[field] not in (None, "", []):
            value, source, note = ae_input[field], "AE", None
            if field == "ae":                         # the form sends a name: add the email
                value = find_ae(value, cfg) or {"name": value, "email": None}
        fields[field] = entry(field, value, source, language, cfg, note)

    # Generic speaker labels: the recipients are Claude's proposal until the AE confirms them.
    if brief.speaker_map and not (ae_input.get("speakers_confirmed") or "recipients" in ae_input):
        fields["recipients"].update(status="form", note="The recorder didn't name the speakers: "
                                                        "check who is who before writing.")
    # A recipient without an email can't be sent to: the AE adds it.
    elif fields["recipients"]["status"] == "ok" and any(not r.get("email") for r in fields["recipients"]["value"]):
        fields["recipients"]["status"] = "form"
    # No timeline statement from the AE → Secfix's typical duration (playbook), clearly labelled.
    if fields["timeline"]["status"] == "omitted":
        fields["timeline"].update(status="playbook", source="playbook",
                                  note="Typical timeline (not discussed in the call).")

    return {"language": language, "fields": fields, "warnings": warnings(brief, fields)}


def warnings(brief: Extraction, fields: dict) -> list[str]:
    """Plain sentences for the AE about thin or missing content (never blocking on their own).

    Example: warnings(minimal_brief, fields) -> ["Only 1 thing heard …", "No promises …", "Typical timeline …"]
    Called by: resolve().
    """
    found = []
    # Same count as checks.check_email(): the writer can also use the trigger and where they stand today.
    heard = len(brief.pains) + len(brief.goals) + bool(brief.trigger) + len(brief.current_state)
    if heard < 2:
        found.append(f"Only {heard} thing(s) heard in the call for 'What we heard' (the email has 2–3 bullets). "
                     "Nothing will be invented: add one in review if you have it.")
    if not [p for p in brief.promises if p.kind != "send_material"]:
        found.append("No promises to check in the call: the email's promise sentence is left out.")
    if fields["timeline"]["status"] == "playbook":
        found.append("Typical timeline used (not discussed in the call): check it fits before sending.")
    return found


def required_missing(resolved: dict) -> list[str]:
    """The fields the AE must fill in before anything is written.

    Example: required_missing(resolve(vtt_brief, ...)) -> ["call_date"]
    Called by: followup/pipeline.py, followup/app.py (shows the form).
    """
    return [name for name, record in resolved["fields"].items() if record["status"] == "form"]


def data_used_rows(resolved: dict) -> list[dict]:
    """Rows for the app's "Data used" panel: field | value | source | note.

    Example: data_used_rows(resolved)[0] -> {"field": "call_date", "value": "2026-03-03",
                                              "source": "header", "status": "ok", "note": ""}
    Called by: followup/app.py.
    """
    return [{"field": name, "value": display(record["value"]), "source": record["source"] or "",
             "status": record["status"], "note": record["note"] or ""}
            for name, record in resolved["fields"].items()]
