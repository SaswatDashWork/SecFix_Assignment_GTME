"""Step 2, dedupe: merge the CSV rows of the same company into one row (+ a second pass after enrich).

The CSV lists some companies several times (234+ domains repeat), and the
copies disagree: one has the city, another the industry, a third a different
note. This step groups rows that are the same company, keeps the best value of
each field, and records which CSV lines were merged, so nothing is lost.

Pipeline:  clean → THIS (stage "csv") → exclude (stage "csv") → enrich → [ai_fill] →
           THIS (stage "vendor") → exclude (stage "vendor")

Stage "vendor" catches what the CSV pass can't see: a recovered or moved domain can land
on a domain another row already has (real run: 8 pairs, e.g. Klarline GmbH ×2 → two BDRs
calling the same people). Rows that resolve to the same vendor company are merged.

Input columns: everything clean.run() makes (see common/columns.py).
Output columns added: company_id, dedupe_key, domain_source, source_rows, row_count,
    all_name_keys (every name the company appeared under; exclude checks them all).
One row per company; raw columns hold every distinct raw value, joined by " | ".

Rules implemented (CLAUDE.md "Traps" → Duplicates; "domain recovery" 2a):
    Key = clean domain; with no domain, name_key + city. Never the name alone.
    Twin match: a row without a domain takes the domain of a row with the same
        name_key + city (only when that pair has exactly one domain).
    Merge keeps the best value per field and lists every source row.

LIVE CHANGES:
    Which value wins in a merge → merge_rows() (row order + best_value()).
    What counts as the same company → dedupe_key().
    Which duplicate survives after enrich → survivor_order().
"""
import hashlib
import logging

import pandas as pd

from common import columns as C
from gtm.clean import industry_group

log = logging.getLogger(__name__)

# Fields where all distinct values are kept, joined (losing one would lose information).
JOINED_COLUMNS = {C.SOURCE: "; ", C.NOTES: "; ", C.WEBSITE_RAW: " | ",
                  C.COUNTRY_RAW: " | ", C.EMPLOYEES_RAW: " | "}

# Fields where one best value is kept (the first non-blank, after sorting the rows).
BEST_VALUE_COLUMNS = [C.COMPANY_NAME, C.NAME_KEY, C.DOMAIN, C.DOMAIN_SOURCE, C.LINKEDIN_SLUG,
                      C.COUNTRY_CODE, C.CITY, C.INDUSTRY_RAW]


def is_blank(value: object) -> bool:
    """True for None, pandas' missing values (NaN, <NA>) and empty text.

    Example: is_blank("") -> True ; is_blank("Köln") -> False
    Called by: best_value(), join_distinct(), fill_twin_domains().
    """
    return value is None or (not isinstance(value, str) and pd.isna(value)) or value == ""


def best_value(values: pd.Series) -> object:
    """Return the first non-blank value, or None if all are blank.

    Example: best_value(pd.Series(["", "Köln", "Kln"])) -> "Köln"
    Called by: merge_rows() (rows are sorted best-first before this).
    """
    for value in values:
        if not is_blank(value):
            return value
    return None


def join_distinct(values: pd.Series, separator: str) -> str:
    """Join the distinct non-blank values, in the order they appear.

    Example: join_distinct(pd.Series(["wrong contact", "", "wrong contact", "call back Q1"]), "; ")
             -> "wrong contact; call back Q1"
    Called by: merge_rows().
    """
    # dict.fromkeys drops repeats but keeps the first-seen order (a set would shuffle).
    return separator.join(dict.fromkeys(str(v) for v in values if not is_blank(v)))


def fill_twin_domains(df: pd.DataFrame) -> pd.DataFrame:
    """Give a row without a domain the domain of its twin (same name_key + city).

    Args:
        df: the clean table.
    Returns:
        The table with domains filled where a safe twin exists, and domain_source
        set to "csv" (domain was in the row), "twin" (copied) or None.
    Example:
        "Holzware Analytics GmbH, Köln, linkedin URL" + "Holzware Analytics, Köln, holzware.de"
        -> the first row gets domain "holzware.de", domain_source "twin"
    Edge cases: blank city → no twin (that would be a name-only match);
        a name+city with two different domains → ambiguous, not filled.
    Called by: run().
    """
    df = df.copy()
    df[C.DOMAIN_SOURCE] = df[C.DOMAIN].map(lambda d: None if is_blank(d) else "csv")

    # Every (name_key, city) pair that has exactly one domain in the file.
    # groupby(...)[DOMAIN].unique() lists the distinct domains per pair.
    with_domain = df[df[C.DOMAIN].notna() & (df[C.CITY] != "")]
    domains = with_domain.groupby([C.NAME_KEY, C.CITY])[C.DOMAIN].unique()
    twin_domain = {pair: found[0] for pair, found in domains.items() if len(found) == 1}

    # RULE (CLAUDE.md domain recovery 2a): twin match costs 0 API calls, so it runs first.
    needs_domain = df[C.DOMAIN].isna() & (df[C.CITY] != "")
    for index in df.index[needs_domain]:
        pair = (df.at[index, C.NAME_KEY], df.at[index, C.CITY])
        if pair in twin_domain:
            df.at[index, C.DOMAIN] = twin_domain[pair]
            df.at[index, C.DOMAIN_SOURCE] = "twin"
    log.info("dedupe: %d rows got a domain from a twin row", (df[C.DOMAIN_SOURCE] == "twin").sum())
    return df


