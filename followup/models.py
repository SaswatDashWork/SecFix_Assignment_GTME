"""Task 2, the data shapes: what Claude must return from a call (the "call brief").

Pydantic models are Python classes that describe a JSON shape. Claude's answer is
validated against them (structured output), so every later step can rely on the
fields being there with the right types, or the answer is rejected.

The key idea: **every fact carries where it came from.** `turn` is the numbered turn
("T07", or "header" for the lines above the first turn) and `quote` is the exact words
from that turn, in the transcript's language. checks.py later confirms each quote
really is in that turn, so a fact Claude made up can't pass.

Where it sits: transcript → extract (fills Extraction) → fields → dates → write → checks.
Two more shapes for step 6 (write.py), at the end of this file:
- Draft: the prose Claude writes (email sentences, one-pager paragraphs, steps, timeline).
  Claude never writes the layout; code assembles it, so the format always matches the kit.
- OnePager: the JSON the kit's render.py reads, field for field as example_kleefeld_data.json.

Rules implemented: CLAUDE.md "Task 2 design" step 3 (every item has a source; internal
items in a separate list), "Never guess" (unknown → null), framework spelling.

LIVE CHANGES:
    A new thing to extract       → add a field to Extraction + a line in prompts/extract.md.
    A new kind of promise        → PromiseKind.
    A new internal category      → InternalKind (and the leak patterns in checks.py).
"""
import datetime as dt     # as `dt`: a field below is called `date`, which would hide the type
from typing import Literal

from pydantic import BaseModel, Field

# The exact spellings the brief allows (followup_brief.md: "ISO 27001", "TISAX AL2", "SOC 2").
FrameworkName = Literal["ISO 27001", "TISAX AL2", "SOC 2"]
# Promises to CHECK something get an [AE to confirm] marker; "send_material" doesn't
# (NOTES.md assumption 1, as in the Kleefeld example).
PromiseKind = Literal["price", "integration", "reference", "check_other", "send_material"]
InternalKind = Literal["budget", "money", "revenue_share", "competitor", "other"]


class Fact(BaseModel):
    """One fact from the call, with its source."""
    text: str = Field(description="The fact, short, in the call's language.")
    turn: str = Field(description='Turn id like "T07", or "header" for lines above the first turn.')
    quote: str = Field(description="Exact words copied from that turn (or header), max ~25 words.")


class Person(BaseModel):
    """Someone on the call."""
    name: str = Field(description="Full name as written in the transcript, e.g. 'Dr. Jana Kessler'.")
    title: str | None = Field(description="Job title if the transcript states it, else null.")
    side: Literal["secfix", "customer"]
    turn: str
    quote: str


class SpeakerGuess(BaseModel):
    """Who a generic label ("Speaker 2") or an unlabelled turn most likely is. The AE confirms."""
    label: str = Field(description='The label in the transcript, e.g. "Speaker 2"; "unlabelled" for paragraph turns.')
    name: str | None
    side: Literal["secfix", "customer"]
    turn: str = Field(description="The turn that shows it, e.g. where the person introduces themselves.")
    quote: str


class ResolvedDate(BaseModel):
    """A date said in the call, resolved against the call date. dates.py verifies it."""
    phrase: str = Field(description='The words as said, e.g. "next Thursday … Thursday the 12th".')
    date: dt.date | None = Field(description="The real date (YYYY-MM-DD), or null if it can't be resolved for sure.")
    time: str | None = Field(description='24-hour time "HH:MM" if one was said, else null.')
    turn: str
    quote: str


class Promise(BaseModel):
    """Something the Secfix AE said they will send, check or do."""
    what: str = Field(description="What the AE will do, short, in the call's language.")
    kind: PromiseKind
    turn: str
    quote: str


class NextStep(BaseModel):
    """The next meeting or action both sides agreed on."""
    what: str = Field(description='E.g. "Demo with the CEO, deeper into TISAX".')
    who: list[str] = Field(description="People or roles taking part, as named in the call.")
    when: ResolvedDate | None
    invite_by: str | None = Field(description="Who sends the invite, if said.")
    turn: str
    quote: str


class TimelineStatement(BaseModel):
    """How long the AE said the project takes, e.g. "three to four months from the kickoff"."""
    text: str
    min_months: float | None
    max_months: float | None
    anchor: Literal["kickoff", "today", "other"]
    starts: ResolvedDate | None = Field(
        default=None, description='A start point the AE proposed in this statement ("if we start in KW 14"), resolved.')
    turn: str
    quote: str


class InternalItem(BaseModel):
    """Something that must NEVER reach the customer text (budget, money, revenue share, competitors)."""
    kind: InternalKind
    text: str
    turn: str
    quote: str


