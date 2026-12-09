"""Step 8, contacts: find 1-3 people to contact at each of this week's accounts.

Walks down the ranked list from rank 1. For each account it reads the vendor's
people page by page, maps every job title to a persona (personas.md), drops
people who left, invalid emails and excluded roles, and picks the best 1-3.
An account with no usable contact is flagged "no_contact" and the next account
fills its slot, so the Monday list only holds accounts a BDR can start.
It stops when capacity (3 BDRs x 25 x 4 = 300) is filled.

Pipeline:  score → THIS (contacts) → export

Input columns: rank, company_id, vendor_id, employees_max, exclude_reason.
Output: the account table + account_status (assigned / no_contact / backlog)
    and contact_count; plus a second table, one row per chosen contact
    (see common/columns.py "Contact table").

Rules implemented:
    personas.md: 1-3 contacts; persona order by size (<=100 vs larger); not useful:
        assistants, working students, interns, sales, marketing, HR, people who left.
    CLAUDE.md: exclusions checked before personas; security before it; whole-word
        matching; drop invalid emails; rank verified > catch_all/unknown, then recency;
        people calls only for the top accounts, stop at 3 matches; unmapped titles logged.
    Brief: no phone field at the vendor → phone column stays blank (README gap).

LIVE CHANGES:
    BDR capacity          → config.yaml `capacity`.
    Add a persona title   → config.yaml `title_rules.personas`.
    Persona order / size  → config.yaml `people`.
"""
import logging
import re
from collections import Counter

import pandas as pd

from common import api_client
from common import columns as C
from gtm.dedupe import is_blank

log = logging.getLogger(__name__)

UMLAUTS = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"))
# Column order of the contact table (also used when no contact was found at all).
CONTACT_COLUMNS = [C.COMPANY_ID, C.PERSON_ID, C.CONTACT_RANK, C.FIRST_NAME, C.LAST_NAME, C.TITLE,
                   C.PERSONA, C.EMAIL, C.EMAIL_STATUS, C.LINKEDIN_URL, C.PHONE, C.LAST_VERIFIED_DAYS]

# German feminine job titles → masculine, so one keyword covers both.
# "geschaeftsfuehrerin" -> "geschaeftsfuehrer", "leiterin" -> "leiter",
# "beauftragte" -> "beauftragter" (only at the end of a word: \b).
FEMININE = ((r"erin\b", "er"), (r"beauftragte\b", "beauftragter"))


def normalize_title(title: str) -> str:
    """Bring a job title into the form the keywords in config.yaml are written in.

    Args:
        title: the vendor's title, e.g. "IT-Leiterin (m/w/d)".
    Returns:
        Lowercase words separated by single spaces.
    Example:
        normalize_title("IT-Leiterin (m/w/d)")             -> "it leiter"
        normalize_title("Geschäftsführerin")               -> "geschaeftsfuehrer"
        normalize_title("Co-Founder & CEO")                -> "co founder ceo"
        normalize_title("Quality & Compliance Manager")    -> "quality compliance manager"
    Called by: map_title().
    """
    value = title.lower()
    # Gender tags: "(m/w/d)", "(w/m/d)", "(f/m/d)", "(m/f/d)" ... -> removed.
    value = re.sub(r"\(\s*[mwfd](\s*/\s*[mwfd])*\s*\)", " ", value)
    for umlaut, plain in UMLAUTS:
        value = value.replace(umlaut, plain)
    # Anything that isn't a letter or digit (& / - , . ( ) ...) -> space; then single spaces.
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    for pattern, replacement in FEMININE:
        value = re.sub(pattern, replacement, value)
    return value


def has_keyword(title: str, keywords: list[str]) -> bool:
    """True if the normalized title contains one of the keywords as WHOLE words.

    \\b = word boundary, so "cto" matches "cto" and "ceo cto" but not "director";
    "it manager" does not match "it security manager".
    Example: has_keyword("assistant to the ceo", ["assistant"]) -> True
    Called by: map_title().
    """
    return any(re.search(rf"\b{re.escape(keyword)}\b", title) for keyword in keywords)


def map_title(title: str | None, rules: dict) -> str:
    """Map a job title to a persona, "excluded", "not_persona" or "unmapped".

    Args:
        title: the vendor's title.
        rules: config `title_rules`.
    Returns:
        "security" / "exec" / "tech" / "it" / "quality", or "excluded",
        "not_persona", "unmapped".
    Example:
        map_title("Assistant to the CEO", rules)    -> "excluded"   (exclusions win)
        map_title("IT Security Manager", rules)     -> "security"   (checked before "it")
        map_title("Geschäftsführerin", rules)       -> "exec"
        map_title("Security Engineer", rules)       -> "not_persona"
        map_title("Chief Happiness Officer", rules) -> "unmapped"   (logged)
    Called by: usable_contacts(); tests.
    """
    if is_blank(title):
        return "unmapped"
    normalized = normalize_title(title)
    # RULE (personas.md + CLAUDE.md): exclusions first, because they win.
    if has_keyword(normalized, rules["exclude"]):
        return "excluded"
    # Personas in config order, most specific first.
    for persona, keywords in rules["personas"].items():
        if has_keyword(normalized, keywords):
            return persona
    if has_keyword(normalized, rules["not_personas"]):
        return "not_persona"
    return "unmapped"


