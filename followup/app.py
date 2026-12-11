"""Task 2 review screen for AEs: transcript in → email + one-pager out, reviewed and approved.

Start it from the project root (venv active, vendor API running for companies not seen before):
    streamlit run followup/app.py
It opens in the browser. What the AE does:
    1. Left sidebar: paste or upload the transcript, type the company's website (or its name, to
       search the Task 1 list), click "Create draft".
    2. If the call doesn't say something the draft needs (call date, AE, recipients, …), a small form
       asks for it, pre-filled with what Claude found. Generic speakers ("Speaker 1") are confirmed here.
    3. Review: the email on the left, the one-pager preview on the right, every field editable,
       [AE to confirm: …] markers highlighted, every check as a green/red/yellow line.
       "Keep as question" turns an open-question marker into the customer wording.
    4. "Check again" re-runs every check and the PDF on the edited text (no new draft).
       "Regenerate" asks the writer for a fresh draft (edits are lost).
       "Approve" re-checks first, then is blocked while a red check or a marker remains,
       unless the AE writes a note (recorded in approval.json).
    5. Download the email (.eml, PDF attached) and the PDF.

Where it sits: the AE's screen → followup/pipeline.py (run, recheck, approve) → every step.
The CLI (followup/__main__.py) calls the same pipeline functions, so both behave the same.
Rules implemented: brief "simple interface, AEs are not technical", "review step where the AE
approves before anything is sent"; CLAUDE.md step 7 (layout, badges, editable fields, Data used panel,
AE-only Task 1 panel, override note) and "error messages for a non-technical AE, never a stack trace".

Streamlit in one line: the whole script runs again from the top on every click; st.session_state is the
memory that survives those reruns (here: the pipeline state, the inputs, and every edited field).

LIVE CHANGES:
    Wording on the screen         → the st.* lines in the *_screen functions.
    A new field in the AE form    → form_screen() (and config.yaml followup.fields).
    Error message for the AE      → PLAIN_ERROR.
"""
import logging
import re
import sys
from pathlib import Path

# `streamlit run followup/app.py` puts followup/ on the import path, not the project root:
# add the root so `common` and `followup` import the same way as in the CLI and the tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st                                    # noqa: E402  (after the path fix above)

from common import api_client, db                         # noqa: E402
from common import llm as L                               # noqa: E402
from common.config import PROJECT_ROOT, load_config, load_playbook  # noqa: E402
from common.log import setup_logging                      # noqa: E402
from followup import company, fields, pipeline, write  # noqa: E402

log = logging.getLogger("followup.app")

# "[AE to confirm: price range]" → group 1 = "price range". Used to highlight markers.
MARKER = re.compile(r"\[AE to confirm: ([^\]]*)\]")
FRAMEWORKS = ["ISO 27001", "TISAX AL2", "SOC 2"]
LANGUAGES = {"en": "English", "de": "German"}
ICONS = {"ok": "✅", "error": "❌", "warning": "⚠️"}
# LIVE CHANGE: what the AE sees when something unexpected breaks (the details go to the log).
PLAIN_ERROR = ("Something went wrong while making the draft. Nothing was sent. Try again; if it happens "
               "again, send this log file to the tool's owner: {log}")
NO_KEY_ERROR = ("The tool can't reach Claude: the Claude key is missing or empty. Nothing was sent. "
                "Ask the tool's owner to set ANTHROPIC_API_KEY in the .env file and restart the app.")


# --- Pure helpers (tested in tests/test_followup_app.py) -----------------------------------------

def highlight(text: str) -> str:
    """Markdown with every [AE to confirm: …] marker on an orange background, for the email preview.

    Example: highlight("Jira [AE to confirm: Jira integration]")
             -> "Jira :orange-background[AE to confirm: Jira integration]"
    Edge cases: markdown joins single line breaks ("Best,\nLena" → "Best, Lena"); two spaces before
        each line break keep them, as in the email.
    Called by: review_screen().
    """
    return MARKER.sub(r":orange-background[AE to confirm: \1]", text).replace("\n", "  \n")