class Framework(BaseModel):
    """A compliance framework, written in the exact allowed spelling."""
    name: FrameworkName
    turn: str
    quote: str = Field(description='As said, e.g. "TISAX, assessment level 2".')


class Extraction(BaseModel):
    """The call brief: everything the email and one-pager may use, each with its source."""
    # Can we use this transcript at all?
    is_sales_call: bool = Field(description="False if this isn't a Secfix sales call with a customer.")
    not_sales_reason: str | None
    # Header facts (read from the header lines, or from what people say if there's no header).
    language: Literal["en", "de"]
    company: Fact | None = Field(description="The customer company's name as written or said.")
    call_date: ResolvedDate | None
    ae: Person | None = Field(description="The Secfix person leading the call.")
    attendees: list[Person] = Field(description="Every customer person on the call.")
    speaker_map: list[SpeakerGuess] = Field(
        description="Only when labels are generic or missing: who each label/turn most likely is.")
    formal_address: list[Fact] = Field(
        description='How customer attendees were addressed formally in the call, e.g. "Frau Kroker". Empty if never.')
    # About the company and where they stand.
    what_they_do: Fact | None
    location: Fact | None
    employees: Fact | None = Field(description="Headcount as said in the call, e.g. 'around 85 people'.")
    current_state: list[Fact] = Field(description="What exists today: policies, ISMS, risk register, …")
    pains: list[Fact]
    goals: list[Fact]
    stack: list[Fact] = Field(description="One tool per item, named as in the call.")
    # Why now and by when.
    framework: Framework | None = Field(description="The primary framework: the one tied to the trigger or deadline.")
    later_frameworks: list[Framework]
    trigger: Fact | None
    deadline: ResolvedDate | None
    # What was agreed.
    next_step: NextStep | None
    promises: list[Promise]
    open_questions: list[Fact] = Field(description="Questions nobody answered in the call.")
    timeline_statements: list[TimelineStatement]
    decision_maker: Fact | None
    # Never in customer text.
    internal: list[InternalItem]


# --- Step 6 (write.py): what Claude writes, and the one-pager contract -------------------

class Step(BaseModel):
    """One "How we get you there" card."""
    title: str
    text: str


class Milestone(BaseModel):
    """One timeline or next-steps line: `when` + `what`."""
    when: str
    what: str


class MarkerLabel(BaseModel):
    """The short words inside an "[AE to confirm: …]" marker, for one promise or open question."""
    id: str = Field(description='The id given in the facts, e.g. "P1" or "Q1".')
    label: str = Field(description='Short, in the call\'s language, e.g. "Jira integration", "Preisrahmen".')


class Draft(BaseModel):
    """The prose Claude writes. Code adds greeting, headings, dates, markers and sign-off."""
    intro: str = Field(description="2 sentences: thanks + one sentence on their situation. Starts lowercase.")
    heard: list[str] = Field(min_length=1, max_length=3, description="2–3 bullets: goals, deadline, pain.")
    next_step_text: str | None = Field(description='The agreed next step WITHOUT the date, e.g. "platform demo '
                                                   'with your CEO Martin". null if none was agreed.')
    promise_sentence: str | None = Field(description="What the AE promised to send or check, one sentence, no "
                                                     "markers. null if nothing was promised.")
    promise_labels: list[MarkerLabel] = Field(description="One label per promise id to check (P1, P2, …).")
    question_labels: list[MarkerLabel] = Field(description="One label per open question id (Q1, Q2, …).")
    situation: str
    why_now: str
    steps: list[Step] = Field(min_length=3, max_length=3)
    timeline: list[Milestone] = Field(min_length=3, max_length=5)
    meeting_what: str | None = Field(description='One-pager next step, e.g. "Demo with your CEO Michael '
                                                 '(Lena sends the invite)". null if none was agreed.')
    promise_items: list[str] = Field(description='One-pager items for this week, e.g. "Lena sends an overview '
                                                 'of how the internal audit works".')


class AEContact(BaseModel):
    name: str
    email: str | None


class Labels(BaseModel):
    """Every heading on the one-pager (playbook.yaml `labels`)."""
    kicker: str
    by: str
    situation: str
    why_now: str
    how: str
    timeline: str
    next_steps: str
    open_questions: str
    ae_role: str


class OnePager(BaseModel):
    """The JSON onepager_template/render.py reads (keys exactly as example_kleefeld_data.json)."""
    language: Literal["en", "de"]
    company: str
    company_short: str
    company_logo: str | None = Field(description="A data: URL, a path relative to the JSON file, or null (name chip).")
    contact_first_name: str
    framework: str
    deadline: str
    situation: str
    why_now: str
    steps: list[Step] = Field(min_length=3, max_length=3)
    timeline: list[Milestone]
    next_steps: list[Milestone]
    open_questions: list[str]
    ae: AEContact
    labels: Labels

