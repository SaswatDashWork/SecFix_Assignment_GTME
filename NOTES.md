# NOTES

## Status (handoff: update after every step)

_Any assistant (Claude Code or Copilot) reads this first and updates it after each step._

- **Last updated:** 9 Dec 2026 (step 11 AI layer built; README next)
- **Current:** Step 1, project setup (see CLAUDE.md §2)
- **Done:**
  - 1a. Kit moved to `data/`; `BRIEF.md` in the root
  - 1b. `.venv` created with Python 3.13.0
  - 1c. Kit packages installed; root `requirements.txt` pinned with `==`
  - 1d. `.gitignore`, `.env.example`, `.env` (key set, checked without printing), `NOTES.md`, `.github/copilot-instructions.md`
  - 1e. `git init -b main`; first commit `68aaf6b chore: project setup and starter kit` (33 files, no `.env`/`.venv`). Not pushed yet. Plan: private GitHub repo + invite lilian@secfix.com; decide on public later.
  - 1f. Vendor API runs in a second terminal: `source .venv/bin/activate && cd data && uvicorn enrichment_api.app:app --port 8000`. Health OK; the Brandtwerk lookup returned 200 with `id cmp_09001`, 85 employees, Automotive Supplier, no certifications, funding 11 months ago, and an IT Security Manager role. `X-Quota-Remaining` works.
- **STEP 1 COMPLETE.**
- **Current: Task 1 step 2, clean `companies.csv` row by row** (no dedupe, no drops; raw values kept). Sub-steps, one at a time:
  - 2a. pip install + pin pandas, pyyaml, pytest
  - 2b. `config.yaml`: `countries` (spelling → DE/AT/CH/NL/FR/GB/PL/US), `dach`, `legal_forms`, `industry_groups` (59 labels → tech/tech_near/not_fit; blank → unknown). Assumptions: IT Consulting=tech; consulting/E-Commerce/Online Shop/Logistik/Logistics/Transport/Pflege=not_fit; Fahrzeugbau, Semiconductors, Elektrotechnik=tech_near; Automotive Software=tech
  - 2c. `common/config.py` `load_config()`, plus `common/__init__.py` and `gtm/__init__.py`
  - 2d–2h. `gtm/clean.py` pure functions, test first in `tests/test_clean.py`: `normalize_country`, `clean_domain` (+ `country_from_tld`), `parse_employees`, `name_key`, `industry_group`
  - 2i. `clean_companies(df, cfg)`: all rows, columns `source_row, company_name, name_key, domain, country_code, city, employees_min/max, industry_raw, industry_group, source, notes, website_raw, country_raw, employees_raw`. Expect 2,978 rows and 2,474 unique domains; Brandtwerk → 3 domains
  - 2j. NOTES, `pytest -q`, commit `feat: clean company rows`
- **Done in step 2:** 2a (pandas 3.1.2, PyYAML 6.0.4, pytest 9.2.0 pinned). 2b `config.yaml` (checked: all 59 CSV industry labels → 58 case-insensitive entries, all 25 country spellings mapped). 2c `common/config.py` `load_config()` (no cache: load once at startup, pass `cfg` on), `__init__.py` files, `pytest.ini` (`pythonpath = .`), `tests/test_config.py`. `pytest -q`: 1 passed.
  2d `normalize_country` (test first, `pytest -q`: 30 passed).
- **Teaching preference (8 Dec):** Dash wants concepts and terms explained in more detail.
  2e `clean_domain`, `country_from_tld` (`pytest -q`: 49 passed). Real CSV: 270 rows without a domain, **2,462 unique domains** (not the 2,474 in CLAUDE.md; 2i should expect 2,462).
  2f `parse_employees` (61 passed; real CSV: 2,450 with a number, 528 unknown, 0 unexpected formats).
  2g `name_key` (72 passed; real CSV: 2,212 unique keys vs 2,462 unique domains, so name alone is not a safe duplicate key; Brandtwerk rows give 3 keys).
  2h `industry_group` (79 passed; rows: tech 1,494, tech_near 613, not_fit 613, unknown 258 = exactly the blanks).
  2i `read_companies` + `clean_companies` (81 passed; 2,978 rows, 2,462 unique domains, 270 no domain, 127 blank country, 528 size unknown).
  2j committed `feat: clean company rows`. **STEP 2 COMPLETE.**
