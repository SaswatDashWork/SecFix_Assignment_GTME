"""Task 2, step 7, checks: plain-code checks on everything the AI wrote, before the AE can approve.

Claude reads the call and writes the prose; this file never trusts either. Each check returns
{"name", "ok", "level", "detail"}: level "error" blocks Approve (unless the AE overrides it with
a note), level "warning" is shown but doesn't block. Details are written for the AE: what is
wrong and where, never a stack trace.

What is checked (CLAUDE.md "Task 2 checks"):
- every fact in the call brief quotes the transcript (exact or near-exact, in the cited turn)
- every number in the customer text comes from the facts (call, our data, dates)
- nothing internal: money, revenue share, budget, other offers, our notes, competitor and
  customer names (regex patterns in config.yaml, names from the kit CSVs)
- framework names spelled exactly; tools in the steps are ones Secfix supports
- no person named who isn't in the call
- email: ≤150 words, all 5 parts, to everyone on the call, signed by the AE
- one-pager: all 7 sections, title parts, length limits, timeline labels
- every promise to check is "[AE to confirm: …]" in BOTH outputs
- the next-step date is verified, after today, and the same in both outputs
- the language of the transcript, Claude's brief and the email agree
Optional: leak_review() asks Claude to spot REWORDED leaks (a warning only).
The layout checks (fits the page, exactly 1 page) need the rendered PDF: they live in render.py.

Pipeline:  write → THIS (checks) → render → review in the app

LIVE CHANGES:
    A new check on AI output   → a check_* function + one line in run().
    Leak words                 → config.yaml `followup.leak_patterns`.
    Length limits              → playbook.yaml `limits`.
    Turn the Claude review off → config.yaml `followup.leak_review: false`.
"""
import datetime as dt
import json
import logging
import re
from pathlib import Path

import pandas as pd

from common import db
from common.config import PROJECT_ROOT
from common.llm import NEVER_EXPIRES, cache_key
from followup.extract import ask_claude, request_args
from followup.fields import name_key
from followup.models import Extraction
from gtm.clean import name_key as company_key
from pydantic import BaseModel

log = logging.getLogger(__name__)

MARKER = "[AE to confirm:"
FRAMEWORKS = ("ISO 27001", "TISAX AL2", "SOC 2")
# Wrong spellings of the three framework names (followup_brief.md: write them exactly).
# Matches "ISO27001", "ISO-27001", "iso 27001" (wrong case), "TISAX AL 2", "TISAX level 2",
# "assessment level 2", "SOC2", "SOC-2", "SOC II", "SOC 2 Type 2" is fine (starts with "SOC 2").
WRONG_FRAMEWORK = re.compile(r"\bISO[-\s]?27001\b|\bTISAX\b(?!\sAL2\b)[^.\n]{0,20}?\blevel\s?2\b|\bTISAX\sAL\s2\b"
                             r"|\bassessment level 2\b|\bSOC[-]?2\b|\bSOC\sII\b", re.IGNORECASE)
# A number in text, not part of a word: "85", "30.000", "3.5". "AL2" and "Q3" don't count (a letter before).
NUMBER = re.compile(r"(?<![A-Za-z\d])\d+(?:[.,]\d+)*")
# Common words per language, to tell English from German (CLAUDE.md "The language check in code").
COMMON_WORDS = {"en": {"the", "and", "you", "we", "to", "of", "is", "for", "with", "our", "your", "this",
                       "that", "it", "are", "be", "on", "in", "what", "can"},
                "de": {"der", "die", "das", "und", "sie", "wir", "ist", "nicht", "mit", "für", "ein", "eine",
                       "ich", "zu", "auf", "den", "dem", "ihr", "ihre", "wie", "es", "auch", "bei"}}
LEAK_PROMPT = Path(__file__).parent / "prompts" / "leak_review.md"


def result(name: str, problems: list[str], level: str = "error", ok_detail: str = "OK") -> dict:
    """One check's outcome. No problems → ok. Example: result("email_words", []) -> {"ok": True, …}."""
    return {"name": name, "ok": not problems, "level": level, "detail": "; ".join(problems) or ok_detail}


# --- Helpers -------------------------------------------------------------------------------

def normalize(text: str) -> str:
    """Make quotes comparable: lowercase, straight quotes and dashes, no markdown, single spaces.

    Example: normalize("**Jana:** We’re  based – in X") -> "jana: we're based - in x"
    Called by: quote_found().
    """
    text = text.replace("**", "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[–—]", "-", text)                      # en/em dash → hyphen
    return " ".join(text.lower().split())


