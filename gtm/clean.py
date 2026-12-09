"""Step 1, clean: turn every messy cell of companies.csv into a clean value.

Each row is cleaned on its own: nothing is dropped or merged here (that is
dedupe's job), and the raw text is kept next to the clean value so a person can
always see what the file said.

Pipeline:  data/companies.csv → THIS (clean) → dedupe

Input columns (raw CSV, `;`-separated): Company Name, Website, Country, City,
    Employees, Industry, Source, Notes.
Output columns: source_row, company_name, name_key, domain, linkedin_slug,
    country_code, city, employees_min, employees_max, industry_raw,
    industry_group, source, notes, website_raw, country_raw, employees_raw.

Rules implemented:
    ICP.md: DACH only → country spellings mapped to ISO codes (cfg["countries"]:
        every English/German name + ISO code, plus config `country_aliases`).
    ICP.md: industry groups tech / tech_near / not_fit (config `industry_groups`).
    CLAUDE.md "Traps": comma domains, emails, LinkedIn URLs, employee formats.

LIVE CHANGES:
    New country spelling → config.yaml `country_aliases` (official names in
                           reference/countries.yaml, generated).
    New industry label    → config.yaml `industry_groups`.
    New legal form        → config.yaml `legal_forms`.
    New employee format   → parse_employees() (+ a test).
"""
import logging
import re
from pathlib import Path

import pandas as pd

from common import columns as C

log = logging.getLogger(__name__)

# Text that means "no employee count" in the CSV (checked: all values in the file).
EMPLOYEES_BLANK = ("", "-", "unknown", "n/a")

# Domain endings that tell us the country. Only DACH matters for the ICP.
DACH_TLDS = {"de": "DE", "at": "AT", "ch": "CH"}


def normalize_country(raw: str | None, country_map: dict[str, str]) -> str | None:
    """Turn any country spelling into an ISO code.

    Args:
        raw: the Country cell, e.g. "Germany ", "Österreich", "GER".
        country_map: config `countries` (lowercase spelling → ISO code).
    Returns:
        "DE", "AT", "CH", "NL", ... or None if blank or not in the map.
    Example:
        normalize_country("Germany ", cfg["countries"]) -> "DE"
    Edge cases: trailing spaces and capitals ignored; unknown spelling → None
        (the country is filled later from the vendor or the domain).
    Called by: run().
    """
    if not isinstance(raw, str):
        return None
    return country_map.get(raw.strip().lower())


def clean_domain(raw: str | None) -> str | None:
    """Turn a messy Website value into a bare domain the vendor accepts.

    Args:
        raw: the Website cell.
    Returns:
        A lowercase bare domain like "firm.de", or None when there isn't one.
    Example:
        clean_domain("https://www.Firm.de/en/home") -> "firm.de"
        clean_domain("prismaworks,de") -> "prismaworks.de"
        clean_domain("info@firm.de") -> "firm.de"
    Edge cases: blank, LinkedIn URLs and values without a dot → None.
    Called by: run().
    """
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()

    # A LinkedIn page belongs to LinkedIn, not the company (slug kept separately).
    if "linkedin." in value:
        return None

    # An email address hides the domain after the @.
    if "@" in value:
        value = value.split("@")[-1]                  # info@firm.de -> firm.de

    # RULE (CLAUDE.md traps): 76 rows use a comma instead of a dot.
    value = value.replace(",", ".")                   # netflow,co,uk -> netflow.co.uk

    # The vendor's /lookup rejects anything that isn't bare (400 invalid_domain).
    value = re.sub(r"^https?://", "", value)          # matches "http://" or "https://" at the start
    value = value.removeprefix("www.")
    value = re.split(r"[/?#:]", value)[0]             # cut at the first / ? # or : (path, query, port)
    value = value.strip(".")
    if "." not in value or " " in value:
        return None
    return value


def parse_linkedin_slug(raw: str | None) -> str | None:
    """Pull the company slug out of a LinkedIn company URL.

    The slug is a good guess for the domain name later (domain recovery).

    Args:
        raw: the Website cell.
    Returns:
        The slug, lowercase, or None if the value isn't a LinkedIn company URL.
    Example:
        parse_linkedin_slug("https://www.linkedin.com/company/holzwareanalytics/")
            -> "holzwareanalytics"
    Edge cases: blank or a normal website → None.
    Called by: run(); used by enrich (domain recovery).
    """
    if not isinstance(raw, str):
        return None
    # "linkedin.com/company/" then capture everything up to the next "/".
    # Example: ".../company/holzwareanalytics/" -> group(1) = "holzwareanalytics".
    match = re.search(r"linkedin\.com/company/([^/?#]+)", raw.strip().lower())
    return match.group(1) if match else None


