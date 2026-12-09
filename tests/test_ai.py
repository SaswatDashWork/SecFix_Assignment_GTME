"""Tests for the optional AI layer. None of them calls Claude or the vendor (all mocked).

Rules proved (CLAUDE.md "Running and testing the AI layer"):
  - a cached rerun makes 0 Claude calls; companies are batched; failed answers aren't cached
  - an AI domain counts only after a vendor name match
  - a low-confidence AI industry is ignored
  - talking points with an unknown number or name are dropped
  - a web finding must pass the identity check
"""
from types import SimpleNamespace

import pandas as pd

from common import columns as C
from common import db, llm as L
from common.config import load_config
from gtm import ai_fill, ai_reasons, ai_research, merge

CFG = load_config()


class FakeMessages:
    """Stands in for client.beta.messages: answers every id except "acc_skip"."""
    def __init__(self):
        self.calls = 0

    def parse(self, messages, output_format, **kwargs):
        self.calls += 1
        items = L.json.loads(messages[0]["content"])
        results = [{"id": i["id"], "group": "tech", "confidence": 0.9} for i in items if i["id"] != "acc_skip"]
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0,
                                cache_read_input_tokens=0, server_tool_use=None)
        return SimpleNamespace(parsed_output=output_format.model_validate({"results": results}),
                               stop_reason="end_turn", usage=usage)


def make_fake_llm(tmp_path) -> tuple[dict, FakeMessages]:
    messages = FakeMessages()
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    llm = {"settings": CFG["ai"] | {"batch_size": 2}, "client": client,
           "conn": db.connect(tmp_path / "t.sqlite"), "counts": L.Counter(), "cost": 0.0, "stopped": False}
    return llm, messages


def test_batches_cache_and_rerun_makes_zero_calls(tmp_path):
    """5 companies, batch size 2 → 3 requests; a rerun → 0; an unanswered company isn't cached."""
    llm, fake = make_fake_llm(tmp_path)
    items = [{"id": f"acc_{n}", "name": f"Firm {n}"} for n in range(4)] + [{"id": "acc_skip", "name": "X"}]
    first = L.ask_each(llm, "industry", "prompt", items, ai_fill.IndustryAnswer)
    assert fake.calls == 3 and len(first) == 4 and llm["cost"] > 0
    second = L.ask_each(llm, "industry", "prompt", items, ai_fill.IndustryAnswer)
    assert second == first
    assert fake.calls == 4          # only the batch with the unanswered company is asked again


def test_ai_domain_needs_vendor_name_match(monkeypatch):
    """A guessed domain is kept only if the vendor's company has our name (and city)."""
    vendor = {"wrong.de": {"name": "Someone Else GmbH", "city": "Köln"},
              "holzware.de": {"name": "Holzware Analytics GmbH", "city": "Köln"}}
    monkeypatch.setattr(ai_fill, "lookup_domain", lambda client, domain, stage: ("ok", vendor[domain], None))
    row = pd.Series({C.ALL_NAME_KEYS: "holzware analytics", C.CITY: "Köln"})
    guesses = [{"domain": "wrong.de", "confidence": 0.9}, {"domain": "https://www.holzware.de/", "confidence": 0.6}]
    domain, confidence, company, _ = ai_fill.verify_domains({}, row, guesses, CFG)
    assert (domain, confidence) == ("holzware.de", 0.6)
    assert ai_fill.verify_domains({}, row, guesses[:1], CFG)[0] is None


def test_low_confidence_ai_industry_is_ignored():
    """merge.py uses the AI group only at or above ai.min_confidence."""
    base = {C.VENDOR_INDUSTRY: "Holzbau-Spezial", C.INDUSTRY_RAW: None, C.INDUSTRY_GROUP: "unknown",
            C.AI_INDUSTRY_GROUP: "tech_near"}
    rows = [merge.merge_row(pd.Series(_merge_defaults() | base | {C.INDUSTRY_CONFIDENCE: confidence}), CFG)
            for confidence in (0.9, 0.3)]
    assert (rows[0][C.INDUSTRY_GROUP], rows[0][C.INDUSTRY_SOURCE]) == ("tech_near", "ai")
    assert rows[1][C.INDUSTRY_GROUP] == "unknown"


def _merge_defaults() -> dict:
    """The other columns merge_row reads, all blank."""
    columns = [C.VENDOR_NAME, C.COMPANY_NAME, C.VENDOR_DOMAIN, C.MOVED_TO, C.DOMAIN, C.DOMAIN_SOURCE,
               C.VENDOR_COUNTRY, C.COUNTRY_CODE, C.VENDOR_CITY, C.CITY, C.VENDOR_EMPLOYEES,
               C.EMPLOYEES_MIN, C.EMPLOYEES_MAX]
    return {column: None for column in columns}


def test_talking_point_with_unknown_number_or_name_is_dropped():
    """Bullets may only use numbers and names that are in the account's own data."""
    item = {"id": "acc_1", "company": "Brandtwerk Software GmbH", "employees": "85",
            "signals": "funding; no TISAX", "reason": "raised €6M 11 months ago"}
    allowed = CFG["ai"]["allowed_terms"]
    keep = {"text": "Brandtwerk raised €6M 11 months ago; TISAX is next", "field": "reason"}
    assert ai_reasons.check_point(keep, item, allowed)
    assert not ai_reasons.check_point({"text": "With 120 staff you need TISAX", "field": "employees"}, item, allowed)
    assert not ai_reasons.check_point({"text": "Like Bosch, you need TISAX", "field": "signals"}, item, allowed)
    assert not ai_reasons.check_point({"text": "Good fit", "field": "revenue"}, item, allowed)
    # Hyphenated titles and plurals of known words pass; generic terms come from ai.allowed_terms.
    item["contact_title"] = "IT-Leiter"
    assert ai_reasons.check_point({"text": "As IT-Leiter you keep control", "field": "contact_title"}, item, allowed)
    assert ai_reasons.check_point({"text": "Many Brandtwerks face OEM audits", "field": "signals"}, item, allowed)


def test_web_finding_identity_check():
    """Own domain passes; a registry needs our name + city; anything else is dropped."""
    row = pd.Series({C.COMPANY_NAME: "Brandtwerk Software GmbH", C.DOMAIN: "brandtwerk-software.de", C.CITY: "Ingolstadt"})
    registries, forms = CFG["ai"]["trusted_registries"], CFG["legal_forms"]
    def finding(url, quote):
        return {"source_url": url, "evidence_quote": quote}
    assert ai_research.is_trusted_finding(finding("https://jobs.brandtwerk-software.de/x", "IT Security Manager"), row, registries, forms)
    assert ai_research.is_trusted_finding(finding("https://enx.com/a", "Brandtwerk Software GmbH, Ingolstadt: AL2"), row, registries, forms)
    assert not ai_research.is_trusted_finding(finding("https://enx.com/a", "Brandtwerk Software GmbH, Berlin: AL2"), row, registries, forms)
    assert not ai_research.is_trusted_finding(finding("https://news.example.com/a", "Brandtwerk Software, Ingolstadt"), row, registries, forms)
