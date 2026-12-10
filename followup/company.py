"""Task 2, step 5, company: what we know about the company on the call.

The AE gives a domain (or picks the company from the Task 1 list). This file returns the
customer-safe vendor facts (name, city, size, industry, certifications), the logo, and the
people at the company, so fields.py can match the attendees to their titles and emails.

Two sources, never a guess:
- The company is in the Task 1 database → the account row is read (read-only) for the
  AE-only panel (score, reason, talking points, CSV notes, why it was excluded).
- The vendor facts always come through api_client.fetch_json(): for a Task 1 company the
  answer is already cached (0 new calls); for a new company it's one /lookup, cached.

Task 1's internal fields (score, reason, talking points, CSV notes) go ONLY into "task1",
never into "company", which is what the writer sees.

Pipeline:  extract → fields → dates → THIS (company) → write → checks → render
(the pipeline calls it before fields.resolve(), which needs the company)

Input: the domain (any form: "https://www.x.de/", "jana@x.de"), the API client, the config.
Output: {"company": {name, short_name, domain, city, country_code, employee_count, industry,
         founded_year, certifications, logo, source, people} | None,
         "task1": {...AE-only panel...} | None, "problem": AE message | None}

Rules implemented: CLAUDE.md "company.py (code)" (Task 1 DB → vendor lookup, logo once and
cached, a 404 or null logo → name shown, people for the To line, internal fields never passed
to the writer); data/enrichment_api/README.md (lookup answers, logo endpoint, people paging).

LIVE CHANGES:
    Which vendor fields the writer may use  → CUSTOMER_SAFE.
    What the AE-only panel shows             → PANEL_COLUMNS.
    How many people pages to read            → config.yaml `followup.max_people_pages`.
"""
import logging
import sqlite3
from urllib.parse import urlparse

from common import db
from common.api_client import fetch_json
from gtm.clean import clean_domain

log = logging.getLogger(__name__)

# ASSUMPTION (NOTES.md, Task 2 #5): last_funding and open_roles are our research, not something
# the customer told us, so they stay out of customer text (€ amounts would also trip the leak check).
CUSTOMER_SAFE = ("name", "domain", "city", "country_code", "employee_count", "industry",
                 "founded_year", "certifications")
# Task 1 columns shown to the AE only (accounts table in output/gtm.sqlite).
PANEL_COLUMNS = ("company_name", "status", "exclude_reason", "priority", "score", "rank", "reason",
                 "signals", "likely_need", "flags", "talking_points", "csv_notes", "bdr", "assigned_week")

MESSAGES = {
    "no_domain": "Please enter the company's website (for example brandtwerk-software.de).",
    "not_found": "We couldn't find {domain} in our company data. Check the website spelling, "
                 "or continue and fill in the company details yourself.",
    "unavailable": "The company database didn't answer right now. You can continue and fill in "
                   "the company details yourself, or try again in a few minutes.",
}


def short_name(name: str, legal_forms: list[str]) -> str:
    """The company name without its legal form, keeping the spelling.

    Example: short_name("Brandtwerk Software GmbH", cfg["legal_forms"]) -> "Brandtwerk Software"
             short_name("KesselWave AG", ...) -> "KesselWave"
    Edge cases: no legal form → the name unchanged. Used for the email subject and the
        platform screenshot ("company_short" in the one-pager JSON).
    Called by: run().
    """
    # Longest first, so "GmbH & Co. KG" is removed whole instead of just "KG".
    for form in sorted(legal_forms, key=len, reverse=True):
        if name.lower().endswith(" " + form):
            return name[: -len(form)].strip().rstrip(",")
    return name


def load_task1_account(conn: sqlite3.Connection, domain: str) -> dict | None:
    """The Task 1 account row for a domain (read-only), with only the panel columns.

    Example: load_task1_account(conn, "brandtwerk-software.de")
             -> {"company_name": "Brandtwerk Software GmbH", "status": "assigned", "score": 93, ...}
    Edge cases: Task 1 never ran (no accounts table) or the domain isn't there → None.
    Called by: run().
    """
    if not db.table_exists(conn, "accounts"):
        return None
    columns = ", ".join(f'"{c}"' for c in PANEL_COLUMNS)
    row = conn.execute(f"SELECT {columns} FROM accounts WHERE domain = ?", (domain,)).fetchone()
    return dict(zip(PANEL_COLUMNS, row)) if row else None


def search_task1(conn: sqlite3.Connection, text: str, limit: int = 10) -> list[dict]:
    """Find Task 1 companies by part of the name or domain, for the app's company picker.

    Example: search_task1(conn, "brandtwerk") -> [{"company_name": "Brandtwerk GmbH", "domain": "brandtwerk.de",
             "city": "Nürnberg", "status": "backlog"}, ...]
    Edge cases: no accounts table or empty text → []. Companies without a domain are skipped
        (the vendor lookup needs one).
    Called by: followup/app.py.
    """
    if not text.strip() or not db.table_exists(conn, "accounts"):
        return []
    # LIKE '%x%' = contains x; lower() on both sides makes it case-insensitive.
    pattern = f"%{text.strip().lower()}%"
    rows = conn.execute(
        "SELECT company_name, domain, city, status FROM accounts "
        "WHERE domain IS NOT NULL AND domain != '' AND (lower(company_name) LIKE ? OR domain LIKE ?) "
        "ORDER BY company_name LIMIT ?", (pattern, pattern, limit)).fetchall()
    return [dict(zip(("company_name", "domain", "city", "status"), row)) for row in rows]


