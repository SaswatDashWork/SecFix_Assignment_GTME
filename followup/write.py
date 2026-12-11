"""Task 2, step 6, write: Claude writes the prose, code builds the email and one-pager around it.

Claude (LLM call 2) gets ONLY the "facts": the call brief's customer-safe items, the resolved
fields, the verified dates, the customer-safe company data and the playbook. It never sees the
brief's `internal` list or Task 1's notes, so it can't leak them. It returns a Draft: the
sentences, paragraphs, steps and timeline.

Code then assembles the exact kit layout around that prose: subject, greeting, headings,
the dates (from dates.py), every "[AE to confirm: …]" marker, the sign-off and the one-pager
JSON. So the format always matches the kit examples, whatever Claude writes, and every promise
to check becomes a marker in BOTH outputs.

Pipeline:  extract → fields → dates → company → THIS (write) → checks → render

Input: brief (extract), resolved (fields), dated (dates), company (company), llm, cfg, playbook.
Output: {"email": {to, subject, body, text}, "onepager": OnePager dict, "draft", "facts",
         "problems": [things the AE should look at], "problem": AE message | None, "cached", "cost"}

Rules implemented: followup_brief.md (email structure, one-pager sections, markers, nothing
internal); CLAUDE.md "Output must match the kit examples' format exactly", "Formal address",
"No promises in the call: email part 4 is dropped", "the price range always appears under
open questions", "Regenerate reruns only the writer".

LIVE CHANGES:
    Fixed email words, labels, limits     → playbook.yaml (email, labels, limits).
    Supported tools for the steps         → playbook.yaml `integrations`.
    What Claude writes / how              → prompts/write.md (+ models.Draft for a new piece).
    Who is the main contact               → config.yaml `followup.seniority`.
"""
import datetime as dt
import json
import logging
import re
from pathlib import Path

from common import db
from common.config import PROJECT_ROOT
from common.llm import NEVER_EXPIRES, cache_key
from followup import dates
from followup.extract import ask_claude, request_args
from followup.fields import HONORIFICS, confirm, marker, name_key, required_missing
from followup.models import Draft, Extraction, OnePager
from gtm.contacts import map_title

log = logging.getLogger(__name__)

PROMPT_FILE = Path(__file__).parent / "prompts" / "write.md"
# The kit example in the call's language is the style reference (Kleefeld EN, Medivio DE).
EXAMPLES = {"en": PROJECT_ROOT / "data" / "followup_examples" / "example_1_kleefeld_data.md",
            "de": PROJECT_ROOT / "data" / "followup_examples" / "example_2_medivio_systems.md"}
TASK = "followup_write"                 # cache-key prefix
# "by the end of June" → "end of June", "bis Ende September" → "Ende September" (the title adds "by"/"bis").
DEADLINE_PREFIX = re.compile(r"^\s*(by|until|bis( zum)?)\s+(the\s+)?", re.IGNORECASE)
MESSAGES = {"form": "Please fill in the missing details first: {fields}."}


# --- Names and greeting ------------------------------------------------------------------

def plain_name(name: str) -> str:
    """The name without "Dr.", "Frau", … Example: plain_name("Dr. Jana Kessler") -> "Jana Kessler"."""
    return " ".join(HONORIFICS.sub("", name).split())


def first_name(name: str) -> str:
    """Example: first_name("Dr. Jana Kessler") -> "Jana". Called by: context(), greeting()."""
    return plain_name(name).split()[0]


def greeting(recipients: list[dict], formal: list[str], language: str, words: dict) -> tuple[str, str | None]:
    """The email's first line, as in the kit examples.

    Args:
        recipients: [{"name": …}] from fields.
        formal: how people were addressed formally in the call, e.g. ["Frau Kroker"].
        language: "en" / "de".
        words: playbook `email.<language>`.
    Returns:
        (greeting line, a note for the AE or None).
    Example: greeting([{"name": "Lea Brandt"}, {"name": "Felix Ott"}], [], "en", words) -> ("Hi Lea, hi Felix,", None)
             greeting([{"name": "Thomas Huber"}], ["Herr Huber"], "de", words) -> ("Hallo Herr Huber,", None)
    Edge cases: German without a formal form from the call → the full name (never a guessed
        Herr/Frau) and a note for the AE (CLAUDE.md "Formal address: never guess a gender").
    Called by: context().
    """
    names, unsure = [], []
    for person in recipients:
        if language != "de":
            names.append(first_name(person["name"]))
            continue
        last = name_key(person["name"]).split()[-1]
        # The call's own form, matched on the last name: "Frau Kroker" ↔ "Elsa Kroker".
        said = [f for f in formal if name_key(f).split()[-1] == last]
        names.append(said[0] if said else plain_name(person["name"]))
        if not said:
            unsure.append(plain_name(person["name"]))
    hello = words["hello"]
    line = ", ".join(f"{hello if i == 0 else hello.lower()} {n}" for i, n in enumerate(names)) + ","
    note = (f"Greeting uses the full name for {', '.join(unsure)} (no Herr/Frau in the call): check it."
            if unsure else None)
    return line, note