def badge(check: dict) -> str:
    """One check as a line for the screen: icon, name, detail.

    Example: badge({"name": "email_length", "ok": True, "level": "error", "detail": "119 words"})
             -> "✅ **email length**: 119 words"
    Called by: review_screen().
    """
    icon = ICONS["ok"] if check["ok"] else ICONS[check["level"]]
    return f"{icon} **{check['name'].replace('_', ' ')}**: {check['detail']}"


def edited_written(written: dict, email: dict, onepager: dict, words: dict) -> dict:
    """The draft with the AE's edits put in; the email's text file is rebuilt from them.

    Args:
        written: the draft from write.run() (not changed: a new dict is returned).
        email: {"to": "Jana Kessler <jana@x.de>, Tobias …", "subject": …, "body": …} as edited.
        onepager: the edited one-pager keys, e.g. {"situation": …, "open_questions": [...]}.
        words: playbook["email"][language] (for the "Subject:" label).
    Returns:
        A new written dict, ready for pipeline.recheck().
    Example: edited_written(w, {"to": "A <a@x.de>", "subject": "S", "body": "B"}, {"situation": "…"}, words)
             ["email"]["to"] -> ["A <a@x.de>"]
    Edge cases: empty open questions (the AE cleared one) are dropped.
    Called by: apply_edits().
    """
    to = [part.strip() for part in email["to"].split(",") if part.strip()]   # names never contain commas
    new_email = {"to": to, "subject": email["subject"], "body": email["body"],
                 "text": write.email_text(to, email["subject"], email["body"], words)}
    new_onepager = written["onepager"] | onepager
    new_onepager["open_questions"] = [q for q in new_onepager["open_questions"] if q.strip()]
    return written | {"email": new_email, "onepager": new_onepager}


# --- Actions (each opens its own clients: Streamlit may run a click on another thread, and an
#     SQLite connection must stay on the thread that opened it) -------------------------------------

@st.cache_resource
def start_logging() -> Path:
    """One log file per app session in output/followup_logs/ (cached: not one per click)."""
    return setup_logging(PROJECT_ROOT / "output" / "followup_logs")


def clients(cfg: dict) -> tuple[dict, dict]:
    """The vendor client and the Claude client, on the same SQLite cache."""
    client = api_client.make_client(cfg)
    return client, L.make_llm(cfg, client["conn"], "followup_llm")


def act(step, log_file: Path) -> None:
    """Run one action (create, recheck, approve) and keep its result; never show a stack trace.

    Args:
        step: a function with no arguments that returns the new pipeline state.
    Edge cases: a setup problem with a plain message (e.g. the API key is missing) is shown as is;
        anything else gets PLAIN_ERROR and the full details go to the log.
    Called by: the buttons in the *_screen functions.
    """
    st.session_state.pop("error", None)                # a new action starts with a clean screen
    try:
        with st.spinner("Working on it… a new call takes about a minute, a known one a few seconds."):
            st.session_state["state"] = step()
    except RuntimeError as problem:                  # our own setup messages are already plain
        st.session_state["error"] = str(problem)
    except Exception as error:                       # noqa: BLE001  (the AE never sees a traceback)
        log.exception("app action failed")
        # The Anthropic SDK raises this before any request when it has no key (or an empty one).
        no_key = "authentication method" in str(error)
        st.session_state["error"] = NO_KEY_ERROR if no_key else PLAIN_ERROR.format(log=log_file.relative_to(PROJECT_ROOT))