def persona_order(employees: object, cfg: dict) -> list[str]:
    """Which personas to look for, best first, for a company of this size.

    Example: persona_order(85, cfg) -> ["exec", "tech", "it"]
             persona_order(250, cfg) -> ["security", "it", "tech", "quality"]
    Edge cases: unknown size → small-company order (ASSUMPTION in config).
    Called by: pick_contacts().
    """
    people = cfg["people"]
    if pd.notna(employees) and employees > people["small_company_max_employees"]:
        return people["order_large"]
    return people["order_small"]


def usable_contacts(people: list[dict], cfg: dict, unmapped: Counter) -> list[dict]:
    """Keep the people who are a persona, still there, and reachable.

    Args:
        people: the vendor's people (one or more pages).
        cfg: config (`title_rules`).
        unmapped: a Counter that collects unknown titles for the run log.
    Returns:
        The usable people, each with a "persona" key added.
    Edge cases: dropped: left the company, email_status "invalid", excluded
        or non-persona titles, and people with neither email nor LinkedIn.
    Called by: fetch_contacts().
    """
    usable = []
    for person in people:
        persona = map_title(person["title"], cfg["title_rules"])
        if persona == "unmapped":
            unmapped[person["title"]] += 1
        # RULE (personas.md + CLAUDE.md): drop people who left, invalid emails, non-personas.
        if (persona in ("excluded", "not_persona", "unmapped") or not person["still_at_company"]
                or person["email_status"] == "invalid"
                or (is_blank(person["email"]) and is_blank(person["linkedin_url"]))):
            continue
        usable.append(person | {"persona": persona})
    return usable


def pick_contacts(usable: list[dict], employees: object, cfg: dict) -> list[dict]:
    """Choose the best 1-3 contacts: persona order for the size, then email, then recency.

    Args:
        usable: from usable_contacts().
        employees: the company's size (final employees_max).
        cfg: config (`people`).
    Returns:
        Up to max_contacts people, best first. Personas outside the size's list
        (e.g. a CEO at a 300-person company) are not picked: personas.md.
    Example:
        85 staff, usable: Head of IT (verified), CEO (catch_all), CTO (verified)
        -> [CEO, CTO, Head of IT]
    Called by: fetch_contacts().
    """
    order = persona_order(employees, cfg)
    email_rank = cfg["people"]["email_status_rank"]

    def sort_key(person: dict) -> tuple:
        # No email address but a LinkedIn URL: still usable, ranked after any email.
        email = 2 if is_blank(person["email"]) else email_rank.get(person["email_status"], 2)
        return (order.index(person["persona"]), email, person["last_verified_days_ago"])

    in_order = [p for p in usable if p["persona"] in order]
    return sorted(in_order, key=sort_key)[: cfg["people"]["max_contacts"]]


def fetch_contacts(client: dict, vendor_id: str, employees: object, cfg: dict,
                   unmapped: Counter) -> list[dict] | None:
    """Read one company's people page by page and pick its contacts.

    Args:
        client: API client.
        vendor_id: e.g. "cmp_09001".
        employees: company size (for the persona order).
        cfg: config.
        unmapped: collects unknown titles.
    Returns:
        The chosen contacts (maybe []), or None if the vendor couldn't answer
        (retries used up / quota stop): the account is then tried again next run.
    Example: fetch_contacts(client, "cmp_09001", 85, cfg, Counter()) -> [CEO, CTO, Head of IT]
    Edge cases: people are NOT sorted by seniority (Brandtwerk's CEO is on page 2),
        so it reads on until max_contacts persona matches or the last page.
    Called by: run().
    """
    usable, page = [], 1
    # RULE (CLAUDE.md budget): page by page, stop once enough persona matches are found.
    while page and len(pick_contacts(usable, employees, cfg)) < cfg["people"]["max_contacts"]:
        status, body = api_client.fetch_json(client, f"/v1/companies/{vendor_id}/people", {"page": page}, "people")
        if status != 200:
            return None
        usable += usable_contacts(body["data"], cfg, unmapped)
        page = body.get("next_page")                  # None on the last page → loop ends
    return pick_contacts(usable, employees, cfg)


