"""Optional web research for signals (certifications, security hiring, funding, audit deadlines).

Off by default (`ai.web_research`; web search is billed per search). For this week's
assigned accounts only, Claude searches the web, but only on the company's own domain
and the trusted registries in config.yaml (the API enforces that list), and reports
findings with a source URL, an evidence quote and a confidence.
Plain code then keeps a finding only if it passes the identity check:
  - the source is on the company's own domain, or
  - the source is a trusted registry AND the quote names our company plus its city or domain.
Findings never overwrite vendor/CSV values, never exclude, never change the score: they
go to web_findings and the account is flagged "web – verify".
On the fictional kit companies it finds nothing (expected): it's built for real lists.

Where it sits: contacts → THIS → ai_reasons → export.
Input columns: company_id, company_name, domain, city, account_status, flags.
Output columns: web_findings, web_checked_at; flags gets "web – verify".

Rules (CLAUDE.md "Task 1 optional AI layer" 5): company facts only, never names of people.

LIVE CHANGES:
    Allowed sources         → config.yaml `ai.trusted_registries`.
    Searches per company    → config.yaml `ai.web_max_searches`.
"""
import logging
from datetime import date
from typing import Literal
from urllib.parse import urlparse

import pandas as pd
from pydantic import BaseModel, Field

from common import columns as C
from common import llm as L
from gtm.clean import name_key
from gtm.dedupe import is_blank

log = logging.getLogger(__name__)

WEB_PROMPT = """You check public facts about one company for a security-compliance vendor. \
Input: JSON with id, name, domain, city. Search only the allowed sites. Report findings of \
these kinds: certification held (ISO 27001, TISAX with level, SOC 2), security_hiring \
(open security job), funding (recent round), audit_deadline (a public compliance deadline). \
Each finding: the value, the exact source_url, a short evidence_quote copied from the page \
that names the company, and a confidence 0-1. Company facts only: never include names of \
people. No finding is fine. Reply with ONLY this JSON: \
{"results": [{"id": "...", "findings": [{"signal": "...", "value": "...", "source_url": "...", \
"evidence_quote": "...", "confidence": 0.0}]}]}"""


class Finding(BaseModel):
    signal: Literal["certification", "security_hiring", "funding", "audit_deadline"]
    value: str
    source_url: str
    evidence_quote: str
    confidence: float = Field(ge=0, le=1)


class WebAnswer(BaseModel):
    id: str
    findings: list[Finding]


def on_site(host: str, site: str) -> bool:
    """True if host is the site or one of its subdomains.

    Example: on_site("jobs.brandtwerk.de", "brandtwerk.de") -> True ; ("evilbrandtwerk.de", ...) -> False
    Called by: is_trusted_finding().
    """
    return host == site or host.endswith("." + site)


def is_trusted_finding(finding: dict, row: pd.Series, registries: list[str], legal_forms: list[str]) -> bool:
    """Identity check (plain code): is this finding really about our company, from a trusted source?

    Args:
        finding: one finding from Claude (source_url, evidence_quote, ...).
        row: our company (company_name, domain, city).
        registries: config `ai.trusted_registries`.
        legal_forms: config `legal_forms` (so "GmbH" doesn't matter in the name check).
    Returns:
        True if it's on the company's own domain, or on a registry and the quote
        names our company plus its city or domain.
    Example: url "https://enx.com/tisax/...", quote "Brandtwerk Software GmbH, Ingolstadt — AL2"
        for Brandtwerk Software (Ingolstadt) -> True; same quote for a Berlin company -> False
    Called by: run().
    """
    host = (urlparse(finding["source_url"]).hostname or "").lower().removeprefix("www.")
    if on_site(host, row[C.DOMAIN]):
        return True
    quote = finding["evidence_quote"].lower()
    names_us = name_key(row[C.COMPANY_NAME], legal_forms) in name_key(quote, legal_forms)
    city_or_domain = (not is_blank(row[C.CITY]) and row[C.CITY].lower() in quote) or row[C.DOMAIN] in quote
    return any(on_site(host, registry) for registry in registries) and names_us and city_or_domain


def run(df: pd.DataFrame, cfg: dict, llm: dict, limit: int | None = None) -> pd.DataFrame:
    """Search trusted sites for signals on this week's assigned accounts.

    Args:
        df: ranked accounts after contacts.
        cfg: config (`ai`, `legal_forms`).
        llm: from common.llm.make_llm().
        limit: --ai-limit (None = all assigned accounts).
    Returns:
        df with web_findings / web_checked_at; flags gets "web – verify" where something was kept.
    Example: -> web_findings "certification: TISAX AL2 (https://enx.com/..., 0.9)"
    Called by: gtm/accounts.py (only with --ai and ai.web_research: true).
    """
    df = df.copy()
    df[C.WEB_FINDINGS] = None
    df[C.WEB_CHECKED_AT] = None
    targets = df[(df[C.ACCOUNT_STATUS] == "assigned") & df[C.DOMAIN].notna()].head(limit)
    registries = cfg["ai"]["trusted_registries"]
    items = [{"id": row[C.COMPANY_ID], "name": row[C.COMPANY_NAME], "domain": row[C.DOMAIN],
              "city": row[C.CITY]} for _, row in targets.iterrows()]
    # Each company may only be searched on its own domain + the registries.
    answers = L.ask_each(llm, "web", WEB_PROMPT, items, WebAnswer,
                         web_domains=lambda item: [item["domain"], *registries])

    kept_total = 0
    for index, row in targets.iterrows():
        if row[C.COMPANY_ID] not in answers:
            continue                                   # not checked (error / cost cap)
        findings = [f for f in answers[row[C.COMPANY_ID]]["findings"]
                    if is_trusted_finding(f, row, registries, cfg["legal_forms"])]
        df.at[index, C.WEB_CHECKED_AT] = date.today().isoformat()
        if findings:
            kept_total += len(findings)
            df.at[index, C.WEB_FINDINGS] = "; ".join(
                f"{f['signal']}: {f['value']} ({f['source_url']}, {f['confidence']:.1f})" for f in findings)
            df.at[index, C.FLAGS] = " | ".join(filter(None, [row[C.FLAGS], "web – verify"]))
    log.info("ai_research: %d accounts checked, %d findings kept after the identity check",
             df[C.WEB_CHECKED_AT].notna().sum(), kept_total)
    return df