def dedupe_key(domain: str | None, name_key: str, city: str, source_row: int) -> str:
    """Decide what makes two rows "the same company".

    Args:
        domain, name_key, city, source_row: from one clean row.
    Returns:
        "domain:<domain>", else "name:<name_key>|<city>", else "row:<source_row>".
    Example:
        dedupe_key("brandtwerk.de", "brandtwerk", "Nürnberg", 5) -> "domain:brandtwerk.de"
        dedupe_key(None, "hofpath", "Wien", 9) -> "name:hofpath|Wien"
        dedupe_key(None, "hofpath", "", 9) -> "row:9"
    Edge cases: no domain and no city → the row stays on its own.
    Called by: run().
    """
    if not is_blank(domain):
        return f"domain:{domain}"
    # RULE (CLAUDE.md traps): never merge on the name alone; two firms can share a name.
    if city:
        return f"name:{name_key}|{city}"
    # ASSUMPTION: 34 rows have neither domain nor city. They stay single rows; their ID
    # uses the CSV line, so it is only stable while the line doesn't move (domain
    # recovery in step 4 gives most of them a domain later).
    return f"row:{source_row}"


def company_id(key: str) -> str:
    """Turn a dedupe key into a short stable ID.

    The same key gives the same ID every run and every week, which the weekly
    upsert uses to update a company instead of adding it twice.

    Example: company_id("domain:brandtwerk.de") -> "acc_" + 10 hex characters
    Called by: run().
    """
    # sha1 = a fixed fingerprint of the text: same input, same output, always.
    return "acc_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def merge_rows(rows: pd.DataFrame, cfg: dict) -> dict:
    """Merge all rows of one company into one record.

    Args:
        rows: the clean rows that share a dedupe key (often just one).
        cfg: config, for the industry groups.
    Returns:
        A dict (column → value) for the merged company.
    Example:
        rows "Autoline GmbH, '', 6, software, wrong contact" and
             "Autoline GmbH, Köln, 1-10, SaaS, already has ISO?"
        -> city "Köln", employees 6-6 (exact beats a range), industry "software",
           notes "wrong contact; already has ISO?", source_rows "237,596"
    Called by: run().
    """
    # Rows with an exact headcount first: "114" says more than "51-200".
    # kind="stable" keeps the CSV order among equals, so the result is the same every run.
    exact = (rows[C.EMPLOYEES_MIN] == rows[C.EMPLOYEES_MAX]).fillna(False)
    rows = rows.loc[exact.sort_values(ascending=False, kind="stable").index]

    merged = {column: best_value(rows[column]) for column in BEST_VALUE_COLUMNS}

    # Min and max must come from the same row, so take both from the first row with a size.
    sized = rows[rows[C.EMPLOYEES_MIN].notna()]
    merged[C.EMPLOYEES_MIN] = sized[C.EMPLOYEES_MIN].iloc[0] if len(sized) else None
    merged[C.EMPLOYEES_MAX] = sized[C.EMPLOYEES_MAX].iloc[0] if len(sized) else None

    # Group recomputed from the chosen label, so label and group always match.
    merged[C.INDUSTRY_GROUP] = industry_group(merged[C.INDUSTRY_RAW], cfg["industry_groups"])

    # RULE (CLAUDE.md §5): never delete data silently; keep every note, source and raw value.
    for column, separator in JOINED_COLUMNS.items():
        merged[column] = join_distinct(rows[column], separator)
    # Every spelling of the name: "brandttec" and "BrandtTec Medizintechnik AG" can be
    # the same domain, and only the short one matches the customer "BrandtTec".
    merged[C.ALL_NAME_KEYS] = join_distinct(rows[C.NAME_KEY], "|")
    merged[C.SOURCE_ROWS] = ",".join(str(r) for r in sorted(rows[C.SOURCE_ROW]))
    merged[C.ROW_COUNT] = len(rows)
    return merged