def quote_found(quote: str, text: str) -> bool:
    """True if every piece of the quote is in the text ("…" may skip words, as quotes do).

    Example: quote_found("next Thursday … the 12th", "How about next Thursday? Yes, the 12th") -> True
    Edge cases: pieces under 4 characters are ignored (", and").
    Called by: check_quotes().
    """
    pieces = [p.strip(" .,") for p in re.split(r"…|\.\.\.", normalize(quote))]
    haystack = normalize(text)
    return all(p in haystack for p in pieces if len(p) >= 4)


def sourced_items(brief: Extraction) -> list[dict]:
    """Every item in the brief that cites a turn and a quote (nested ones included).

    Example: sourced_items(brandtwerk_brief)[0] -> {"turn": "header", "quote": "Tuesday, 3 March 2026, …", …}
    Called by: check_quotes().
    """
    found = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if "turn" in value and "quote" in value:
                found.append(value)
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    walk(brief.model_dump(mode="json"))
    return found


def customer_prose(written: dict) -> str:
    """All customer-facing text written for this call (email + one-pager prose), one string.

    The fixed labels and the AE's footer are left out: they are Secfix's own text.
    Called by: most checks.
    """
    page = written["onepager"]
    parts = [written["email"]["subject"], written["email"]["body"], page["situation"], page["why_now"],
             *[f"{s['title']} {s['text']}" for s in page["steps"]],
             *[f"{m['when']} {m['what']}" for m in page["timeline"] + page["next_steps"]],
             *page["open_questions"]]
    return "\n".join(parts)


def detect_language(text: str) -> str:
    """"en" or "de", by counting common words. Example: detect_language("Wir haben die Frist") -> "de"."""
    words = re.findall(r"[a-zäöüß]+", text.lower())
    counts = {lang: sum(w in common for w in words) for lang, common in COMMON_WORDS.items()}
    return max(counts, key=counts.get)


def load_names(cfg: dict, which: str) -> list[str]:
    """Competitor / customer names from the kit CSVs, without legal form, lowercase.

    Example: load_names(cfg, "competitor") -> ["certiflow", "komplio", "auditpilot", …]
    Called by: check_internal().
    """
    source = cfg["exclusions"][which]
    names = pd.read_csv(PROJECT_ROOT / source["path"])[source["name_column"]].dropna()
    return [key for key in (company_key(n, cfg["legal_forms"]) for n in names) if key]


# --- The checks -----------------------------------------------------------------------------

def check_quotes(brief: Extraction, tr: dict, confirmed: list[str] | None = None) -> list[dict]:
    """Every fact quotes the transcript: in its cited turn (error if nowhere, warning if elsewhere).

    Args:
        confirmed: values the AE typed in the form (e.g. the call date "2026-03-10" when the call
            had none). Claude cites them as turn "header"; they're a real source, not invented.
    Example: a fact citing T23 whose quote is only in T25 → warning "found in T25, not T23".
    Called by: run().
    """
    turns = {t["id"]: f"{t['speaker'] or ''}: {t['text']}" for t in tr["turns"]}
    turns["header"] = "\n".join([tr["header"] or "", *(confirmed or [])])
    whole = "\n".join(turns.values())
    missing, moved = [], []
    for item in sourced_items(brief):
        if quote_found(item["quote"], turns.get(item["turn"], "")):
            continue
        if quote_found(item["quote"], whole):
            other = next(t for t, text in turns.items() if quote_found(item["quote"], text))
            moved.append(f"\"{item['quote'][:60]}\" found in {other}, not {item['turn']}")
        else:
            missing.append(f"\"{item['quote'][:60]}\" ({item['turn']})")
    return [result("facts_quote_the_call", [f"not in the transcript: {m}" for m in missing]),
            result("quotes_in_cited_turn", moved, level="warning")]


