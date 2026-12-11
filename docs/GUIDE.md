# How this project works: a plain-language guide

**Part 1 (sections 1–8): Task 1**, the Monday account list for BDRs.
**Part 2 (sections 9–18): Task 2**, the follow-up tool for AEs, plus **section 14: the database (both tasks)**.

This guide is for explaining the project, changing it live, and answering questions about it.
It covers what happens, where it happens, and how to change it.
For function-by-function detail, see [MODULES.md](MODULES.md).

---

## 1. The whole thing in one minute

Secfix has a messy spreadsheet of ~3,000 companies, and 3 BDRs who need to know **whom to call first on Monday**.

The tool does what a careful researcher would do by hand, in seconds once the vendor answers are cached, and the same way every time:

1. **Tidy** every row: one way to write each country, website and company size.
2. **Find duplicates:** the same company listed 5 times becomes 1 row.
3. **Throw out** who we must never call (customers, competitors) and who doesn't fit (wrong country, size or industry). Each one gets a written reason.
4. **Look each company up** at the data vendor ("DataNest") for its real size, industry, certifications, funding and open jobs.
5. **Score** each company: points for being a good fit and for signs it needs us now. Then write the reason in plain words.
6. **Pick 1–3 people** to contact at the top companies (CEO, CTO, Head of IT …, depending on size).
7. **Hand out the top 300**: 3 BDRs × 25 accounts a day × 4 days. Save everything so next week adds to it instead of starting over.

**One command:**

```bash
python -m gtm.accounts --input data/companies.csv
```

It produces `output/accounts.csv` (who to call, in order, and why), `output/contacts.csv` (the people) and `output/excluded.csv` (who we skipped, and why).

---

## 2. The pipeline as a story, following Brandtwerk

| # | Step (file) | What happens | Brandtwerk example |
|---|---|---|---|
| 1 | **clean** (`gtm/clean.py`) | Countries "Germany", "GER", "Deutschland" → `DE`. Websites "https://www.Brandtwerk-Software.de/kontakt" → `brandtwerk-software.de`. Sizes "ca. 80" → 80–80, "51-200" → 51–200 | 5 messy rows become 5 clean rows |
| 2 | **dedupe** (`gtm/dedupe.py`) | Rows with the same website = same company. No website → same name + same city. Never the name alone | 5 rows → **3 companies** (brandtwerk-software.de, brandtwerk.de, brandtwerkdigital.io) |
| 3 | **exclude, pass 1** (`gtm/exclude.py`) | Before any API call: customers, competitors, outside DACH, clearly wrong industry or size | Brandtwerk Software stays |
| 4 | **enrich** (`gtm/enrich.py`) | Ask the vendor about each company. No website? Guess a few (from the name and LinkedIn) and accept a guess only if the vendor's name and city match | Vendor: 85 staff, Automotive Supplier, raised €6M 11 months ago, hiring "IT Security Manager", no TISAX |
| 4b | **dedupe, pass 2** | A guessed or moved website can turn out to be another row's website → merge them | – |
| 5 | **exclude, pass 2** | Same checks again, now with the vendor's facts (the vendor's website could be a customer's) | stays |
| 6 | **merge** (`gtm/merge.py`) | Choose one value per field: the vendor wins, the CSV is the fallback. Remember the source of each value | employees 85, source "vendor" |
| 7 | **score** (`gtm/score.py`) | Add points (table below), write the reason, rank everyone | **93 points, rank #1**: "Automotive Supplier, 85 staff, raised €6M 11 months ago, hiring IT Security Manager (m/w/d), no TISAX." |
| 8 | **contacts** (`gtm/contacts.py`) | For the top ~325, read the vendor's people list. Match job titles to personas and pick up to 3 | CEO Michael Brandt, CTO Jana Kessler, Head of IT Tobias Wendt |
| 9 | **export** (`gtm/export.py`) | Give out BDR/day slots, save to the database, write the 3 CSVs | BDR 1, day 1 |

The order lives in **`gtm/accounts.py`**. That's the file to open first: it reads top to bottom like the table above.

### Scoring, in one table (all numbers in `config.yaml → scoring`)

| What | Points | Why (kit file) |
|---|---|---|
| Tech industry / tech-near industry | +25 / +20 | ICP.md "good fit" |
| Size known (10–500) | +10 | a BDR can plan with it |
| Funding in the last 12 months | +20 | ICP.md signal |
| Hiring for a security role | +20 | ICP.md signal (security titles only) |
| Automotive and no TISAX | +20 | ICP.md signal |
| Already has ISO 27001 | −15 | ICP.md: "lower priority", not excluded |
| CSV notes ("hot lead (old)" +5, "not interested 2024" −5 …) | ±5 | small nudges, shown as flags |
| Lead source (it-sa +3, Webinar +2) | +2/+3 | small nudge |