def country_from_tld(domain: str | None) -> str | None:
    """Guess a DACH country from the domain ending.

    Args:
        domain: a clean domain, e.g. "firm.de".
    Returns:
        "DE", "AT" or "CH"; None for .com, .io and any other ending.
    Example:
        country_from_tld("firm.at") -> "AT"
    Edge cases: None → None.
    Called by: merge (fallback when CSV and vendor have no country).
    """
    if not isinstance(domain, str):
        return None
    return DACH_TLDS.get(domain.split(".")[-1])


def parse_employees(raw: str | None) -> tuple[int | None, int | None]:
    """Turn an Employees text into a (min, max) range.

    Args:
        raw: the Employees cell.
    Returns:
        (min, max); a single number gives min = max; (None, None) if unknown.
    Example:
        parse_employees("51-200") -> (51, 200)
        parse_employees("ca. 80") -> (80, 80)
        parse_employees("45 Mitarbeiter") -> (45, 45)
    Edge cases: "", "-", "unknown", "n/a" → (None, None). A new format logs a
        WARNING and gives (None, None), so the run never stops on it.
    Called by: run().
    """
    if not isinstance(raw, str):
        return (None, None)
    value = raw.strip().lower()
    if value in EMPLOYEES_BLANK:
        return (None, None)

    # A range: digits, a dash, digits. "51-200" -> (51, 200).
    match = re.fullmatch(r"(\d+)-(\d+)", value)
    if match:
        return (int(match.group(1)), int(match.group(2)))

    # One number, with an optional "ca. " before and " mitarbeiter"/" employees" after.
    # Matches "80", "ca. 80", "80 mitarbeiter", "80 employees".
    match = re.fullmatch(r"(?:ca\. )?(\d+)(?: mitarbeiter| employees)?", value)
    if match:
        number = int(match.group(1))
        return (number, number)

    # LIVE CHANGE: a new format shows up here in the log; add a pattern above + a test.
    log.warning("Unknown employee format: %r", raw)
    return (None, None)


def name_key(name: str | None, legal_forms: list[str]) -> str:
    """Simplify a company name so spellings of the same company match.

    Args:
        name: the Company Name cell.
        legal_forms: config `legal_forms` (e.g. "gmbh", "ug (haftungsbeschränkt)").
    Returns:
        Lowercase name, legal form removed, umlauts spelled out, punctuation → one space.
    Example:
        name_key("BrandtWerk UG (haftungsbeschränkt)", cfg["legal_forms"]) -> "brandtwerk"
        name_key("Südflow Gmbh", cfg["legal_forms"]) -> "suedflow"
    Edge cases: blank → ""; "Visa" keeps its "sa" (a form is removed only as a
        separate last word); "AG Data GmbH" → "ag data" (only the end is checked).
    Called by: run(); also exclude (customer/competitor names).
    """
    if not isinstance(name, str):
        return ""
    value = name.strip().lower()

    # Longest first, so "gmbh & co. kg" is removed whole instead of just "kg".
    for form in sorted(legal_forms, key=len, reverse=True):
        if value.endswith(" " + form):
            value = value.removesuffix(form)
            break

    # "Süd" and "Sued" must give the same key.
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(umlaut, plain)

    # \W = any character that is not a letter or digit; runs of them (and "_") become one space.
    # "foo, inc" -> "foo inc" ; "brandtwerk-software" -> "brandtwerk software".
    return re.sub(r"[\W_]+", " ", value).strip()


def normalize_label(label: str) -> str:
    """Reduce an industry label to a form where small spelling differences vanish.

    Args:
        label: any industry label.
    Returns:
        Lowercase words separated by single spaces; "&", "and", "und" removed;
        umlauts spelled out; hyphens, slashes and commas become spaces.
    Example:
        normalize_label("IT Services & Consulting")    -> "it services consulting"
        normalize_label("IT Services and Consulting")  -> "it services consulting"
        normalize_label("IT-Dienstleistungen")         -> "it dienstleistungen"
        normalize_label("Öffentliche Verwaltung")      -> "oeffentliche verwaltung"
    Called by: industry_group().
    """
    value = label.strip().lower()
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(umlaut, plain)
    words = re.split(r"[\W_]+", value)              # split on anything that isn't a letter/digit
    # "and"/"und" and "&" (already split away above) carry no meaning for matching.
    return " ".join(w for w in words if w and w not in ("and", "und"))


