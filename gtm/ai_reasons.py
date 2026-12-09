"""Optional BDR talking points: 2-3 bullets per assigned account, checked by plain code.

The plain-code `reason` (score.py) stays the source of truth. With --ai and
`ai.talking_points: true`, Claude writes 2-3 short bullets a BDR can use in the first
email or call, ONLY from that account's own fields (industry, size, signals, reason,
likely need, CSV notes, top contact's persona). Each bullet names the field it used.
Plain code then drops any bullet that:
  - names a field that wasn't given, or
  - contains a number that isn't in the account's data, or
  - contains a capitalized word (a name) that isn't in the data or `ai.allowed_terms`.
Only this week's assigned accounts (≤300), to keep cost and time low.

Where it sits: contacts → ai_research → THIS → export.
Input columns: company_id, account_status, company_name, industry, employees_min/max,
    city, country_code, signals, reason, likely_need, notes; contacts: persona, title.
Output column: talking_points ("bullet (from: field) | bullet (from: field)").

LIVE CHANGES:
    A new check on AI output → add a test inside check_point().
    Words always allowed      → config.yaml `ai.allowed_terms`.
"""
import json
import logging
import re

import pandas as pd
from pydantic import BaseModel

from common import columns as C
from common import llm as L

log = logging.getLogger(__name__)

TALKING_PROMPT = """You help a BDR at Secfix (compliance automation for ISO 27001 and TISAX) \
open a first email or call. Input: a JSON list of accounts. For each account write 2-3 short \
bullets in English (max 25 words each) that the BDR can use. Use ONLY facts from that \
account's own fields; no outside facts, no numbers or names that are not in the fields. \
"notes" are internal CRM notes: use them for context, never quote them. For each bullet give \
`field`: the one input field it is based on. Answer every id."""

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")             # "85", "6", "2.5" (also inside "€6M")
CAPITALIZED = re.compile(r"\b[A-ZÄÖÜ][\w&-]*")      # "Brandtwerk", "TISAX", "Ingolstadt"


class Point(BaseModel):
    text: str
    field: str


class TalkingAnswer(BaseModel):
    id: str
    points: list[Point]


def check_point(point: dict, item: dict, allowed_terms: list[str]) -> bool:
    """Plain-code check that one bullet only uses facts from the account's data.

    Args:
        point: {"text": ..., "field": ...} from Claude.
        item: the account data Claude was given.
        allowed_terms: config `ai.allowed_terms` (e.g. TISAX, ISO).
    Returns:
        True to keep the bullet, False to drop it.
    Example: item {"employees": "85", ...}
        "With 85 staff, TISAX AL2 is within reach" -> True
        "With 120 staff ..."                        -> False (120 isn't in the data)
        "Like Bosch, you need TISAX"                -> False (Bosch isn't in the data)
    Edge cases: the first word of a bullet is always capitalized, so it's skipped.
    Called by: run().
    """
    if point["field"] not in item or point["field"] == "id":
        return False
    data = json.dumps({k: v for k, v in item.items() if k != "id"}, ensure_ascii=False)
    if not set(NUMBER.findall(point["text"])) <= set(NUMBER.findall(data)):   # <= : "is a subset of"
        return False
    known = {word.lower() for word in re.findall(r"\w+", data)} | {t.lower() for t in allowed_terms}
    words = CAPITALIZED.findall(point["text"])
    if point["text"][:1].isupper():
        words = words[1:]                  # sentence start, not a name
    # Split "IT-Leiter" into "IT" + "Leiter"; accept a plural of a known word ("Suppliers").
    parts = [part.lower() for word in words for part in word.split("-") if part]
    return all(part in known or part.removesuffix("s") in known for part in parts)


def account_item(row: pd.Series, contact: pd.Series | None) -> dict:
    """Collect the fields Claude may use for one account (and nothing else).

    Example: -> {"id": "acc_…", "company": "Brandtwerk Software GmbH", "employees": "85", ...}
    Called by: run().
    """
    low, high = row[C.EMPLOYEES_MIN], row[C.EMPLOYEES_MAX]
    employees = None if pd.isna(low) else (f"{low:.0f}" if low == high else f"{low:.0f}-{high:.0f}")
    return {"id": row[C.COMPANY_ID], "company": row[C.COMPANY_NAME], "industry": row[C.INDUSTRY],
            "employees": employees, "city": row[C.CITY], "country": row[C.COUNTRY_CODE],
            "signals": row[C.SIGNALS], "reason": row[C.REASON], "likely_need": row[C.LIKELY_NEED],
            "notes": row[C.NOTES],
            "contact_persona": None if contact is None else contact[C.PERSONA],
            "contact_title": None if contact is None else contact[C.TITLE]}


def run(df: pd.DataFrame, people: pd.DataFrame, cfg: dict, llm: dict, limit: int | None = None) -> pd.DataFrame:
    """Write and check talking points for this week's assigned accounts.

    Args:
        df: ranked accounts after contacts.
        people: the contacts table from contacts.run().
        cfg: config (`ai`).
        llm: from common.llm.make_llm().
        limit: --ai-limit (None = all assigned).
    Returns:
        df with a talking_points column (blank where nothing passed the check).
    Example: -> "Automotive supplier without TISAX: ask about OEM audit dates (from: signals) | ..."
    Called by: gtm/accounts.py (only with --ai and ai.talking_points: true).
    """
    df = df.copy()
    df[C.TALKING_POINTS] = None
    targets = df[df[C.ACCOUNT_STATUS] == "assigned"].head(limit)
    # Top contact per company (contact_rank 1), looked up by company_id.
    top = people[people[C.CONTACT_RANK] == 1].set_index(C.COMPANY_ID)
    items = {row[C.COMPANY_ID]: account_item(row, top.loc[row[C.COMPANY_ID]] if row[C.COMPANY_ID] in top.index else None)
             for _, row in targets.iterrows()}
    answers = L.ask_each(llm, "talking_points", TALKING_PROMPT, list(items.values()), TalkingAnswer)

    allowed, dropped = cfg["ai"]["allowed_terms"], 0
    for index, row in targets.iterrows():
        answer = answers.get(row[C.COMPANY_ID])
        if not answer:
            continue
        # Check against the same JSON-safe data Claude saw.
        item = {k: L.plain(v) for k, v in items[row[C.COMPANY_ID]].items()}
        good = [p for p in answer["points"] if check_point(p, item, allowed)]
        dropped += len(answer["points"]) - len(good)
        df.at[index, C.TALKING_POINTS] = " | ".join(f"{p['text']} (from: {p['field']})" for p in good) or None
    log.info("ai_reasons: talking points for %d accounts, %d bullets dropped by the check",
             df[C.TALKING_POINTS].notna().sum(), dropped)
    return df
