"""Optional AI gap-filling: domains plain code couldn't find, industries nobody could map.

Runs only with --ai. Two tasks, both through common/llm.py (cached, batched, parallel):
  1. Domain fallback: for companies still "no_domain_found" after the plain-code
     candidates, Claude suggests up to 3 domains. Each one counts ONLY if the vendor
     /lookup returns a company whose name (and city) matches ours, the same check
     as the plain-code recovery. domain_source = "ai+vendor_verified".
  2. Industry: for companies whose CSV and vendor labels are both missing from
     config.yaml, Claude picks an ICP group from the name and labels only, with a
     confidence. merge.py uses it only above ai.min_confidence; it never excludes.

Where it sits: enrich → THIS → exclude (vendor) → merge.
    Before exclude (vendor) on purpose: an AI-found domain can turn out to be a customer.
Input columns: company_id, company_name, city, country_code, linkedin_slug, industry_raw,
    domain, lookup_status, vendor_industry, industry_group, exclude_reason.
Output columns: domain, domain_source, domain_confidence, lookup_status, vendor_*,
    ai_industry_group, industry_confidence.

Rules (CLAUDE.md "Task 1 optional AI layer"): AI never overwrites a CSV or vendor value;
    never estimates employees or certifications; values carry source + confidence.

LIVE CHANGES:
    Turn a task off      → config.yaml `ai.domain_fallback` / `ai.classify_industry`.
    Change the prompts   → DOMAIN_PROMPT / INDUSTRY_PROMPT below (the cache key includes them).
"""
import logging
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from common import columns as C
from common import llm as L
from gtm.clean import clean_domain, industry_group
from gtm.dedupe import is_blank
from gtm.enrich import is_same_company, lookup_domain, vendor_columns

log = logging.getLogger(__name__)

DOMAIN_PROMPT = """You find company websites. Input: a JSON list of companies \
(id, name, city, country, linkedin_slug, industry). For each, suggest up to 3 likely \
domains (bare, like "example.de"), most likely first, each with a confidence 0-1. \
Prefer the country's TLD. Return an empty list if you have no real idea. Answer every id."""

INDUSTRY_PROMPT = """You classify companies for a security-compliance vendor (ISO 27001, TISAX). \
Input: a JSON list of companies (id, name, csv_label, vendor_label). Use ONLY these fields. \
Groups: "tech" = software, SaaS, IT services, cybersecurity, fintech; "tech_near" = \
automotive suppliers, machinery/manufacturing, medical devices, electronics; "not_fit" = \
construction, retail, agencies, consulting, hospitals, banks/insurance, education, other; \
"unknown" = the fields don't tell. Give a confidence 0-1. Answer every id."""


class DomainGuess(BaseModel):
    domain: str
    confidence: float = Field(ge=0, le=1)


class DomainAnswer(BaseModel):
    id: str
    domains: list[DomainGuess]


class IndustryAnswer(BaseModel):
    id: str
    group: Literal["tech", "tech_near", "not_fit", "unknown"]   # Literal = only these values pass
    confidence: float = Field(ge=0, le=1)


def verify_domains(client: dict, row: pd.Series, guesses: list[dict], cfg: dict) -> tuple:
    """Try Claude's domain guesses with the vendor; keep the first one that is really ours.

    Args:
        client: vendor API client.
        row: a company with no domain.
        guesses: [{"domain": "x.de", "confidence": 0.8}, ...] from Claude.
        cfg: config (legal_forms, ai.max_domain_suggestions).
    Returns:
        (domain, confidence, company dict, moved_to), or (None, None, None, None).
    Example: guesses [{"domain": "holzware.de", "confidence": 0.6}] and the vendor's
        "Holzware Analytics GmbH" in the same city -> ("holzware.de", 0.6, {...}, None)
    Edge cases: a guess that's someone else's company is rejected (name check);
        messy guesses ("https://www.x.de/") are cleaned first.
    Called by: run().
    """
    # RULE (CLAUDE.md 2c): an AI domain counts only after a vendor name match.
    for guess in guesses[: cfg["ai"]["max_domain_suggestions"]]:
        domain = clean_domain(guess["domain"])
        if not domain:
            continue
        status, company, moved_to = lookup_domain(client, domain, "ai_recovery")
        if status == "ok" and is_same_company(company, row, cfg["legal_forms"]):
            return domain, guess["confidence"], company, moved_to
        if status == "failed":           # vendor stopped (quota): no more tries
            break
    return None, None, None, None