def industry_group(raw: str | None, groups: dict[str, list[str]]) -> str:
    """Map an industry label to its ICP group.

    Args:
        raw: an industry label (CSV, vendor or a future list), e.g. "Maschinenbau".
        groups: config `industry_groups` (group → list of labels).
    Returns:
        "tech", "tech_near", "not_fit" or "unknown".
    Example:
        industry_group("Maschinenbau", cfg["industry_groups"]) -> "tech_near"
        industry_group("Computer and Network Security", ...) -> "tech"
            (config says "Computer & Network Security")
    Edge cases: both sides go through normalize_label(), so case, "&"/"and"/"und",
        hyphens and umlauts don't matter; blank or unlisted → "unknown" (kept, the
        vendor's industry decides later).
    Called by: run(); dedupe; later merge (vendor industry).
    """
    if not isinstance(raw, str) or not raw.strip():
        return "unknown"
    value = normalize_label(raw)
    for group, labels in groups.items():
        if value in [normalize_label(label) for label in labels]:
            return group
    return "unknown"


def read_companies(path: Path) -> pd.DataFrame:
    """Read the raw company CSV with every cell as the exact text in the file.

    Args:
        path: path to companies.csv.
    Returns:
        A DataFrame (pandas table) of strings, one row per CSV line.
    Example:
        read_companies(Path("data/companies.csv")) -> 2,978 rows × 8 columns
    Edge cases: dtype=str keeps "001" or "51-200" as text; keep_default_na=False
        keeps blanks as "" instead of turning "n/a" into NaN (missing value).
    Called by: gtm/accounts.py (the orchestrator), before run().
    """
    return pd.read_csv(path, sep=";", dtype=str, keep_default_na=False, encoding="utf-8")


def run(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Clean every row of the raw company table.

    Args:
        df: the raw table from read_companies().
        cfg: the loaded config.yaml.
    Returns:
        A new table with the clean columns listed in the module docstring.
        Same number of rows, same order; raw values kept.
    Example:
        a row "BrandtWerk UG (haftungsbeschränkt);brandtwerk,de;Germany ;...;ca. 80"
        -> name_key "brandtwerk", domain "brandtwerk.de", country_code "DE",
           employees_min 80, employees_max 80
    Called by: gtm/accounts.py.
    """
    sizes = [parse_employees(v) for v in df[C.RAW_EMPLOYEES]]

    def column(values: list) -> pd.Series:
        # dtype=object keeps None as None (pandas would otherwise turn it into NaN).
        return pd.Series(values, index=df.index, dtype=object)

    return pd.DataFrame({
        C.SOURCE_ROW: df.index + 2,                    # index 0 = line 2 (line 1 is the header)
        C.COMPANY_NAME: df[C.RAW_NAME].str.strip(),
        C.NAME_KEY: column([name_key(v, cfg["legal_forms"]) for v in df[C.RAW_NAME]]),
        C.DOMAIN: column([clean_domain(v) for v in df[C.RAW_WEBSITE]]),
        C.LINKEDIN_SLUG: column([parse_linkedin_slug(v) for v in df[C.RAW_WEBSITE]]),
        C.COUNTRY_CODE: column([normalize_country(v, cfg["countries"]) for v in df[C.RAW_COUNTRY]]),
        C.CITY: df[C.RAW_CITY].str.strip(),
        # "Int64" (capital I) is pandas' whole-number type that allows blanks.
        C.EMPLOYEES_MIN: pd.array([low for low, _ in sizes], dtype="Int64"),
        C.EMPLOYEES_MAX: pd.array([high for _, high in sizes], dtype="Int64"),
        C.INDUSTRY_RAW: df[C.RAW_INDUSTRY],
        C.INDUSTRY_GROUP: column([industry_group(v, cfg["industry_groups"]) for v in df[C.RAW_INDUSTRY]]),
        C.SOURCE: df[C.RAW_SOURCE].str.strip(),
        # RULE (CLAUDE.md traps): notes are flags for BDRs, never exclusions or facts.
        C.NOTES: df[C.RAW_NOTES].str.strip(),
        C.WEBSITE_RAW: df[C.RAW_WEBSITE],
        C.COUNTRY_RAW: df[C.RAW_COUNTRY],
        C.EMPLOYEES_RAW: df[C.RAW_EMPLOYEES],
    })