def check_numbers(written: dict, dated: dict, brief: Extraction | None = None) -> dict:
    """Every number in the customer text comes from the facts Claude got (call, our data, dates).

    Durations said in words ("three to four months") count as their digits: Claude read them as
    min/max months in the brief's timeline statements, quoted from the call.

    Example: "Brandtwerk, 90 employees" when the call and vendor say 85 → "90 isn't in the call or our data".
    Called by: run().
    """
    # The facts minus our own settings (length limits, word budget): those aren't facts about the customer.
    facts = {k: v for k, v in written["facts"].items() if k not in ("limits", "email_words_left")}
    allowed_text = json.dumps(facts, ensure_ascii=False) + dated["next_step"]["long"] + dated["next_step"]["short"]
    for t in (brief.timeline_statements if brief else []):
        # :g writes 3.0 as "3" (as_number reads "." as a thousands dot: "3.0" would become 30).
        allowed_text += "".join(f" {m:g}" for m in (t.min_months, t.max_months) if m is not None)
    as_number = lambda n: float(n.replace(".", "").replace(",", "."))   # "30.000" → 30000, "3,5" → 3.5
    allowed = {as_number(n) for n in NUMBER.findall(allowed_text)}
    unknown = sorted({n for n in NUMBER.findall(customer_prose(written)) if as_number(n) not in allowed})
    return result("numbers_from_the_call", [f"{n} isn't in the call or our data" for n in unknown])


def check_internal(written: dict, cfg: dict, task1: dict | None) -> dict:
    """Nothing internal: leak words (money, revenue, budget, other offers, our notes), competitor
    and other customer names, Task 1 notes.

    Example: "… a big quote of 45k" → "money: '45k'"; "unlike CertiFlow" → "competitor: certiflow".
    Called by: run().
    """
    text = customer_prose(written)
    # Markers are the AE's own notes and are removed before sending: "[AE to confirm: price range]" is fine.
    text = re.sub(r"\[AE to confirm:[^\]]*\]", " ", text)
    lower = text.lower()
    problems = []
    for group, patterns in cfg["followup"]["leak_patterns"].items():
        for pattern in patterns:
            if hit := re.search(pattern, lower):
                problems.append(f"{group.replace('_', ' ')}: '{hit.group(0)}'")
    # Names: whole words, compared without legal form ("CertiFlow GmbH" → "certiflow").
    plain = company_key(text, [])
    for which in ("competitor", "customer"):
        for name in load_names(cfg, which):
            if re.search(rf"\b{re.escape(name)}\b", plain):
                problems.append(f"{which} name: {name}")
    for note in filter(None, [(task1 or {}).get("csv_notes")]):
        if note.lower() in lower:
            problems.append(f"our CSV note: '{note}'")
    return result("nothing_internal", problems)


def check_frameworks(written: dict) -> dict:
    """Framework names exactly "ISO 27001", "TISAX AL2", "SOC 2" (followup_brief.md).

    Example: "ISO27001" or "TISAX level 2" → error.
    Called by: run().
    """
    text = customer_prose(written)
    wrong = [m.group(0) for m in WRONG_FRAMEWORK.finditer(text) if m.group(0) not in FRAMEWORKS]
    framework = written["onepager"]["framework"]
    if framework not in FRAMEWORKS:
        wrong.append(f"title framework '{framework}'")
    return result("framework_spelling", [f"write it exactly: '{w}'" for w in wrong])


def check_tools(written: dict) -> dict:
    """The steps name only tools Secfix connects to (playbook integrations).

    Example: "Connect Jira and Microsoft 365" → "Jira isn't a supported integration".
    Called by: run().
    """
    steps = " ".join(f"{s['title']} {s['text']}" for s in written["onepager"]["steps"]).lower()
    named = [t for t in written["facts"]["stack_not_supported"] if re.search(rf"\b{re.escape(t.lower())}\b", steps)]
    return result("steps_name_supported_tools", [f"{t} isn't a supported integration: don't promise it in the steps"
                                                 for t in named])


def check_people(written: dict, brief: Extraction, company: dict | None) -> dict:
    """No one is named who wasn't part of the call (e.g. a vendor contact Claude saw nowhere).

    Example: "Dieter will join" when Dieter is only in the vendor list → error.
    Called by: run().
    """
    said = normalize(json.dumps(brief.model_dump(mode="json"), ensure_ascii=False))
    text = customer_prose(written)
    strangers = set()
    for person in (company or {}).get("people", []):
        first = person["name"].split()[0]
        if first.lower() not in said and re.search(rf"\b{re.escape(first)}\b", text):
            strangers.add(person["name"])
    return result("only_people_from_the_call", [f"{n} wasn't in the call" for n in sorted(strangers)])


