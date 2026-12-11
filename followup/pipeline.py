"""Task 2 orchestrator: one call transcript + one company → a reviewed email and one-pager.

The whole Task 2 pipeline reads top to bottom in run(): each step is one line,
`x = <step>.run(...)`, and each step file has its module map in docs/MODULES.md.
Both the command line (followup/__main__.py) and the AE's screen (followup/app.py) call run(),
so they always behave the same.

    transcript → extract (Claude) → company → fields → dates → write (Claude) → checks → render
                                                                      ↑ one "shorten" retry if the page overflows

run() stops early, with a plain message for the AE, when:
- the transcript can't be used (empty, too short, too long, not a sales call)  → stage "problem"
- a required field is missing (call date, AE, recipients, …)                 → stage "form"
Otherwise it returns the draft with every check                                → stage "draft"
and, if asked to approve and nothing blocks (or the AE overrides with a note)   → stage "approved".

Rules implemented: brief "One command runs each task", "Running it twice gives no
unnecessary API or LLM calls" (every step is cached), "the AE approves before anything is
sent" (approve()); CLAUDE.md "Task 2 design" (order of the steps, review, override with a note).

LIVE CHANGES:
    Add, remove or reorder a step   → the step lines in run().
    Automatic shorten retries        → config.yaml `followup.shorten_retries`.
"""
import datetime as dt
import json
import logging
import shutil
from pathlib import Path

from followup import checks, company, dates, extract, fields, render, transcript, write

log = logging.getLogger(__name__)


def today_for(resolved: dict, today: dt.date | None) -> dt.date:
    """The day the follow-up is written: given, else the day after the call (brief: within 24 hours).

    Example: today_for(brandtwerk_resolved, None) -> date(2026, 3, 4)   (call on Tue 3 March)
    Called by: run().
    """
    if today:
        return today
    return dt.date.fromisoformat(resolved["fields"]["call_date"]["value"]) + dt.timedelta(days=1)


def layout_feedback(layout: list[dict]) -> str | None:
    """What to tell the writer when the page overflows or a line is too long; None when all is fine.

    Example: layout_feedback([{"name": "onepager_fits_the_page", "ok": False, "level": "error",
             "detail": "the content is 57 px taller …"}]) -> "The one-pager doesn't fit on one A4 page: …"
    Edge cases: a yellow "page is full" warning isn't worth a retry (nothing is cut off).
    Called by: run().
    """
    red = [c["detail"] for c in layout if not c["ok"] and c["level"] == "error"]
    if not red:
        return None
    return ("The one-pager doesn't fit on one A4 page: " + "; ".join(red) + ". Make every one-pager "
            "field about 25% shorter (situation, steps, timeline, next steps), keep all facts and markers, "
            "and keep the email as it was.")


def approve(state: dict, override_note: str | None = None) -> dict:
    """The AE approves the draft: allowed only if nothing blocks it, or with a note explaining why.

    Copies the final files into output/<company>/approved/ with approval.json (who, when, what was
    overridden). A later draft (rerun, Regenerate) only rewrites the draft files one folder up, so
    what was approved and sent is never overwritten.
    Args:
        state: the result of run() at stage "draft".
        override_note: the AE's reason for approving despite red checks or open markers.
    Returns:
        The state with stage "approved", or unchanged with a message saying what still blocks.
    Example: approve(brandtwerk_state) -> stage "draft", message "Approve is blocked: 4 open markers …"
    Called by: run() (CLI --approve), followup/app.py (the Approve button).
    """
    if state["blocking"] and not (override_note and override_note.strip()):
        return state | {"message": "Approve is blocked: " + " | ".join(state["blocking"])
                                   + ". Resolve these, or approve with a note explaining why."}
    record = {"approved_at": dt.datetime.now().isoformat(timespec="seconds"),
              "ae": state["written"]["onepager"]["ae"], "override_note": override_note,
              "overridden": state["blocking"],
              # File names only (same folder): no local paths like /Users/<name>/… in a committed file.
              "files": {k: Path(v).name for k, v in state["rendered"]["files"].items() if v}}
    approved = Path(state["rendered"]["folder"]) / "approved"
    shutil.rmtree(approved, ignore_errors=True)          # a re-approval replaces the old approved set
    approved.mkdir(parents=True)
    for file in state["rendered"]["files"].values():
        if file:
            shutil.copy2(file, approved)                 # copy2 keeps the file's timestamps
    path = approved / "approval.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    log.info("approved by %s%s", record["ae"]["name"], " (override)" if state["blocking"] else "")
    return state | {"stage": "approved", "approval": record,
                    "message": "Approved. The email and PDF are ready to send from " + str(path.parent)}