def contact_row(person: dict, company_id: str, rank: int) -> dict:
    """One row of the contact table.

    Example: -> {"company_id": "acc_…", "person_id": "cmp_09001_p01", "persona": "exec", ..., "phone": None}
    Called by: run().
    """
    return {
        C.COMPANY_ID: company_id, C.PERSON_ID: person["id"], C.CONTACT_RANK: rank,
        C.FIRST_NAME: person["first_name"], C.LAST_NAME: person["last_name"],
        C.TITLE: person["title"], C.PERSONA: person["persona"],
        C.EMAIL: person["email"], C.EMAIL_STATUS: person["email_status"],
        C.LINKEDIN_URL: person["linkedin_url"],
        C.PHONE: None,                                # RULE (brief): the vendor has no phone field
        C.LAST_VERIFIED_DAYS: person["last_verified_days_ago"],
    }


def capacity(cfg: dict) -> int:
    """Accounts per week: bdrs x accounts_per_day x days.

    Example: capacity(cfg) -> 300   (3 x 25 x 4)
    Called by: run().
    """
    c = cfg["capacity"]
    return c["bdrs"] * c["accounts_per_day"] * c["days"]


def run(df: pd.DataFrame, cfg: dict, client: dict,
        assigned_before: frozenset[str] = frozenset()) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fill this week's slots with NEW accounts that have at least one usable contact.

    Args:
        df: ranked companies from score.run().
        cfg: the loaded config.yaml.
        client: API client.
        assigned_before: company_ids assigned in an EARLIER week (from the database).
            Their contacts are refreshed (to catch people who left), they stay
            "assigned", and they don't take one of this week's slots.
    Returns:
        (accounts with account_status, contact_count, contacts_checked; contact table).
        account_status: "assigned", "no_contact" (tried, none usable),
        "backlog" (ranked, not reached this week). Excluded companies: blank.
    Example: 1,505 ranked → 300 new "assigned", ~25 "no_contact", the rest "backlog"
    Edge cases: a company the vendor didn't find has no vendor_id → no call;
        a failed people call → contacts_checked False (retried next run).
    Called by: gtm/accounts.py.
    """
    df = df.copy()
    df[C.ACCOUNT_STATUS] = None
    df.loc[df[C.RANK].notna(), C.ACCOUNT_STATUS] = "backlog"
    df[C.CONTACT_COUNT] = 0
    df[C.CONTACTS_CHECKED] = False
    rows, unmapped = [], Counter()

    def check(index: object, company: pd.Series) -> list[dict] | None:
        """Fetch and record one company's contacts; None if the API couldn't answer."""
        if is_blank(company[C.VENDOR_ID]):
            chosen = []                                       # vendor never found it: no people to ask for
        else:
            chosen = fetch_contacts(client, company[C.VENDOR_ID], company[C.EMPLOYEES_MAX], cfg, unmapped)
        if chosen is None:
            return None                                       # API problem: retried next run
        df.at[index, C.CONTACT_COUNT] = len(chosen)
        df.at[index, C.CONTACTS_CHECKED] = True
        rows.extend(contact_row(p, company[C.COMPANY_ID], i) for i, p in enumerate(chosen, start=1))
        return chosen

    ranked = df[df[C.RANK].notna()].sort_values(C.RANK)
    earlier = ranked[C.COMPANY_ID].isin(assigned_before)

    # 1. Accounts from earlier weeks: refresh their contacts, keep them assigned, no slot used.
    for index, company in ranked[earlier].iterrows():
        df.at[index, C.ACCOUNT_STATUS] = "assigned"
        check(index, company)

    # 2. New accounts, best rank first, until this week's slots are full.
    slots, tried, assigned = capacity(cfg), 0, 0
    for index, company in ranked[~earlier].iterrows():
        if assigned >= slots or tried >= cfg["people"]["max_accounts"]:
            break
        tried += 1
        chosen = check(index, company)
        if chosen is None:
            continue                                          # stays "backlog"
        # RULE (CLAUDE.md step 9): no usable contact → flagged, the next account fills the slot.
        df.at[index, C.ACCOUNT_STATUS] = "assigned" if chosen else "no_contact"
        assigned += bool(chosen)                              # True counts as 1

    contacts = pd.DataFrame(rows, columns=CONTACT_COLUMNS)
    log.info("contacts: %d earlier accounts refreshed, %d new accounts tried, %d new assigned, %s, %d contacts",
             earlier.sum(), tried, assigned, df[C.ACCOUNT_STATUS].value_counts().to_dict(), len(contacts))
    if unmapped:
        # LIVE CHANGE: add each of these to config.yaml title_rules (or not_personas).
        log.warning("contacts: unmapped titles (add to config.yaml title_rules): %s", dict(unmapped.most_common()))
    return df, contacts