- **Next action:** probe the vendor API with ~15 companies that have missing CSV values (size/industry/country filled? labels? 404/moved shapes? empty vendor fields?), then plan step 3 (dedupe/merge).
- **Each session:** the vendor API must be running (second terminal, command above) before any enrichment.
- **Open questions for Secfix:** is next week's file the full list again or only new/changed rows? (Assumption: either works, because we upsert by a stable key.)

## Task 2 status (follow-up tool)

- **10 Dec:** plan approved (see CLAUDE.md "Task 2 design"). Build order: transcript → models/extract → fields → dates → company → playbook/write → checks → render → pipeline/CLI (then commit the Brandtwerk outputs) → app.
- **Module 1 done: `followup/transcript.py`.** Any format → numbered turns `[T07] Name: text`. 6 transcripts tested (kit Brandtwerk, DE kit, Teams VTT, Speaker 1/2/3 + timestamps, plain paragraphs, minimal); expected counts checked with grep/awk, not with the code itself.
- **Module 2 done: `followup/models.py`, `prompts/extract.md`, `extract.py`.** Real Claude runs (10 Dec, Opus 5.5, effort high): Brandtwerk $0.14, FeinCore $0.16, ~9k input tokens each; every quote found in its cited turn; all key facts right (TISAX AL2, 12 March 10:00, 30 June, Jira/price/reference; ISO 27001, 17 March 10:00, 30 Sep, KW 14 → 30 March, "Frau Kroker", all internal bait in `internal`). Rerun: 0 calls (cache). Total spent on prompt checks: $0.59.
- **Module 3 done: `followup/fields.py`.** Every field gets value + source + status (ok / form / marker / omitted / playbook). Tested on 5 calls: Brandtwerk complete; FeinCore "rund 140" vs vendor 134 → note; VTT → call date in the AE form; Speaker 1/2/3 → names from the vendor, AE confirms; minimal → deadline + next step markers, stack left out, playbook timeline, 3 warnings.
- **Module 4 done: `followup/dates.py`** (+ `playbook.yaml` with typical durations, `common/config.load_playbook`). Claude's dates are checked against their own words (weekday, day number, month, quarter, KW, year, time, after the call); a failing date → `[AE to confirm: …]`. Kit formats EN/DE (long for the email, short for the one-pager). Timeline frame: kickoff, prep window, "kickoff needed by", deadline, tight. Both kit timelines pass the label check.
- **Next:** `followup/company.py` (Task 1 DB read-only → vendor lookup fallback, logo, people for recipients).

## Decisions log (becomes the README "Decisions" section)

- **Task 2, LLM vs code (10 Dec, Dash):** Claude reads the transcript (header, attendees, dates, facts) in ONE pass; code only normalizes the shape (`transcript.py`), verifies Claude's answers (quotes in the cited turn, dates vs calendar, names in the text, language) and enforces every check. Why: transcripts come in any format and language, and a code parser for every German/English date phrase is a lot of code to maintain; verification stays in code so the checks never trust Claude's word. Chunking for very long calls → README "build next" (`count_tokens` + a plain message above the limit instead).
- **Bug (10 Dec): "400 The compiled grammar is too large".** The API's strict structured output compiles the JSON schema into a grammar; the call-brief schema (26 fields, many optional nested objects) is over its limit. Fix: Claude answers with one JSON object, the schema is appended to the cached instructions, and pydantic validates it (`common/llm.parse_json_text`, which now logs the first wrong field). Same safety: anything invalid is rejected with a plain AE message and never cached. The 400 happened before any reading, so it cost $0.
- **First real run missed "if we start in KW 14"** (a start point, not a duration). Added `starts` (a resolved date) to `TimelineStatement` + one prompt line; the rerun resolved KW 14 → 2026-03-30.
- **`fields.py` decisions (10 Dec):** an AE entry overrides the transcript (ASSUMPTION → README: the form is pre-filled, so a different value is a deliberate correction). A first name from the call ("Torben") matches a vendor contact only if no one else at the company has that first name; otherwise the AE types it. Recipients without an email → AE form (we never guess an address). Quotes may include the speaker label, because Claude sees `[T01] Lena Vogt: …`.
- **`transcript.py`: a line that isn't a new turn is added to the previous turn** (wrapped lines, "*(end of recording)*"), never dropped. VTT cue ids are skipped only if they sit right before a timing line and have no spaces, so speech can't be mistaken for an id.
- **ASSUMPTIONS for Task 2 (10 Dec, accepted by Dash; → README):**
  1. Only promises to *check* something (price, integration, reference, other check) get `[AE to confirm: …]`; promises to *send* known material are a plain sentence + a next-steps item (as in the Kleefeld example).
  2. An unsupported tool gets a marker only if the customer asked us to connect it or the AE promised to check it (Jira, Personio); other unsupported tools (Confluence, Jamf, Entra ID) are just not named in the steps.
  3. The one-pager title uses the template's `company` (full legal name, unchanged template); the email subject uses `company_short`, as in the examples.
  4. The email doesn't say "today" about the call (it is sent the day after); `today` defaults to call date + 1.
  5. Vendor `last_funding` and `open_roles` are not customer-safe fields (our data, not what the customer told us; € amounts would also trip the leak check).
  6. Claude resolves date phrases; `dates.py` verifies weekday, day number and "after the call" ("next Thursday" said on Tue 3 March + "the 12th" → 12 March; 5 March fails).