def recheck(state: dict, cfg: dict, playbook: dict, llm: dict | None, folder: Path | None = None) -> dict:
    """After the AE edits the draft: run every check and render the files again, on the edited text.

    The writer is NOT called again: the AE's words are kept exactly. Only the optional Claude
    leak review may run once for the new text (cached per text).
    Args:
        state: a "draft" state whose state["written"] holds the AE's edited email and one-pager.
        llm: the Claude client for the leak review (None = skip it).
    Returns:
        The state with fresh checks, files and blockers.
    Example: recheck(state_with_jira_answered, …)["blocking"] -> ["3 open markers: …"]   (was 4)
    Called by: followup/app.py ("Check again", and always before "Approve").
    """
    written = state["written"]
    found_checks = checks.run(written, state["brief"], state["tr"], state["resolved"], state["dated"],
                              state["company"], state["task1"], cfg, playbook, llm, reviewed=True)
    rendered = render.run(written, state["dated"], folder or (Path(state["rendered"]["folder"])
                                                              if state["rendered"] else None))
    all_checks = found_checks + rendered["checks"]
    return state | {"checks": all_checks, "rendered": rendered, "message": rendered["problem"],
                    "blocking": checks.blocking(all_checks, written)}


def run(text: str, domain: str | None, cfg: dict, playbook: dict, client: dict, llm: dict,
        ae_input: dict | None = None, today: dt.date | None = None, attempt: int = 0,
        folder: Path | None = None) -> dict:
    """Run every Task 2 step for one call.

    Args:
        text: the transcript, in any format.
        domain: the company's website (any form: "brandtwerk-software.de", "https://www.x.de/").
        cfg, playbook: config.yaml and playbook.yaml.
        client: the vendor API client (api_client.make_client); its SQLite file holds every cache.
        llm: the Claude client (common.llm.make_llm(cfg, conn, "followup_llm")).
        ae_input: what the AE entered in the form, e.g. {"call_date": "2026-03-10", "ae": "Lena Vogt"}.
        today: the day the follow-up is written (default: the day after the call).
        attempt: 0, or 1, 2, … when the AE clicks "Regenerate" (a fresh draft from the writer).
        folder: where the files go (default output/<company>/).
    Returns:
        {"stage": "problem" | "form" | "draft", "message", "tr", "brief", "company", "task1",
         "resolved", "dated", "written", "checks", "rendered", "blocking", "warnings"}
    Example: run(open("data/call_transcript.md").read(), "brandtwerk-software.de", …)["stage"] -> "draft"
    Called by: followup/__main__.py (CLI), followup/app.py.
    """
    state = {"stage": "problem", "message": None, "tr": None, "brief": None, "company": None, "task1": None,
             "resolved": None, "dated": None, "written": None, "checks": [], "rendered": None,
             "blocking": [], "warnings": []}

    # 1. Transcript → numbered turns (code). 2. Claude reads the call (cached).
    tr = transcript.run(text, cfg)
    extracted = extract.run(tr, llm)
    brief = extracted["brief"]
    # The call had no date (common in VTT/Zoom exports) and the AE has now given one: read the call
    # again WITH the date, so "Friday the 13th" or "end of Q3" become real dates. One extra call,
    # only in this case, cached like every other. Other AE fields don't need a re-read.
    if brief and not (brief.call_date and brief.call_date.date) and (ae_input or {}).get("call_date"):
        extracted = extract.run(tr, llm, {"call_date": str(ae_input["call_date"])})
    state |= {"tr": tr, "brief": extracted["brief"]}
    if extracted["brief"] is None or extracted["problem"]:
        return state | {"message": extracted["problem"]}

    # 3. Company facts, logo, people (vendor, cached) + the AE-only Task 1 panel.
    found = company.run(domain, client, cfg)
    state |= {"company": found["company"], "task1": found["task1"]}
    if found["problem"]:
        state["warnings"].append(found["problem"])      # not fatal: the AE fills the company fields

    # 4. Every field with its source; missing required fields → the AE form, nothing written yet.
    resolved = fields.resolve(extracted["brief"], found["company"], ae_input, cfg)
    state |= {"resolved": resolved, "warnings": state["warnings"] + resolved["warnings"]}
    missing = fields.required_missing(resolved)
    if missing:
        return state | {"stage": "form", "message": write.MESSAGES["form"].format(
            fields=", ".join(m.replace("_", " ") for m in missing))}

    # 5. Dates verified and formatted (code).
    dated = dates.run(resolved, today_for(resolved, today), playbook, cfg)

    # 6–8. Claude writes; code checks and renders. If the page overflows, one "shorten" retry.
    feedback = None
    for retry in range(cfg["followup"]["shorten_retries"] + 1):
        written = write.run(extracted["brief"], resolved, dated, found["company"], llm, cfg, playbook,
                            attempt=attempt, feedback=feedback)
        if written["problem"]:
            return state | {"dated": dated, "message": written["problem"]}
        found_checks = checks.run(written, extracted["brief"], tr, resolved, dated, found["company"],
                                  found["task1"], cfg, playbook, llm)
        rendered = render.run(written, dated, folder)
        # A red layout check, or a one-pager line over its length limit, gets one automatic rewrite.
        feedback = layout_feedback(rendered["checks"] + [c for c in found_checks if c["name"] == "onepager_lengths"])
        if feedback is None:
            break
        log.info("the one-pager doesn't fit (try %d): asking the writer to shorten it", retry + 1)

    all_checks = found_checks + rendered["checks"]
    return state | {"stage": "draft", "dated": dated, "written": written, "checks": all_checks,
                    "rendered": rendered, "blocking": checks.blocking(all_checks, written),
                    "warnings": state["warnings"] + written["problems"],
                    "message": rendered["problem"]}