def create(cfg: dict, playbook: dict) -> dict:
    """A new draft from the saved inputs (the transcript and company, the AE form, the attempt)."""
    inputs = st.session_state["inputs"]
    client, llm = clients(cfg)
    state = pipeline.run(inputs["text"], inputs["domain"], cfg, playbook, client, llm,
                         ae_input=inputs["ae_input"], attempt=inputs["attempt"])
    st.session_state["version"] = st.session_state.get("version", 0) + 1     # fresh edit fields
    return state


def seed(key: str, value: object) -> str:
    """Give an edit field its starting value once; later reruns keep what the AE typed.

    Example: st.text_input("Subject", key=seed("subject_1", "Brandtwerk …"))
    """
    if key not in st.session_state:
        st.session_state[key] = value
    return key


def apply_edits(state: dict, playbook: dict) -> dict:
    """Read every edit field of the current draft into a new written dict."""
    v, ss = st.session_state["version"], st.session_state
    onepager = state["written"]["onepager"]
    edits = {"situation": ss[f"situation_{v}"], "why_now": ss[f"why_now_{v}"],
             "steps": [{"title": ss[f"step_title_{v}_{i}"], "text": ss[f"step_text_{v}_{i}"]}
                       for i in range(len(onepager["steps"]))],
             "timeline": [{"when": ss[f"tl_when_{v}_{i}"], "what": ss[f"tl_what_{v}_{i}"]}
                          for i in range(len(onepager["timeline"]))],
             "next_steps": [{"when": ss[f"ns_when_{v}_{i}"], "what": ss[f"ns_what_{v}_{i}"]}
                            for i in range(len(onepager["next_steps"]))],
             "open_questions": [ss[f"oq_{v}_{i}"] for i in range(len(onepager["open_questions"]))]}
    email = {"to": ss[f"to_{v}"], "subject": ss[f"subject_{v}"], "body": ss[f"body_{v}"]}
    words = playbook["email"][state["resolved"]["language"]]
    return edited_written(state["written"], email, edits, words)


# --- Screens -------------------------------------------------------------------------------------

def input_screen(cfg: dict, playbook: dict, log_file: Path) -> None:
    """Sidebar: transcript + company → "Create draft"."""
    st.sidebar.header("1. The call")
    upload = st.sidebar.file_uploader("Upload the transcript", type=["md", "txt", "vtt", "srt"])
    pasted = st.sidebar.text_area("…or paste it here", height=200)
    text = upload.getvalue().decode("utf-8", errors="replace") if upload else pasted

    st.sidebar.header("2. The company")
    typed = st.sidebar.text_input("Website (e.g. brandtwerk-software.de) or name to search our list").strip()
    domain = typed
    # A name (no dot) → search the Task 1 list, pick one.
    if typed and "." not in typed:
        conn = db.connect(PROJECT_ROOT / cfg["db_path"])
        matches = company.search_task1(conn, typed)
        conn.close()
        if matches:
            pick = st.sidebar.selectbox("Pick the company", matches,
                                        format_func=lambda m: f"{m['company_name']} ({m['domain']}, {m['city'] or '?'})")
            domain = pick["domain"]
        else:
            st.sidebar.info("Not in our list: type the website instead.")

    if st.sidebar.button("Create draft", type="primary", disabled=not text.strip()):
        st.session_state["inputs"] = {"text": text, "domain": domain or None, "ae_input": None, "attempt": 0}
        act(lambda: create(cfg, playbook), log_file)
        st.rerun()