Priority bands: **A** ≥ 70 (about 2+ signals), **B** ≥ 50 (about 1 signal), **C** below that.

---

## 3. Where things live

```
config.yaml        ← EVERY rule and number. Most live changes happen here.
gtm/accounts.py    ← the orchestrator: the list of steps, in order
gtm/<step>.py      ← one file per step, each with one run(df, cfg)
gtm/ai_*.py        ← the optional Claude steps (only with --ai)
followup/          ← Task 2: one file per step (transcript, extract, fields, dates, company, write,
                     checks, render), prompts/ (what Claude is told), models.py (the JSON shapes)
playbook.yaml      ← Task 2: Secfix's own content (phases, steps, integrations, labels, email words, limits)
common/            ← shared tools: api_client (vendor calls), db (SQLite), llm (Claude), config, log
tests/             ← pytest tests, one per tricky rule (never call the real API or Claude)
data/              ← the starter kit (never edited)
output/            ← the 3 CSVs (committed) + gtm.sqlite + run logs (not committed)
docs/              ← this guide + MODULES.md (function-level maps)
NOTES.md           ← decision log, bugs found and fixed: the interview script
```

**Where the data is stored:** the original `data/companies.csv` is never changed. Everything the tool learns goes into **`output/gtm.sqlite`**, one database file with three parts:

- `api_cache`: every vendor answer (and every Claude answer), so a rerun costs **0 calls**.
- `accounts`: the account history, one row per company, updated weekly.
- `contacts`: the contact history, one row per person; people who left are marked inactive, never deleted.

Task 2 uses the same file (it reads `accounts` and adds its own cached answers). Full explanation: **section 14**.

---

## 4. Words you'll use (simple definitions)

| Word | Meaning here |
|---|---|
| **DataFrame (`df`)** | A table in memory (pandas). Each step takes a table and returns a table |
| **`cfg`** | The contents of `config.yaml`, loaded once and passed to every step |
| **Dedupe key** | What makes two rows "the same company": the website, else name + city |
| **`company_id`** | A short fingerprint of the dedupe key (`acc_3f…`). The same company gets the same ID every week. That's how next week updates instead of duplicating |
| **Cache** | A saved copy of every API answer. Same question → answer from the file, no call |
| **Upsert** | "Insert, or update if it already exists". Used for the weekly file |
| **Rate limit** | The vendor allows 5 calls/second; we use 4 to stay safe |
| **Retry with backoff** | On a temporary error (503), wait 1 s, 2 s, 4 s, 8 s and try again |
| **Quota guard** | The vendor allows 10,000 calls/day; we stop below 300 left |
| **Persona** | The kind of person we want: exec (CEO/founder), tech (CTO), it (Head of IT), security (CISO), quality |
| **`<field>_source`** | Where a value came from: vendor, csv, ai… so nobody mistakes a guess for a fact |
| **Signal** | A sign a company needs Secfix now (funding, security hiring, automotive without TISAX) |
| **Structured output** | Claude must answer in an exact JSON shape; pydantic checks it |

---

## 5. Live changes: recipes

**The routine for every change** (CLAUDE.md §6):

1. Say the change in one sentence.
2. Find the place: usually `config.yaml`.
3. Edit.
4. Run `pytest -q`, then `python -m gtm.accounts --input data/companies.csv --limit 50`.
5. Look at the result in `output/limit_run/`.
6. Explain it in 2 lines.

A `--limit` run is a **safe test**: it writes to `output/limit_run/` with its own throwaway history, so the real CSVs and history are untouched. It still uses the cache, so it makes ~0 vendor calls. To update the real files, run without `--limit`.

### Drill 1: change BDR capacity (e.g. 4 BDRs, 20 per day)
- **Edit** `config.yaml → capacity: bdrs: 4, accounts_per_day: 20`.
- **Run** the full command. This week's list is recomputed: 4 × 20 × 4 = 320 accounts. Earlier weeks' assignments stay as they were.
- **Check** in `accounts.csv`: `bdr` now runs BDR 1–4 and `day` 1–4.

### Drill 2: change the rate limit to 2 per second
- **Edit** `config.yaml → api: rate_per_second: 2`. That's all: the client spaces calls ≥ 0.5 s apart.
- To see it, run with `--refresh --limit 20` (only refreshed calls are rate-limited; cached ones are instant).

### Drill 3: add a persona job title (e.g. "Leiter Informationstechnik" → it)
- **Check first** whether it's already covered: `python -c "from common.config import load_config; from gtm.contacts import map_title; print(map_title('Leiter Informationstechnik', load_config()['title_rules']))"` → `unmapped` today. ("Head of IT Operations" already maps to `it`, because the rules match whole words: "head of it".)
- **Edit** `config.yaml → title_rules → personas → it:` and add `leiter informationstechnik`. Write it lowercase, umlauts as ae/oe/ue, hyphens as spaces.
- **Test:** add the title to `tests/fixtures/vendor_titles.yaml` with the expected persona, then run `pytest -q tests/test_contacts_titles.py`.
- **Watch out:** exclusions win first ("Sales" in a title always excludes). Security is checked before IT ("IT Security Manager" contains "IT Manager").

