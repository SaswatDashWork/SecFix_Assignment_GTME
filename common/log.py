"""Logging setup: every message goes to the terminal and to a run log file.

Every module gets its own logger with `log = logging.getLogger(__name__)` and
writes `log.info(...)`, `log.warning(...)`; this file decides where those go.
Called once, at the start of a run, by gtm/accounts.py.

Rule (CLAUDE.md §5): "Log, don't print. Use the logging module and write a run
log to output/." A run log shows afterwards what happened: rows per step,
API calls, warnings, errors.

LIVE CHANGES:
    More or less detail → the `level` argument (logging.DEBUG shows more).
    Message layout      → LOG_FORMAT.
"""
import logging
from datetime import datetime
from pathlib import Path

# One line per message: time, level, which module wrote it, the message.
# e.g. "2026-12-09 10:15:02 INFO gtm.accounts: clean: 2978 rows"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(output_dir: Path, level: int = logging.INFO) -> Path:
    """Send log messages to the terminal and to a new file in output_dir.

    Args:
        output_dir: folder for the log file; created if it doesn't exist.
        level: lowest level shown (INFO shows INFO, WARNING and ERROR).
    Returns:
        The path of the new log file.
    Example:
        setup_logging(Path("output")) -> Path("output/run_20261209_101502.log")
    Edge cases: one file per run (timestamp in the name), so a rerun never
        overwrites the previous log.
    Called by: gtm/accounts.py main().
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    log_file = output_dir / f"run_{datetime.now():%Y%m%d_%H%M%S}.log"

    # force=True replaces any earlier setup (matters when tests call this twice).
    # Two handlers = two destinations: the file, and the terminal (StreamHandler).
    logging.basicConfig(
        level=level,
        format=LOG_FORMAT,
        datefmt=DATE_FORMAT,
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()],
        force=True,
    )
    return log_file
