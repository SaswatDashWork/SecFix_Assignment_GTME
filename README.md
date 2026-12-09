# Secfix GTM Engineer take-home

Task 1 (account and contact base) is built. Task 2 (AE follow-up tool) and Task 3 (launch) are in progress. Their sections will be added here.

All data is fictional (starter kit in `data/`). No secrets are in the repo: keys live in `.env`, which is git-ignored.

## Quick start

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set DATANEST_API_KEY (any dn_test_… value)

# Terminal 2: the vendor API (starter kit)
cd data && uvicorn enrichment_api.app:app --port 8000     # check: http://localhost:8000/v1/health
```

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

## Architecture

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
- `docs/MODULES.md` has a map of every module.

### Where an LLM is used, and where plain code is used instead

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
- With `--ai` off, the output is identical. Its 5 columns stay blank.

## Decisions and trade-offs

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
- **Second dedupe after enrich:** a recovered or moved domain can land on a domain another row already has. The snapshot-2 test found 8 such pairs, including Klarline GmbH assigned twice.
  - Rows that resolve to the same vendor company are merged.
  - The row with its own CSV domain survives, so its ID stays stable.
  - The other moves its notes, sources and CSV rows in, and is listed in `excluded.csv` as "duplicate of acc_…".
- **Weekly upsert:** SQLite tables keyed by `company_id` and `person_id`. Column types:
  - **State** columns (status, score, reason) are always recomputed.
  - **Data** columns: a new non-blank value wins, and a blank never erases.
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

## Assumptions (questions for Secfix)

1. Monday's list = the top 300 new accounts. The rest of the ranked base is the backlog.
2. CSV notes ("not interested 2024", …) lower or raise priority and show as flags. They never exclude.
3. Not-fit industries and sizes are excluded with a reason. Unknown size or industry stays until the vendor decides.
4. Unclear industries are mapped in `config.yaml` and marked `# assumption`: IT Consulting = tech; Logistics/Transport/E-Commerce = not fit; Fahrzeugbau/Elektrotechnik = tech-near.
5. Not personas (personas.md doesn't list them): CFO, COO, Datenschutzbeauftragter, security engineer, software engineer, product manager. A CEO at a company with more than 100 employees isn't picked. Unknown size uses the small-company order.
6. The 34 companies with no domain and no city get a row-based ID. It is not stable if the CSV order changes.
7. BDR-owned fields come back from the CRM through a sync that isn't built yet.
8. The optional web research uses a paid search tool, so it stays off by default because the kit says "don't pay for any tool". The trusted-registry list and the $10 per 1,000 searches price need checking.

## Next week's run (tested against the vendor's snapshot 2)

The vendor's `DATANEST_SNAPSHOT=2` serves "next week" data: some sizes change and some CEOs leave. Test: week 1 (2026-W50), then 3 BDR notes added by hand, then week 2 (2026-W51) with `--refresh`.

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

## Known gaps

- **No phone numbers:** the vendor has no phone field. The `phone` column exists but is always blank. Email (with status) and LinkedIn cover the email and LinkedIn steps of the sequence. The call step needs phone enrichment (see What to build next).

## What breaks at 50,000 companies, and the fix

| Breaks | Why | Fix |
|---|---|---|
| Vendor quota | ~30,000 lookups vs 10,000/day | The quota guard and cache already let a run stop and resume. Next: a queue that spreads lookups over days, newest and best-fit first |
| Run time | 4 req/s → ~2 h of lookups. `iterrows` loops in Python | Acceptable for a weekly batch. Vectorize the hot loops, or run lookups with async workers within the rate limit |
| SQLite | One writer, local file | Fine for one pipeline. Shared CRM sync or several users → Postgres with the same upsert SQL |
| Customer/competitor matching | List size grows | Already dictionary lookups. Add an index for the name keys |
| Claude cost | Talking points for more accounts | Still only this week's 300. For bulk jobs, use the Message Batches API (50% cheaper, async) |
| Dedupe accuracy | More name variants and group companies | Add fuzzy name matching with a human review queue (never auto-merge on name alone) |

## What to build next

1. **Phone enrichment** from a second provider, only for assigned contacts, cached. *Impact:* unblocks the call step of the sequence.
2. **CRM sync** (HubSpot/Salesforce): push accounts and contacts, and pull `bdr_status`/`bdr_notes` back. *Impact:* BDRs work in the CRM, not CSVs. The upsert already protects their fields.
3. **Unmapped-values review loop:** unknown countries, industries and titles go to `review_mappings.csv` with a Claude suggestion, and a person approves each one into `config.yaml`. *Impact:* the rules learn from each new list, and repeats cost 0 AI calls.
4. **Web research on** (with Secfix's OK): sourced certifications and security hiring on real lists. *Impact:* better signals where the vendor is thin.
5. **Weekly schedule** (cron/CI) with `--refresh` for assigned accounts. *Impact:* the Monday list builds itself.

## Tests

```bash
pytest -q        # 324 tests, about 5 s. No real vendor or Claude calls (fakes and mocks)
```

The tests cover:
- all 25 country spellings, every website and employee format, Brandtwerk → 3 companies, customer exclusion by name;
- the API client's 503/429/404/quota/moved handling, and a second run making 0 calls;
- the score and reason text, 42 real vendor titles → persona, the weekly upsert;
- the AI layer, mocked: batching and cache, the vendor check on AI domains, the confidence gate, the talking-point check, the web identity check.

## AI tools used

- **Claude Code** (Claude Opus 5.5) helped write the code, tests and docs, working one module at a time under the rules in `CLAUDE.md`. Every module was run on the real kit data and reviewed before committing.
- **GitHub Copilot** is the fallback editor assistant, following the same rules (`.github/copilot-instructions.md`).
- **Claude API** inside the pipeline, optional, as described above (`common/llm.py`).