def lookup_company(client: dict, domain: str) -> tuple[dict | None, str | None]:
    """Ask the vendor about a domain, following a "moved" answer once.

    Returns:
        (vendor company, None) on success, or (None, problem key: "not_found" / "unavailable").
    Example: lookup_company(client, "brandtwerk-software.de") -> ({"id": "cmp_09001", ...}, None)
    Edge cases: 400 invalid_domain and 404 → "not_found"; no answer (vendor down, quota) →
        "unavailable"; moved twice → "not_found" (README: follow it once).
    Called by: run().
    """
    for _ in range(2):                                     # the first try + one "moved"
        status, body = fetch_json(client, "/v1/companies/lookup", {"domain": domain}, "followup_lookup")
        if status is None:
            return None, "unavailable"
        if status != 200:
            return None, "not_found"
        if body["status"] == "ok":
            return body["company"], None
        log.info("%s moved to %s", domain, body["new_domain"])
        domain = body["new_domain"]
    return None, "not_found"


def fetch_people(client: dict, vendor_id: str, max_pages: int) -> list[dict]:
    """Everyone the vendor lists as still at the company: name, title, usable email.

    Example: fetch_people(client, "cmp_09001", 5)
             -> [{"name": "Jana Kessler", "title": "CTO", "email": "jana.kessler@brandtwerk-software.de"}, ...]
    Edge cases: people who left are skipped (an old address bounces); an "invalid" email
        becomes None, so fields.py asks the AE for it; a failed page ends the reading.
    Called by: run().
    """
    people, page = [], 1
    while page and page <= max_pages:
        status, body = fetch_json(client, f"/v1/companies/{vendor_id}/people", {"page": page}, "followup_people")
        if status != 200:
            break
        for person in body["data"]:
            if not person["still_at_company"]:
                continue
            email = person["email"] if person["email_status"] != "invalid" else None
            people.append({"name": f"{person['first_name']} {person['last_name']}",
                           "title": person["title"], "email": email})
        page = body.get("next_page")                      # None on the last page → loop ends
    return people


def fetch_logo(client: dict, logo_url: str | None) -> str | None:
    """The company logo as a data: URL, or None (the template then shows the company name).

    Example: fetch_logo(client, "http://localhost:8000/v1/companies/cmp_09001/logo")
             -> "data:image/png;base64,iVBORw0KGgo..."
    Edge cases: no logo_url (~20% in the kit) or a dead link (~5%, 404) → None, never a crash.
    Called by: run().
    """
    if not logo_url:
        return None
    # logo_url is a full link; fetch_json wants the path ("/v1/companies/cmp_09001/logo").
    status, body = fetch_json(client, urlparse(logo_url).path, {}, "followup_logo", binary=True)
    return body["data_url"] if status == 200 else None


def run(domain_input: str | None, client: dict, cfg: dict) -> dict:
    """Get the company facts, logo, people and the AE-only Task 1 panel for one domain.

    Args:
        domain_input: what the AE typed or picked ("brandtwerk-software.de", "https://www.x.de/", "jana@x.de").
        client: from api_client.make_client() (its SQLite file also holds the Task 1 tables).
        cfg: the config (legal_forms, followup.max_people_pages).
    Returns:
        {"company": dict | None, "task1": dict | None, "problem": AE message | None}
    Example: run("brandtwerk-software.de", client, cfg)["company"]["employee_count"] -> 85
    Edge cases: no domain / not found / vendor down → company None + a plain message; the AE
        then fills the company fields in the form (fields.py). The Task 1 panel still shows if found.
    Called by: followup/pipeline.py, followup/app.py.
    """
    domain = clean_domain(domain_input)
    if not domain:
        return {"company": None, "task1": None, "problem": MESSAGES["no_domain"]}
    task1 = load_task1_account(client["conn"], domain)
    if task1 and task1["status"] == "excluded":
        # RULE (CLAUDE.md "Task 1 link"): warn the AE if Task 1 excluded this company.
        task1["warning"] = f"Task 1 excluded this company: {task1['exclude_reason']}"

    vendor, problem = lookup_company(client, domain)
    if vendor is None:
        return {"company": None, "task1": task1, "problem": MESSAGES[problem].format(domain=domain)}

    company = {field: vendor.get(field) for field in CUSTOMER_SAFE}
    company["short_name"] = short_name(vendor["name"], cfg["legal_forms"])
    company["logo"] = fetch_logo(client, vendor.get("logo_url"))
    company["people"] = fetch_people(client, vendor["id"], cfg["followup"]["max_people_pages"])
    company["source"] = "task1" if task1 else "vendor"
    log.info("Company %s (%s): %d people, logo %s", company["name"], company["source"],
             len(company["people"]), "yes" if company["logo"] else "no")
    return {"company": company, "task1": task1, "problem": None}