def check_email(written: dict, brief: Extraction, resolved: dict, playbook: dict,
                reviewed: bool = False) -> list[dict]:
    """≤150 words; the 5 parts in order; to everyone on the call; signed by the AE.

    Edge cases: after the AE's review (reviewed=True) the promise markers may be gone on purpose
        (answered), so their count isn't required here; check_promises() gives the yellow reminder.
    Called by: run().
    """
    language = resolved["language"]
    words, limits = playbook["email"][language], playbook["limits"][language]
    email = written["email"]
    body = email["body"]
    lines = body.splitlines()
    count = len(body.replace("**", "").split())
    length = result("email_length", [f"{count} words (max {limits['email_words']})"]
                    if count > limits["email_words"] else [], ok_detail=f"{count} words")

    parts, notes = [], []
    if not (lines[0].startswith(words["hello"]) and lines[0].endswith(",")):
        parts.append(f"greeting should start with '{words['hello']}' and end with a comma")
    paragraphs = body.split("\n\n")
    intro = paragraphs[1] if len(paragraphs) > 1 else ""
    if len(re.findall(r"[.!?](?:\s|$)", intro)) != 2:
        parts.append("the intro should be 2 sentences: thanks + their situation")
    if words["heard"] not in lines:
        parts.append(f"'{words['heard']}' heading missing")
    bullets = [line for line in lines if line.startswith("- ")]
    heard_facts = len(brief.pains) + len(brief.goals) + bool(brief.trigger) + len(brief.current_state)
    if len(bullets) > 3 or (len(bullets) < 2 and heard_facts >= 2):
        parts.append(f"{len(bullets)} bullets under '{words['heard']}' (2–3 expected)")
    elif len(bullets) < 2:
        notes.append("Only 1 thing heard in the call: the email has 1 bullet. Add one if you have it.")
    if not any(line.startswith(words["next_step"]) for line in lines):
        parts.append(f"'{words['next_step']}' line missing")
    checks = [p for p in brief.promises if p.kind != "send_material"]
    marker_line = next((line for line in lines if MARKER in line and not line.startswith(words["next_step"])), "")
    # The draft must mark every promise; after review a removed marker was answered (see check_promises).
    if checks and not reviewed and marker_line.count(MARKER) < len(checks):
        parts.append(f"{len(checks)} promises to check, but {marker_line.count(MARKER)} markers after the promise sentence")
    ae_first = resolved["fields"]["ae"]["value"]["name"].split()[0]
    if lines[-2:] != [words["sign_off"], ae_first]:
        parts.append(f"sign-off should be '{words['sign_off']}' and then '{ae_first}'")

    recipients = resolved["fields"]["recipients"]["value"] or []
    to_problems = [f"no email address for {r['name']}" for r in recipients if not r.get("email")]
    if len(email["to"]) != len(recipients):
        to_problems.append(f"{len(email['to'])} recipients, but {len(recipients)} people from their side were on the call")
    return [length, result("email_parts", parts), result("email_to_everyone_on_the_call", to_problems),
            result("few_facts_heard", notes, level="warning")]


def check_onepager(written: dict, resolved: dict, playbook: dict) -> list[dict]:
    """All 7 sections, the title parts and the length limits per language.

    Called by: run().
    """
    page = written["onepager"]
    limits = playbook["limits"][resolved["language"]]
    missing = [name for name, ok in [
        ("title (company, framework, deadline)", page["company"] and page["framework"] and page["deadline"]),
        ("situation", page["situation"]), ("why now", page["why_now"]),
        ("3 steps", len(page["steps"]) == 3 and all(s["title"] and s["text"] for s in page["steps"])),
        ("timeline (3–5 items)", 3 <= len(page["timeline"]) <= 5), ("next steps", page["next_steps"]),
        ("open questions", page["open_questions"])] if not ok]
    if re.match(r"(by|bis)\s", page["deadline"], re.IGNORECASE):
        missing.append(f"deadline '{page['deadline']}' starts with by/bis (the title adds it)")
    # (field, its texts, limit key). Long text would be cut off on the fixed A4 page.
    measured = [("situation", [page["situation"]], "situation"), ("why now", [page["why_now"]], "why_now"),
                ("step title", [s["title"] for s in page["steps"]], "step_title"),
                ("step text", [s["text"] for s in page["steps"]], "step_text"),
                ("timeline", [m["what"] for m in page["timeline"]], "timeline_what"),
                ("next step", [m["what"] for m in page["next_steps"]], "next_step_what"),
                ("open question", page["open_questions"], "open_question")]
    too_long = [f"{label} has {len(t)} characters (max {limits[key]})"
                for label, texts, key in measured for t in texts if len(t) > limits[key]]
    return [result("onepager_sections", [f"missing: {m}" for m in missing]), result("onepager_lengths", too_long)]