def form_screen(state: dict, cfg: dict, playbook: dict, log_file: Path) -> None:
    """The AE form: only the required fields the call didn't give, pre-filled with Claude's guess."""
    st.info(state["message"])
    resolved, missing = state["resolved"]["fields"], fields.required_missing(state["resolved"])
    brief = state["brief"]
    with st.form("ae_form"):
        answers: dict = {}
        for name in missing:
            record = resolved[name]
            if record["note"]:
                st.caption(record["note"])
            if name == "call_date":
                answers[name] = st.date_input("Date of the call").isoformat()
            elif name == "language":
                answers[name] = st.selectbox("Language of the call", list(LANGUAGES), format_func=LANGUAGES.get)
            elif name == "ae":
                answers[name] = st.selectbox("AE (who sends the email)",
                                             [a["name"] for a in cfg["followup"]["ae_directory"]])
            elif name == "company":
                answers[name] = st.text_input("Company name", value=record["value"] or "")
            elif name == "framework":
                answers[name] = st.selectbox("Main framework", FRAMEWORKS)
            elif name == "recipients":
                # Generic speakers: show Claude's guess of who is who, with the quote it used.
                if brief.speaker_map:
                    st.write("Who is who (Claude's guess from the call):")
                    st.dataframe([{"label": s.label, "name": s.name, "side": s.side, "because": s.quote}
                                  for s in brief.speaker_map], hide_index=True)
                rows = [{"name": r.get("name", ""), "email": r.get("email") or ""} for r in record["value"] or []]
                edited = st.data_editor(rows or [{"name": "", "email": ""}], num_rows="dynamic",
                                        key="recipients_editor", column_config={"name": "Name", "email": "Email"})
                answers[name] = [r for r in edited if r.get("name")]
        submitted = st.form_submit_button("Write the draft", type="primary")
    if submitted:
        inputs = st.session_state["inputs"]
        inputs["ae_input"] = (inputs["ae_input"] or {}) | answers
        act(lambda: create(cfg, playbook), log_file)
        st.rerun()


