# Secfix GTM Engineer take-home

- **Task 1:** the Monday account and contact list for the BDRs.
- **Task 2:** a follow-up tool for AEs. Call transcript + company → a checked, ready-to-send email and a one-pager PDF, approved by the AE.
- **Task 3:** the launch to the AEs (a Slack message and a Loom).

All data is fictional (starter kit in `data/`). No secrets are in the repo: keys live in `.env`, which is git-ignored.

## Quick start

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium   # once per machine: renders and measures the one-pager
cp .env.example .env          # set DATANEST_API_KEY (any dn_test_… value) and ANTHROPIC_API_KEY (Task 2)

# Terminal 2: the vendor API (starter kit)
cd data && uvicorn enrichment_api.app:app --port 8000     # check: http://localhost:8000/v1/health
```

Python 3.13 (3.15 is too new for some packages).

**Which key is needed when:**
- Task 1 needs only `DATANEST_API_KEY`. `ANTHROPIC_API_KEY` is needed only with `--ai`.
- Task 2 needs both.

**The first run on a new machine:** the cache (`output/gtm.sqlite`) is not in the repo. So the first Task 1 run needs the vendor API running, makes about 2,200 vendor calls and takes about 10 minutes. After that, a rerun makes 0 calls.

Task 2 uses the Task 1 data when it's there. Without it, Task 2 looks the company up at the vendor instead.

## Task 1: Monday account and contact list

**One command:**

```bash
python -m gtm.accounts --input data/companies.csv
```

| Option | What it does |
|---|---|
| `--limit 50` | only the first 50 CSV rows (quick test) |
| `--refresh` | ask the vendor again, ignoring the 7-day cache |
| `--week 2026-W51` | run as a given ISO week (weekly upsert test) |
| `--ai` / `--ai-limit 20` | turn on the optional Claude layer, capped at N companies per task |

The committed CSVs were made with `python -m gtm.accounts --input data/companies.csv --ai --ai-limit 20`. Rerunning that command gives identical files.

The plain command gives the same list with no AI values or talking points. One backlog account differs: Falkware Solutions, whose website only the AI found.

**Monday morning, for a BDR:**
1. Open `accounts.csv` and filter `status = assigned`, `bdr = <your number 1–3>` and `day = 1`. That gives 25 accounts, best first (`rank`).
2. Each row says why the account fits (`reason`, `signals`) and what to check first (`flags`, e.g. "size unknown – BDR to check" or a CSV note like "call back Q1").
3. The people to contact are in `contacts.csv`, filtered the same way (`bdr`, `day`), in work order (`contact_rank`). Each has an email with `email_status` and a LinkedIn URL.
4. Write your progress in `bdr_status` and `bdr_notes`. The pipeline never overwrites them.

**Next week's file:** run the same command on the new CSV (`--input data/<new file>.csv`). Cached vendor answers older than 7 days are fetched again automatically; add `--refresh` to fetch everything again.
- The 300 new accounts get assigned. This week's accounts keep their BDR and day.
- Changed vendor data is updated, and a company already in the list is updated, never added twice.
- A contact who left becomes `inactive` with a reason, never deleted. New people are added.

**Outputs** (committed, in `output/`):

| File | Rows | What |
|---|---|---|
| `accounts.csv` | 1,497 | every ICP-fit company, ranked: 300 `assigned` (BDR 1–3, day 1–4), 25 `no_contact`, 1,172 `backlog`. Includes the plain-words `reason`, `signals`, `likely_need`, `flags`, and a `<field>_source` for each value |
| `contacts.csv` | 553 | 1–3 persona contacts per assigned account, in work order: email, email status, LinkedIn URL, `phone` (always blank, see Known gaps) |
| `excluded.csv` | 1,205 | every excluded company with its reason (customer, possible customer – review, competitor, outside DACH, size, industry, duplicate of another account) |
| `run_<time>.log` | – | API calls per stage, cache hits, quota left, unmapped values (git-ignored) |

The history lives in `output/gtm.sqlite`, which is git-ignored. It holds the vendor cache plus the account and contact tables. The CSVs are written from it.

**Results of the real run:**
- 2,978 rows → 2,702 companies. Brandtwerk's 5 rows → 3 companies.
- Two exclusion passes and a second dedupe after enrich leave 1,497 ICP fits, ranked A 16 / B 250 / C 1,231.
- Brandtwerk Software GmbH, the Task 2 call company, ranks #1. Its contacts are the CEO, CTO and Head of IT, the same people as in the call transcript.
- The run used 2,214 vendor calls out of 10,000/day. A rerun makes **0 calls** and writes byte-identical CSVs.

## Task 2: follow-up email and one-pager for AEs

**One command (the AE's screen):**

```bash
streamlit run followup/app.py      # opens http://localhost:8501
```

**What the AE does:**
1. Paste or upload the transcript, and type the company's website (or search the Task 1 list by name). Click **Create draft**.
2. If the call didn't say something the tool needs (the call date, who the AE was, the recipients' emails, the framework), a short form asks for just that, pre-filled with what was found.
3. Review: the email is on the left, the one-pager on the right, and the checks are shown as green, yellow or red badges.
   - Anything open is highlighted as `[AE to confirm: …]`. The AE answers it, or clicks **Keep as question**: then it appears for the customer in the kit's style ("Price range for your scope (Lena)").
   - **Check again** re-runs every check on the edits. **Regenerate** writes a fresh draft.
4. **Approve** is blocked while a check is red or a marker is open, unless the AE writes an override note. Then the files are ready to download and send.

**The same from the command line** (tests, scripts and the submitted output):

```bash
python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de
#   --approve [--override "note"]    approve (blocked by red checks or open markers unless a note is given)
#   --call-date, --ae, --language, --framework, --today    fill in what the call doesn't say
#   --regenerate N                   a fresh draft
```

Exit codes: 0 = draft or approved, 1 = a problem (e.g. the transcript is unusable), 2 = the AE form is needed.

**If something goes wrong:**

| The app says | What to do |
|---|---|
| "The tool can't reach Claude: the Claude key is missing or empty" | Set `ANTHROPIC_API_KEY` in `.env`, then restart the app (Ctrl+C, then `streamlit run followup/app.py`) |
| "Something went wrong … send this log file" | Click **Create draft** again. If it happens again, send the named file from `output/followup_logs/` to the tool's owner |
| **Approve** stays blocked | Look for the red badges and the highlighted `[AE to confirm: …]` markers. Fix or answer them and click **Check again**, or write an override note |
| The company isn't found | Check that the vendor API is running (`http://localhost:8000/v1/health`) and that the website is spelled right (any form works: `https://www.x.de/`, `x.de`, or an attendee's email) |