def survivor_order(rows: pd.DataFrame) -> list:
    """Sort the duplicates of one vendor company: the row to keep comes first.

    The survivor is the row that still has its own CSV domain (not moved, not guessed),
    so its company_id (built from that domain) stays the same week after week.
    Example: [Klarline (derived+vendor_verified, row 1575), Klarline (csv, row 1856)]
             -> the csv row first
    Called by: merge_same_vendor().
    """
    def rank(index) -> tuple:
        row = rows.loc[index]
        return (not is_blank(row[C.MOVED_TO]),                 # moved domains last
                row[C.DOMAIN_SOURCE] not in ("csv", "twin"),    # guessed domains after real ones
                min(int(r) for r in str(row[C.SOURCE_ROWS]).split(",")))   # then CSV order
    return sorted(rows.index, key=rank)


def merge_same_vendor(df: pd.DataFrame) -> pd.DataFrame:
    """Merge kept companies that turned out to be the same vendor company.

    Args:
        df: companies after enrich (needs vendor_id, moved_to, exclude_reason).
    Returns:
        The same rows; each survivor gains the others' notes, sources, names and CSV rows;
        the others are excluded with "duplicate of <id> (same vendor company)".
    Example: Klarline GmbH (klarline.ch, csv) + Klarline GmbH (recovered klarline.ch)
             -> one account; the second appears in excluded.csv pointing to the first
    Edge cases: companies the vendor didn't find (no vendor_id) are never merged here.
    Called by: run(stage="vendor").
    """
    df = df.copy()
    kept = df[df[C.EXCLUDE_REASON].isna() & df[C.VENDOR_ID].notna()]
    for _, rows in kept.groupby(C.VENDOR_ID, sort=False):
        if len(rows) < 2:
            continue
        order = survivor_order(rows)
        keep, others = order[0], order[1:]
        rows = rows.loc[order]                     # survivor's values first in every join
        # RULE (CLAUDE.md §5): never delete silently: notes, sources, names, rows all move over.
        for column, separator in JOINED_COLUMNS.items():
            df.at[keep, column] = join_distinct(rows[column], separator)
        names = (name for keys in rows[C.ALL_NAME_KEYS] for name in str(keys).split("|"))
        df.at[keep, C.ALL_NAME_KEYS] = "|".join(dict.fromkeys(names))
        source_rows = sorted(int(r) for keys in rows[C.SOURCE_ROWS] for r in str(keys).split(","))
        df.at[keep, C.SOURCE_ROWS] = ",".join(map(str, source_rows))
        df.at[keep, C.ROW_COUNT] = int(rows[C.ROW_COUNT].sum())
        for other in others:
            df.at[other, C.EXCLUDE_REASON] = f"duplicate of {df.at[keep, C.COMPANY_ID]} (same vendor company)"
            df.at[other, C.EXCLUDE_STAGE] = "vendor"
    merged = df[C.EXCLUDE_REASON].fillna("").str.startswith("duplicate of").sum()
    log.info("dedupe (vendor): %d companies merged into another with the same vendor company", merged)
    return df


def run(df: pd.DataFrame, cfg: dict, stage: str = "csv") -> pd.DataFrame:
    """Turn the clean rows into one row per company (stage "csv"), or merge rows that
    turned out to be the same vendor company (stage "vendor").

    Args:
        df: the clean table from clean.run() (csv), or the table after enrich (vendor).
        cfg: the loaded config.yaml.
        stage: "csv" (before any API call) or "vendor" (after enrich).
    Returns:
        csv: one row per company with company_id first, in CSV order of first appearance.
        vendor: the same rows; duplicates excluded with a reason (see merge_same_vendor).
    Example:
        the 5 Brandtwerk rows -> 3 companies (brandtwerk-software.de,
        brandtwerk.de, brandtwerkdigital.io)
    Called by: gtm/accounts.py.
    """
    if stage == "vendor":
        return merge_same_vendor(df)
    df = fill_twin_domains(df)
    df[C.DEDUPE_KEY] = [dedupe_key(d, n, c, r) for d, n, c, r in
                        zip(df[C.DOMAIN], df[C.NAME_KEY], df[C.CITY], df[C.SOURCE_ROW])]

    # groupby splits the table into one small table per key; sort=False keeps CSV order.
    records = [merge_rows(rows, cfg) | {C.DEDUPE_KEY: key, C.COMPANY_ID: company_id(key)}
               for key, rows in df.groupby(C.DEDUPE_KEY, sort=False)]
    out = pd.DataFrame(records)
    for column in (C.EMPLOYEES_MIN, C.EMPLOYEES_MAX):
        out[column] = out[column].astype("Int64")    # back to whole numbers with blanks

    # Put the ID first so it is the first column in every export.
    out = out[[C.COMPANY_ID] + [c for c in out.columns if c != C.COMPANY_ID]]
    log.info("dedupe: %d rows -> %d companies (%d merged from 2+ rows)",
             len(df), len(out), (out[C.ROW_COUNT] > 1).sum())
    return out
