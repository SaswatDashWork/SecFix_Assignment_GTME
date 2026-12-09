"""Step 4, enrich: look up every kept company at the vendor, and find missing domains.

For each company that survived exclude (stage "csv"):
    has a domain → /lookup it; if the vendor says "moved", follow the new domain once.
    no domain    → domain recovery: try up to max_tries candidate domains built
                   from the LinkedIn slug and the name, and keep the first one whose
                   vendor company has the same name (and city, if both are known).
Vendor values go into their own vendor_* columns; merge decides later which wins.

Pipeline:  exclude (csv) → THIS (enrich) → exclude (vendor) → merge

Input columns: domain, linkedin_slug, all_name_keys, city, country_code, exclude_reason.
Output columns added: lookup_status, moved_to, vendor_* (see common/columns.py).
    domain / domain_source are filled for recovered companies
    (domain_source = "derived+vendor_verified").

Rules implemented:
    README (enrichment_api): /lookup answers ok / moved / 400 invalid_domain / 404 not_found.
    CLAUDE.md: follow "moved" once and record the new domain; domain recovery 2b;
        no web search (the kit companies are fictional); vendor calls only for kept companies.

LIVE CHANGES:
    Number of guesses per company → config.yaml `domain_recovery.max_tries`.
    Which endings are tried       → `domain_recovery.tlds`.
    What counts as "same company" → is_same_company().
    Which vendor fields are kept  → vendor_columns().
"""
import logging

import pandas as pd

from common import api_client
from common import columns as C
from gtm.clean import name_key
from gtm.dedupe import is_blank

log = logging.getLogger(__name__)

LOOKUP = "/v1/companies/lookup"
COUNTRY_TLD = {"DE": "de", "AT": "at", "CH": "ch"}
LOG_EVERY = 100          # progress line every N companies (a full run takes ~8 minutes)


def lookup_domain(client: dict, domain: str, stage: str) -> tuple[str, dict | None, str | None]:
    """Ask the vendor about one domain, following a "moved" answer once.

    Args:
        client: from api_client.make_client().
        domain: a bare domain, e.g. "brandtwerk.de".
        stage: call-count label ("lookup" or "recovery").
    Returns:
        (lookup_status, company dict or None, moved_to or None).
    Example:
        lookup_domain(client, "brandtwerk.de", "lookup") -> ("ok", {"id": "cmp_00259", ...}, None)
        old domain that moved -> ("ok", {...new company...}, "new-domain.de")
    Edge cases: 404 → "not_found"; 400 → "invalid_domain"; moved twice → "moved_again"
        (followed only once, as the rule says); no answer after retries/quota stop → "failed".
    Called by: run(), recover_domain().
    """
    moved_to = None
    status, body = api_client.fetch_json(client, LOOKUP, {"domain": domain}, stage)

    # RULE (README + CLAUDE.md): "moved" is HTTP 200 with new_domain; follow it once.
    if status == 200 and body["status"] == "moved":
        moved_to = body["new_domain"]
        status, body = api_client.fetch_json(client, LOOKUP, {"domain": moved_to}, stage)

    if status is None:
        return "failed", None, moved_to
    if status == 200 and body["status"] == "ok":
        return "ok", body["company"], moved_to
    if status == 200:
        return "moved_again", None, moved_to
    # 400 / 404: the vendor's own error code, e.g. "not_found".
    return body["detail"]["error"], None, moved_to


def candidate_domains(row: pd.Series, cfg: dict) -> list[str]:
    """List the domains to try for a company without a website, most likely first.

    Stems: LinkedIn slug, full name slug, first word of the name.
    Order: every stem with the country TLD, then every stem with the config TLDs.
    (Measured on known domains: name slug 81%, country TLD 61%.)

    Args:
        row: one company (uses linkedin_slug, name_key, country_code).
        cfg: config (`domain_recovery`).
    Returns:
        Up to max_tries distinct domains.
    Example:
        name_key "holzware analytics", slug "holzwareanalytics", country "DE", max_tries 3
        -> ["holzwareanalytics.de", "holzware.de", "holzwareanalytics.com"]
    Edge cases: unknown country → no country TLD, start with .com; no slug → name only.
    Called by: recover_domain().
    """
    # name_key is already lowercase, umlauts as ae/oe/ue, punctuation as spaces.
    stems = [row[C.LINKEDIN_SLUG], row[C.NAME_KEY].replace(" ", ""), row[C.NAME_KEY].split(" ")[0]]
    stems = [s for s in dict.fromkeys(stems) if not is_blank(s)]     # drop repeats and blanks

    country_tld = COUNTRY_TLD.get(row[C.COUNTRY_CODE])
    tlds = cfg["domain_recovery"]["tlds"]
    candidates = [f"{s}.{country_tld}" for s in stems if country_tld] + [f"{s}.{t}" for t in tlds for s in stems]
    return list(dict.fromkeys(candidates))[: cfg["domain_recovery"]["max_tries"]]


def is_same_company(company: dict, row: pd.Series, legal_forms: list[str]) -> bool:
    """Check that a vendor company is really ours (protects against a lucky guess).

    Args:
        company: the vendor's company dict.
        row: our company (uses all_name_keys, city).
        legal_forms: config `legal_forms`, to compare names without "GmbH" etc.
    Returns:
        True if the vendor name matches one of our names and the cities don't disagree.
    Example:
        vendor "BrandtWerk UG (haftungsbeschränkt)", Nürnberg vs ours "brandtwerk", Nürnberg -> True
        vendor "Holzware GmbH", Berlin vs ours "holzware analytics", Köln -> False
    Edge cases: a blank city on either side is not a disagreement.
    Called by: recover_domain().
    """
    same_name = name_key(company["name"], legal_forms) in row[C.ALL_NAME_KEYS].split("|")
    city, vendor_city = row[C.CITY], company.get("city")
    same_city = is_blank(city) or is_blank(vendor_city) or city == vendor_city
    return same_name and same_city