def check_promises(written: dict, brief: Extraction, reviewed: bool = False) -> dict:
    """Every promise to check is a marker in BOTH outputs (followup_brief.md + CLAUDE.md).

    Example: the Jira marker in the email but not under open questions → error.
    Edge cases: after the AE's review (reviewed=True) a marker that's gone was answered or kept as a
        question on purpose, so it's only a yellow reminder; open markers still block Approve.
    Called by: run().
    """
    email_markers = set(re.findall(r"\[AE to confirm:[^\]]*\]", written["email"]["body"]))
    page_markers = set(written["onepager"]["open_questions"])
    checks = [p for p in brief.promises if p.kind != "send_material"]
    # The next-step date and deadline markers have their own place on the page, not under open questions.
    elsewhere = {m["when"] for m in written["onepager"]["next_steps"]} | {written["onepager"]["deadline"]}
    problems = [f"'{m}' is in the email but not under open questions"
                for m in sorted(email_markers - page_markers - elsewhere)]
    found = len(email_markers & page_markers)
    if found < len(checks):
        problems.append(f"{len(checks)} promises to check, only {found} marked in both outputs")
    if reviewed and problems:
        return result("promises_marked_in_both", ["after your edits, check every promise is answered: " + p
                                                  for p in problems], level="warning")
    return result("promises_marked_in_both", problems)


def check_next_step(written: dict, resolved: dict, dated: dict) -> dict:
    """The next-step date is verified, after today, and written the same way in both outputs.

    Example: Brandtwerk → email "Thursday, 12 March, 10:00", one-pager "Thu, 12 March, 10:00".
    Edge cases: no next step agreed → OK here (it is a marker, which blocks Approve on its own).
    Called by: run().
    """
    if resolved["fields"]["next_step"]["status"] != "ok":
        return result("next_step_date", [], ok_detail="no next step agreed: marked for the AE")
    step = dated["next_step"]
    if step["status"] != "ok":
        return result("next_step_date", [f"date couldn't be verified ({'; '.join(step['problems'])})"])
    problems = []
    if step["date"] <= dated["today"]:
        problems.append(f"{step['date']} is not after today ({dated['today']})")
    if step["long"] not in written["email"]["body"]:
        problems.append(f"email doesn't show '{step['long']}'")
    if written["onepager"]["next_steps"][0]["when"] != step["short"]:
        problems.append(f"one-pager doesn't show '{step['short']}'")
    return result("next_step_date", problems, ok_detail=step["long"])


def check_language(written: dict, brief: Extraction, tr: dict, resolved: dict) -> dict:
    """The transcript's language (by code), Claude's reading and the email all agree.

    Example: a German call with an English email → error.
    Called by: run().
    """
    spoken = detect_language(" ".join(t["text"] for t in tr["turns"]))
    wanted = resolved["language"]
    problems = []
    if spoken != brief.language:
        problems.append(f"the call sounds {spoken}, Claude read it as {brief.language}")
    if detect_language(written["email"]["body"]) != wanted:
        problems.append(f"the email isn't in {wanted}")
    return result("language", problems, ok_detail=wanted)


# --- Optional: Claude looks for reworded leaks ---------------------------------------------------

class LeakFinding(BaseModel):
    text: str
    internal: str
    why: str


class LeakReview(BaseModel):
    findings: list[LeakFinding]