**Outputs:** the submitted, approved version is in **`output/brandtwerk-software/approved/`**:
- `email.txt` (To, Subject, body) and `email.eml` (HTML + plain text, PDF attached, opens in any mail app);
- `onepager.pdf`, plus `onepager.json` and `onepager_preview.png`;
- `next_step.ics` (the demo on Thu 12 March, 10:00);
- `approval.json` (when, which AE, any override).

The folder above it holds the latest draft. A rerun or Regenerate rewrites only the draft, never `approved/`.

**The Brandtwerk result:**
- To Jana and Tobias (everyone from Brandtwerk on the call; not the CEO), signed by Lena, 103 words, with all 5 parts.
- TISAX AL2 by end of June, the demo on Thursday, 12 March, 10:00, and Lena's 3 promises (Jira, price range, automotive reference call). In the one-pager they are open questions, as in the kit examples.
- Nothing internal: no budget, no €45k quote, no revenue share, no CertiFlow.
- One page in the kit design, with the vendor's logo. After review: 19 checks, 17 green and 2 yellow reminders ("the page is full", "check every promise is answered"). Nothing red, no open markers, approved without an override.
- Claude cost for a new call: about $0.25 (reading $0.14, writing $0.09, leak review $0.01). A rerun: $0, 0 vendor calls.

