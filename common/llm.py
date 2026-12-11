"""Shared Claude helper for the optional AI layer: batching, parallel calls, cache, cost.

Every AI task (domain suggestions, industry, talking points, web research) sends its
companies through ask_each(). It:
  1. looks each company up in the SQLite cache first (a rerun costs 0 calls),
  2. packs the rest into batches (one request answers `batch_size` companies, so the
     instructions are paid for once per batch, not once per company),
  3. sends `max_workers` batches in parallel,
  4. saves each answer as soon as it arrives (a crash or Ctrl-C loses nothing paid for),
  5. stops sending once the run has spent `ai.max_cost_usd`.
Retries: the Anthropic SDK itself retries rate limits (429), server errors (5xx) and
timeouts with backoff (`ai.max_retries`). A batch that still fails is logged and skipped;
its companies stay uncached and are tried again on the next run. One bad batch never
stops the pipeline.

Where it sits: used by gtm/ai_fill.py, gtm/ai_research.py, gtm/ai_reasons.py.
Rule (CLAUDE.md): strict JSON validated with pydantic, cached by input hash, cost logged.

LIVE CHANGES:
    Model, batch size, parallel requests, cost cap → config.yaml `ai`.
    A new AI task → call ask_each() with its own instructions + pydantic schema.

Credentials: `ant auth login` (the SDK finds it), or ANTHROPIC_API_KEY in .env.
"""
import hashlib
import json
import logging
import os
import re
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError, create_model

from common import db
from common.config import PROJECT_ROOT

log = logging.getLogger(__name__)

NEVER_EXPIRES = 3650          # days: an AI answer for the same input stays valid
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def make_llm(cfg: dict, conn: sqlite3.Connection, section: str = "ai") -> dict:
    """Create the Claude client and the run's counters.

    Args:
        cfg: the loaded config.
        conn: the pipeline's SQLite connection (answers are cached in api_cache).
        section: which config block holds the settings: "ai" (Task 1) or
            "followup_llm" (Task 2), so each task can use its own model and limits.
    Returns:
        A dict: settings, client, conn, counts (Counter), cost (USD), stopped (bool).
    Example: make_llm(cfg, client["conn"])["settings"]["model"] -> "claude-opus-5-5"
    Called by: gtm/accounts.py (only with --ai), followup/extract.py.
    """
    # An EMPTY variable from the terminal (e.g. `export ANTHROPIC_API_KEY=`) counts as missing:
    # load_dotenv never replaces an existing variable, so it would hide the key in .env.
    if os.environ.get("ANTHROPIC_API_KEY") == "":
        del os.environ["ANTHROPIC_API_KEY"]
    load_dotenv(PROJECT_ROOT / ".env")   # puts ANTHROPIC_API_KEY (if set) into the environment
    settings = cfg[section]
    # The zero-argument client finds ANTHROPIC_API_KEY or an `ant auth login` profile.
    client = anthropic.Anthropic(max_retries=settings["max_retries"], timeout=settings["timeout_seconds"])
    return {"settings": settings, "client": client, "conn": conn,
            "counts": Counter(), "cost": 0.0, "stopped": False}


def plain(value: object) -> object:
    """Make one table value JSON-safe: NaN → None, numpy numbers → Python numbers.

    Example: plain(float("nan")) -> None ; plain(numpy.int64(85)) -> 85
    Called by: ask_each().
    """
    if isinstance(value, (list, dict, str)) or value is None:
        return value
    if value != value:               # NaN is the only value not equal to itself
        return None
    return value.item() if hasattr(value, "item") else value   # .item(): numpy → Python


def cache_key(task: str, model: str, instructions: str, item: dict) -> str:
    """Build a stable cache key from everything that changes the answer.

    Example: cache_key("industry", "claude-opus-5-5", "...", {"id": "acc_1", ...}) -> "llm:industry:3f2a…"
    Edge cases: a new prompt or model gives a new key, so old answers aren't reused wrongly.
    Called by: ask_each().
    """
    # sort_keys: the same dict always gives the same text, so the same hash.
    text = json.dumps([model, instructions, item], sort_keys=True, ensure_ascii=False)
    return f"llm:{task}:{hashlib.sha1(text.encode()).hexdigest()}"


