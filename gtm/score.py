"""Step 7, score: give every kept company points, a plain-words reason, and a rank.

Fit is already decided (excluded companies never reach a score). Here we decide
who to contact FIRST: industry, size known, the three ICP signals (funding,
security hiring, automotive without TISAX), ISO 27001 as "lower priority", and
small nudges from CSV notes and lead source. All weights are in config.yaml.

Pipeline:  merge → THIS (score) → contacts

Input columns: industry, industry_group, employees_min/max, employees_source,
    vendor_funding_months_ago, vendor_funding_eur, vendor_open_roles,
    vendor_certifications, notes, source, lookup_status, domain_source, exclude_reason.
Output columns added: score, score_detail, signals, signal_count, reason,
    flags, likely_need, priority, rank.

Rules implemented:
    ICP.md "Signals that a company needs us now": funding in the last 12 months,
        hiring for security roles, automotive supplier without TISAX.
    ICP.md: "Companies that already have ISO 27001 are a lower priority."
    CLAUDE.md: notes are flags, never facts or exclusions; "already has ISO?" is
        checked against vendor certifications; the reason is plain words and the
        same inputs always give the same text.
    ASSUMPTION: the weights (config.yaml `scoring`), agreed with Dash on 9 Dec.

LIVE CHANGES:
    Change a weight / band        → config.yaml `scoring`.
    Funding window, keywords      → config.yaml `signals`.
    Add a scoring signal          → config.yaml `scoring.signals` + find_signals()
                                    + score_points() + build_reason().
    Reason wording                → build_reason().
"""
import logging

import pandas as pd

from common import columns as C
from gtm.dedupe import is_blank

log = logging.getLogger(__name__)


def split_list(text: object) -> list[str]:
    """Split a "; "-joined cell into its items.

    Example: split_list("ISO 27001; TISAX") -> ["ISO 27001", "TISAX"] ; split_list(None) -> []
    Called by: find_signals().
    """
    return [] if is_blank(text) else [item.strip() for item in str(text).split(";") if item.strip()]


def matches_any(text: str, keywords: list[str]) -> bool:
    """True if the lowercase text contains any keyword.

    Example: matches_any("IT Security Manager (m/w/d)", ["security"]) -> True
             matches_any("Senior Backend Engineer", ["security"]) -> False
    Called by: find_signals().
    """
    text = text.lower()
    return any(keyword in text for keyword in keywords)


def find_signals(row: pd.Series, cfg: dict) -> dict:
    """Collect the facts the score and reason are built from, for one company.

    Args:
        row: one merged company.
        cfg: config (`signals`).
    Returns:
        A dict of facts: funding, security roles, automotive, TISAX, ISO 27001,
        notes, sources, size.
    Example:
        vendor_open_roles "IT Security Manager (m/w/d); Senior Backend Engineer"
        -> security_roles ["IT Security Manager (m/w/d)"]
    Edge cases: blank vendor fields (company not found) → no signals, never an error.
    Called by: score_company().
    """
    settings = cfg["signals"]
    certifications = split_list(row[C.VENDOR_CERTIFICATIONS])
    months = row[C.VENDOR_FUNDING_MONTHS]
    industry = "" if is_blank(row[C.INDUSTRY]) else str(row[C.INDUSTRY])
    return {
        "industry": industry,
        "industry_group": row[C.INDUSTRY_GROUP],
        "employees": (row[C.EMPLOYEES_MIN], row[C.EMPLOYEES_MAX]),
        "employees_source": row[C.EMPLOYEES_SOURCE],
        # RULE (ICP.md): funding "in the last 12 months".
        "funding": pd.notna(months) and months <= settings["funding_max_months"],
        "funding_months": None if pd.isna(months) else int(months),
        "funding_eur": row[C.VENDOR_FUNDING_EUR],
        # RULE (CLAUDE.md traps): only security titles count, not every open role.
        "security_roles": [r for r in split_list(row[C.VENDOR_OPEN_ROLES])
                           if matches_any(r, settings["security_role_keywords"])],
        "automotive": matches_any(industry, settings["automotive_keywords"]),
        "has_tisax": any("tisax" in c.lower() for c in certifications),
        "has_iso27001": any("27001" in c for c in certifications),
        "vendor_found": row[C.LOOKUP_STATUS] == "ok",
        "notes": split_list(row[C.NOTES]),
        "sources": split_list(row[C.SOURCE]),
        "domain_recovered": row[C.DOMAIN_SOURCE] in ("derived+vendor_verified", "ai+vendor_verified"),
        # RULE (CLAUDE.md): an account that uses any AI value is flagged "AI-assisted".
        "ai_assisted": "ai" in (row[C.DOMAIN_SOURCE] or "").split("+") or row.get(C.INDUSTRY_SOURCE) == "ai",
    }