def leak_review(written: dict, brief: Extraction, llm: dict) -> dict:
    """Ask Claude whether the draft hints at an internal item in other words (a warning only).

    Example: "a big share of your business" → warning "reveals: the contract is a third of their revenue".
    Edge cases: no internal items → no call; Claude fails → a warning that the review didn't run.
    Cached by draft, so a rerun makes 0 calls.
    Called by: run() when config.yaml followup.leak_review is true.
    """
    if not brief.internal:
        return result("leak_review", [], level="warning", ok_detail="nothing internal in the call")
    instructions = LEAK_PROMPT.read_text()
    user_text = json.dumps({"internal": [i.text for i in brief.internal], "draft": customer_prose(written)},
                           ensure_ascii=False, indent=1)
    key = cache_key("followup_leak_review", llm["settings"]["model"], instructions, {"user": user_text})
    cached = db.load_cached(llm["conn"], key, NEVER_EXPIRES)
    if cached:
        review = LeakReview.model_validate(cached[1])
    else:
        try:
            review, problem, cost, _ = ask_claude(llm, request_args(llm["settings"], instructions, user_text),
                                                  LeakReview, "leak_review")
        except Exception as error:   # noqa: BLE001 - an OPTIONAL review must never block Approve
            # e.g. no usable Claude key ("Could not resolve authentication method"): the code checks
            # still decide; the AE sees that this extra review didn't run.
            log.warning("leak review failed: %s", error)
            review, problem, cost = None, "Claude couldn't be reached; check ANTHROPIC_API_KEY in .env", 0.0
        llm["cost"] += cost
        llm["counts"]["leak_review_requests"] += 1
        if review is None:
            return result("leak_review", [f"the extra leak review didn't run ({problem})"], level="warning")
        db.save_cached(llm["conn"], key, 200, review.model_dump())
    return result("leak_review", [f"\"{f.text}\" may reveal: {f.internal} ({f.why})" for f in review.findings],
                  level="warning", ok_detail="no reworded leaks found")


# --- Entry point and gates for the app --------------------------------------------------------

def run(written: dict, brief: Extraction, tr: dict, resolved: dict, dated: dict, company: dict | None,
        task1: dict | None, cfg: dict, playbook: dict, llm: dict | None = None,
        reviewed: bool = False) -> list[dict]:
    """Run every check on one draft.

    Args:
        written: from write.run() (email, onepager, facts).
        brief, tr, resolved, dated, company, task1: from the earlier steps.
        cfg, playbook: the config and playbook.yaml.
        llm: pass it to also run the optional Claude leak review.
        reviewed: True when the AE has edited the draft (pipeline.recheck): a promise marker the AE
            answered is no longer an error (in check_email and check_promises).
    Returns:
        [{"name", "ok", "level", "detail"}, …] in the order the app shows them.
    Example: [c["name"] for c in run(…) if not c["ok"]] -> [] for the Brandtwerk golden case
    Called by: followup/pipeline.py, followup/app.py (again after every AE edit).
    """
    # What the AE typed in the form counts as a source for the quote check (e.g. the call date).
    confirmed = [str(f["value"]) for f in resolved["fields"].values()
                 if f["source"] == "AE" and isinstance(f["value"], (str, dt.date))]
    checks = [*check_quotes(brief, tr, confirmed), check_numbers(written, dated, brief), check_internal(written, cfg, task1),
              check_frameworks(written), check_tools(written), check_people(written, brief, company),
              *check_email(written, brief, resolved, playbook, reviewed), *check_onepager(written, resolved, playbook),
              check_promises(written, brief, reviewed), check_next_step(written, resolved, dated),
              check_language(written, brief, tr, resolved)]
    if llm and cfg["followup"]["leak_review"]:
        checks.append(leak_review(written, brief, llm))
    failed = [c["name"] for c in checks if not c["ok"]]
    log.info("checks: %d run, %s", len(checks), f"not ok: {', '.join(failed)}" if failed else "all ok")
    return checks


def open_markers(written: dict) -> list[str]:
    """Every "[AE to confirm: …]" still in the email or one-pager (each blocks Approve).

    Example: open_markers(brandtwerk_draft) -> ["[AE to confirm: Jira integration]", …]
    Called by: blocking(), followup/app.py (highlights them).
    """
    text = written["email"]["body"] + "\n" + json.dumps(written["onepager"], ensure_ascii=False)
    return sorted(set(re.findall(r"\[AE to confirm:[^\]]*\]", text)))


def blocking(checks: list[dict], written: dict) -> list[str]:
    """Why Approve is blocked: red checks and open markers. Empty → the AE may approve.

    Example: blocking(checks, brandtwerk_draft) -> ["3 open markers: …"]
    Edge cases: the AE can still override with a note (app.py records it).
    Called by: followup/pipeline.py, followup/app.py.
    """
    reasons = [f"{c['name']}: {c['detail']}" for c in checks if not c["ok"] and c["level"] == "error"]
    markers = open_markers(written)
    if markers:
        reasons.append(f"{len(markers)} open markers: {', '.join(markers)}")
    return reasons