def main_contact(recipients: list[dict], cfg: dict) -> str:
    """The most senior attendee's first name (the one-pager screenshot says "Hi <name>!").

    Example: main_contact([{"name": "Tobias Wendt", "title": "Head of IT"},
                           {"name": "Dr. Jana Kessler", "title": "CTO"}], cfg) -> "Jana"
    Edge cases: unknown titles rank last; a tie keeps the call's order.
    Called by: context().
    """
    order = cfg["followup"]["seniority"]
    rank = lambda p: (order.index(persona) if (persona := map_title(p.get("title"), cfg["title_rules"])) in order
                      else len(order))
    return first_name(min(recipients, key=rank)["name"])        # min() keeps the first of equals


# --- Facts for Claude ------------------------------------------------------------------------

def match_tools(stack: list[str], integrations: list[dict]) -> tuple[list[str], list[str]]:
    """Split the customer's tools into ones Secfix connects to (by playbook name) and the rest.

    Example: match_tools(["Microsoft 365", "Jira", "M365"], playbook["integrations"])
             -> (["Microsoft 365"], ["Jira"])
    Called by: writer_facts().
    """
    supported, other = [], []
    for tool in stack:
        key = tool.lower().strip()
        hit = next((i["name"] for i in integrations if key in [i["name"].lower(), *i["aliases"]]), None)
        if hit and hit not in supported:
            supported.append(hit)
        elif not hit:
            other.append(tool)
    return supported, other


def context(brief: Extraction, resolved: dict, dated: dict, company: dict | None,
            playbook: dict, cfg: dict) -> dict:
    """Everything the assembly needs, worked out once from the earlier steps.

    Returns: {"language", "words", "recipients", "greeting", "ae", "ae_first", "company",
              "company_short", "logo", "contact", "framework", "deadline", "next_step_long",
              "next_step_short", "has_next_step", "promises", "questions", "has_price", "notes"}
    Example: context(brandtwerk…)["deadline"] -> "end of June"
    Called by: run().
    """
    fields, language = resolved["fields"], resolved["language"]
    words = playbook["email"][language]
    recipients = fields["recipients"]["value"]
    line, note = greeting(recipients, [f.text for f in brief.formal_address], language, words)
    ae = fields["ae"]["value"]
    name = company["name"] if company else fields["company"]["value"]
    short = company["short_name"] if company else name
    # Deadline as the title shows it: "end of June"; a deadline that didn't verify → its marker.
    deadline = (DEADLINE_PREFIX.sub("", dated["deadline"]["phrase"]) if dated["deadline"]["status"] == "ok"
                else marker("deadline", language, cfg))
    # Promises to CHECK something get a marker (NOTES.md assumption 1); ids P1, P2, … for Claude.
    promises = [{"id": f"P{i}", "what": p.what, "kind": p.kind, "check": p.kind != "send_material"}
                for i, p in enumerate(brief.promises, 1)]
    questions = [{"id": f"Q{i}", "text": q.text} for i, q in enumerate(brief.open_questions, 1)]
    return {
        "language": language, "words": words, "recipients": recipients, "greeting": line,
        "ae": ae, "ae_first": first_name(ae["name"]), "company": name, "company_short": short,
        "logo": fields["logo"]["value"], "contact": main_contact(recipients, cfg),
        "framework": fields["framework"]["value"], "deadline": deadline,
        "next_step_long": dated["next_step"]["long"], "next_step_short": dated["next_step"]["short"],
        "has_next_step": fields["next_step"]["status"] == "ok",
        "promises": promises, "questions": questions,
        "has_price": any(p["kind"] == "price" for p in promises), "notes": [note] if note else [],
    }


def fixed_email_words(ctx: dict) -> int:
    """How many words the code's own email parts take (greeting, headings, dates, markers, sign-off).

    Claude gets 150 minus this as its budget. Example: Brandtwerk ≈ 30.
    Called by: writer_facts().
    """
    markers = " ".join(confirm(p["what"]) for p in ctx["promises"] if p["check"])
    words = ctx["words"]
    text = " ".join([ctx["greeting"], words["heard"], words["next_step"], words["date_word"], ctx["next_step_long"],
                     markers, words["sign_off"], ctx["ae_first"]])
    return len(text.split())