### Drill 4: add a scoring signal (e.g. "founded in the last 3 years" +10)
A signal touches **one config line and three small spots** in `gtm/score.py`:
1. `config.yaml → scoring → signals:` add `young_company: 10`, and under `signals:` add `young_company_max_years: 3`.
2. `find_signals()`: add the fact, e.g. `"young": pd.notna(row[C.VENDOR_FOUNDED]) and 2026 - row[C.VENDOR_FOUNDED] <= settings["young_company_max_years"]`.
3. `signal_names()`: `if facts["young"]: names.append("young company")`.
4. `score_points()`: add `"young company": "young_company"` to the `signal_weight` mapping.
5. (Optional) `build_reason()`: add the words, e.g. `parts.append(f"founded {year}")`.
6. **Test:** in `tests/test_score.py`, copy a signal test and expect +10 and the reason text. Then run `pytest -q`.

### Drill 5: change a weight or the priority bands
- **Edit** `config.yaml → scoring` (e.g. `iso27001_held: -25`, `priority_bands: A: 75`).
- No code change. A rerun re-ranks everything; the reason text and detail follow automatically.

### Drill 6: add a check on AI output (talking points)
- **Where:** `gtm/ai_reasons.py → check_point()`. Each check is a few lines that return `False` to drop a bullet.
- **Example:** no bullet longer than 25 words: `if len(point["text"].split()) > 25: return False`.
- **Test:** add an assert to `test_talking_point_with_unknown_number_or_name_is_dropped` in `tests/test_ai.py`.
- Cached Claude answers are re-checked on the next run for free: the check runs after the cache.

### More likely changes

| Change | Where |
|---|---|
| Industry label → ICP group (e.g. "Logistik" becomes tech-near) | `config.yaml → industry_groups` (move the label) |
| ICP size 10–500 → 20–1,000 | `config.yaml → icp` |
| New customer or competitor | `data/customers.csv` / `data/competitors.csv` (read by `exclude.py`) |
| Count a new word as a security role | `config.yaml → signals → security_role_keywords` |
| Persona order for small/large companies, or the 100-employee line | `config.yaml → people` |
| Max contacts per account (3 → 2) | `config.yaml → people → max_contacts` |
| Stop/allow the CSV pre-filter | `config.yaml → prefilter → csv_industry_size` |
| New CRM column or column order | `gtm/export.py → ACCOUNT_COLUMNS` / `CONTACT_COLUMNS` |
| Claude model or cost cap | `config.yaml → ai → model / max_cost_usd` |

---

## 6. When something goes wrong

| You see | It means | Do |
|---|---|---|
| "3 companies in a row failed completely: is the vendor API running?" | The vendor isn't running | Start it in terminal 2: `cd data && uvicorn enrichment_api.app:app --port 8000`, check `localhost:8000/v1/health` |
| "the API key was rejected" | DATANEST_API_KEY wrong or missing | Set a `dn_test_…` value in `.env` |
| "daily quota exceeded" / "only N calls left" | Used up the vendor's 10,000/day | The run finishes from the cache. More calls tomorrow (or after restarting the fake vendor) |
| "Claude refused the request: … credit balance" | No Claude credits | Add credits, or run without `--ai` |
| `KeyError: 'something'` | A column or config key name is misspelled | Check the name in `common/columns.py` or `config.yaml` |
| A test fails after a change | The change broke a rule a test protects | Read the test's docstring: it says which rule |
| "unmapped title: X" in the log | A job title no rule knows | Add it to `title_rules` (Drill 3) |

The full log of every run is in `output/run_<time>.log`.

---

## 7. Questions to expect, with short answers

**Data quality**

1. **How do you know two rows are the same company?** Same cleaned website, or with no website, the same normalized name *and* city. Never the name alone: "AutoData GmbH" in two cities can be two companies. After the vendor lookup we merge again if two rows turn out to be one vendor company.
2. **What did you do with conflicting values?** The vendor wins, with the CSV as fallback, and every value records its source (`employees_source = vendor`). The old CSV value is kept too. For duplicates, an exact headcount beats a range.
3. **What about the company that looks like a customer but has a different domain?** It's excluded as "possible customer – review". Contacting an existing customer is worse than losing one lead. That's an open question for Secfix.
4. **Why not exclude on CSV notes like "not interested 2024"?** It's old and vague. It lowers the score by 5 and shows as a flag, so the BDR decides.

**Vendor API**

5. **What happens when the API fails?**
   - 503 or rate limit → wait and retry, up to 4 times.
   - Out of quota → stop calling and finish from the cache.
   - Bad key → stop at once.
   - Vendor not running → stop after 3 companies.
   - One bad company never stops the run. It's logged and retried next run.