def run(df: pd.DataFrame, cfg: dict, client: dict, llm: dict, limit: int | None = None) -> pd.DataFrame:
    """Fill missing domains and industry groups with Claude, verified where possible.

    Args:
        df: companies after enrich.
        cfg: config (`ai` section).
        client: vendor API client (verifies the AI domains).
        llm: from common.llm.make_llm().
        limit: --ai-limit: at most this many companies per task (None = all).
    Returns:
        The same rows with the AI columns added (blank where AI wasn't needed or wasn't sure).
    Example: 26 kit companies without a domain -> a few verified, the rest stay "no_domain_found".
    Called by: gtm/accounts.py (only with --ai).
    """
    df = df.copy()
    for column in [C.DOMAIN_CONFIDENCE, C.AI_INDUSTRY_GROUP, C.INDUSTRY_CONFIDENCE]:
        df[column] = None
    kept = df[df[C.EXCLUDE_REASON].isna()]

    # --- 1. Domains the plain-code candidates didn't find ---
    if cfg["ai"]["domain_fallback"]:
        missing = kept[kept[C.LOOKUP_STATUS] == "no_domain_found"].head(limit)
        items = [{"id": row[C.COMPANY_ID], "name": row[C.COMPANY_NAME], "city": row[C.CITY],
                  "country": row[C.COUNTRY_CODE], "linkedin_slug": row[C.LINKEDIN_SLUG],
                  "industry": row[C.INDUSTRY_RAW]} for _, row in missing.iterrows()]
        answers = L.ask_each(llm, "domain", DOMAIN_PROMPT, items, DomainAnswer)
        found = 0
        for index, row in missing.iterrows():
            guesses = answers.get(row[C.COMPANY_ID], {}).get("domains", [])
            domain, confidence, company, moved_to = verify_domains(client, row, guesses, cfg)
            if domain:
                found += 1
                new = {C.DOMAIN: domain, C.DOMAIN_SOURCE: "ai+vendor_verified", C.DOMAIN_CONFIDENCE: confidence,
                       C.LOOKUP_STATUS: "ok", C.MOVED_TO: moved_to} | vendor_columns(company)
                for column, value in new.items():
                    df[column] = df[column].astype(object)   # allow text in an all-blank column
                    df.at[index, column] = value
        log.info("ai_fill: %d of %d missing domains found and vendor-verified", found, len(missing))

    # --- 2. Industry labels neither config.yaml nor the vendor could place ---
    if cfg["ai"]["classify_industry"]:
        vendor_groups = kept[C.VENDOR_INDUSTRY].map(lambda label: industry_group(label, cfg["industry_groups"]))
        unknown = kept[(vendor_groups == "unknown") & (kept[C.INDUSTRY_GROUP] == "unknown")].head(limit)
        items = [{"id": row[C.COMPANY_ID], "name": row[C.COMPANY_NAME],
                  "csv_label": None if is_blank(row[C.INDUSTRY_RAW]) else row[C.INDUSTRY_RAW],
                  "vendor_label": row[C.VENDOR_INDUSTRY]} for _, row in unknown.iterrows()]
        answers = L.ask_each(llm, "industry", INDUSTRY_PROMPT, items, IndustryAnswer)
        for index, row in unknown.iterrows():
            answer = answers.get(row[C.COMPANY_ID])
            if answer:
                df.at[index, C.AI_INDUSTRY_GROUP] = answer["group"]
                df.at[index, C.INDUSTRY_CONFIDENCE] = answer["confidence"]
        log.info("ai_fill: %d unknown industries sent to Claude, %d answered", len(unknown), len(answers))
    return df