def recover_domain(client: dict, row: pd.Series, cfg: dict) -> tuple[str | None, str, dict | None, str | None]:
    """Try candidate domains until the vendor confirms one.

    Args:
        client: API client.
        row: a kept company with no domain.
        cfg: config.
    Returns:
        (domain or None, lookup_status, company or None, moved_to or None).
    Example:
        -> ("holzwareanalytics.de", "ok", {...}, None)   on a verified hit
        -> (None, "no_domain_found", None, None)          after max_tries misses
    Edge cases: a hit whose name doesn't match is a miss (someone else's domain);
        stops early once the API client has stopped (quota), status "failed".
    Called by: run().
    """
    # RULE (CLAUDE.md 2b): stop at the first verified match; cap tries (quota).
    for candidate in candidate_domains(row, cfg):
        status, company, moved_to = lookup_domain(client, candidate, "recovery")
        if status == "ok" and is_same_company(company, row, cfg["legal_forms"]):
            return candidate, "ok", company, moved_to
        if status == "failed":
            return None, "failed", None, None
    return None, "no_domain_found", None, None


def vendor_columns(company: dict | None) -> dict:
    """Flatten the vendor's company answer into vendor_* columns.

    Args:
        company: the vendor's company dict, or None (not found / failed).
    Returns:
        Column → value; all None when there is no company.
    Example:
        {"employee_count": 114, "certifications": ["ISO 27001"], "last_funding": None, ...}
        -> {"vendor_employees": 114, "vendor_certifications": "ISO 27001",
            "vendor_funding_months_ago": None, ...}
    Edge cases: last_funding is null for companies without funding; lists become
        "; "-joined text so they fit in one CSV cell.
    Called by: run().
    """
    company = company or {}
    funding = company.get("last_funding") or {}
    return {
        C.VENDOR_ID: company.get("id"),
        C.VENDOR_NAME: company.get("name"),
        C.VENDOR_DOMAIN: company.get("domain"),
        C.VENDOR_COUNTRY: company.get("country_code"),
        C.VENDOR_CITY: company.get("city"),
        C.VENDOR_EMPLOYEES: company.get("employee_count"),
        C.VENDOR_INDUSTRY: company.get("industry"),
        C.VENDOR_FOUNDED: company.get("founded_year"),
        C.VENDOR_CERTIFICATIONS: "; ".join(company.get("certifications") or []),
        C.VENDOR_FUNDING_MONTHS: funding.get("months_ago"),
        C.VENDOR_FUNDING_EUR: funding.get("amount_eur"),
        C.VENDOR_LOGO_URL: company.get("logo_url"),
        C.VENDOR_OPEN_ROLES: "; ".join(company.get("open_roles") or []),
    }


def run(df: pd.DataFrame, cfg: dict, client: dict) -> pd.DataFrame:
    """Look up every kept company; recover domains for those without one.

    Args:
        df: companies after exclude (stage "csv").
        cfg: the loaded config.yaml.
        client: from api_client.make_client() (made once in accounts.py).
    Returns:
        The same rows with lookup_status, moved_to and vendor_* columns.
        Excluded companies are not looked up (all blank: saves calls).
    Example:
        brandtwerk.de -> lookup_status "ok", vendor_id "cmp_00259", vendor_employees 114
    Called by: gtm/accounts.py.
    """
    df = df.copy()
    # Create every new column up front, so they exist even if no company is kept
    # (e.g. a small --limit run where all rows are excluded).
    for column in [C.LOOKUP_STATUS, C.MOVED_TO, *vendor_columns(None)]:
        df[column] = None
    kept = df.index[df[C.EXCLUDE_REASON].isna()]
    results = {}                                   # row index -> new column values

    for done, index in enumerate(kept, start=1):
        row = df.loc[index]
        if is_blank(row[C.DOMAIN]):
            domain, status, company, moved_to = recover_domain(client, row, cfg)
            new = {C.DOMAIN: domain, C.DOMAIN_SOURCE: "derived+vendor_verified" if domain else None}
        else:
            status, company, moved_to = lookup_domain(client, row[C.DOMAIN], "lookup")
            new = {}
        results[index] = new | {C.LOOKUP_STATUS: status, C.MOVED_TO: moved_to} | vendor_columns(company)
        if done % LOG_EVERY == 0:
            log.info("enrich: %d / %d companies", done, len(kept))

    # One table of results, joined back onto the rows they belong to (by index).
    new_values = pd.DataFrame.from_dict(results, orient="index")
    for column in new_values.columns:
        # astype(object) first: a column of only blanks is stored as numbers (float), and
        # pandas refuses to write text like "x.de" into it. object = "any value allowed".
        df[column] = df[column].astype(object)
        df.loc[new_values.index, column] = new_values[column]

    log.info("enrich: %s", df[C.LOOKUP_STATUS].value_counts().to_dict())
    log.info("enrich: %d domains recovered, %d moved",
             (df[C.DOMAIN_SOURCE] == "derived+vendor_verified").sum(), df[C.MOVED_TO].notna().sum())
    return df