6. **Why does a second run make 0 calls?** Every final answer is cached in SQLite, 404s included. The cache expires after 7 days, so next week's run gets fresh data; `--refresh` forces it.
7. **How many calls does a run use?** About 2,200 of the 10,000/day. A pre-filter skips obviously unfit companies first, and people are fetched only for the top ~325.

**Ranking and contacts**

8. **Why is Brandtwerk #1?** It has all three signals: funding 11 months ago, hiring an IT Security Manager, automotive without TISAX. Plus tech-near and known size: 93 points.
9. **Why not use an LLM for the scoring?** The ranking must be exact, explainable, repeatable and free. The same input always gives the same score and reason. The LLM is only used where code can't do the job (guessing domains, writing talking points), and its output is checked.
10. **How do you pick contacts?** Titles are normalized first: German/English, gender tags removed. Then exclusions are checked (assistants, sales, HR…), then personas from most to least specific. The order follows personas.md: ≤100 staff → CEO, CTO, Head of IT; larger → CISO, Head of IT, CTO, Quality. Within a persona: verified email first, then most recently verified.
11. **What if a company has no usable contact?** It goes to the backlog and the next company takes its slot. The Monday list only holds accounts a BDR can start.
12. **Phone numbers?** The vendor has none. The column exists and is blank. Phone enrichment from a second provider is the top "build next" item.

**Next week**

13. **How does next week's file work without duplicates?** Each company keeps the same ID (from its website), so the database updates the existing row:
    - Changing facts (score, status) are recomputed.
    - Data fields update only when the new value isn't blank.
    - BDR fields (`bdr_status`, `bdr_notes`) are never touched.
    - Contacts who left become inactive, never deleted.
    - Earlier weeks' BDR assignments stay; 300 *new* accounts are assigned.
14. **What if I rerun the same week after changing something?** This week's list is recomputed with the new settings. Earlier weeks stay as they were.

**AI**

15. **Where do you use AI and why there?**
    - Guessing missing websites: always confirmed by the vendor.
    - Classifying unknown industry labels: used only at ≥ 0.7 confidence, never to exclude.
    - BDR talking points: checked by code for invented numbers and names.
    - Optional sourced web research: off by default because it's billed per search.

    All of it is off unless `--ai` is on, and the output is identical without it.
16. **How do you stop the AI from making things up?**
    - AI values go in their own columns with a source and a confidence.
    - Domains count only after a vendor name match.
    - Talking points: plain code drops any bullet with a number, a name or a field that isn't in the account's data.
    - It never estimates sizes or certifications.
17. **What does it cost?** About $0.11 for 20 accounts. For all 300 assigned accounts the estimate is ~$1.10. A rerun costs $0 (cached). There's a hard cap of $5 per run.

**Scale and next steps**

18. **What breaks at 50,000 companies?**
    - The vendor quota (~30k lookups) → spread over days with the existing cache and quota guard, queued by fit.
    - Run time (~2 h of lookups) → fine weekly, or parallel within the rate limit.
    - SQLite → Postgres if several people or a CRM sync write at once.
    - Fuzzy duplicate names → a review queue, never automatic merges on name alone.
19. **What would you build next?** Phone enrichment; a CRM sync (push accounts and contacts, pull BDR fields back); a review loop that turns unknown labels and titles into config rules; a weekly schedule.
20. **What assumptions did you make?** See README "Assumptions". The main ones: the top 300 are new each week; notes never exclude; unclear industries are mapped in config and marked `# assumption`; CFO/COO and similar aren't personas.

**Bugs you found (good interview stories)**

21. **What bugs did you find?** All are in NOTES.md:
    - A customer slipped through because dedupe kept only one name. Fixed: all names are kept and checked.
    - Guessed domains lost their "guessed" label in merge. Fixed.
    - Klarline GmbH ended up in the list twice. A recovered domain landed on another row's domain, and the next-week test exposed it. Fixed: a second dedupe after enrich.
    - A same-week rerun after a capacity change kept stale BDR slots. Fixed: this week's assignment is recomputed.
    - `--limit` test runs overwrote the real files. Fixed: they write to `output/limit_run/`.

---

## 8. Demo script (2 minutes)

1. Open `gtm/accounts.py` and show the step list.
2. Run `python -m gtm.accounts --input data/companies.csv`. It finishes in a few seconds with 0 API calls (cache); point at the log line "lookup: 0 calls, 1473 from cache".
3. Open `output/accounts.csv` and show row 1: Brandtwerk, its reason, BDR 1 day 1.
4. Open `output/contacts.csv`: the CEO, CTO and Head of IT, with email status and LinkedIn; phone is blank.
5. Do a live change (e.g. Drill 1), then `pytest -q` and a `--limit 50` check.

---
---

# Part 2: Task 2, the follow-up tool for AEs

