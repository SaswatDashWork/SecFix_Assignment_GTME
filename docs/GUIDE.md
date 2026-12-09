# How this project works: a plain-language guide (Task 1)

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