def writer_facts(ctx: dict, brief: Extraction, resolved: dict, dated: dict, company: dict | None,
                 playbook: dict) -> dict:
    """The only things Claude may write from (JSON-ready). No internal items, no Task 1 notes.

    Example: writer_facts(…)["stack_supported"] -> ["Microsoft 365", "Azure", "Intune"]
    Called by: run().
    """
    fields, language = resolved["fields"], ctx["language"]
    texts = lambda items: [item.text for item in items]
    supported, other = match_tools(fields["stack"]["value"] or [], playbook["integrations"])
    frame = dated["frame"]
    as_text = lambda d: d.isoformat() if isinstance(d, dt.date) else d
    step = brief.next_step if ctx["has_next_step"] else None
    limits = playbook["limits"][language]
    return {
        "language": language, "company": ctx["company"], "company_short": ctx["company_short"],
        "industry": company.get("industry") if company else None,
        "location": fields["location"]["value"], "employees": fields["employees"]["value"],
        "what_they_do": brief.what_they_do.text if brief.what_they_do else None,
        "current_state": texts(brief.current_state), "pains": texts(brief.pains), "goals": texts(brief.goals),
        "trigger": brief.trigger.text if brief.trigger else None,
        "framework": ctx["framework"], "later_frameworks": fields["later_frameworks"]["value"] or [],
        "deadline": {"as_said": ctx["deadline"], "date": as_text(dated["deadline"]["date"])},
        "stack_supported": supported, "stack_not_supported": other,
        "next_step": ({"what": step.what, "who": step.who, "invite_by": step.invite_by,
                       "date": ctx["next_step_long"]} if step else None),
        "promises": ctx["promises"], "open_questions": ctx["questions"],
        # The AE's own words on duration and start ("Start in KW 14"), so the timeline can use them.
        "timeline_statements": texts(brief.timeline_statements),
        "recipients": [{"name": plain_name(r["name"]), "title": r.get("title")} for r in ctx["recipients"]],
        "main_contact": ctx["contact"], "ae_first_name": ctx["ae_first"],
        "timeline_frame": {
            "today": as_text(frame["today"]),
            "kickoff": as_text(frame["kickoff"]),
            "kickoff_month": dates.MONTHS[language][frame["kickoff"].month - 1],
            "prep_months": list(frame["prep_months"]),
            "source": "playbook" if frame["prep_source"] == "playbook" else "AE in the call",
            "ready_earliest": as_text(frame["ready_earliest"]), "ready_latest": as_text(frame["ready_latest"]),
            "deadline": as_text(frame["deadline"]), "deadline_label": frame["deadline_label"],
            "kickoff_needed_by": as_text(frame["kickoff_needed_by"]), "tight": frame["tight"]},
        "playbook_phases": playbook["frameworks"][ctx["framework"]]["phases"][language],
        "playbook_steps": playbook["steps"][language],
        "limits": limits, "email_words_left": limits["email_words"] - fixed_email_words(ctx),
    }