## 9. The whole thing in one minute

After a first sales call, the AE (account executive) owes the customer a **follow-up email** with a **one-page PDF** attached, within 24 hours. The tool writes both from the call transcript. The AE reviews and approves; nothing is sent automatically.

The split that makes it trustworthy:

- **Claude reads and writes.** It reads the transcript into a "call brief", where every fact carries the exact quote it came from. Then it writes the sentences of the email and the one-pager.
- **Plain code does everything that must be exactly right.** It cleans up the transcript format, fills gaps in a fixed order, verifies every date against a calendar, builds the exact kit layout around Claude's sentences, runs 16 checks, and makes the PDF with the kit's own `render.py`.

Brandtwerk example: Lena's 32-minute call becomes an email to Jana and Tobias, 119 words, with "Thursday, 12 March, 10:00" and three `[AE to confirm: …]` markers for what Lena promised to check (Jira, price range, a reference call), plus a one-pager titled "Brandtwerk Software GmbH × Secfix: TISAX AL2 by end of June".

**Commands:**

```bash
python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de   # CLI: draft + checks
python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de --approve --override "markers checked with Lena"  # approve
python -m followup --transcript call.vtt --company acme.de --call-date 2026-03-03 --ae "Lena Vogt"   # fill the AE form from the command line
streamlit run followup/app.py                                                             # the AE's screen
```

---

## 10. The pipeline as a story, following Brandtwerk

| # | Step (file) | Who | What happens | Brandtwerk example |
|---|---|---|---|---|
| 1 | **transcript** (`followup/transcript.py`) | code | Any export (kit markdown, `Name:`, timestamps, Teams VTT, `Speaker 1:`, plain paragraphs) becomes numbered turns `[T07] Name: text` | 43 turns, `[T06] Jana: … we need TISAX, assessment level 2, by the end of June` |
| 2 | **extract** (`followup/extract.py`) | **Claude** | Reads the whole call once and returns the call brief: situation, pains, stack, framework, deadline, next step, promises, open questions… each with `turn` + exact `quote`. Budget, money, revenue share and competitor opinions go into a separate `internal` list | framework TISAX AL2 (T06), deadline 30 June, next step 12 March 10:00 (T34), 4 promises, 4 internal items |
| 3 | **fields** (`followup/fields.py`) | code | Decides each field's value and source in a fixed order: AE input → transcript → our data → marker. Missing **required** fields → AE form; **important** → `[AE to confirm: …]`; **optional** → left out with a note | 85 people (said in the call; vendor also says 85), recipients Jana + Tobias with vendor emails |
| 4 | **dates** (`followup/dates.py`) | code | Checks every date Claude resolved against its own words (weekday, day number, month, KW…) and formats it like the kit; builds the timeline frame | "next Thursday … the 12th" said Tue 3 March → **12 March** ✓ (5 March would fail). Kickoff needed by 30 March; plan is tight |
| 5 | **company** (`followup/company.py`) | code + vendor API | Customer-safe vendor facts, logo, people list; the Task 1 row for the AE-only panel | logo PNG, 18 people, Task 1: rank 1, score 93 (AE only) |
| 6 | **write** (`followup/write.py`) | **Claude** + code | Claude writes the prose from a `facts` JSON built in code (no internal items in it). Code builds the exact kit layout around it | "Hi Jana, hi Tobias," … "**Next step:** … on Thursday, 12 March, 10:00." … "Best,\nLena" |
| 7 | **checks** (`followup/checks.py`) | code (+ optional Claude) | 16 checks: quotes, numbers, nothing internal, spelling, recipients, dates, 150 words, 7 sections, markers in both outputs, language… Optional Claude review for reworded leaks (warning only) | all green; Approve blocked only by the 4 open markers |
| 8 | **render** (`followup/render.py`) | code | Writes `onepager.json`, runs the kit's **unchanged** `render.py` → PDF; measures the page (fits, 1 page); writes `email.txt`, `email.eml` (PDF attached), `next_step.ics` | 1 page; "page is full" warning (footer 30 px into the margin) |
| 9 | **pipeline + CLI** (`followup/pipeline.py`) | code | Runs 1–8 in order; stops for the AE form if a required field is missing; if the page overflows, asks the writer once to shorten; `approve()` is the gate | stage "draft", 16 checks OK, Approve blocked by 4 markers; rerun 0 calls |
| 10 | **app** (`followup/app.py`) | code | The AE's screen: sidebar inputs → AE form if needed → email + one-pager picture side by side, badges, edit, Check again, Regenerate, Approve (+ note), downloads | blocked by 4 markers until Lena answers or keeps them |

---

## 11. How the functions connect

Each file has **one entry function, `run(...)`**, that the pipeline calls. Everything else in a file is a helper for that `run`. This is the whole chain, with what each step hands to the next:

```
python -m followup (__main__.main) ──► pipeline.run(text, domain, cfg, playbook, client, llm, ae_input) ──► state
   (every line below runs inside pipeline.run; write → checks → render repeats once if the page overflows)

transcript text ──► transcript.run(text, cfg) ───────────────────────────► tr
                         normalize → number_turns → problem_message
tr ─────────────► extract.run(tr, llm) ───────────────────────────────────► brief (models.Extraction)
                         load_instructions → cache? → ask_claude(count_tokens → create → parse_json_text)
domain ─────────► company.run(domain, client, cfg) ───────────────────────► company, task1
                         clean_domain → load_task1_account → lookup_company → fetch_logo → fetch_people
brief, company ─► fields.resolve(brief, company, ae_input, cfg) ──────────► resolved
                         find_ae, resolve_recipients, number_in → entry (per field) → warnings
resolved ───────► dates.run(resolved, today, playbook, cfg) ──────────────► dated
                         verify_date → format_long / format_short → timeline_frame
all of these ───► write.run(brief, resolved, dated, company, llm, cfg, playbook) ► written
                         context → writer_facts → cache? → ask_claude(Draft) → assemble_email + assemble_onepager
written ────────► checks.run(written, brief, tr, resolved, dated, company, task1, cfg, playbook, llm) ► checks
                         check_quotes, check_numbers, check_internal, … → leak_review (optional)
written, dated ─► render.run(written, dated) ─────────────────────────────► files + layout checks
                         template_html → check_layout → render_pdf (kit) → check_one_page → email + .ics files
checks + markers ► checks.blocking(checks, written) ──────────────────────► reasons Approve is blocked
state (+ note) ──► pipeline.approve(state, override_note) ─────────────────► approved/ (final files + approval.json)

The app (followup/app.py) adds one loop after the draft:
AE edits ───────► app.edited_written → pipeline.recheck(state) ───────────► new checks + files (no new draft)
                         checks.run(reviewed=True) → render.run (PDF + onepager_preview.png)
Approve ────────► pipeline.approve(pipeline.recheck(edits), note)       (what's approved = what was checked)
```

**Shared tools** (in `common/`, used by both tasks):

| Tool | Used by | What it gives |
|---|---|---|
| `config.load_config()` / `load_playbook()` | everything | `cfg` (config.yaml) and the playbook (playbook.yaml) |
| `api_client.make_client(cfg)` + `fetch_json(...)` | company | vendor calls with rate limit, retries, quota guard, cache |
| `llm.make_llm(cfg, conn, "followup_llm")` | extract, write, checks | the Claude client + counters + running cost |
| `llm.cache_key`, `llm.parse_json_text` | extract, write, checks | the cache key for a Claude answer; JSON → validated model |
| `db.load_cached` / `db.save_cached` | api_client, extract, write, checks | read / write one cached answer |
| `extract.ask_claude(llm, args, schema, step)` | extract, write, checks | one Claude call with every failure turned into a plain AE message |

---

## 12. The data passed between steps

These are plain Python dicts (and two pydantic models). Knowing their shape is most of understanding the code.