## Architecture

### Task 1

```mermaid
flowchart TD
    CSV[data/companies.csv] --> clean[clean<br/>country, domain, size, industry]
    clean --> dedupe[dedupe<br/>domain or name+city, twin domains]
    dedupe --> ex1[exclude pass 1: CSV<br/>customers, competitors, non-DACH, pre-filter]
    ex1 --> enrich[enrich<br/>/lookup, moved once, domain recovery]
    enrich -. --ai .-> aifill[ai_fill<br/>AI domains vendor-verified, AI industry]
    enrich --> ex2
    aifill -.-> ex2[exclude pass 2: vendor<br/>vendor/moved domain + name, ICP]
    ex2 --> merge[merge<br/>vendor wins, CSV fallback, field_source]
    merge --> score[score<br/>points, plain-words reason, rank]
    score --> contacts[contacts<br/>people for top accounts, title → persona, 1-3 each]
    contacts -. --ai .-> aiweb[ai_research<br/>web signals, off by default]
    contacts -. --ai .-> aitp[ai_reasons<br/>talking points, checked by code]
    contacts --> export
    aiweb -.-> export
    aitp -.-> export[export<br/>weekly upsert, 3 CSVs]
    API[(DataNest API)] <--> client[common/api_client<br/>4 req/s, retries, quota guard]
    client <--> cache[(SQLite<br/>cache + history)]
    enrich --- client
    contacts --- client
    export --- cache
```

- **One file per step** in `gtm/`, each with one `run(df, cfg)` entry point. `gtm/accounts.py` lists the steps top to bottom.
- **Shared code** lives in `common/`: config, logging, API client, SQLite, Claude helper.
- **Every rule and number** is in `config.yaml`: ICP, industry map, scoring weights, signals, personas and title rules, BDR capacity, API limits, AI settings.
- `docs/MODULES.md` has a map of every module. `docs/GUIDE.md` explains how they connect and how the database works, in plain words.

### Task 2

```mermaid
flowchart TD
    T[transcript<br/>any format: kit, Name:, VTT/SRT, Speaker 1, paragraphs] --> norm[transcript<br/>normalize → numbered turns T01, T02 …]
    C[company website or name] --> comp[company<br/>Task 1 DB or /lookup, people, logo<br/>customer-safe fields only]
    norm --> ext[extract · Claude call 1<br/>facts with a quote for each, dates, internal items]
    ext --> fld[fields<br/>transcript → our data → AE → marker]
    comp --> fld
    fld -- required field missing --> form[AE form]
    form --> fld
    fld --> dts[dates<br/>verify Claude's dates, kit formats, timeline frame]
    dts --> wr[write · Claude call 2<br/>prose only; code builds the kit layout and markers]
    PB[playbook.yaml<br/>phases, integrations, labels EN/DE] --> wr
    wr --> chk[checks<br/>16 code checks + optional Claude leak review<br/>+ layout and 1-page checks in render = 19]
    chk --> rnd[render<br/>kit template → PDF, layout + 1-page check,<br/>.txt / .eml / .ics]
    rnd -- page too full --> wr
    rnd --> rev[review in the app<br/>edit, Check again, Keep as question]
    rev --> chk
    rev --> appr[Approve<br/>blocked by red checks or open markers<br/>unless an override note]
    ext --- cache[(SQLite cache<br/>Claude + vendor answers)]
    wr --- cache
    comp --- cache
```

