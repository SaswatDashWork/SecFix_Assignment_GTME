"""Task 1 orchestrator: the one command that runs every pipeline step in order.

Run from the project root (venv active):
    python -m gtm.accounts --input data/companies.csv
    python -m gtm.accounts --input data/companies.csv --limit 50   # quick test run → output/limit_run/
    python -m gtm.accounts --input data/companies.csv --refresh    # ignore the API cache
    python -m gtm.accounts --input data/companies.csv --week 2026-W51   # simulate next week
    python -m gtm.accounts --input data/companies.csv --ai --ai-limit 20   # optional Claude layer

The pipeline reads top to bottom in main(): each step is one line,
`df = <step>.run(df, cfg)`, and each step file has its own module map in
docs/MODULES.md. Steps not built yet are listed as comments, in order.

Rule (brief): "One command runs each task."

LIVE CHANGES:
    Add, remove or reorder a step → the step lines in main().
    New command-line option       → parse_args().

Needs the vendor API running (see README) and DATANEST_API_KEY in .env.
--ai also needs Claude credentials: `ant auth login`, or ANTHROPIC_API_KEY in .env.
"""
import argparse
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from common.config import PROJECT_ROOT, load_config
from common import api_client, db, llm as L
from common.log import setup_logging
from gtm import ai_fill, ai_reasons, ai_research, clean, contacts, dedupe, enrich, exclude, export, merge, score

log = logging.getLogger(__name__)

OUTPUT_DIR = PROJECT_ROOT / "output"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Read the command-line options.

    Args:
        argv: the options as a list; None means "use what was typed in the terminal".
    Returns:
        An object with .input, .limit, .refresh, .week, .ai (bool) and .ai_limit (int or None).
    Example:
        parse_args(["--input", "data/companies.csv", "--limit", "50"]).limit -> 50
    Called by: main().
    """
    parser = argparse.ArgumentParser(description="Task 1: build the Monday account and contact list.")
    parser.add_argument("--input", type=Path, required=True, help="raw companies CSV (;-separated)")
    parser.add_argument("--limit", type=int, default=None, help="only use the first N rows (quick runs)")
    # store_true: the flag takes no value; present = True, absent = False.
    parser.add_argument("--refresh", action="store_true", help="ask the vendor again, ignoring the cache")
    parser.add_argument("--week", default=None, help="ISO week label like 2026-W51 (default: this week)")
    parser.add_argument("--ai", action="store_true", help="turn on the optional Claude layer (config ai.*)")
    parser.add_argument("--ai-limit", type=int, default=None, help="at most N companies per AI task")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, output_dir: Path = OUTPUT_DIR) -> pd.DataFrame:
    """Run the Task 1 pipeline from the raw CSV to the output files.

    Args:
        argv: command-line options (None = from the terminal; tests pass a list).
        output_dir: where the run log (and later the CSVs) go; tests pass a temp folder.
    Returns:
        The final table (returned so tests can check it).
    Example:
        main(["--input", "data/companies.csv", "--limit", "5"]) -> 5 clean rows
    Called by: the terminal (`python -m gtm.accounts`), tests.
    """
    args = parse_args(argv)
    log_file = setup_logging(output_dir)
    cfg = load_config()
    # ISO week, zero-padded ("2026-W09"), so weeks sort correctly as text.
    year, week_number, _ = date.today().isocalendar()
    week = args.week or f"{year}-W{week_number:02d}"
    log.info("Run started: input=%s limit=%s refresh=%s week=%s log=%s",
             args.input, args.limit, args.refresh, week, log_file)
    # One API client for the whole run: shared cache, rate limit and call counts.
    client = api_client.make_client(cfg, refresh=args.refresh)
    # The optional AI layer: only made when asked for, so a normal run needs no Claude key.
    llm = L.make_llm(cfg, client["conn"]) if (args.ai or cfg["ai"]["enabled"]) else None

    df = clean.read_companies(args.input)
    # --limit keeps only the first N rows, so a test run is fast and uses few API calls.
    if args.limit:
        df = df.head(args.limit)

    # --- The pipeline, one step per line (CLAUDE.md "Task 1 pipeline order") ---
    df = clean.run(df, cfg)
    log.info("clean: %d rows", len(df))
    df = dedupe.run(df, cfg)                       # step 2: one row per company
    df = exclude.run(df, cfg, stage="csv")         # step 3: customers, competitors, non-DACH
    df = enrich.run(df, cfg, client)               # step 4: domain recovery + /lookup
    if llm:
        df = ai_fill.run(df, cfg, client, llm, args.ai_limit)   # optional: AI domains + industry
    df = dedupe.run(df, cfg, stage="vendor")       # step 4b: merge rows that are one vendor company
    df = exclude.run(df, cfg, stage="vendor")      # step 5: re-check with vendor data
    df = merge.run(df, cfg)                        # step 6: vendor wins, CSV fallback
    df = score.run(df, cfg)                        # step 7: points, reason, rank
    # --limit is a test run: its weekly history goes to a throwaway file and its CSVs to
    # output/limit_run/, so the real history and the committed CSVs stay untouched.
    # (The API cache is still shared, so a test run reuses earlier answers.)
    history = client["conn"]
    if args.limit:
        output_dir = output_dir / "limit_run"
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "history.sqlite").unlink(missing_ok=True)      # start empty each time
        history = db.connect(output_dir / "history.sqlite")
    # Accounts assigned in earlier weeks keep their BDR; only their contacts are refreshed.
    assigned_before = export.load_assigned_before(history, week)
    df, people = contacts.run(df, cfg, client, assigned_before)   # step 8: 1-3 contacts per account
    if llm and cfg["ai"]["web_research"]:
        df = ai_research.run(df, cfg, llm, args.ai_limit)          # optional: sourced web signals
    if llm and cfg["ai"]["talking_points"]:
        df = ai_reasons.run(df, people, cfg, llm, args.ai_limit)   # optional: BDR talking points
    export.run(df, people, cfg, history, week, output_dir, assigned_before)  # step 9: CSVs + upsert

    api_client.log_summary(client)                 # calls per stage, cache hits, quota left
    if llm:
        L.log_summary(llm)                         # Claude requests, cache hits, cost
    log.info("Run finished")
    return df


# Runs only when started from the terminal, not when a test imports this file.
if __name__ == "__main__":
    main()