- **Timeline (10 Dec): the writer lays out the milestones, code checks them.** The two kit timelines don't follow one formula (Kleefeld "March / April–June / July / End of Q3", Medivio "April / April–Juli / August / September"), so `dates.py` gives Claude a verified frame (kickoff, prep months, ready earliest/latest, deadline, "kickoff needed by" only from the AE's own duration) and `check_timeline_labels` enforces months/ranges only, 3–5 items, in order, nothing after the deadline. ASSUMPTION: playbook typical prep months (ISO 27001 / TISAX AL2 3–4, SOC 2 5–6) are Secfix content used only when the AE gave no duration, labelled as typical.
- **Date words that can't be checked** ("ten o'clock") are skipped rather than flagged; numbers like "30.000 €" or "10.30" are never read as a day (regex excludes a digit after the dot). Month names are matched case-sensitively so "may"/"march" as verbs don't count.

- **Python 3.13, not 3.15.** 3.15 is very new and prebuilt packages (pillow, playwright) may be missing. 3.13 was already installed. Note: `python3` points to different versions in different shells (pyenv 3.11.9 vs Homebrew 3.15), so always create the venv with `python3.13` explicitly.
- **Open questions → assumptions (9 Dec, CLAUDE.md §10), until Secfix answers:**
  - Q5: a name matches a customer but the domain differs (AutoData GmbH `autodata.tech` vs customer `autodata.com`) → excluded as "possible customer – review". Contacting a customer is worse than losing one lead.
  - Q6: not-fit industry or size → excluded with a reason, not ranked low. Unknown size or industry stays until the vendor data decides.
  - Q7: the vendor has no phone numbers → email + LinkedIn are enough for now; phone column stays empty; phone enrichment goes under "build next".
  - Q9: companies without a website get candidate domains (twin row, LinkedIn slug, name slug, first word × TLDs; optional AI last), each kept only after a vendor `/lookup` name match; labelled `domain_source`, calls count against the quota.
