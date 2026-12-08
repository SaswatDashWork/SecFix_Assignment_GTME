"""Clean the company list. The value functions are pure; only read_companies touches a file."""
import logging
import re
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def normalize_country(raw: str | None, country_map: dict[str, str]) -> str | None:
    """Turn any country spelling into an ISO code; None if blank or unknown."""
    if not isinstance(raw, str):
        return None
    return country_map.get(raw.strip().lower())


def clean_domain(raw: str | None) -> str | None:
    """Turn a messy website value into a bare domain; None if there isn't one."""
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()
    if "linkedin." in value:                      # a LinkedIn page is not their domain
        return None
    if "@" in value:                              # info@firm.de -> firm.de
        value = value.split("@")[-1]
    value = value.replace(",", ".")               # firm,de -> firm.de
    value = re.sub(r"^https?://", "", value)      # drop the protocol
    value = value.removeprefix("www.")
    value = re.split(r"[/?#:]", value)[0]         # drop path, query, port
    value = value.strip(".")
    if "." not in value or " " in value:
        return None
    return value


def country_from_tld(domain: str | None) -> str | None:
    """Guess a DACH country from the domain ending; None for .com, .io and so on."""
    if not isinstance(domain, str):
        return None
    return {"de": "DE", "at": "AT", "ch": "CH"}.get(domain.split(".")[-1])


def parse_employees(raw: str | None) -> tuple[int | None, int | None]:
    """Turn an employee text into (min, max); (None, None) if not known."""
    if not isinstance(raw, str):
        return (None, None)
    value = raw.strip().lower()
    if value in ("", "-", "unknown", "n/a"):
        return (None, None)
    match = re.fullmatch(r"(\d+)-(\d+)", value)                       # 51-200
    if match:
        return (int(match.group(1)), int(match.group(2)))
    match = re.fullmatch(r"(?:ca\. )?(\d+)(?: mitarbeiter| employees)?", value)
    if match:                                                         # 80, ca. 80, 80 employees
        number = int(match.group(1))
        return (number, number)
    log.warning("Unknown employee format: %r", raw)
    return (None, None)


def name_key(name: str | None, legal_forms: list[str]) -> str:
    """Simplify a company name for matching: no legal form, case, umlauts or punctuation."""
    if not isinstance(name, str):
        return ""
    value = name.strip().lower()
    for form in sorted(legal_forms, key=len, reverse=True):   # longest first
        if value.endswith(" " + form):
            value = value.removesuffix(form)
            break
    for umlaut, plain in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(umlaut, plain)
    return re.sub(r"[\W_]+", " ", value).strip()               # punctuation -> one space


def industry_group(raw: str | None, groups: dict[str, list[str]]) -> str:
    """Return the ICP group for an industry label; "unknown" if blank or not listed."""
    if not isinstance(raw, str):
        return "unknown"
    value = raw.strip().lower()
    for group, labels in groups.items():
        if value in [label.lower() for label in labels]:
            return group
    return "unknown"


def read_companies(path: Path) -> pd.DataFrame:
    """Read the raw company CSV with every cell as the exact text in the file."""
    return pd.read_csv(path, sep=";", dtype=str, keep_default_na=False, encoding="utf-8")


def clean_companies(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Clean every row; nothing is dropped or merged, and raw values are kept."""
    sizes = [parse_employees(v) for v in df["Employees"]]

    def column(values: list) -> pd.Series:
        return pd.Series(values, index=df.index, dtype=object)   # keeps None as None

    return pd.DataFrame({
        "source_row": df.index + 2,                              # line number in the CSV
        "company_name": df["Company Name"].str.strip(),
        "name_key": column([name_key(v, cfg["legal_forms"]) for v in df["Company Name"]]),
        "domain": column([clean_domain(v) for v in df["Website"]]),
        "country_code": column([normalize_country(v, cfg["countries"]) for v in df["Country"]]),
        "city": df["City"].str.strip(),
        "employees_min": pd.array([low for low, _ in sizes], dtype="Int64"),
        "employees_max": pd.array([high for _, high in sizes], dtype="Int64"),
        "industry_raw": df["Industry"],
        "industry_group": column([industry_group(v, cfg["industry_groups"]) for v in df["Industry"]]),
        "source": df["Source"].str.strip(),
        "notes": df["Notes"].str.strip(),
        "website_raw": df["Website"],
        "country_raw": df["Country"],
        "employees_raw": df["Employees"],
    })