- **One file per step** in `followup/`, each with a `run(...)`. `followup/pipeline.py` runs them in order. The app and the CLI call the same three functions: `run` (new draft), `recheck` (after edits) and `approve`.
- **Claude writes; code decides.** Claude reads the call and writes the prose. Code checks every answer against the transcript, builds the exact kit layout, and runs every gate.
- **Secfix content** (framework phases, supported integrations, labels in English and German, length limits) is in `playbook.yaml`, so sales can change it without touching code.

### Where an LLM is used, and where plain code is used instead

**Task 1**

| Part | How | Why |
|---|---|---|
| Cleaning, dedupe, exclusions, scoring, reason text, persona mapping, upsert | **Plain code** | It must be exact, repeatable, testable and free. The same input always gives the same ranking and reason |
| Domains no rule could find (26 on the kit) | **Claude (optional)**, then a vendor `/lookup` name check | Claude guesses well, but only the vendor's confirmation makes a guess count |
| Industry labels no map knows (0 on the kit) | **Claude (optional)**, from the name and label only, with a confidence | Future lists bring new labels. The answer is used only at ≥ 0.7 confidence and never excludes |
| BDR talking points (300 assigned) | **Claude (optional)**, then a code check | Writing is the LLM's strength. Code drops any bullet with a number or name not in the account's data |
| Web signals: certifications, security jobs, funding | **Claude + web search (optional, off)** | Real lists only. Search is limited to the company's own site and trusted registries, an identity check runs in code, and the result is display-only. Billed per search, so it stays off until Secfix agrees |

**Claude settings** (`config.yaml: ai`):
- Model `claude-opus-5-5` at effort `low`.
- 10 companies per request, 4 requests in parallel. The SDK retries rate limits and server errors.
- Each answer is cached in SQLite the moment it arrives, so a rerun costs 0 calls and a crash wastes nothing.
- A cost cap of $5 per run. The log shows the cost.
- With `--ai` off on a fresh run, the output is the same except the AI columns stay blank and the 1 AI-found domain (Falkware Solutions) stays unfound. The committed CSVs come from `--ai --ai-limit 20`; rerunning that gives identical files at $0.
- Switching `--ai` off after an AI run never loses data: a stored vendor value is never replaced by a CSV fallback (see Weekly upsert).

**Task 2**

| Part | How | Why |
|---|---|---|
| Turning any transcript format into numbered turns | **Plain code** | It's a shape problem. Numbered turns let every fact point to the place it came from |
| Reading the call: header, attendees, goals, pains, stack, deadline, next step, promises, internal items, date phrases → real dates | **Claude** (call 1, Opus 5.5, effort high) | Calls come in any format and in English or German. A code parser for every date phrase ("nächsten Donnerstag", "KW 14", "end of Q3") would be large and fragile |
| Checking what Claude read | **Plain code** | Each fact must quote the transcript (found in the cited turn). Each date must match its own words (weekday, day number, after the call). Names must be in the text. Claude's word is never trusted on its own |
| Filling gaps (transcript → our data → AE → marker) | **Plain code** | Never guess: a missing fact is asked for or marked, never invented |
| Writing the email and one-pager prose | **Claude** (call 2), with the kit example in the call's language as the style reference | Writing is the LLM's strength. Claude gets only a facts JSON built by code: the internal items, Task 1 notes and funding never reach it |
| Layout: subject, greeting, headings, both date formats, markers, sign-off, the one-pager JSON | **Plain code** | The kit format is fixed text. Code gets it right every time; asking Claude would make it a thing to check instead of a guarantee |
| The 16 checks (words, parts, recipients, numbers, leaks, frameworks, tools, people, promises, dates, language, timeline, one page) | **Plain code** | The gate must be exact and free |
| Reworded leaks ("a big share of their business") | **Claude (optional), warning only** | Code can't catch a rewording. The review can only warn; the code checks stay the gate |

## Decisions and trade-offs

### Task 1

- **Dedupe key:** clean domain, else normalized name + city, never name alone.
  - 2,978 rows → 2,702 companies.
  - Merged rows keep the best value per field (an exact headcount beats a range) and list every source row.
  - 29 missing domains come from a "twin" row with the same name and city.
