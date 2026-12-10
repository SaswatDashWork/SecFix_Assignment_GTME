"""Task 2, step 2, extract: Claude reads the call and writes the call brief (LLM call 1).

Claude gets the header lines and the numbered turns from transcript.py, plus the
detailed instructions in prompts/extract.md and the JSON schema of models.Extraction.
It answers with one JSON object; pydantic validates it, so the answer is either valid
or rejected. (Not the API's strict structured output: the brief schema is too big for
its grammar, "compiled grammar is too large", found on the first real call, 10 Dec.)
Every item carries a turn id and an exact quote; checks.py verifies them later.

One pass only: the whole call goes in one request, so Claude sees changes made late
in the call. Before sending, count_tokens (free) measures the request and logs the
tokens and estimated cost; above `followup_llm.single_pass_max_tokens` the AE gets a
plain message and nothing is sent. Chunking very long calls is in the README as "build next".

Pipeline:  transcript → THIS (extract) → fields → dates → company → write → checks → render

Input: the dict from transcript.run(); optional facts the AE confirmed (e.g. the call date).
Output: {"brief": Extraction | None, "problem": AE message | None, "cached": bool,
         "tokens": int | None, "cost": USD}

Rules implemented: CLAUDE.md "Task 2 design" step 3 (strict JSON, sources, internal list),
"Single pass only", "a rerun makes 0 calls" (answer cached in SQLite by input hash),
"error messages for a non-technical AE".

LIVE CHANGES:
    What Claude extracts / how       → prompts/extract.md (+ models.py for a new field).
    Model, effort, token limit       → config.yaml `followup_llm`.
    Wording of the AE messages       → MESSAGES.
"""
import json
import logging
from pathlib import Path

import anthropic
from pydantic import BaseModel

from common import db
from common.llm import FALLBACK_BETA, NEVER_EXPIRES, cache_key, parse_json_text, request_cost
from followup.models import Extraction

log = logging.getLogger(__name__)

PROMPT_FILE = Path(__file__).parent / "prompts" / "extract.md"
TASK = "followup_extract"            # cache-key prefix, so these answers never mix with Task 1's

# What the AE sees when something goes wrong: what happened + what to do. Never a stack trace.
MESSAGES = {
    "too_long": "This transcript is too long to read in one pass ({tokens:,} tokens, limit {limit:,}). "
                "Split it at a natural break (e.g. the demo part) and run each part.",
    "credentials": "Claude isn't set up on this computer. Ask your GTM engineer to add the Claude key, then try again.",
    "rejected": "Claude couldn't take this request ({detail}). Try again; if it happens again, tell your GTM engineer.",
    "unavailable": "Claude didn't answer (busy or offline). Wait a minute and try again.",
    "refusal": "Claude declined this request. Check that it's the right transcript; if it is, tell your GTM engineer.",
    "truncated": "Claude's answer was cut off before it was complete, so nothing was used. "
                 "Try again; if it happens again, tell your GTM engineer (raise followup_llm.max_tokens).",
    "invalid": "Claude's answer wasn't in the expected format, so nothing was used. Try again.",
    "not_sales": "This doesn't look like a sales call with a customer ({reason}). Check that you picked the right transcript.",
}


