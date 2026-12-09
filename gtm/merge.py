"""Step 6, merge: one final value per field, vendor first, CSV as fallback.

The CSV and the vendor often disagree (CSV "51-200" employees, vendor 114). The
vendor's data is newer and cleaner, so it wins; the CSV fills what the vendor
doesn't know. Every final value records where it came from (<field>_source),
and the CSV value is copied to <field>_csv before it is replaced, so nothing is lost.

Pipeline:  exclude (vendor) → THIS (merge) → score

Input columns: the clean CSV columns + vendor_* + moved_to (from enrich).
Output: company_name, domain, country_code, city, employees_min, employees_max,
    industry_group now hold the FINAL values; new: industry, name_source,
    country_source, city_source, employees_source, industry_source, <field>_csv.

Rules implemented (CLAUDE.md traps + open question 3):
    "CSV vs vendor: the vendor wins, with the CSV as fallback. Record <field>_source."
    Country: vendor → CSV → domain TLD (.de/.at/.ch) → "unknown" (kept, flagged later).
    Employees: the vendor's exact count wins over a CSV number or range.
    Domain: a "moved" domain is the company's current domain.

LIVE CHANGES:
    Which source wins for a field → merge_row() (order of the candidates).
    Add a merged field             → merge_row() + common/columns.py MERGED_FIELDS.
"""
import logging

import pandas as pd

from common import columns as C
from gtm.clean import country_from_tld, industry_group
from gtm.dedupe import is_blank

log = logging.getLogger(__name__)


def first_known(*candidates: tuple[object, str]) -> tuple[object, str]:
    """Return the first non-blank (value, source) pair, in the order given.

    Args:
        candidates: (value, source name) pairs, best source first.
    Returns:
        (value, source), or (None, "unknown") if every value is blank.
    Example:
        first_known((None, "vendor"), ("Köln", "csv")) -> ("Köln", "csv")
        first_known((None, "vendor"), ("", "csv"))     -> (None, "unknown")
    Called by: merge_row().
    """
    for value, source in candidates:
        if not is_blank(value):
            return value, source
    return None, "unknown"