def request_cost(usage, settings: dict) -> float:
    """Price one response in USD from its token usage.

    Example: 2,000 input + 500 output tokens at $4/$20 per 1M -> 0.018
    Edge cases: cache tokens and web searches count when present.
    Called by: ask_batch().
    """
    input_tokens = (usage.input_tokens + (usage.cache_creation_input_tokens or 0)
                    + (usage.cache_read_input_tokens or 0))
    server = getattr(usage, "server_tool_use", None)
    searches = (getattr(server, "web_search_requests", 0) or 0) if server else 0
    return (input_tokens * settings["price_input_per_mtok"] / 1e6
            + usage.output_tokens * settings["price_output_per_mtok"] / 1e6
            + searches * settings["price_per_search_usd"])


def parse_json_text(text: str, schema: type[BaseModel]) -> BaseModel | None:
    """Validate a JSON object written as plain text (used with web search).

    Example: parse_json_text('Here: {"results": []}', Batch) -> Batch(results=[])
    Edge cases: no JSON or wrong fields → None, with a log line naming the first wrong field.
    Called by: ask_batch() (web search can't use structured output: its citations clash),
        followup/extract.py (the brief schema is too big for structured output's grammar).
    """
    # Regex: from the first "{" to the last "}" (DOTALL lets "." cross line breaks).
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        log.warning("answer has no JSON object")
        return None
    try:
        return schema.model_validate_json(match.group(0))
    except ValidationError as error:
        first = error.errors()[0]
        log.warning("answer doesn't match %s (%d errors), first: %s at %s", schema.__name__,
                    error.error_count(), first["msg"], ".".join(map(str, first["loc"])))
        return None


def ask_batch(llm: dict, instructions: str, items: list[dict], schema: type[BaseModel],
              web_domains: list[str] | None) -> tuple[list[dict], float, str]:
    """Send one batch to Claude and return its validated answers (runs in a worker thread).

    Args:
        llm: from make_llm().
        instructions: the task's system prompt.
        items: the companies in this batch (each has an "id").
        schema: the pydantic model of ONE answer (must have an `id` field).
        web_domains: None = no web; a list = allow web search on these sites only.
    Returns:
        (answers as dicts, cost in USD, outcome) — outcome "ok", "refusal", "invalid" or "error".
    Example: -> ([{"id": "acc_1", "group": "tech", "confidence": 0.9}], 0.004, "ok")
    Edge cases: any API error after the SDK's retries → ([], 0, "error"); never raises.
    Called by: ask_each().
    """
    settings = llm["settings"]
    # Wrapper schema: one request answers many companies → {"results": [answer, answer, ...]}.
    batch_schema = create_model("Batch", results=(list[schema], ...))
    # Compact JSON (no spaces) = fewer input tokens.
    messages = [{"role": "user", "content": json.dumps(items, ensure_ascii=False, separators=(",", ":"))}]
    common = dict(model=settings["model"], max_tokens=settings["max_tokens"], system=instructions,
                  output_config={"effort": settings["effort"]},
                  # If the model declines, the API reruns the request on a fallback model.
                  betas=[FALLBACK_BETA], fallbacks="default")
    try:
        if web_domains is None:
            response = llm["client"].beta.messages.parse(messages=messages, output_format=batch_schema, **common)
            parsed = response.parsed_output
        else:
            tool = {"type": "web_search_20260318", "name": "web_search",
                    "max_uses": settings["web_max_searches"], "allowed_domains": web_domains}
            response = llm["client"].beta.messages.create(messages=messages, tools=[tool], **common)
            # A long search turn can pause; send it back so the server continues (max 3 times).
            for _ in range(3):
                if response.stop_reason != "pause_turn":
                    break
                messages = [messages[0], {"role": "assistant", "content": response.content}]
                response = llm["client"].beta.messages.create(messages=messages, tools=[tool], **common)
            text = "".join(block.text for block in response.content if block.type == "text")
            parsed = parse_json_text(text, batch_schema)
    # Most specific errors first: a bad key stops the AI layer; anything else skips the batch.
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        log.error("ai: Claude rejected the credentials (%s). Run `ant auth login` or set "
                  "ANTHROPIC_API_KEY in .env. AI layer stopped.", type(error).__name__)
        llm["stopped"] = True
        return [], 0.0, "error"
    except anthropic.BadRequestError as error:
        # A 400 is our request or the account, not bad luck: retrying won't help.
        log.error("ai: Claude refused the request: %s", error.message)
        if "credit balance" in error.message:     # no credits: every batch would fail the same way
            log.error("ai: add credits (console.anthropic.com → Plans & Billing). AI layer stopped.")
            llm["stopped"] = True
        return [], 0.0, "error"
    except anthropic.APIError as error:
        log.warning("ai: batch failed after retries (%s); tried again next run", type(error).__name__)
        return [], 0.0, "error"

    cost = request_cost(response.usage, settings)
    if response.stop_reason == "refusal":
        return [], cost, "refusal"
    if parsed is None:
        # Usually max_tokens was hit: lower ai.batch_size or raise ai.max_tokens.
        log.warning("ai: answer not valid JSON (stop_reason=%s)", response.stop_reason)
        return [], cost, "invalid"
    return [answer.model_dump() for answer in parsed.results], cost, "ok"