def signal_names(facts: dict) -> list[str]:
    """Name the ICP signals that fired, in a fixed order.

    Example: -> ["funding", "security hiring", "no TISAX"]
    Called by: score_points(), score_company().
    """
    names = []
    if facts["funding"]:
        names.append("funding")
    if facts["security_roles"]:
        names.append("security hiring")
    if facts["automotive"] and not facts["has_tisax"]:
        names.append("no TISAX")
    return names


def score_points(facts: dict, cfg: dict) -> tuple[int, str]:
    """Add up the points and list each component.

    Args:
        facts: from find_signals().
        cfg: config (`scoring`).
    Returns:
        (total score, detail text).
    Example:
        tech, size known, funding, security hiring, no ISO
        -> (75, "tech +25; size known +10; funding +20; security hiring +20")
    Called by: score_company().
    """
    weights = cfg["scoring"]
    parts = []                                         # (label, points), in a fixed order
    parts.append((facts["industry_group"], weights["industry"].get(facts["industry_group"], 0)))
    if pd.notna(facts["employees"][0]):
        parts.append(("size known", weights["size_known"]))
    signal_weight = {"funding": "funding", "security hiring": "security_hiring",
                     "no TISAX": "automotive_no_tisax"}
    for name in signal_names(facts):
        parts.append((name, weights["signals"][signal_weight[name]]))
    if facts["has_iso27001"]:
        parts.append(("has ISO 27001", weights["iso27001_held"]))
    for note in facts["notes"]:
        if note in weights["notes"]:
            parts.append((f"note '{note}'", weights["notes"][note]))
    for source in facts["sources"]:
        if source in weights["sources"]:
            parts.append((f"source '{source}'", weights["sources"][source]))

    parts = [(label, points) for label, points in parts if points]   # drop 0-point lines
    # "{points:+d}" writes the sign: +20, -15.
    return sum(p for _, p in parts), "; ".join(f"{label} {points:+d}" for label, points in parts)


def describe_size(facts: dict) -> str:
    """Say the size in words, naming the CSV when the vendor had no number.

    Example: (85, 85, "vendor") -> "85 staff" ; (51, 200, "csv") -> "51-200 staff (CSV)"
    Called by: build_reason().
    """
    low, high = facts["employees"]
    if pd.isna(low):
        return "size unknown"
    size = f"{low}" if low == high else f"{low}-{high}"
    return f"{size} staff" + (" (CSV)" if facts["employees_source"] == "csv" else "")


def describe_money(eur: object) -> str:
    """Write an amount in euros briefly.

    Example: describe_money(6000000) -> "€6.0M" ; describe_money(750000) -> "€750k" ; None -> ""
    Called by: build_reason().
    """
    if pd.isna(eur):
        return ""
    return f"€{eur / 1_000_000:.1f}M" if eur >= 1_000_000 else f"€{eur / 1000:.0f}k"


def build_reason(facts: dict) -> str:
    """Write the plain-words reason a BDR reads, from the facts only.

    The same facts always give the same text (fixed order, no randomness), so
    it is testable and can't contain anything that isn't in the data.

    Example:
        -> "Automotive Supplier, 85 staff, raised €6.0M 11 months ago,
            hiring IT Security Manager (m/w/d), no TISAX."
    Called by: score_company().
    """
    parts = [facts["industry"] or "industry unknown", describe_size(facts)]
    if facts["funding"]:
        amount = describe_money(facts["funding_eur"])
        parts.append(f"raised {amount + ' ' if amount else ''}{facts['funding_months']} months ago")
    if facts["security_roles"]:
        parts.append(f"hiring {facts['security_roles'][0]}")
    if facts["automotive"] and not facts["has_tisax"]:
        parts.append("no TISAX")
    if facts["has_iso27001"]:
        parts.append("already ISO 27001 (lower priority)")
    return ", ".join(parts) + "."