def load_instructions() -> str:
    """The extraction instructions (a file, so they can change without code) + the answer schema.

    Example: load_instructions().startswith("You read the transcript") -> True
    Called by: run().
    """
    # The schema comes from models.py, so adding a field there updates the prompt too.
    schema = json.dumps(Extraction.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
    return (PROMPT_FILE.read_text()
            + "\n\n# Answer format\n\nAnswer with ONE JSON object and nothing else. "
              "It must match this JSON schema exactly (use null / [] for anything not said):\n\n" + schema)


def build_user_message(tr: dict, ae_input: dict | None) -> str:
    """Put the header, the numbered turns and any AE-confirmed facts into one message.

    Args:
        tr: from transcript.run() (uses "header" and "text").
        ae_input: facts the AE confirmed in the app, e.g. {"call_date": "2026-03-10"}, or None.
    Returns:
        The user message text.
    Example: build_user_message({"header": "", "text": "[T01] Lena: Hi"}, None)
             -> "## Header lines\\n\\n(none)\\n\\n## Transcript (numbered turns)\\n\\n[T01] Lena: Hi"
    Called by: run().
    """
    parts = ["## Header lines", tr["header"] or "(none)", "## Transcript (numbered turns)", tr["text"]]
    if ae_input:
        # sort_keys: the same facts always give the same text → the same cache key.
        parts += ["## Facts confirmed by the AE", json.dumps(ae_input, ensure_ascii=False, sort_keys=True)]
    return "\n\n".join(parts)


def request_args(settings: dict, instructions: str, user_text: str) -> dict:
    """The parts of the request shared by count_tokens and the real call.

    Example: request_args(cfg["followup_llm"], "...", "...")["model"] -> "claude-opus-5-5"
    Called by: run().
    """
    return {
        "model": settings["model"],
        # cache_control: the long, unchanging instructions are cached by Anthropic for a few
        # minutes, so a second extraction soon after (e.g. after the AE gave the call date)
        # pays ~10% for them.
        "system": [{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": user_text}],
    }


def ask_claude(llm: dict, args: dict, schema: type[BaseModel] = Extraction,
               step: str = "extract") -> tuple[BaseModel | None, str | None, float, int | None]:
    """Measure the request, then (if it fits) get the answer from Claude, validated against `schema`.

    Args:
        llm: from common.llm.make_llm(cfg, conn, "followup_llm").
        args: from request_args().
        schema: the pydantic model the answer must match (Extraction; write.py passes Draft).
        step: the name in the log lines ("extract" / "write").
    Returns:
        (answer or None, AE message or None, cost in USD, input tokens or None).
    Example: ask_claude(llm, args) -> (Extraction(...), None, 0.12, 6400)
    Edge cases: over the token limit → no call; credentials, 400, network errors, refusal,
        a cut-off answer or invalid JSON → an AE message, never a partial brief; never raises.
    Called by: run(), followup/write.py.
    """
    settings = llm["settings"]
    try:
        # 1. Measure first (free): too long → stop before paying for anything.
        tokens = llm["client"].messages.count_tokens(**args).input_tokens
        log.info("%s: %d input tokens (~$%.3f input cost)", step, tokens,
                 tokens * settings["price_input_per_mtok"] / 1e6)
        limit = settings["single_pass_max_tokens"]
        if tokens > limit:
            return None, MESSAGES["too_long"].format(tokens=tokens, limit=limit), 0.0, tokens
        # 2. The real call. The answer is JSON text, validated below.
        response = llm["client"].beta.messages.create(
            **args, max_tokens=settings["max_tokens"], output_config={"effort": settings["effort"]},
            # If Claude declines, the API reruns the request on a fallback model (as in Task 1).
            betas=[FALLBACK_BETA], fallbacks="default")
    # Most specific errors first.
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        log.error("%s: credentials rejected (%s)", step, type(error).__name__)
        return None, MESSAGES["credentials"], 0.0, None
    except anthropic.BadRequestError as error:
        log.error("%s: request rejected: %s", step, error.message)
        return None, MESSAGES["rejected"].format(detail=error.message[:120]), 0.0, None
    except anthropic.APIError as error:
        log.warning("%s: no answer after retries (%s)", step, type(error).__name__)
        return None, MESSAGES["unavailable"], 0.0, None

    cost = request_cost(response.usage, settings)
    log.info("%s: stop_reason=%s, cost $%.3f", step, response.stop_reason, cost)
    if response.stop_reason == "refusal":
        return None, MESSAGES["refusal"], cost, tokens
    if response.stop_reason == "max_tokens":
        return None, MESSAGES["truncated"], cost, tokens
    # Thinking blocks come first; the answer is in the text block(s).
    text = "".join(block.text for block in response.content if block.type == "text")
    answer = parse_json_text(text, schema)           # None (and a log line) if it doesn't match
    if answer is None:
        return None, MESSAGES["invalid"], cost, tokens
    return answer, None, cost, tokens


def run(tr: dict, llm: dict, ae_input: dict | None = None) -> dict:
    """Get the call brief for one transcript: from the cache if possible, else from Claude.

    Args:
        tr: from transcript.run().
        llm: from common.llm.make_llm(cfg, conn, "followup_llm").
        ae_input: facts the AE confirmed (call date, speaker names, …), or None.
    Returns:
        {"brief", "problem", "cached", "tokens", "cost"}. A brief for a non-sales call is
        returned together with a problem message, so the app can still show it.
    Example: run(transcript.run(text, cfg), llm)["brief"].framework.name -> "TISAX AL2"
    Edge cases: transcript problem (empty/short) → that message, no call; same input again
        → cached answer, 0 calls; new AE facts → new cache key → one new call.
    Called by: followup/pipeline.py, followup/app.py.
    """
    if tr["problem"]:
        return {"brief": None, "problem": tr["problem"], "cached": False, "tokens": None, "cost": 0.0}

    settings, conn = llm["settings"], llm["conn"]
    instructions = load_instructions()
    user_text = build_user_message(tr, ae_input)
    # The key covers model + instructions + input: change any of them → a fresh answer.
    key = cache_key(TASK, settings["model"], instructions, {"user": user_text})

    cached = db.load_cached(conn, key, NEVER_EXPIRES)
    if cached:
        llm["counts"]["extract_cache_hits"] += 1
        brief, problem, cost, tokens, from_cache = Extraction.model_validate(cached[1]), None, 0.0, None, True
    else:
        brief, problem, cost, tokens = ask_claude(llm, request_args(settings, instructions, user_text))
        from_cache = False
        llm["cost"] += cost
        llm["counts"]["extract_requests"] += 1
        if brief is not None:
            # mode="json": dates become "2026-03-12" text, so the dict can be stored as JSON.
            db.save_cached(conn, key, 200, brief.model_dump(mode="json"))

    if brief is not None and not brief.is_sales_call:
        problem = MESSAGES["not_sales"].format(reason=brief.not_sales_reason or "no reason given")
    return {"brief": brief, "problem": problem, "cached": from_cache, "tokens": tokens, "cost": cost}