def ask_each(llm: dict, task: str, instructions: str, items: list[dict], schema: type[BaseModel],
             web_domains=None) -> dict[str, dict]:
    """Get one validated answer per company: cache first, then batched parallel requests.

    Args:
        llm: from make_llm().
        task: short name for logs and cache keys, e.g. "industry".
        instructions: the system prompt (kept identical across batches).
        items: one dict per company, each with a unique "id" (company_id).
        schema: pydantic model of one answer, with an `id: str` field.
        web_domains: None for no web search, or a function item -> allowed sites
            (web research sends one company per request so each gets its own sites).
    Returns:
        {company id: answer dict}. Companies without an answer are simply missing.
    Example: ask_each(llm, "industry", PROMPT, [{"id": "acc_1", ...}], IndustryAnswer)
             -> {"acc_1": {"id": "acc_1", "group": "tech_near", "confidence": 0.85}}
    Edge cases: an answer whose id wasn't asked is ignored; a missing one isn't cached.
    Called by: gtm/ai_fill.py, gtm/ai_research.py, gtm/ai_reasons.py.
    """
    settings, conn = llm["settings"], llm["conn"]
    items = [{key: plain(value) for key, value in item.items()} for item in items]
    keys = {item["id"]: cache_key(task, settings["model"], instructions, item) for item in items}

    # 1. Cache: answers saved by earlier runs cost nothing.
    answers, todo = {}, []
    for item in items:
        cached = db.load_cached(conn, keys[item["id"]], NEVER_EXPIRES)
        if cached:
            answers[item["id"]] = cached[1]
        else:
            todo.append(item)
    llm["counts"][f"{task}_cache_hits"] += len(answers)

    # 2. Batches: web research = 1 company per request (own allowed sites), else batch_size.
    size = 1 if web_domains else settings["batch_size"]
    batches = [todo[i:i + size] for i in range(0, len(todo), size)]
    workers = settings["max_workers"]

    # 3. Parallel, in waves of `max_workers` batches, so the cost cap is checked between waves.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(batches), workers):
            if llm["stopped"] or llm["cost"] >= settings["max_cost_usd"]:
                log.warning("ai: %s stopped (cost $%.2f, cap $%.2f); %d batches left for next run",
                            task, llm["cost"], settings["max_cost_usd"], len(batches) - start)
                break
            wave = batches[start:start + workers]
            # pool.map runs ask_batch on each batch in its own thread and returns in order.
            results = pool.map(lambda batch: ask_batch(llm, instructions, batch, schema,
                                                       web_domains(batch[0]) if web_domains else None), wave)
            # 4. Save in the main thread (one SQLite connection must stay in one thread).
            for batch, (batch_answers, cost, outcome) in zip(wave, results):
                llm["cost"] += cost
                llm["counts"][f"{task}_requests"] += 1
                llm["counts"][f"{task}_{outcome}"] += 1
                asked = {item["id"] for item in batch}
                for answer in batch_answers:
                    if answer["id"] in asked:
                        answers[answer["id"]] = answer
                        db.save_cached(conn, keys[answer["id"]], 200, answer)
    log.info("ai: %s: %d answers (%d from cache), run cost so far $%.3f",
             task, len(answers), llm["counts"][f"{task}_cache_hits"], llm["cost"])
    return answers


def log_summary(llm: dict) -> None:
    """Log requests, cache hits, outcomes and total cost for the run.

    Example: "ai summary: {'industry_requests': 2, 'industry_ok': 2, ...}, cost $0.031"
    Called by: gtm/accounts.py at the end of an --ai run.
    """
    log.info("ai summary: %s, cost $%.3f", dict(llm["counts"]), llm["cost"])
