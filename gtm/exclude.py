"""Step 3 (and 5), exclude: mark companies we must not or need not contact.

Excluded companies are never deleted: they stay in the table with a plain-words
exclude_reason, and later steps skip them. export writes them to excluded.csv,
so anyone can see why a company is missing from the Monday list.

This step runs twice:
    stage "csv"    (before any API call): customers, competitors, known non-DACH
                   countries and the optional CSV pre-filter. Saves vendor calls.
    stage "vendor" (after lookup): the same checks on the vendor's own data: its
                   domain, the "moved" domain and its company name against
                   customers/competitors (a recovered or moved domain can turn out
                   to be a customer), and its country, size and industry against the ICP.

Pipeline:  dedupe → THIS (stage "csv") → enrich → THIS (stage "vendor") → merge

Input columns (csv): all_name_keys, domain, country_code, employees_min,
    employees_max, employees_raw, industry_raw, industry_group.
Input columns (vendor): lookup_status, vendor_domain, moved_to, vendor_name,
    vendor_country, vendor_employees, vendor_industry.
Output columns added: exclude_reason, exclude_stage (both blank = kept).

Rules implemented:
    ICP.md "Never contact": customers.csv, competitors.csv.
    ICP.md "Not a fit": outside DACH; fewer than 10 or more than 500; other industries.
    CLAUDE.md open question 5: name match + different domain → "possible customer – review".

LIVE CHANGES:
    ICP size range          → config.yaml `icp`.
    Pre-filter on or off    → config.yaml `prefilter.csv_industry_size`.
    Another never-contact list → config.yaml `exclusions` (new entry, same shape).
    Reason wording          → csv_reason() / vendor_reason() / match_never_contact().
"""
import logging

import pandas as pd

from common import columns as C
from common.config import PROJECT_ROOT
from gtm.clean import clean_domain, industry_group, name_key

log = logging.getLogger(__name__)


def load_never_contact(cfg: dict) -> list[dict]:
    """Read customers.csv and competitors.csv into one list of entries.

    Args:
        cfg: config; uses `exclusions` (kind → path, name_column) and `legal_forms`.
    Returns:
        One dict per row: {"kind", "name", "name_key", "domain"}.
    Example:
        -> [{"kind": "competitor", "name": "CertiFlow GmbH",
             "name_key": "certiflow", "domain": "certiflow.io"}, ...]
    Edge cases: a blank Domain (11 customers) → domain None; the entry still
        matches by name.
    Called by: run().
    """
    entries = []
    for kind, source in cfg["exclusions"].items():
        table = pd.read_csv(PROJECT_ROOT / source["path"], dtype=str, keep_default_na=False)
        for name, domain in zip(table[source["name_column"]], table["Domain"]):
            # Same cleaning as our own rows, so "AutoData GmbH" and "Autodata" match.
            entries.append({"kind": kind, "name": name,
                            "name_key": name_key(name, cfg["legal_forms"]),
                            "domain": clean_domain(domain)})
    return entries


def match_never_contact(domain: str | None, keys: list[str], entries: list[dict]) -> str | None:
    """Return a reason if a company is a customer or competitor, else None.

    Args:
        domain: our company's domain (may be None).
        keys: every name_key our company appeared under (from all_name_keys).
        entries: from load_never_contact().
    Returns:
        A plain-words reason, or None if no match.
    Example:
        match_never_contact("certiflow.io", ["certiflow"], entries)
            -> "competitor (domain match: CertiFlow GmbH)"
        match_never_contact("autodata.tech", ["autodata"], entries)
            -> "possible customer – review (same name as AutoData GmbH, autodata.com)"
    Edge cases: an empty name_key never matches by name; ANY of the company's
        names matching is enough (merged rows can use different spellings).
    Called by: run().
    """
    # A domain match is certain, so it is checked first and wins.
    for entry in entries:
        if domain and domain == entry["domain"]:
            return f"{entry['kind']} (domain match: {entry['name']})"

    for entry in entries:
        if entry["name_key"] and entry["name_key"] in keys:
            # RULE (brief + ICP.md): name match where either side has no domain → exclude.
            if not domain or not entry["domain"]:
                return f"{entry['kind']} (name match: {entry['name']})"
            # ASSUMPTION (open question 5): same name, different domain → probably the
            # same company under another domain. Contacting a customer is worse than
            # losing one lead, so exclude, but flag it for a human to review.
            return (f"possible {entry['kind']} – review "
                    f"(same name as {entry['name']}, {entry['domain']})")
    return None


def csv_reason(row: pd.Series, entries: list[dict], cfg: dict) -> str | None:
    """Decide from CSV data alone whether to exclude one company.

    Checks in order of importance, and returns the first reason found:
    never-contact → country → (pre-filter) industry → size.

    Args:
        row: one deduped company.
        entries: the never-contact list.
        cfg: config (`dach`, `icp`, `prefilter`).
    Returns:
        A plain-words reason, or None to keep the company.
    Example:
        a company with country_code "NL" -> "outside DACH (NL)"
        a company with industry "Bau"    -> "not-fit industry (Bau)"
        a company with "1001-5000"       -> "too large (CSV: 1001-5000 employees)"
    Edge cases: unknown country, industry or size → kept (the vendor decides).
    Called by: run().
    """
    # RULE (ICP.md "Never contact"): checked first, because it matters most.
    reason = match_never_contact(row[C.DOMAIN], row[C.ALL_NAME_KEYS].split("|"), entries)
    if reason:
        return reason

    # RULE (ICP.md): outside DACH. A blank country is NOT excluded here.
    country = row[C.COUNTRY_CODE]
    if country and country not in cfg["dach"]:
        return f"outside DACH ({country})"

    # The rest is the optional pre-filter: the CSV may be wrong, the vendor might disagree.
    if not cfg["prefilter"]["csv_industry_size"]:
        return None

    # RULE (ICP.md "Not a fit"): other industries.
    if row[C.INDUSTRY_GROUP] == "not_fit":
        return f"not-fit industry ({row[C.INDUSTRY_RAW]})"

    # RULE (ICP.md): fewer than 10 or more than 500. Only when the WHOLE range is
    # outside: "1-10" can still be 10 people, so it stays and the vendor decides.
    low, high = row[C.EMPLOYEES_MIN], row[C.EMPLOYEES_MAX]
    if pd.notna(high) and high < cfg["icp"]["employees_min"]:
        return f"too small (CSV: {row[C.EMPLOYEES_RAW]} employees)"
    if pd.notna(low) and low > cfg["icp"]["employees_max"]:
        return f"too large (CSV: {row[C.EMPLOYEES_RAW]} employees)"
    return None