def load_instructions(language: str) -> str:
    """The writing instructions + the kit example in the call's language + the answer schema.

    Example: "Medivio" in load_instructions("de") -> True
    Called by: run().
    """
    schema = json.dumps(Draft.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    return (PROMPT_FILE.read_text()
            + "\n\n# Example\n\n" + EXAMPLES[language].read_text()
            + "\n\n# Answer format\n\nAnswer with ONE JSON object and nothing else. "
              "It must match this JSON schema exactly:\n\n" + schema)


# --- Assembly (code, the kit layout) ------------------------------------------------------------

def labels_by_id(items: list, draft_labels: list, problems: list[str], fallback: str) -> dict[str, str]:
    """Claude's marker labels by id; a missing one falls back to the brief's own words.

    Example: labels_by_id([{"id": "P1", "what": "Send a price range"}], [MarkerLabel(id="P1", label="price range")],
                          [], "what") -> {"P1": "price range"}
    Called by: markers().
    """
    given = {m.id: m.label for m in draft_labels}
    out = {}
    for item in items:
        if item["id"] not in given:
            problems.append(f"No marker label from Claude for {item['id']}: the call's words are used.")
        out[item["id"]] = given.get(item["id"], item[fallback])
    return out


def markers(draft: Draft, ctx: dict, problems: list[str]) -> tuple[list[str], list[str]]:
    """The promise markers (email + one-pager) and the one-pager's open questions.

    Example: Brandtwerk -> (["[AE to confirm: Jira integration]", "[AE to confirm: price range]",
             "[AE to confirm: automotive reference call]"], [those three + "[AE to confirm: Scope: …]"])
    Edge cases: no price promise → the price range is still an open question (both kit examples).
    Called by: assemble_email(), assemble_onepager().
    """
    checks = [p for p in ctx["promises"] if p["check"]]
    promise_labels = labels_by_id(checks, draft.promise_labels, problems, "what")
    question_labels = labels_by_id(ctx["questions"], draft.question_labels, problems, "text")
    promise_markers = [confirm(promise_labels[p["id"]]) for p in checks]
    open_questions = promise_markers + [confirm(question_labels[q["id"]]) for q in ctx["questions"]]
    if not ctx["has_price"]:
        open_questions.append(confirm(ctx["words"]["price_label"]))
    return promise_markers, open_questions


def assemble_email(draft: Draft, ctx: dict, problems: list[str]) -> dict:
    """The email in the kit layout (markdown bold kept, as in the examples).

    Returns: {"to": ["Name <email>"], "subject", "body", "text"} (text = To/Subject lines + body).
    Example body (Kleefeld):
        Hi Lea, hi Felix,\\n\\nthanks for …\\n\\nWhat we heard:\\n- …\\n\\n**Next step:** platform demo with your
        CEO Martin on Wednesday, 18 March, 15:00.\\n\\nAs promised, I'll … [AE to confirm: price range]\\n\\nBest,\\nLena
    Edge cases: no next step agreed → "**Next step:** [AE to confirm: …]"; no promises → part 4 dropped.
    Called by: run().
    """
    words = ctx["words"]
    promise_markers, _ = markers(draft, ctx, problems)
    lines = [ctx["greeting"], "", draft.intro, "", words["heard"], *[f"- {b}" for b in draft.heard], ""]
    if ctx["has_next_step"] and draft.next_step_text:
        lines += [f"{words['next_step']} {draft.next_step_text} {words['date_word']} {ctx['next_step_long']}.", ""]
    else:
        lines += [f"{words['next_step']} {ctx['next_step_long']}", ""]
    # Part 4: the promise sentence + one marker per promise to check; dropped when there's neither.
    promise = " ".join(part for part in [draft.promise_sentence, *promise_markers] if part)
    if promise:
        lines += [promise, ""]
    lines += [words["sign_off"], ctx["ae_first"]]
    body = "\n".join(lines)
    to = [f"{plain_name(r['name'])} <{r['email']}>" for r in ctx["recipients"]]
    subject = words["subject"].format(company_short=ctx["company_short"])
    return {"to": to, "subject": subject, "body": body, "text": email_text(to, subject, body, words)}


def email_text(to: list[str], subject: str, body: str, words: dict) -> str:
    """The email as one text file, in the kit layout: To line, Subject line, blank line, body.

    Example: email_text(["Jana Kessler <jana@x.de>"], "Brandtwerk Software × Secfix: …", "Hi Jana,…",
             playbook["email"]["en"]) -> "To: Jana Kessler <jana@x.de>\\nSubject: Brandtwerk …\\n\\nHi Jana,…\\n"
    Called by: assemble_email(), followup/app.py (after the AE edits the email).
    """
    return f"To: {', '.join(to)}\n{words['subject_label']} {subject}\n\n{body}\n"


def assemble_onepager(draft: Draft, ctx: dict, playbook: dict, problems: list[str]) -> OnePager:
    """The one-pager JSON for render.py, keys exactly as example_kleefeld_data.json.

    Example: assemble_onepager(…).next_steps[0] -> {"when": "Thu, 12 March, 10:00",
             "what": "Demo with your CEO Michael (Lena sends the invite)"}
    Called by: run().
    """
    words = ctx["words"]
    _, open_questions = markers(draft, ctx, [])          # problems already noted by the email
    next_steps = []
    if ctx["has_next_step"] and draft.meeting_what:
        next_steps.append({"when": ctx["next_step_short"], "what": draft.meeting_what})
    elif not ctx["has_next_step"]:
        next_steps.append({"when": ctx["next_step_short"], "what": words["no_next_step"]})
    next_steps += [{"when": words["this_week"], "what": item} for item in draft.promise_items]
    return OnePager(
        language=ctx["language"], company=ctx["company"], company_short=ctx["company_short"],
        company_logo=ctx["logo"], contact_first_name=ctx["contact"], framework=ctx["framework"],
        deadline=ctx["deadline"], situation=draft.situation, why_now=draft.why_now, steps=draft.steps,
        timeline=draft.timeline, next_steps=next_steps, open_questions=open_questions,
        ae=ctx["ae"], labels=playbook["labels"][ctx["language"]])


def keep_as_question(text: str, ae_first: str, language: str, playbook: dict) -> str:
    """At review, an open-question marker the AE keeps is rewritten for the customer (kit JSON style).

    Example: keep_as_question("[AE to confirm: price range]", "Lena", "en", playbook)
             -> "Price range for your scope (Lena)"
             keep_as_question("[AE to confirm: Anbindung eigenes Rechenzentrum]", "Jonas", "de", playbook)
             -> "Anbindung eigenes Rechenzentrum (Jonas)"
    Called by: followup/app.py (review), tests.
    """
    words = playbook["email"][language]
    label = text.removeprefix("[AE to confirm: ").removesuffix("]").strip()
    if label.lower() == words["price_label"].lower():
        return words["price_question"].format(ae=ae_first)
    return f"{label[:1].upper()}{label[1:]} ({ae_first})"


# --- Entry point ------------------------------------------------------------------------------

def run(brief: Extraction, resolved: dict, dated: dict, company: dict | None, llm: dict,
        cfg: dict, playbook: dict, attempt: int = 0, feedback: str | None = None) -> dict:
    """Write the email and the one-pager for one call.

    Args:
        brief, resolved, dated, company: from extract, fields, dates, company.
        llm: from common.llm.make_llm(cfg, conn, "followup_llm").
        cfg, playbook: the config and playbook.yaml.
        attempt: 0 normally; "Regenerate" in the app passes 1, 2, … for a fresh draft
            (part of the cache key, so the same attempt again costs 0 calls).
        feedback: what was wrong with the last draft, e.g. "the one-pager is 57 px too tall";
            pipeline.py passes it for the automatic "shorten" retry (also part of the cache key).
    Returns:
        {"email", "onepager", "draft", "facts", "problems", "problem", "cached", "cost"}.
    Example: run(…)["email"]["subject"] -> "Brandtwerk Software × Secfix: summary and next steps"
    Edge cases: required fields missing → no call, a message naming them; Claude fails → its
        plain AE message (extract.MESSAGES), nothing assembled.
    Called by: followup/pipeline.py, followup/app.py.
    """
    empty = {"email": None, "onepager": None, "draft": None, "facts": None, "problems": [], "cached": False, "cost": 0.0}
    missing = required_missing(resolved)
    if missing:
        return empty | {"problem": MESSAGES["form"].format(fields=", ".join(f.replace("_", " ") for f in missing))}

    ctx = context(brief, resolved, dated, company, playbook, cfg)
    facts = writer_facts(ctx, brief, resolved, dated, company, playbook)
    settings, conn = llm["settings"], llm["conn"]
    instructions = load_instructions(ctx["language"])
    user_text = "facts:\n" + json.dumps(facts, ensure_ascii=False, indent=1)
    if feedback:
        user_text += "\n\nfeedback on the last draft (fix this):\n" + feedback
    key = cache_key(TASK, settings["model"], instructions, {"user": user_text, "attempt": attempt})
    cached = db.load_cached(conn, key, NEVER_EXPIRES)
    if cached:
        llm["counts"]["write_cache_hits"] += 1
        draft, problem, cost = Draft.model_validate(cached[1]), None, 0.0
    else:
        draft, problem, cost, _ = ask_claude(llm, request_args(settings, instructions, user_text), Draft, "write")
        llm["cost"] += cost
        llm["counts"]["write_requests"] += 1
        if draft is not None:
            db.save_cached(conn, key, 200, draft.model_dump(mode="json"))
    if draft is None:
        return empty | {"problem": problem, "cost": cost, "facts": facts}

    # Things the AE should look at (the hard checks are in checks.py).
    problems = list(ctx["notes"])
    email = assemble_email(draft, ctx, problems)
    onepager = assemble_onepager(draft, ctx, playbook, problems)
    problems += [f"Timeline: {p}" for p in dates.check_timeline_labels(
        [m.model_dump() for m in draft.timeline], dated["frame"])]
    log.info("write: %s, %d problems, cost $%.3f", "cached" if cached else "new draft", len(problems), cost)
    return {"email": email, "onepager": onepager.model_dump(), "draft": draft, "facts": facts,
            "problems": problems, "problem": None, "cached": bool(cached), "cost": cost}