- **Customers and competitors:** excluded on a domain match, or on a name match where either side has no domain.
  - A name match with a *different* domain (AutoData `autodata.tech` vs customer `autodata.com`) is excluded as "possible customer – review". Contacting a customer is worse than losing one lead.
  - The check runs again on the vendor's domain, the `moved` domain and the vendor name. A recovered domain can turn out to be a customer.
- **Vendor wins over the CSV**, with the CSV as fallback. Each value records its `<field>_source`, and the old CSV value is kept in `<field>_csv`.
  - Trade-off: "Nordcore Security UG" is excluded because the vendor says Construction. The reason is visible in `excluded.csv`.
- **Pre-filter before any API call:** clearly not-fit CSV industries and sizes are skipped. This saves ~600 lookups.
  - Trade-off: the vendor might have corrected a wrong CSV value. Switch it off with `prefilter.csv_industry_size`.
- **Domain recovery:** 144 companies had no domain. Candidates come from the LinkedIn slug, the name and the first word, combined with the country TLD first, then .com/.io/.cloud/.tech.
  - At most 3 tries each, stopping at the first vendor name and city match.
  - 118 recovered with 221 calls.
- **Score:** each component is a config weight.
  - Tech +25 / tech-near +20, size known +10.
  - Each ICP signal +20: funding ≤ 12 months, hiring for security (security titles only; "Senior Backend Engineer" doesn't count), automotive without TISAX.
  - ISO 27001 already held −15. That means lower priority, not excluded (ICP.md).
  - CSV notes ±5 and are shown as flags, never treated as facts. "already has ISO?" is checked against the vendor's certifications.
  - The `reason` is built from the same components, so it always matches the score.
- **Contacts:** people are fetched only for the top accounts, page by page, stopping at 3 persona matches. That took 505 calls for 325 accounts.
  - Titles are normalized: gender tags removed, German feminine forms folded, umlauts handled.
  - Exclusion keywords are checked first ("Assistant to the CEO" is not the CEO), then personas from most to least specific (security before IT). Matching uses whole words ("director" doesn't contain "CTO").
  - All 42 vendor titles are mapped. Unknown titles are logged.
  - An account with no usable contact (25) goes to the backlog, and the next account takes its slot. The Monday list only holds accounts a BDR can start.
- **Second dedupe after enrich:** a recovered or moved domain can land on a domain another row already has. A test of next week's run found 8 such pairs, including Klarline GmbH assigned twice.
  - Rows that resolve to the same vendor company are merged.
  - The row with its own CSV domain survives, so its ID stays stable.
  - The other moves its notes, sources and CSV rows in, and is listed in `excluded.csv` as "duplicate of acc_…".
- **Weekly upsert:** SQLite tables keyed by `company_id` and `person_id`. Column types:
  - **State** columns (status, score, reason) are always recomputed.
  - **Data** columns: a new non-blank value wins, and a blank never erases. A vendor value is never replaced by a CSV fallback (when the vendor wasn't reached that week: API down, quota, or `--ai` off).
  - **Assignment** (week, BDR, day) is set once.
  - **BDR-owned** fields (`bdr_status`, `bdr_notes`) are never written by the pipeline.
  - Departed contacts become `inactive` with a reason and are never deleted. Each week assigns 300 *new* accounts.
  - Trade-off: a value the vendor truly removed stays until it's replaced.
- **API client:**
  - Calls spaced at ≤ 4/s, timeout 10 s.
  - Retries with backoff (1, 2, 4, 8 s) on 503, `rate_limited` and timeouts.
  - Stops on `quota_exceeded`, a 401, or quota < 300, then finishes from the cache.
  - Every final answer is cached for 7 days, 404s included. `--refresh` ignores the cache.
  - One bad company never stops the run.

### Task 2

- **One reading pass, then verified by code.** Claude reads the whole call once, as strict JSON validated with pydantic. Every fact carries a quote and a turn number, and code checks the quote is really there. The API's strict structured output rejected this schema ("compiled grammar is too large"), so the schema goes in the cached instructions and pydantic validates the answer. An invalid answer is never cached or used.
- **Internal items are extracted, not ignored.** Budget, the €45k quote, the revenue share and the CertiFlow opinion land in a separate `internal` list. The writer never sees them, and the leak check uses them, together with leak patterns in English and German, competitor and customer names from the kit CSVs, and the Task 1 CSV notes.
- **Code builds the layout.** A regression test feeds the kit examples' own facts and prose through our code and gets both kit emails back character for character (English and German) and the Kleefeld JSON key for key.
- **Markers.** Each promise to *check* something (price, integration, reference) becomes `[AE to confirm: …]` after the promise sentence and under open questions. The price range is always an open question unless it was settled, as in both kit examples. Approve is blocked while a marker is open. At review, a removed marker counts as answered: the check turns yellow, not red.
- **Only supported tools are named in the steps** (`playbook.yaml integrations`: Microsoft 365, Azure, Intune, Google Workspace, AWS, GitHub). A tool the customer asked about that isn't on the list (Jira) becomes a marker, never a claim.
- **Dates:** Claude turns phrases into dates, and code verifies them ("next Thursday … the 12th" said on Tue 3 March → 12 March; 5 March fails). A date that fails becomes a marker. Timeline months come from the AE's own words ("3–4 months from kickoff"). Without them, the playbook's typical duration is used and labelled as typical.
- **A call with no date** (common in Teams/Zoom exports): the AE gives the date in the form, and Claude reads the call once more with it, so "Friday the 13th" or "end of Q3" become real, verified dates. One extra reading call, only in that case.
- **One automatic rewrite** when the page overflows or a one-pager line is over its length limit, with the measured problem. Then the AE sees the result either way.
- **When sources disagree** (85 people in the call, "ca. 80" in the CSV), the transcript wins (newer, first-hand), and the app shows the other value to the AE.
- **One page is measured, not hoped for.** The kit's `render.py` runs unchanged. A headless browser fills the same template and measures every section against the footer. Too long → one automatic "shorten" rewrite with the measured problem, then the AE sees the result. The PDF must have exactly 1 page (pypdf).
- **The preview is a picture of the page,** not the PDF or its HTML. Chrome won't show a PDF inside the app's frame, and embedding the HTML would run Claude's text with access to the app.
- **The leak review is optional and never blocks:** if Claude can't be reached, it shows a yellow "didn't run" warning, and the code checks still decide.
- **Errors for AEs are plain** ("This transcript is too short to write a follow-up…"), never a stack trace. The details go to `output/followup_logs/`.
- **Left out:** sending the email (the AE sends it from their own mail app, using the `.eml`), web research on the company (the companies are fictional, and the brief allows only the call and our data), and long calls in several parts (see What to build next).

## Assumptions (questions for Secfix)

**Task 1**

1. Monday's list = the top 300 new accounts. The rest of the ranked base is the backlog.
2. CSV notes ("not interested 2024", …) lower or raise priority and show as flags. They never exclude.
3. Not-fit industries and sizes are excluded with a reason. Unknown size or industry stays until the vendor decides.
4. Unclear industries are mapped in `config.yaml` and marked `# assumption`: IT Consulting = tech; Logistics/Transport/E-Commerce = not fit; Fahrzeugbau/Elektrotechnik = tech-near.
5. Not personas (personas.md doesn't list them): CFO, COO, Datenschutzbeauftragter, security engineer, software engineer, product manager. A CEO at a company with more than 100 employees isn't picked. Unknown size uses the small-company order.
6. The 34 companies with no domain and no city get a row-based ID. It is not stable if the CSV order changes.
7. BDR-owned fields come back from the CRM through a sync that isn't built yet.
8. The optional web research uses a paid search tool, so it stays off by default because the kit says "don't pay for any tool". The trusted-registry list and the $10 per 1,000 searches price need checking.

**Task 2**

1. `[AE to confirm: …]` markers are resolved by the AE before sending (answered, or kept as an open question in the customer's wording). Approve is blocked until then, unless the AE overrides with a note.
2. Only promises to *check* something get a marker. A promise to *send* known material is a plain sentence plus a next-steps item, as in the Kleefeld example.
3. "Today" = the day after the call unless given (the brief: 4 March 2026).
4. The email goes to everyone from the customer's side who was on the call, not to people who weren't (Brandtwerk: Jana and Tobias, not the CEO). The main contact on the one-pager is the most senior attendee.
5. German emails use "Sie". "Herr/Frau <name>" only if the call itself uses that form; otherwise the full name plus a note to the AE. The tool never guesses a gender.
6. Vendor funding and open roles are our data, not something the customer told us, so they stay out of the email and one-pager. Task 1's score, reason and notes appear only in an AE-only panel.
7. Customer names from `customers.csv` are blocked in customer text. A reference customer is confirmed by the AE first, never named by the tool.
8. The TISAX and SOC 2 phases in `playbook.yaml` are written in the style of the kit's ISO 27001 examples. Secfix should confirm them.
9. AE emails aren't in the transcript, so `config.yaml followup.ae_directory` lists the AEs (fictional: Lena Vogt, Jonas Hartmann). An AE who isn't listed is picked in the form, from that list.
10. The app has no login. `approval.json` names the call's AE, not the person who clicked Approve.

## Known gaps

- **No phone numbers:** the vendor has no phone field. The `phone` column exists but is always blank. Email (with status) and LinkedIn cover the email and LinkedIn steps of the sequence. The call step needs phone enrichment (see What to build next).
- **Very long calls** (over 150,000 tokens, roughly 3+ hours) get a plain message instead of a draft. Reading them in parts is in What to build next.
- **A new AE** must be added to `config.yaml` once before they appear in the form.

## What breaks at 50,000 companies, and the fix

| Breaks | Why | Fix |
|---|---|---|
| Vendor quota | ~30,000 lookups vs 10,000/day | The quota guard and cache already let a run stop and resume. Next: a queue that spreads lookups over days, newest and best-fit first |
| Run time | 4 req/s → ~2 h of lookups. `iterrows` loops in Python | Acceptable for a weekly batch. Vectorize the hot loops, or run lookups with async workers within the rate limit |
| SQLite | One writer, local file | Fine for one pipeline. Shared CRM sync or several users → Postgres with the same upsert SQL |
| Customer/competitor matching | List size grows | Already dictionary lookups. Add an index for the name keys |
| Claude cost | Talking points for more accounts | Still only this week's 300. For bulk jobs, use the Message Batches API (50% cheaper, async) |
| Dedupe accuracy | More name variants and group companies | Add fuzzy name matching with a human review queue (never auto-merge on name alone) |
| Task 2 company search | The app searches the Task 1 table by name | Fine to ~100k rows in SQLite. Beyond that, a name index or the CRM's own search |
| Task 2 at many AEs | One local app, one SQLite file, no login | Host the app once (e.g. Streamlit on an internal server), Postgres for the cache, SSO, and an `approved_by` field |

Task 2 runs once per call, so the number of companies hardly affects it. Its cost grows with the number of calls (about $0.25 each).

## What to build next

**Task 1**

1. **Phone enrichment** from a second provider, only for assigned contacts, cached. *Impact:* unblocks the call step of the sequence.
2. **CRM sync** (HubSpot/Salesforce): push accounts and contacts, and pull `bdr_status`/`bdr_notes` back. *Impact:* BDRs work in the CRM, not CSVs. The upsert already protects their fields.
3. **Unmapped-values review loop:** unknown countries, industries and titles go to `review_mappings.csv` with a Claude suggestion, and a person approves each one into `config.yaml`. *Impact:* the rules learn from each new list, and repeats cost 0 AI calls.
4. **Web research on** (with Secfix's OK): sourced certifications and security hiring on real lists. *Impact:* better signals where the vendor is thin.
5. **Weekly schedule** (cron/CI) with `--refresh` for assigned accounts. *Impact:* the Monday list builds itself.

**Task 2**

1. **Straight from the meeting recorder:** a webhook or a Slack command (`/followup`) starts the draft the moment the recording ends, and the AE gets a link to the review. *Impact:* the follow-up goes out the same day, every time.
2. **Send from the tool and log it in the CRM** (Gmail/Outlook + HubSpot/Salesforce): Approve sends the email with the PDF and saves the call, the facts and the open points on the deal. *Impact:* no copy-paste, and every promise is tracked on the deal.
3. **Reference suggestions, AE-only:** customers from `customers.csv` with the same framework and industry, to answer "can you find a reference?". *Impact:* fewer open promises per call.
4. **Long calls in parts:** split at natural breaks, read each part, then merge the facts. *Impact:* works for workshops and multi-hour calls.
5. **Login and a "Someone else" AE option:** record who approved, and let a new AE use the tool without a config change. *Impact:* ready for the whole team.
6. **More transcript formats** (e.g. "Name | 00:12" exports) as test fixtures. Unknown formats already work as plain paragraphs.

## Tests

```bash
pytest -q        # 560 tests, about 50 s. No real vendor or Claude calls (fakes and mocks)
```

The tests cover:
- all 25 country spellings, every website and employee format, Brandtwerk → 3 companies, customer exclusion by name;
- the API client's 503/429/404/quota/moved handling, and a second run making 0 calls;
- the score and reason text, 42 real vendor titles → persona, the weekly upsert;
- the AI layer, mocked: batching and cache, the vendor check on AI domains, the confidence gate, the talking-point check, the web identity check.
- Task 2:
  - six transcript formats (kit, German, Teams VTT, Speaker 1/2/3 with timestamps, plain paragraphs, a minimal call with no deadline, next step or promises). Each was also run once with real Claude in the final check, and all end with only real open points marked;
  - the Brandtwerk golden case and a made-up German call (FeinCore: ISO 27001, German dates, "Frau Kroker", German budget and competitor bait);
  - the kit format regression (both kit emails rebuilt character for character);
  - each check with a passing and a failing case, and the one-page and layout checks;
  - a company not in Task 1 (falls back to lookup), a logo 404 (the name is shown), and a cached rerun making 0 calls;
  - the app itself, clicked through headlessly: approve blocked, then allowed with a note; keep as question; the AE form; a crash shows a plain message.

## Task 3: launch to the AEs

**Slack message:** 
New: call follow-ups in minutes, not half an hour.
Upload your call transcript + the company's website: you get a ready-to-send email + a personalised one-pager PDF.
Nothing is made up: every fact comes from the call or our data, and open points are marked for you to confirm before you approve.
Try it after your next first call: "http://followup.secfix.internal(attach_deployed_app)"
3-min how-to: https://www.loom.com/share/23934fd676b94c04b8333d61bd23fd1d
Questions? Reply in the thread

**Loom:** https://www.loom.com/share/23934fd676b94c04b8333d61bd23fd1d

## AI tools used

- **Claude Code** (Claude Opus 5.5) helped write the code, tests and docs, working one module at a time. 
- Every module was run on the real kit data and reviewed before committing.
- **GitHub Copilot** is the fallback editor assistant, following the same rules (`.github/copilot-instructions.md`).
- **Claude API** inside the Task 1 pipeline, optional, as described above (`common/llm.py`).
- **Claude API** inside Task 2: reading the call, writing the prose, and the optional leak review (`followup/extract.py`, `followup/write.py`, `followup/checks.py`).