def vendor_reason(row: pd.Series, entries: list[dict], cfg: dict) -> str | None:
    """Decide from the vendor's data whether to exclude one company.

    Same order as csv_reason(): never-contact → country → industry → size.
    Only companies the vendor found (lookup_status "ok") are checked; for the
    rest, the CSV check in pass 1 stands.

    Args:
        row: one company after enrich.
        entries: the never-contact list.
        cfg: config (`dach`, `icp`, `industry_groups`, `legal_forms`).
    Returns:
        A plain-words reason (marked "vendor:"), or None to keep the company.
    Example:
        vendor_country "PL"            -> "outside DACH (vendor: PL)"
        vendor_employees 1200          -> "too large (vendor: 1200 employees)"
        vendor_industry "Construction" -> "not-fit industry (vendor: Construction)"
        moved_to "autodata.com"        -> "customer (domain match: AutoData)"
    Edge cases: blank vendor values → no reason (pass 1 already checked the CSV).
        The pre-filter switch doesn't apply: vendor values are the trusted ones.
    Called by: run().
    """
    if row[C.LOOKUP_STATUS] != "ok":
        return None

    # RULE (CLAUDE.md pipeline step 6): a recovered or moved domain, or the vendor's
    # official name, can reveal a customer that the CSV row didn't.
    vendor_keys = [name_key(row[C.VENDOR_NAME], cfg["legal_forms"])]
    for domain in dict.fromkeys([row[C.MOVED_TO], row[C.VENDOR_DOMAIN]]):   # dict.fromkeys: no repeats
        reason = match_never_contact(domain if isinstance(domain, str) else None, vendor_keys, entries)
        if reason:
            return reason

    # RULE (ICP.md): outside DACH, other industries, fewer than 10 or more than 500.
    country = row[C.VENDOR_COUNTRY]
    if isinstance(country, str) and country not in cfg["dach"]:
        return f"outside DACH (vendor: {country})"
    if industry_group(row[C.VENDOR_INDUSTRY], cfg["industry_groups"]) == "not_fit":
        return f"not-fit industry (vendor: {row[C.VENDOR_INDUSTRY]})"
    employees = row[C.VENDOR_EMPLOYEES]
    if pd.notna(employees) and employees < cfg["icp"]["employees_min"]:
        return f"too small (vendor: {int(employees)} employees)"
    if pd.notna(employees) and employees > cfg["icp"]["employees_max"]:
        return f"too large (vendor: {int(employees)} employees)"
    return None


def run(df: pd.DataFrame, cfg: dict, stage: str) -> pd.DataFrame:
    """Add exclude_reason / exclude_stage; excluded rows stay in the table.

    Args:
        df: the deduped companies (stage "csv") or the enriched ones (stage "vendor").
        cfg: the loaded config.yaml.
        stage: "csv" (uses csv_reason) or "vendor" (uses vendor_reason).
    Returns:
        The same rows, with exclude_reason filled for excluded companies.
    Example:
        CertiFlow (certiflow,io in the CSV) -> exclude_reason
        "competitor (domain match: CertiFlow GmbH)", exclude_stage "csv"
        a company the vendor places in Poland -> "outside DACH (vendor: PL)", stage "vendor"
    Edge cases: a company excluded in an earlier stage keeps its first reason.
    Called by: gtm/accounts.py.
    """
    df = df.copy()
    entries = load_never_contact(cfg)
    if C.EXCLUDE_REASON not in df.columns:
        df[C.EXCLUDE_REASON] = None
        df[C.EXCLUDE_STAGE] = None

    # Only companies not excluded yet are checked; a first reason is never overwritten.
    todo = df[C.EXCLUDE_REASON].isna()
    reason_for = csv_reason if stage == "csv" else vendor_reason
    if todo.any():                       # apply() on an empty table would return the wrong shape
        reasons = df[todo].apply(lambda row: reason_for(row, entries, cfg), axis=1)  # axis=1: one row at a time
        df.loc[todo, C.EXCLUDE_REASON] = reasons
        df.loc[todo & df[C.EXCLUDE_REASON].notna(), C.EXCLUDE_STAGE] = stage

    # Count this stage's reasons by their first words ("outside DACH (NL)" -> "outside DACH").
    this_stage = df.loc[df[C.EXCLUDE_STAGE] == stage, C.EXCLUDE_REASON]
    summary = this_stage.str.split(" \\(").str[0].value_counts()
    log.info("exclude (%s): %d excluded at this stage, %d kept. %s", stage, len(this_stage),
             df[C.EXCLUDE_REASON].isna().sum(), summary.to_dict())
    return df