def review_screen(state: dict, cfg: dict, playbook: dict, log_file: Path) -> None:
    """Email left, one-pager right, checks, panels, and the Check again / Regenerate / Approve buttons."""
    v, written = st.session_state["version"], state["written"]
    onepager, language = written["onepager"], state["resolved"]["language"]
    ae_first = write.first_name(onepager["ae"]["name"])

    if state["stage"] == "approved":
        st.success(state["message"])
    elif state["blocking"]:
        st.warning("**Approve is blocked by:**\n\n" + "\n".join(f"- {b}" for b in state["blocking"]))
    else:
        st.success("Every check is green and no marker is left: ready to approve.")
    if state["message"] and state["stage"] != "approved":
        st.info(state["message"])

    left, right = st.columns(2)
    with left:
        st.subheader("Email")
        st.text_input("To", key=seed(f"to_{v}", ", ".join(written["email"]["to"])))
        st.text_input("Subject", key=seed(f"subject_{v}", written["email"]["subject"]))
        st.text_area("Body (answer or remove each [AE to confirm: …])", height=430,
                     key=seed(f"body_{v}", written["email"]["body"]))
        with st.expander("Preview with the markers highlighted", expanded=True):
            st.markdown(highlight(st.session_state[f"body_{v}"]))
    with right:
        st.subheader("One-pager")
        # A picture of the page, made by the layout check from the same template as the PDF.
        # (Browsers won't show a PDF inside Streamlit's sandboxed frame, and embedding the HTML would
        # run it with access to the app while it holds Claude's text.) The PDF is under "Files".
        png = state["rendered"]["files"].get("png") if state["rendered"] else None
        if png and Path(png).exists():
            st.image(str(png), width="stretch")
        with st.expander("Edit the one-pager"):
            st.text_area("Your situation", key=seed(f"situation_{v}", onepager["situation"]))
            st.text_area("Why now", key=seed(f"why_now_{v}", onepager["why_now"]))
            for i, step in enumerate(onepager["steps"]):
                st.text_input(f"Step {i + 1} title", key=seed(f"step_title_{v}_{i}", step["title"]))
                st.text_area(f"Step {i + 1} text", key=seed(f"step_text_{v}_{i}", step["text"]))
            for prefix, label, items in (("tl", "Timeline", onepager["timeline"]),
                                         ("ns", "Next step", onepager["next_steps"])):
                for i, item in enumerate(items):
                    when, what = st.columns([1, 3])
                    when.text_input(f"{label} {i + 1}: when", key=seed(f"{prefix}_when_{v}_{i}", item["when"]))
                    what.text_input(f"{label} {i + 1}: what", key=seed(f"{prefix}_what_{v}_{i}", item["what"]))
            st.caption("Open questions: answer a marker, keep it as a question for the customer, or clear it.")
            for i, question in enumerate(onepager["open_questions"]):
                key = seed(f"oq_{v}_{i}", question)
                text_col, button_col = st.columns([4, 1])
                text_col.text_input(f"Open question {i + 1}", key=key)
                if MARKER.search(st.session_state[key]):
                    button_col.button("Keep as question", key=f"keep_{v}_{i}", on_click=keep_question,
                                      args=(key, ae_first, language, playbook))
        st.caption("The preview shows the last checked version: click **Check again** after editing.")

    st.subheader("Checks")
    for check in state["checks"]:
        st.markdown(badge(check))
    for warning in state["warnings"]:
        st.warning(warning)

    with st.expander("Data used (where each fact came from)"):
        st.dataframe(fields.data_used_rows(state["resolved"]), hide_index=True)
    if state["task1"]:
        with st.expander("Task 1 notes, for you only (never in the email or one-pager)"):
            if state["task1"].get("warning"):
                st.error(state["task1"]["warning"])
            st.table({k: [str(val)] for k, val in state["task1"].items() if val not in (None, "") and k != "warning"})

    st.divider()
    check_col, regen_col, approve_col = st.columns(3)
    if check_col.button("Check again", help="Re-runs every check and the PDF on your edits."):
        act(lambda: pipeline.recheck(state | {"written": apply_edits(state, playbook)}, cfg, playbook,
                                     clients(cfg)[1]), log_file)
        st.rerun()
    if regen_col.button("Regenerate", help="A fresh draft from the writer. Your edits are lost."):
        st.session_state["inputs"]["attempt"] += 1
        act(lambda: create(cfg, playbook), log_file)
        st.rerun()
    note = approve_col.text_input("Override note (only to approve despite blockers)")
    if approve_col.button("Approve", type="primary"):
        # Always re-check the edited text first, so what is approved is what was checked.
        act(lambda: pipeline.approve(pipeline.recheck(state | {"written": apply_edits(state, playbook)},
                                                      cfg, playbook, clients(cfg)[1]), note), log_file)
        st.rerun()

    st.subheader("Files")
    for name, path in (state["rendered"]["files"] if state["rendered"] else {}).items():
        if path and Path(path).exists():
            st.download_button(f"Download {Path(path).name}", Path(path).read_bytes(), file_name=Path(path).name,
                               key=f"dl_{name}")


def keep_question(key: str, ae_first: str, language: str, playbook: dict) -> None:
    """Button callback: rewrite one open-question marker in the customer wording (kit style).

    Example: "[AE to confirm: price range]" -> "Price range for your scope (Lena)"
    """
    st.session_state[key] = write.keep_as_question(st.session_state[key], ae_first, language, playbook)


def main() -> None:
    """Draw the screen for the current stage: inputs → problem / form / review."""
    st.set_page_config(page_title="Secfix follow-up", layout="wide")
    cfg, playbook = load_config(), load_playbook()
    log_file = start_logging()
    st.title("Call → follow-up email + one-pager")
    input_screen(cfg, playbook, log_file)

    if st.session_state.get("error"):
        st.error(st.session_state["error"])
    state = st.session_state.get("state")
    if not state:
        st.write("Paste or upload a call transcript on the left, add the company, and click **Create draft**.")
        return
    if state["stage"] == "problem":
        st.error(state["message"])
    elif state["stage"] == "form":
        form_screen(state, cfg, playbook, log_file)
    else:
        review_screen(state, cfg, playbook, log_file)


# Streamlit runs this file as "__main__"; the tests import it without drawing anything.
if __name__ == "__main__":
    main()
