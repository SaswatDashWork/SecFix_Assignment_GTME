"""Data-driven title test (CLAUDE.md "Tests are data-driven"): every real vendor title
maps to the persona we expect. The table lives in tests/fixtures/vendor_titles.yaml."""
import json
import sqlite3

import pytest
import yaml

from common.config import PROJECT_ROOT, load_config
from gtm.contacts import map_title

CFG = load_config()
EXPECTED = yaml.safe_load((PROJECT_ROOT / "tests" / "fixtures" / "vendor_titles.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("title, persona", EXPECTED.items())
def test_every_real_vendor_title(title, persona):
    assert map_title(title, CFG["title_rules"]) == persona


def test_cache_has_no_title_missing_from_the_table():
    """Reads the local cache (never the API). Fails when the vendor returned a title
    nobody has decided on yet; skipped on a fresh checkout without a cache."""
    db = PROJECT_ROOT / CFG["db_path"]
    if not db.exists():
        pytest.skip("no local cache yet: run the pipeline once")
    rows = sqlite3.connect(db).execute(
        "SELECT body FROM api_cache WHERE cache_key LIKE '%/people?%' AND status = 200").fetchall()
    titles = {person["title"] for (body,) in rows for person in json.loads(body)["data"]}
    assert titles - EXPECTED.keys() == set()