| Name | Made by | Shape (main keys) |
|---|---|---|
| `tr` | transcript | `format`, `header` (raw lines), `turns` [{id, speaker, text, ts}], `text` ("[T01] Lena: …"), `speakers`, `generic_speakers`, `words`, `problem` |
| `brief` | extract | `models.Extraction`: language, company, call_date, ae, attendees, speaker_map, formal_address, what_they_do, location, employees, current_state, pains, goals, stack, framework, later_frameworks, trigger, deadline, next_step, promises, open_questions, timeline_statements, decision_maker, **internal**. Every item: `turn` + `quote` |
| `company` | company | name, short_name, domain, city, country_code, employee_count, industry, founded_year, certifications, logo (data: URL or None), source ("task1"/"vendor"), people [{name, title, email}] |
| `task1` | company | the Task 1 row for the AE-only panel: status, score, reason, talking_points, csv_notes, exclude_reason, … (+ `warning` if excluded). **Never reaches Claude or the customer** |
| `resolved` | fields | `language`, `fields` {name: {value, source, status, level, note}}, `warnings`. Status = ok / form / marker / omitted / playbook |
| `dated` | dates | `call_date`, `today`, `next_step` {date, time, long, short, status, problems}, `deadline` {date, phrase, status}, `frame` {kickoff, prep_months, ready_*, deadline_label, kickoff_needed_by, tight} |
| `written` | write | `email` {to, subject, body, text}, `onepager` (the kit JSON), `draft` (Claude's prose), `facts` (what Claude saw), `problems`, `problem`, `cached`, `cost` |
| `checks` | checks / render | list of {name, ok, level ("error" blocks / "warning" shows), detail} |

---

## 13. Where Claude is used, where plain code is, and why

| Job | Who | Why |
|---|---|---|
| Turn any export into turns | code | the shapes are few and fixed; code is exact and free |
| Read the call (facts, attendees, dates, promises, internal items) | **Claude** | meaning, not format: "assessment level 2" = TISAX AL2, "next Thursday … the 12th" |
| Verify Claude's quotes and dates | code | never trust the model's word: a quote must be in the cited turn, a date must match its own words |
| Fill gaps (AE → call → our data → marker) | code | a fixed, testable order; never a guess |
| Write sentences | **Claude** | tone and wording, in English or German |
| Layout, dates, markers, sign-off, JSON | code | must match the kit exactly, every time |
| 16 checks | code | the hard gate before Approve |
| Reworded leaks ("a big share of your business") | **Claude** (optional) | code can't see meaning; it's only a warning |
| PDF | the kit's `render.py`, unchanged | the design is Secfix's |

Cost: about $0.14–0.16 to read a call, $0.09 to write, $0.01 for the leak review. A rerun costs $0 (cached).

---

## 14. The database (both tasks)

There is **one database file: `output/gtm.sqlite`** (SQLite: a database in a single file, built into Python, no server). It is not committed (it can be rebuilt), the CSVs and the Task 2 outputs are. Code: `common/db.py`.

### The three tables

| Table | One row per | Written by | Read by |
|---|---|---|---|
| `api_cache` | one question we already paid for: a vendor call **or** a Claude answer | `db.save_cached` (from `api_client.fetch_json`, `extract`, `write`, `checks.leak_review`, Task 1 AI steps) | `db.load_cached` (same callers, before every call) |
| `accounts` | company (Task 1 account history, weekly upsert) | `gtm/export.py` | Task 1 next week; **Task 2 `company.py` (read-only)** for the AE panel and the company picker |
| `contacts` | person (Task 1) | `gtm/export.py` | Task 1 next week |

### `api_cache`: why a rerun costs nothing

Columns: `cache_key` (the question), `status` (HTTP status: 200, 400, 404), `body` (the answer as JSON text), `fetched_at` (when).

Two kinds of keys live side by side:

| Kind | Key looks like | How old it may be |
|---|---|---|
| Vendor call | `/v1/companies/lookup?domain=brandtwerk-software.de`, `/v1/companies/cmp_09001/people?page=2`, `/v1/companies/cmp_09001/logo?` | `api.cache_max_age_days` (a week), so next week's data is fetched again |
| Claude answer | `llm:followup_extract:3f2a…`, `llm:followup_write:19ab…`, `llm:followup_leak_review:…`, `llm:talking_points:…` | never expires: the key already contains everything that could change the answer |

A Claude key is `llm:<task>:` + a fingerprint (SHA-1 hash) of **model + instructions + input**. So:
- same transcript, same prompt, same model → same key → the saved answer, **0 calls**;
- the prompt file changes, or the AE corrects a fact, or "Regenerate" (attempt 1, 2 …) → a new key → one new call.

The logo is stored too: the PNG bytes as a `data:image/png;base64,…` text inside the JSON body.

Only **final** answers are saved (200, 400, 404 and valid Claude answers). Failures (503, timeouts, invalid JSON, a refusal) are never cached, so the next run tries again.

### Look inside (handy in the interview)

```bash
sqlite3 output/gtm.sqlite
.tables
SELECT count(*) FROM api_cache;                                         -- ~2,300 answers
SELECT substr(cache_key,1,60), status FROM api_cache WHERE cache_key LIKE 'llm:followup%';
SELECT company_name, status, score, reason FROM accounts WHERE domain = 'brandtwerk-software.de';
.quit
```

To force one fresh Claude answer, delete its row (`DELETE FROM api_cache WHERE cache_key LIKE 'llm:followup_write:%';`), or change the prompt. To refresh vendor data, use Task 1's `--refresh`.

---

## 15. Files Task 2 writes

Into `output/<company>/` (e.g. `output/brandtwerk-software/`):

| File | What | Made by |
|---|---|---|
| `onepager.json` | the exact JSON the kit's `render.py` reads | `render.run` |
| `onepager.pdf` | the one-pager in the kit design | the kit's `render.py`, unchanged |
| `onepager_preview.png` | a picture of the same page, shown in the app | `render.check_layout` |
| `email.txt` | To / Subject / body, markdown bold kept (as in the kit examples) | `render.write_email_files` |
| `email.eml` | a real email: plain + HTML (real bold) + the PDF attached; opens in Mail/Outlook | `render.write_email_files` |
| `next_step.ics` | the agreed meeting (only if its date was verified), 60 minutes | `render.write_ics` |
| `approved/approval.json` | who approved, when, override note (if any), the files (copied into `approved/`, so a later draft never overwrites what was sent) | `pipeline.approve` |

Every CLI run also writes a log to `output/followup_logs/run_<time>.log` (not committed): calls, cache hits, checks, cost.

**CLI exit codes:** 0 = draft ready (or approved), 1 = a problem (the message says what to do), 2 = the AE form needs a field (e.g. `--call-date`).

---

## 16. Live changes for Task 2: recipes

| Change | Where (one edit) | Then |
|---|---|---|
| **Add a check on AI output** (e.g. "no exclamation marks") | `followup/checks.py`: a `check_no_exclamation(written)` returning `result("no_exclamation", problems)`, plus one line in `run()` | add a pass + fail test in `tests/test_followup_checks.py` |
| A new leak word (e.g. "Rabatt") | `config.yaml → followup.leak_patterns` (pick the group) | `pytest -q tests/test_followup_checks.py` |
| **Run on a German transcript** | nothing: `python -m followup --transcript tests/fixtures/call_de.md --company feincore.at` | German labels, dates, "Sie", "Viele Grüße" come from `playbook.yaml` |
| Add a supported tool (e.g. Jira) | `playbook.yaml → integrations` | Jira may then be named in the steps |
| Change a heading or email wording | `playbook.yaml → labels` / `email` | |
| Make the text shorter / longer | `playbook.yaml → limits` | the layout check still measures the real page |
| Add an AE | `config.yaml → followup.ae_directory` | |
| Make a field required / a marker / optional | `config.yaml → followup.fields` (move the name between lists) | |
| Use a cheaper model | `config.yaml → followup_llm.model` | new cache keys → one new call each |
| Turn the Claude leak review off | `config.yaml → followup.leak_review: false` | |
| Change how Claude reads or writes | `followup/prompts/extract.md` / `write.md` | new cache keys; rerun the real check script |

---

## 17. When something goes wrong (Task 2)

| The AE sees | What it means | What to do |
|---|---|---|
| "This transcript is too short / empty" | under `followup.min_words` spoken words | paste the full transcript |
| "too long to read in one pass" | over `followup_llm.single_pass_max_tokens` | split at a natural break (chunking = build next) |
| "Claude isn't set up on this computer" | no valid Claude key | add the key to `.env` |
| "Please fill in the missing details first: call date" | a **required** field is missing (e.g. a VTT export has no date) | fill the form |
| a red check | something is wrong in the draft; the detail says what and where | edit the text, or Regenerate |
| "the page is full" (yellow) | the footer moved into the bottom margin; nothing is cut off | optional: shorten |
| "… end below the footer line" (red) | text would be cut off or spill onto page 2 | shorten the named sections |
| "Approve is blocked by: …" | a red check or an open `[AE to confirm: …]` marker | resolve it, or approve with `--override "why"` |
| "Something went wrong … send this log file" (app) | an unexpected error; nothing was sent | try again; the log in `output/followup_logs/` has the details |
| the app ignores a code change (developer) | `streamlit run` keeps imported modules in memory | stop it (Ctrl+C) and start it again |
| `Executable doesn't exist … chrome-headless-shell` (developer) | Playwright's browser isn't downloaded | `playwright install chromium` once |

---

## 18. Questions to expect (Task 2), with short answers

1. **How do you stop the AI from making things up?** Three layers. Claude must quote the transcript for every fact, and code checks the quote is in that turn. Claude writes only from a `facts` JSON built in code, and code checks every number in the output is in those facts. Anything unclear or promised becomes `[AE to confirm: …]`, and Approve stays blocked until the AE resolves it.
2. **How do you keep internal things out (budget, revenue, competitors)?** Claude separates them into `internal` while reading. The writer never receives them. Code blocks leak words in English and German, plus competitor and customer names from the kit CSVs. An optional Claude review catches rewordings as a warning.
3. **Why not let Claude do the layout too?** The kit format is fixed text. Code gets it right every time; Claude would make it something to check instead of a guarantee. The regression tests rebuild both kit emails character for character.
4. **How are dates handled?** Claude resolves "next Thursday … the 12th" to a date; code verifies it against the words and the calendar (weekday, day, month, quarter, KW, after the call). A date that fails becomes a marker, never a wrong date.
5. **What if the transcript has no header, or says "Speaker 1"?** The AE fills the missing required fields in a small form; with generic labels, Claude proposes who is who with a quote and the AE confirms.
6. **Does it work in German?** Yes, as a first-class language: German labels, dates ("Dienstag, 17. März, um 10:00 Uhr"), "Sie", Herr/Frau only if said in the call, German leak words. Tested on a German fixture call.
7. **What does a rerun cost?** $0: every vendor and Claude answer is cached in `output/gtm.sqlite`.
8. **How do you know the PDF fits?** The page is a fixed A4. The tool renders the same template in a headless browser and measures every section against the footer, then counts the PDF's pages. A real German draft spilled onto page 2 in testing; the limits were tightened and the check names the sections to shorten.
9. **Why is the TISAX plan "tight"?** Lena said 3–4 months from kickoff; the deadline is 30 June. Code works out the latest kickoff (30 March) and flags that 4 months from today ends after the deadline.

