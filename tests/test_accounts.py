"""Tests for gtm/accounts.py (the orchestrator) and common/log.py."""
from common.config import PROJECT_ROOT
from gtm.accounts import main

CSV = str(PROJECT_ROOT / "data" / "companies.csv")


def test_limit_keeps_only_the_first_rows(tmp_path):
    """--limit N gives N rows (quick runs, few API calls)."""
    df = main(["--input", CSV, "--limit", "5"], output_dir=tmp_path)
    assert len(df) == 5


def test_run_writes_a_log_file(tmp_path):
    """Rule (CLAUDE.md §5): log, don't print; a run log is written to the output folder."""
    main(["--input", CSV, "--limit", "5"], output_dir=tmp_path)
    logs = list(tmp_path.glob("run_*.log"))
    assert len(logs) == 1
    text = logs[0].read_text(encoding="utf-8")
    assert "clean: 5 rows" in text
    assert "Run finished" in text