def build_flags(facts: dict) -> str:
    """List what the BDR should know or check before contacting.

    Example: -> "Note: wrong contact | Note 'already has ISO?': vendor shows no ISO 27001"
    Edge cases: CSV notes are shown as notes, never as facts (CLAUDE.md).
    Called by: score_company().
    """
    flags = []
    for note in facts["notes"]:
        if note == "already has ISO?":
            # RULE (CLAUDE.md traps): check the note against the vendor's certifications.
            if not facts["vendor_found"]:
                verdict = "not checked (vendor has no data)"
            else:
                verdict = "vendor confirms ISO 27001" if facts["has_iso27001"] else "vendor shows no ISO 27001"
            flags.append(f"Note 'already has ISO?': {verdict}")
        else:
            flags.append(f"Note: {note}")
    if pd.isna(facts["employees"][0]):
        flags.append("size unknown – BDR to check")
    if not facts["vendor_found"]:
        flags.append("not found at vendor – CSV data only")
    if facts["domain_recovered"]:
        flags.append("domain guessed, confirmed by vendor")
    if facts["ai_assisted"]:
        flags.append("AI-assisted")
    return " | ".join(flags)


def likely_need(facts: dict) -> str:
    """Say which certification the company most likely needs next, from the data.

    Example:
        automotive, no TISAX -> "TISAX (likely AL2)"
        tech, no ISO 27001  -> "ISO 27001"
        has ISO 27001       -> "has ISO 27001: check TISAX / renewal"
    ASSUMPTION: AL2 is the usual TISAX level for suppliers handling customer data.
    Called by: score_company().
    """
    if facts["automotive"] and not facts["has_tisax"]:
        return "TISAX (likely AL2)"
    if not facts["has_iso27001"]:
        return "ISO 27001"
    return "has ISO 27001: check TISAX / renewal"


def priority(score: int, bands: dict) -> str:
    """A / B / C from the score bands.

    Example: priority(75, {"A": 70, "B": 50}) -> "A"
    Called by: score_company().
    """
    return "A" if score >= bands["A"] else "B" if score >= bands["B"] else "C"


def score_company(row: pd.Series, cfg: dict) -> dict:
    """Score one company: points, detail, signals, reason, flags, need, priority.

    Called by: run().
    """
    facts = find_signals(row, cfg)
    score, detail = score_points(facts, cfg)
    names = signal_names(facts)
    return {
        C.SCORE: score, C.SCORE_DETAIL: detail,
        C.SIGNALS: "; ".join(names), C.SIGNAL_COUNT: len(names),
        C.REASON: build_reason(facts), C.FLAGS: build_flags(facts),
        C.LIKELY_NEED: likely_need(facts),
        C.PRIORITY: priority(score, cfg["scoring"]["priority_bands"]),
        "_funding_months": facts["funding_months"],    # tie-break only, dropped below
    }


def run(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Score and rank every kept company; excluded companies get no score or rank.

    Args:
        df: companies after merge.
        cfg: the loaded config.yaml.
    Returns:
        The table sorted by rank (kept companies first, rank 1 = contact first),
        then excluded companies.
    Example:
        a tech company with funding + security hiring -> score 75, priority "A", rank near the top
    Edge cases: ties are broken by more signals, then more recent funding, then
        company_id, so the order is the same on every run.
    Called by: gtm/accounts.py.
    """
    df = df.copy()
    kept = df[C.EXCLUDE_REASON].isna()
    if not kept.any():                   # e.g. a tiny --limit run where everything was excluded
        for column in (C.SCORE, C.SCORE_DETAIL, C.SIGNALS, C.SIGNAL_COUNT, C.REASON,
                       C.FLAGS, C.LIKELY_NEED, C.PRIORITY, C.RANK):
            df[column] = None
        return df
    scored = pd.DataFrame([score_company(row, cfg) for _, row in df[kept].iterrows()],
                          index=df.index[kept])

    # Rank: score high → low; ties: more signals, more recent funding (missing last), then ID.
    scored[C.COMPANY_ID] = df.loc[kept, C.COMPANY_ID]
    scored = scored.sort_values([C.SCORE, C.SIGNAL_COUNT, "_funding_months", C.COMPANY_ID],
                                ascending=[False, False, True, True], na_position="last")
    scored[C.RANK] = range(1, len(scored) + 1)
    scored = scored.drop(columns=["_funding_months", C.COMPANY_ID])

    # join() adds the new columns by index; excluded rows get blanks.
    df = df.join(scored)
    for column in (C.RANK, C.SCORE, C.SIGNAL_COUNT):
        df[column] = df[column].astype("Int64")      # whole numbers; excluded rows stay blank
    df = df.sort_values(C.RANK, na_position="last")

    signals = df.loc[kept, C.SIGNALS].str.split("; ").explode()
    log.info("score: %d ranked; priority %s; signals %s", kept.sum(),
             df.loc[kept, C.PRIORITY].value_counts().to_dict(), signals[signals != ""].value_counts().to_dict())
    return df