- **Dedupe (step 2, 9 Dec):** key = domain, else name_key + city, else the single row. 2,978 rows → **2,702 companies** (276 merged). Twin match fills **29** domains, not the 31 in CLAUDE.md: the other 2 would need a name-only match (blank city), which the rule forbids. A name+city with two different domains (15 pairs, e.g. alpenpoint Nürnberg) is ambiguous and not filled. Merge: an exact headcount beats a range; otherwise the first non-blank value in CSV order; notes, sources and raw values are all kept, joined. ASSUMPTION: the 34 rows with no domain and no city stay single rows with a row-based ID (unstable if the CSV line moves).
- **Exclude pass 1, CSV (step 3, 9 Dec):** 2,702 companies → 1,106 excluded, **1,596 kept** (1,452 with a domain = vendor lookups; 144 without → domain recovery). Reasons: not-fit industry 463, outside DACH 382, too small 151, customer 58, possible customer – review 30, too large 16, competitor 6. Excluded rows stay in the table with `exclude_reason`. Size is excluded only when the whole CSV range is outside 10–500 ("1-10" stays; the vendor decides). Blank country, industry or size → kept.
- **Bug found + fixed:** dedupe kept only one name per company, so "BrandtTec Medizintechnik AG" (brandttecmedizintechnik.ch) slipped past the customer "BrandtTec" although one of its CSV rows was named "brandttec". Dedupe now keeps `all_name_keys` and exclude checks every one.
- **API client + cache (step 5, 9 Dec):** `common/api_client.py` + `common/db.py` (SQLite `output/gtm.sqlite`). Checked with curl first: error bodies are `{"detail": {"error": code, "message": ...}}`; `x-quota-remaining` comes on every answer, errors too (errors also cost quota); a random 503 appeared on the very first call. Rate limit = calls spaced ≥ 1/4 s (a token bucket in its simplest form, enough for one caller). Retries: 503, `rate_limited` (waits `Retry-After`), timeouts; backoff 1, 2, 4, 8 s. `quota_exceeded`, a 401 or `X-Quota-Remaining` < 300 → stop all calls, finish from the cache. 200/400/404 are cached; failures are not (the next run retries them). Cache expires after 7 days (`--refresh` ignores it). Real smoke test: 6 lookups, then 0 calls / 6 from cache. The client is a dict + functions, not a class (CLAUDE.md: no classes unless asked). New packages: requests, python-dotenv.
- **Enrich (step 4, 9 Dec), full real run:** 1,596 kept → **1,570 found** (`ok`), 26 `no_domain_found`; 0 `not_found`, 0 `failed`. Domain recovery: **118 of 144** recovered with ≤3 guesses each (221 calls). 23 domains `moved` (followed once). 61 random 503s, all retried successfully. Calls: 1,488 lookup + 221 recovery = 1,709 (quota left 8,252). Candidate order is data-driven: on the 2,448 known domains the full name slug matches 81%, the first word 18%; the country TLD 61%, .com/.cloud/.tech/.io ~7% each. A guess counts only if the vendor's name matches one of our names and the cities don't disagree.
- **Bug fixed:** pandas 3 stores an all-blank column as float and refuses text ("Invalid value 'x.de' for dtype 'float64'"); enrich casts target columns to `object` before writing.
- **Country + industry maps widened for future lists (9 Dec, Dash's request):**
  - Countries: `reference/countries.yaml` = all 249 ISO 3166-1 countries, English + official German names + alpha-2/alpha-3 codes, umlauts also spelled out (1,304 spellings, 0 conflicts). Generated once by `scripts/build_countries.py` from pycountry (Debian iso-codes); pycountry is not a pipeline dependency. Informal spellings (GER, UK, Suisse, Holland, Svizzera, ...) are hand-kept in `config.yaml: country_aliases`. `load_config()` merges both into `cfg["countries"]`.
  - Industries: `config.yaml: industry_groups` now has the 59 CSV labels, all 16 vendor labels (from the cache), LinkedIn labels and common German terms, each tagged with its source. LinkedIn's official V2 list (learn.microsoft.com) was too long to read whole: only the not-fit sectors and the deprecated V1 labels were read verbatim; other LinkedIn labels are marked `li?` (unverified). Unclear sectors (Telecommunications, Wholesale) are deliberately left unmapped → "unknown" → the vendor decides.
  - Matching is now forgiving (`clean.normalize_label`): case, "&"/"and"/"und", hyphens, slashes, umlauts are ignored. Real-file results unchanged.
- **Exclude pass 2 + merge (step 7, 9 Dec):** pass 2 checks only vendor values (vendor/moved domain and vendor name against customers/competitors; vendor country, size, industry against the ICP) and excludes **91 more** (too small 52, not-fit industry 33, too large 6) → **1,505 kept**. 1 of the 23 moved companies was excluded here. Merge: vendor → CSV (→ domain TLD for country) with `<field>_source`; the CSV value is copied to `<field>_csv` before it's replaced. Kept: 1,479 values from the vendor, 26 from the CSV (vendor didn't find them); 5 have unknown size (all vendor-not-found) → flag "size unknown – BDR to check" in score.
- **Trade-off seen:** "Nordcore Security UG" is excluded because the vendor says "Construction" though the name sounds like security. The rule (vendor wins) applies; the reason is visible in excluded.csv for review. An unmapped vendor label never excludes and never overrides a mapped CSV label.
- **Score (step 8, 9 Dec):** weights agreed with Dash (config `scoring`, an ASSUMPTION → README): tech +25 / tech-near +20, size known +10, each ICP signal +20 (funding ≤12 months, security hiring, automotive without TISAX), ISO 27001 −15, notes ±5 (hot lead, call back Q1, not interested 2024), source it-sa +3 / webinar +2. Security hiring = title contains a keyword from config (only 2 titles exist in snapshot 1; "Senior Backend Engineer" at 763 companies must not count). Real run: 1,505 ranked; A 16 / B 250 / C 1,239; signals: security hiring 138, no TISAX 128, funding 73; median score 35, rank 300 = 43. **Brandtwerk Software GmbH (the Task 2 call company) ranks #1** (93: all three signals, 85 staff). Brandtwerk Digital rank 870, BrandtWerk UG (has ISO 27001) rank 1,291. Vendor labels can contradict names ("BauWerk GmbH" = Automotive Supplier): the vendor wins, as agreed. `likely_need` from plain code (automotive no TISAX → "TISAX (likely AL2)", else no ISO → "ISO 27001").
- **Contacts (step 9, 9 Dec):** checked the real people endpoint first: list is under `data` (not `people`), paging via `next_page`; people are NOT sorted by seniority (Brandtwerk's CEO/CTO/Head of IT are on page 2), so it reads on until 3 usable persona matches. Full run: **325 accounts tried → 300 assigned, 25 no_contact (slot filled by the next account, last assigned = rank 325), 553 contacts** (1 per account: 107, 2: 133, 3: 60), 505 people calls (quota left 7,707), rerun 0 calls. Vendor uses 42 distinct titles; 0 unmapped. Emails: 428 verified, 101 catch_all, 24 unknown, 0 invalid; 28 without email, 77 without LinkedIn (blank). Brandtwerk Software → CEO, CTO, Head of IT (all verified). Rank 2 (Gründata Health) had no usable contact → backlog. Title matching uses whole words (`\b`), because "director" contains "cto". "Co-Founder & CTO" → exec (founder; personas.md lists Founder with CEO/MD). A CEO at a >100 company is not picked (personas.md's larger-company list has no CEO). ASSUMPTION: unknown size → small-company persona order. Phone column always blank (vendor has no phone field → README gap + next step).
- **Export + weekly upsert (step 10, 9 Dec):** SQLite tables `accounts` (key company_id) and `contacts` (key person_id) in `output/gtm.sqlite` hold the history; the CSVs are written from them. Column kinds: **state** (status, rank, score, reason, …) always replaced; **data** (name, domain, employees, email, …) new non-blank wins, a blank never erases; **keep-first** (assigned_week, bdr, day) set once; **BDR-owned** (bdr_status, bdr_notes) never written by the pipeline (ASSUMPTION: a CRM sync writes them back). Accounts assigned in an earlier week keep their BDR/day and only get their contacts refreshed; 300 NEW accounts are assigned each week; rerunning the same week gives the same list. A contact that was active but isn't picked at a re-checked company → inactive with a reason (never deleted); companies whose people call failed are left as they were. BDR/day: rank order, round-robin over BDR 1–3, day 1 = best 75. Real run (2026-W50): accounts.csv 1,505 (300 assigned, 25 per BDR per day), contacts.csv 553, excluded.csv 1,197; rerun: 0 calls and byte-identical CSVs. Brandtwerk Software's contacts = Michael Brandt (CEO), Jana Kessler (CTO), Tobias Wendt (Head of IT), the people in the Task 2 transcript. Weekly test uses made-up week-1/week-2 rows (old CEO leaves, new CEO, size change, BDR edits, failed refresh, blank value); a real snapshot-2 run needs the vendor restarted with DATANEST_SNAPSHOT=2.
- **Trade-off (README):** "a blank never erases" also means a value the vendor truly removed (e.g. funding dropped) stays until a new value arrives; state fields (score, signals, reason) are always recomputed, so ranking is never stale.
- **AI layer (step 11, 9 Dec):** built `common/llm.py`, `gtm/ai_fill.py`, `gtm/ai_research.py`, `gtm/ai_reasons.py`; off by default, `--ai` / `--ai-limit N`. Model `claude-opus-5-5` at effort `low` (config `ai.model`; Haiku 5.5 is ~40× cheaper if quality holds). Batches of 10 companies per request, 4 requests in parallel, SDK retries (4) for 429/5xx/timeouts, every answer cached in SQLite by hash of (model, prompt, company data) the moment it arrives, cost cap $5 per run, cost logged. Structured output via `beta.messages.parse` + pydantic; server-side refusal fallback on. Web research can't use structured output (citations clash, 400), so it asks for JSON in plain text and pydantic validates it. Differences from the plan above: web findings are display-only (not scored) to keep the score fully plain-code; industry answers are cached per company (name + labels), not per label. Kit data: 26 companies need the domain fallback, 0 need industry classification. With `--ai` off: 0 changes to the first 31 CSV columns (checked by diff). New packages: anthropic 2.18.0, pydantic 2.14.4. 5 mocked tests (321 total).
- **First real AI run (9 Dec, `--ai --ai-limit 20`):** cost $0.114 (domains $0.042, talking points $0.072); rerun 0 Claude calls, 0 vendor calls. 1 of 20 domains found + vendor-verified (Falkware Solutions GmbH → falkware.com, Linz; Claude's confidence only 0.15 but the vendor name+city match is what counts). The talking-point check first dropped 7 of ~47 bullets, all false alarms: "OEM" (generic automotive term → added to `ai.allowed_terms`), "IT-Leiter" (hyphen split bug, fixed), "Suppliers" (plural, now accepted). Bug found + fixed: merge relabelled every vendor-confirmed guessed domain as "vendor", so the 118 plain-code recoveries never showed the "domain guessed" flag; merge now keeps `derived+vendor_verified` / `ai+vendor_verified`. Credits: the first try failed with "credit balance too low" (400); the client now logs Claude's message and stops the AI layer on a billing error instead of retrying every batch.
- **Bug found by the snapshot-2 run + fixed (9 Dec): same company twice.** Dedupe ran only before enrich, so a recovered or moved domain could land on a domain another row already had: 8 pairs (16 accounts), Klarline GmbH assigned twice (two BDRs, same 2 contacts). Fix: `dedupe.run(df, cfg, stage="vendor")` after enrich/ai_fill merges kept rows with the same vendor_id. Survivor = the row with its own CSV domain (not moved, not guessed), so its company_id stays stable; notes, sources, names and CSV rows move into it; the others are excluded "duplicate of acc_… (same vendor company)" (never deleted). Week 1 now: 1,497 accounts (was 1,505), 1,205 excluded, 0 shared vendor ids. ASSUMPTION/edge: if a later week creates such a duplicate after both were already exported, the retired id becomes "excluded" in the history; its contacts are not auto-moved (rare: needs a new move onto an existing domain).
- **Snapshot-2 test (9 Dec), interview prep. Not in the README because the setting is only in the vendor's code, not the kit docs.** Committed data = week 1. The vendor's `DATANEST_SNAPSHOT=2` serves "next week" data: some sizes change and some CEOs leave. Test: week 1 (2026-W50), then 3 BDR notes added by hand, then week 2 (2026-W51) with `--refresh`.
  | Check | Result |
  |---|---|
  | Duplicates | 0 company IDs, 0 people, 0 accounts sharing a vendor company (1,497 accounts both weeks) |
  | Changed sizes | 23 employee counts updated (e.g. KlarFlow AG 123 → 162) |
  | Departed CEO | AxioWorks AG: old CEO `inactive` with a reason, not deleted. New CEO added as contact #1 |
  | Earlier assignments | 300 / 300 week-1 accounts kept their week, BDR and day |
  | BDR fields | all 3 test notes kept |
  | New work | 300 new accounts assigned for 2026-W51 (600 total), 1,099 contacts |
  | Vendor calls | 2,819 fresh calls (`--refresh`), within the 10,000/day quota |
  The committed CSVs are the week-1 state.
- **Robustness fixes (9 Dec, predicted live-demo bugs):** (1) a same-week rerun after a change (e.g. BDR capacity) kept the old BDR/day (keep-first applied within the week); now this week's assignment is cleared and recomputed, only EARLIER weeks' assignments are kept, and contacts.csv lists only contacts of assigned accounts. (2) `--limit N` wrote into the real history and CSVs; now it writes to `output/limit_run/` with a throwaway history (cache still shared). (3) vendor API not running: each company waited ~30 s of retries → hours; now the client stops after 3 companies in a row fail completely, with a hint to check /v1/health.
- **Kit lives in `data/`**, not edited. Our pinned `requirements.txt` is in the root; the kit's file uses `>=` and covers only the kit.
- **"Next week's file"** ([BRIEF.md:35](BRIEF.md)) is a new raw CSV run through the same single command. The vendor's `DATANEST_SNAPSHOT=2` (found only in `app.py`, not documented) also changes vendor data. Test the weekly upsert with both a made-up week-2 CSV and snapshot 2.
- **Merge rule:** a blank or lower-trust value never overwrites a good one. The vendor beats the CSV; record `<field>_source`.
- **Kit vs CLAUDE.md mismatches found on 8 Dec:** BRIEF.md and data/ were missing (fixed); DATANEST_SNAPSHOT only in `app.py`; kit requirements not pinned; logo URLs hardcode port 8000.
- **Industry groups (config.yaml):** labels the ICP doesn't name are assumptions, marked `# assumption` in the config: IT Consulting = tech (IT services); E-Commerce/Online Shop = retail; Logistik/Logistics/Transport and Pflege = not fit; Fahrzeugbau, Elektrotechnik, Semiconductors = tech-near. Blank → unknown, and the vendor's industry decides.
- **Unique domains = 2,462, not 2,474.** Fixing comma typos (`holzpoint,de`) reveals 12 more duplicate pairs (246 repeated domains, not 234). Checked samples: same name and city.
- **AI tools:** Claude Code (main), GitHub Copilot as a fallback when Claude credits run out. Same rules for both via `.github/copilot-instructions.md`.

## Planned: "unmapped values" review loop (agreed 8 Dec, NOT built yet)

**Goal:** when plain code meets a value it doesn't know, Claude suggests a mapping, a human approves it, and the rule goes into `config.yaml`. AI never changes data or ranking by itself.

**When to build:** part A with the pipeline CLI; part B after Task 1 works end to end (or when the Claude API is set up for Task 2). Must not delay core steps or Task 2.

**Where it applies** (each is "code returned unknown, but the raw value was not blank"):

| Kind | Detected in | Suggestion must be one of | Approved into `config.yaml` |
|---|---|---|---|
| country | `normalize_country` returns None | ISO code | `countries` |
| industry | `industry_group` returns `unknown` (CSV and vendor values) | tech / tech_near / not_fit | `industry_groups` |
| employees | `parse_employees` hits an unknown format | min and max numbers found in the text | new pattern needs code + test |
| job title | persona matching (step 7) | a persona from `personas.md` / not_a_contact | title map |

Blank values and blank-like ones ("-", "n/a", "unknown") are never sent.

**Part A (plain code, free):**
- `collect_unmapped(df, cfg)`: one entry per DISTINCT (kind, raw value) with row count and example source rows.
- Write `output/review_mappings.csv`: `kind, raw_value, row_count, example_rows, suggestion, confidence, reason, model, input_tokens, output_tokens, est_cost, status` (status = pending). Log a WARNING with the count.

**Part B (Claude API):**
- Only the distinct raw values are sent (no personal data, no company records), batched in one call per kind.
- Strict JSON, validated; a suggestion outside the allowed list is discarded.
- Cached in SQLite by (kind, normalized raw value): a rerun makes 0 calls.
- Cheapest suitable model (check current models and prices at build time); model name, max values per run and cost limit in `config.yaml`. Log tokens and estimated cost per run.
- No key, API error or limit reached: pipeline continues, values stay pending, logged.

**Review:** a person copies approved lines into `config.yaml` (no automatic edits). Until then the value stays "unknown", so it can't exclude or rank a company.

**Tests:** distinct values collected once; blanks skipped; invalid suggestion discarded; second run makes 0 LLM calls (mock); API failure doesn't stop the run.

## Planned for step 11 (AI layer): Claude classifies industries the code can't (agreed 9 Dec)

- **Trigger (plain code decides):** a kept company whose industry group is still "unknown" after the vendor label AND the CSV label (`industry_group()` found no match in `config.yaml`, or both labels are blank).
- **Input to Claude:** only the distinct unmapped label(s) + the company name (no personal data). One call per distinct label, cached in SQLite by label, so a rerun costs 0 calls.
- **Output:** strict JSON `{group: tech|tech_near|not_fit|unknown, confidence: 0-1, reason}`, validated; anything outside the allowed groups is discarded.
- **Use:** stored in `industry_group_ai`, `industry_group_ai_confidence`, `industry_source = "ai"`; never overwrites a code or vendor value. Scoring uses it only above `ai.min_confidence`, the account is flagged "AI-assisted", and an AI "not_fit" never excludes on its own (flag for review instead).
- **Learning loop:** each new label + suggestion also goes to `output/review_mappings.csv`; a person copies approved ones into `config.yaml: industry_groups`, so next time plain code handles it with 0 AI calls.
- **Real-data check (9 Dec):** 0 of the 1,596 kept companies need it today (the vendor's 16 labels and all CSV labels are mapped). It matters for future lists with new labels.

## Planned for step 11 (AI layer): Claude web research for signals (decided 9 Dec, Dash)

**Why:** the tool must adapt to real lists, not only the fictional kit. On real data, public sources often show certifications and signals the vendor lacks. On kit data it will find nothing verifiable and leave the columns blank: that's expected and fine.

- **Off by default** (`ai.web_research: false`, `--ai`); runs only for the top accounts (this week's 300), cached in SQLite by company + question, cost cap per run in `config.yaml`.
- **What it looks for:** certifications they already hold (ISO 27001, TISAX + level, SOC 2), security/compliance roles or job ads, recent funding, an audit deadline or customer requirement mentioned publicly. Then "likely next need" is derived by plain code from those facts.
- **Where it may look (trust order, in config):** the company's own domain (trust/security/imprint pages), official registries (ENX TISAX results list, certification bodies' ISO 27001 databases), the company's own job postings, press releases.
- **Identity check (plain code, required):** a finding counts only if the source is on the company's own domain, or a registry entry whose name + city (or domain) matches ours. Anything else is dropped. This is what stops a "real AutoData" from leaking into a fictional "AutoData GmbH".
- **Output per finding:** `value`, `source_url`, `checked_at`, `confidence` (0–1), `evidence_quote` (the sentence it's based on), stored in `web_*` columns, strict JSON validated with pydantic.
- **Rules:** never overwrites a vendor or CSV value; never excludes on its own; used in the score only above `ai.min_confidence`; the account is flagged "web – verify"; the reason text names the source ("ISO 27001 per company website, checked 9 Dec").
- **Still banned:** estimating a value with no source (employee counts, certifications "probably held"). A web finding is allowed because it carries a URL and a quote; a guess isn't.
- **Domains (optional):** the same web step may propose a domain for the 26 companies with no domain found; it is used only after a vendor `/lookup` name match, like every other guess.
- **Tests:** mocked Claude/web responses only: finding on own domain accepted; lookalike company on another domain rejected; low confidence ignored in score; never overwrites vendor; cached rerun = 0 calls; switched off = identical output.
- **Meanwhile in step 8 (plain code):** `likely_need` from existing data (automotive + no TISAX → "TISAX AL2"; tech + no ISO 27001 → "ISO 27001"; has ISO 27001 → "lower priority"). Web findings will feed the same function later.
- **CLAUDE.md updated (9 Dec):** checked BRIEF.md and every kit README first: nothing forbids web research. Two kit rules shape it: "don't use real personal data" → company facts only, no person names stored; "don't pay for any tool" → web search is billed per search, so it stays off by default (question for Secfix, CLAUDE.md open question 4). Estimates with no source stay banned; web-found domains still need a vendor name match.

## Build next (README), not building now

- **Claude web research for missing company data** when CSV and vendor have nothing: value + source URL + confidence + "needs review", labelled in the priority reason, never used to exclude without a human check, cached with a cost cap. Skipped now: the kit's companies are fictional (a search would find nothing or the wrong real company), and depth beats breadth.

## Pipeline order and step 5 notes

- Order: clean -> dedupe -> exclude customers/competitors -> enrich -> merge (vendor wins, CSV fallback) -> ICP rules (country, size, industry) on the best value -> score. A CSV size or industry alone never excludes before enrichment.
- Run `industry_group` on the vendor's `industry` too. `Automotive Supplier` (seen for Brandtwerk) is not in `config.yaml` yet and would give `unknown`; collect all vendor labels and add them.
