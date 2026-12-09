"""Tests for gtm/accounts.py (the orchestrator) and common/log.py.
The vendor is faked (every domain answers 404), so no real API call is made."""
import pytest

from common import api_client
from common.config import PROJECT_ROOT
from gtm.accounts import main

CSV = str(PROJECT_ROOT / "data" / "companies.csv")


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch, tmp_path):
    """autouse=True: applies to every test in this file. Fake vendor + a temp cache file."""
    monkeypatch.setenv("DATANEST_API_KEY", "dn_test_fake")
    monkeypatch.setattr(api_client, "fetch_json",
                        lambda client, path, params, stage: (404, {"detail": {"error": "not_found"}}))
    real_make_client = api_client.make_client
    monkeypatch.setattr(api_client, "make_client",
                        lambda cfg, refresh=False: real_make_client(cfg | {"db_path": str(tmp_path / "t.sqlite")}, refresh))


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


def test_limit_run_leaves_the_real_outputs_alone(tmp_path):
    """Live-change protocol runs `--limit 50`: it must not overwrite the real CSVs or weekly history."""
    main(["--input", CSV, "--limit", "5"], output_dir=tmp_path)
    assert (tmp_path / "limit_run" / "accounts.csv").exists()
    assert not (tmp_path / "accounts.csv").exists()