def merge_row(row: pd.Series, cfg: dict) -> dict:
    """Pick the final value and its source for each merged field of one company.

    Args:
        row: one company after enrich (CSV columns + vendor_* columns).
        cfg: config (`industry_groups`).
    Returns:
        Column → final value, including the *_source columns.
    Example:
        CSV "51-200", vendor 114      -> employees_min 114, employees_max 114, employees_source "vendor"
        CSV country blank, vendor none, domain "x.at" -> country_code "AT", country_source "tld"
        CSV "Software", vendor "Automotive Supplier" -> industry "Automotive Supplier", group "tech_near"
    Edge cases: a company the vendor didn't find keeps its CSV values (source "csv");
        an industry label nobody could map keeps group "unknown".
    Called by: run().
    """
    # RULE (CLAUDE.md): follow "moved" → the new domain is the current one.
    domain, domain_source = first_known((row[C.MOVED_TO], "vendor (moved)"),
                                        (row[C.VENDOR_DOMAIN], "vendor"),
                                        (row[C.DOMAIN], row[C.DOMAIN_SOURCE]))
    # A guessed domain the vendor confirmed keeps its "guessed" label, so score.py can flag it.
    if domain == row[C.DOMAIN] and str(row[C.DOMAIN_SOURCE]).endswith("+vendor_verified"):
        domain_source = row[C.DOMAIN_SOURCE]
    name, name_source = first_known((row[C.VENDOR_NAME], "vendor"), (row[C.COMPANY_NAME], "csv"))
    city, city_source = first_known((row[C.VENDOR_CITY], "vendor"), (row[C.CITY], "csv"))

    # RULE (CLAUDE.md traps): blank country → vendor, else the domain ending, else "unknown".
    country, country_source = first_known((row[C.VENDOR_COUNTRY], "vendor"),
                                          (row[C.COUNTRY_CODE], "csv"),
                                          (country_from_tld(domain), "tld"))

    # The vendor gives one exact number; the CSV may only have a range ("51-200").
    if pd.notna(row[C.VENDOR_EMPLOYEES]):
        low = high = int(row[C.VENDOR_EMPLOYEES])
        employees_source = "vendor"
    else:
        low, high = row[C.EMPLOYEES_MIN], row[C.EMPLOYEES_MAX]
        employees_source = "csv" if pd.notna(low) else "unknown"

    # A vendor label counts only if config.yaml knows it; otherwise the CSV label may.
    vendor_group = industry_group(row[C.VENDOR_INDUSTRY], cfg["industry_groups"])
    if vendor_group != "unknown":
        industry, group, industry_source = row[C.VENDOR_INDUSTRY], vendor_group, "vendor"
    elif row[C.INDUSTRY_GROUP] != "unknown":
        industry, group, industry_source = row[C.INDUSTRY_RAW], row[C.INDUSTRY_GROUP], "csv"
    else:
        # Nobody could map it: keep whichever label exists, so a person (or the
        # optional AI step) can classify it later.
        industry, industry_source = first_known((row[C.VENDOR_INDUSTRY], "vendor"), (row[C.INDUSTRY_RAW], "csv"))
        group = "unknown"
        # Optional AI group (--ai): used only when nobody else could place the label, and
        # only above ai.min_confidence (CLAUDE.md). .get: the column exists only with --ai.
        ai_group, confidence = row.get(C.AI_INDUSTRY_GROUP), row.get(C.INDUSTRY_CONFIDENCE)
        if ai_group not in (None, "unknown") and confidence >= cfg["ai"]["min_confidence"]:
            group, industry_source = ai_group, "ai"

    return {
        C.COMPANY_NAME: name, C.NAME_SOURCE: name_source,
        C.DOMAIN: domain, C.DOMAIN_SOURCE: domain_source,
        C.COUNTRY_CODE: country or "unknown", C.COUNTRY_SOURCE: country_source,
        C.CITY: city, C.CITY_SOURCE: city_source,
        C.EMPLOYEES_MIN: low, C.EMPLOYEES_MAX: high, C.EMPLOYEES_SOURCE: employees_source,
        C.INDUSTRY: industry, C.INDUSTRY_GROUP: group, C.INDUSTRY_SOURCE: industry_source,
    }


def run(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Replace the working columns with the final merged values, keeping CSV copies.

    Args:
        df: companies after exclude (stage "vendor").
        cfg: the loaded config.yaml.
    Returns:
        Same rows; merged fields hold final values; <field>_csv holds the CSV value;
        <field>_source says where each final value came from.
    Example:
        CSV "51-200", vendor 114 -> employees_min 114 / employees_max 114 (source "vendor"),
        employees_min_csv 51 / employees_max_csv 200
    Edge cases: excluded companies are merged too (harmless), so excluded.csv
        shows the same final values as the account list.
    Called by: gtm/accounts.py.
    """
    df = df.copy()
    # RULE (CLAUDE.md §5): never delete data silently. Keep the CSV value of each
    # field before it is overwritten, e.g. employees_min -> employees_min_csv.
    for column in C.MERGED_FIELDS:
        df[f"{column}_csv"] = df[column]

    merged = pd.DataFrame([merge_row(row, cfg) for _, row in df.iterrows()], index=df.index)
    for column in merged.columns:
        df[column] = merged[column]
    for column in (C.EMPLOYEES_MIN, C.EMPLOYEES_MAX):
        df[column] = df[column].astype("Int64")      # whole numbers that allow blanks

    kept = df[df[C.EXCLUDE_REASON].isna()]
    for source_column in (C.COUNTRY_SOURCE, C.EMPLOYEES_SOURCE, C.INDUSTRY_SOURCE):
        log.info("merge: kept companies by %s: %s", source_column, kept[source_column].value_counts().to_dict())
    return df
