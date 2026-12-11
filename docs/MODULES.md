# Project guide: outline and module maps

Dash's reference for explaining and changing the code. Updated after every module.
Rules and numbers come from CLAUDE.md and the kit in `data/`; decisions are in `NOTES.md`.

## Project outline (Task 1)

**Goal:** BDRs open one list on Monday and know whom to contact first (300 accounts a week = 3 BDRs × 25 × 4 days).

**One command:** `python -m gtm.accounts --input data/companies.csv` (`--limit N` for quick runs, `--refresh` to ignore the API cache, `--week 2026-W51` to simulate another week). Needs the vendor API running and `DATANEST_API_KEY` in `.env`.

| # | Step | File | Input → output | Status |
|---|---|---|---|---|
| 1 | clean | `gtm/clean.py` | raw CSV → one clean row per CSV line | done |
| 2 | dedupe (+ twin match) | `gtm/dedupe.py` | clean rows → one row per company | done (2,978 rows → 2,702 companies) |
| 3 | exclude pass 1 (no API) | `gtm/exclude.py` (`stage="csv"`) | customers, competitors, non-DACH, CSV pre-filter | done (1,106 excluded, 1,596 kept) |
| 4 | domain recovery + lookup | `gtm/enrich.py` | candidate domains, `/lookup`, follow `moved` once | done |
| 5 | exclude pass 2 (vendor data) | `gtm/exclude.py` (`stage="vendor"`) | vendor domain/name vs customers; vendor country/size/industry vs ICP | done (91 more excluded, 1,505 kept) |
| 6 | merge | `gtm/merge.py` | vendor wins, CSV fallback, `<field>_source` | done |
| 7 | score + reason | `gtm/score.py` | points + plain-words reason, ranked | done (1,505 ranked; Brandtwerk Software #1) |
| 8 | contacts | `gtm/contacts.py` | top N only: title → persona, 1–3 contacts; no contact → backlog | done (300 assigned, 553 contacts) |
| 9 | export + weekly upsert | `gtm/export.py` | `output/accounts.csv`, `contacts.csv`, `excluded.csv` | done (1,505 / 553 / 1,197 rows) |
| – | orchestrator | `gtm/accounts.py` | runs steps 1–9 in order | done (all steps) |
| – | shared code | `common/` | config, columns, logging, SQLite cache, API client | done |
| – | optional AI layer | `gtm/ai_fill.py`, `gtm/ai_reasons.py` | gap filling + talking points (off by default) | todo |

**Where data lives**

| What | Where | Written by |
|---|---|---|
| Kit inputs (never changed) | `data/` | nobody: read only |
| Rows between steps | in memory (pandas DataFrames passed from step to step) | each `run()` |
| Vendor + LLM responses (cache, so reruns make 0 calls) | `output/gtm.sqlite`, table `api_cache` (gitignored) | `common/db.py` |
| Accounts/contacts history for the weekly upsert | `output/gtm.sqlite`, tables `accounts` + `contacts` | `gtm/export.py` via `common/db.py` |
| Final lists | `output/*.csv` (committed) | `gtm/export.py` |
| Run log | `output/run_<date>.log` | `common/log.py` |

**Terms**
- **DataFrame:** a pandas table (rows × named columns) held in memory.
- **`run(df, cfg)`:** every step's single entry function: takes the table and the config, returns a new table.
- **Pure function:** takes values, returns values, touches no file or network, so it's easy to test.
- **Regex:** a text pattern, e.g. `(\d+)-(\d+)` matches "51-200".
- **SQLite:** a database in one file; built into Python (`sqlite3`), no server.
- **Cache:** a saved copy of an answer, so the same question isn't paid for twice.
- **Backoff:** waiting longer after each failed try (1, 2, 4, 8 s) so a struggling server can recover.
- **Mock / fake:** a stand-in for the real API in tests, playing back prepared answers.

---

## Module maps

### `gtm/clean.py`: step 1, clean

**What:** turns every messy cell of `companies.csv` into a clean value. One output row per CSV line; nothing dropped or merged; raw text kept beside the clean value.
**Where:** `data/companies.csv → clean → dedupe`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `normalize_country` | country text, `cfg["countries"]` | ISO code / None | any spelling → `DE`, `AT`, … (`"Germany "` → `DE`) | `run` |
| `clean_domain` | Website text | bare domain / None | strip protocol, `www.`, path, email part; `,` → `.` | `run` |
| `parse_linkedin_slug` | Website text | slug / None | `…/company/holzwareanalytics/` → `holzwareanalytics` | `run` → domain recovery |
| `country_from_tld` | domain | DE/AT/CH / None | country from `.de/.at/.ch` | merge |
| `parse_employees` | Employees text | (min, max) | ranges, `ca. N`, `N Mitarbeiter`; warns on a new format | `run` |
| `name_key` | name, `legal_forms` | matching key | strip legal form, umlauts → ae/oe/ue, punctuation → space | `run`, exclude |
| `normalize_label` | industry label | simplified label | lowercase, umlauts → ae/oe/ue, drops "&"/"and"/"und", punctuation → space | `industry_group` |
| `industry_group` | label, `industry_groups` | tech / tech_near / not_fit / unknown | config lookup after `normalize_label` on both sides | `run`, dedupe, merge |
| `read_companies` | path | raw DataFrame | read CSV, every cell as text | `accounts.py` |
| `run` | raw df, cfg | clean df | applies all of the above to every row | `accounts.py` |

**Data flow:** `read_companies → run → (normalize_country, clean_domain, parse_linkedin_slug, parse_employees, name_key, industry_group per row)`

**Non-obvious lines**
- `re.split(r"[/?#:]", value)[0]`: cut at the first `/ ? # :`, so path, query and port go in one step.
- `linkedin\.com/company/([^/?#]+)`: capture everything after `company/` up to the next `/`. All 116 LinkedIn values share this shape (checked with `cut | grep | sort | uniq -c`).
- `dtype="Int64"`: pandas' whole-number type that allows blanks; plain `int` can't hold "unknown".
- `keep_default_na=False` in `read_companies`: keeps "n/a" as the text "n/a" instead of a pandas missing value, so `parse_employees` sees exactly what the file says.

**Country and industry maps (for future lists)**
- `cfg["countries"]` = `reference/countries.yaml` (all 249 ISO countries in English + German + codes, generated by `scripts/build_countries.py`, 1,304 spellings) + `config.yaml: country_aliases` (hand-made: GER, UK, Suisse, Holland, …). Merged in `common/config.py: load_config()`.
- `industry_groups`: CSV (59), vendor (16), LinkedIn and German labels, each tagged with its source; unclear sectors deliberately left out (→ unknown → vendor decides).
- `normalize_label("IT Services & Consulting") == normalize_label("IT Services and Consulting")`: small spelling differences don't break matching.

**Live changes:** new country spelling → `config.yaml: country_aliases` · new industry label → `industry_groups` · new legal form → `legal_forms` · new employee format → `parse_employees()` + a test.

**Tests:** `tests/test_config.py`: English/German/alias country names, all 249 ISO codes, all 16 vendor labels, no label in two groups, normalization, future-list labels. `tests/test_clean.py`: every country spelling, every employee format, every website shape, LinkedIn slugs, real-file checks (2,978 rows, 116 LinkedIn rows, Brandtwerk → 3 domains).

### `gtm/accounts.py` + `common/log.py`: orchestrator and logging

**What:** `accounts.py` is the one command for Task 1. It reads the CSV, runs each step's `run()` in order and logs what happened. `log.py` sends every log message to the terminal and to a new `output/run_<timestamp>.log`.
**Where:** the top of the pipeline; it calls every step.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `parse_args` | option list or None | `.input`, `.limit` | reads `--input` and `--limit` | `main` |
| `main` | options, output folder | final DataFrame | logging → config → read CSV → limit → steps in order | terminal, tests |
| `setup_logging` | output folder | log file path | terminal + file logging, one file per run | `main` |

**Data flow:** `parse_args → setup_logging → load_config → read_companies → head(limit) → clean.run → (later steps)`

**Non-obvious lines**
- `if __name__ == "__main__": main()`: runs only when started from the terminal (`python -m gtm.accounts`), not when a test imports the file.
- `basicConfig(..., force=True)`: replaces any earlier logging setup, so tests that run `main()` twice don't stack handlers.
- `main(argv=None, output_dir=...)`: tests pass their own options and a temporary folder, so they never write into the real `output/`.
- Every module logs with `log = logging.getLogger(__name__)`; the name shows in each line, so you can see which step wrote it.

**Live changes:** add/reorder a step → the step lines in `main()` · new option (e.g. `--refresh`, `--ai`) → `parse_args()` · log detail → `level` in `setup_logging`.

**Tests:** `tests/test_accounts.py`: `--limit 5` gives 5 rows; a run writes a log with "clean: 5 rows" and "Run finished".

### `gtm/dedupe.py`: step 2, dedupe

**What:** merges CSV rows of the same company into one row, keeps the best value per field, and lists every source line. Before merging, a row without a domain borrows one from its "twin" (same name + city).
**Where:** `clean → dedupe → exclude (csv)`
**Result on the real file:** 2,978 rows → 2,702 companies; 276 merged from 2+ rows; 29 domains from twins.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `is_blank` | any value | bool | None, NaN, `<NA>` or "" → True | helpers |
| `best_value` | column of one company's rows | first non-blank value | picks the winner after sorting | `merge_rows` |
| `join_distinct` | column, separator | joined text | keeps every distinct note/source/raw value | `merge_rows` |
| `fill_twin_domains` | clean df | df + `domain_source` | copies a domain from a same name+city row (only if exactly one domain) | `run` |
| `dedupe_key` | domain, name_key, city, row | key text | `domain:…` → `name:…\|city` → `row:N` | `run` |
| `company_id` | key | `acc_` + 10 hex | stable ID from the key (same key → same ID every week) | `run` |
| `merge_rows` | one company's rows, cfg | dict | exact headcount first; best value per field; join notes/sources; `source_rows`; `all_name_keys` (every name spelling, for exclusion) | `run` |
| `run` | clean df, cfg | one row per company | twin fill → key → group → merge | `accounts.py` |

**Data flow:** `fill_twin_domains → dedupe_key → groupby(key) → merge_rows (best_value, join_distinct, company_id) → one table`

**Non-obvious lines**
- `df.groupby(C.DEDUPE_KEY, sort=False)`: splits the table into one mini-table per key; `sort=False` keeps CSV order, so the output is the same every run.
- `exact.sort_values(ascending=False, kind="stable")`: puts rows with an exact headcount ("114") before ranges ("51-200"); "stable" keeps CSV order among equals.
- `dict.fromkeys(...)`: removes repeats but keeps first-seen order (a `set` would shuffle).
- `hashlib.sha1(key)…[:10]`: a fingerprint of the key. Same text in → same ID out, which is what lets next week's file update a company instead of adding it again.

**Rules and assumptions**
- RULE: never merge on the name alone. No domain and no city → the row stays on its own (34 rows).
- Twin match needs a city on both sides and exactly one domain for that name+city (15 pairs are ambiguous, e.g. alpenpoint Nürnberg).
- CLAUDE.md expected 31 twins; the real count is 29 because the other 2 would need a name-only match.

**Live changes:** which value wins → `merge_rows()` · what counts as the same company → `dedupe_key()` · keep more fields joined → `JOINED_COLUMNS`.

**Tests:** `tests/test_dedupe.py`: Brandtwerk 5 → 3; unique domains and IDs; all 2,978 lines traceable in `source_rows`; best-value merge (city, exact count, notes); twin fill; ambiguous twin not filled; never merge on name alone; stable ID.

**Stage "vendor" (added 9 Dec, after enrich):** `merge_same_vendor(df)` merges kept rows that resolved to the same `vendor_id` (a recovered or moved domain landed on another row's domain). `survivor_order(rows)` keeps the row with its own CSV domain first (not moved → real domain → CSV order), so its `company_id` is stable; the others fold their notes, sources, `all_name_keys`, `source_rows` into it and are excluded as "duplicate of acc_… (same vendor company)". Test: `test_same_vendor_company_is_merged_after_enrich`.

### `gtm/exclude.py`: steps 3 and 5, exclude

**What:** marks companies we must not contact (customers, competitors) or that aren't ICP (outside DACH, not-fit industry, size outside 10–500). Nothing is deleted: each excluded company keeps a plain-words `exclude_reason` and the `exclude_stage`; later steps skip them; export writes them to `excluded.csv`.
**Where:** `dedupe → exclude (csv) → enrich → exclude (vendor, step 7 of the plan) → merge`
**Result on the real file:** stage csv: 2,702 → 1,106 excluded, 1,596 kept (1,452 with a domain to look up, 144 without). Stage vendor: 91 more excluded (too small 52, not-fit industry 33, too large 6) → 1,505 kept.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `load_never_contact` | cfg (`exclusions`) | list of {kind, name, name_key, domain} | reads customers.csv + competitors.csv, cleaned like our rows | `run` |
| `match_never_contact` | domain, all name keys, entries | reason / None | domain match → name match (one side blank) → "possible … – review" (both have different domains) | `csv_reason` |
| `csv_reason` | one company, entries, cfg | reason / None | never-contact → country → (pre-filter) industry → size; first reason wins | `run` |
| `vendor_reason` | one enriched company, entries, cfg | reason / None | vendor/moved domain + vendor name vs never-contact; vendor country, industry, size vs ICP | `run` |
| `run` | companies, cfg, stage | same rows + `exclude_reason`, `exclude_stage` | applies `csv_reason` (stage csv) or `vendor_reason` (stage vendor) to rows not excluded yet; logs this stage's counts | `accounts.py` |

**Data flow:** `load_never_contact → for each kept company: csv_reason (match_never_contact → country → industry → size) → exclude_reason`

**Non-obvious lines**
- `df[todo].apply(lambda row: csv_reason(...), axis=1)`: runs the function once per row (`axis=1` = rows, not columns).
- `if pd.notna(high) and high < cfg["icp"]["employees_min"]`: "too small" only if even the top of the range is below 10, so "1-10" stays for the vendor to decide.
- `str.split(" \\(").str[0].value_counts()`: groups reasons by their first words for the log ("outside DACH (NL)" → "outside DACH").
- A kept company's reason is `NaN` (pandas' "missing"), not `None`; test with `pd.isna(...)`.

**Rules and assumptions**
- RULE (ICP.md): never contact customers/competitors; outside DACH, other industries, <10 or >500 are not a fit.
- ASSUMPTION (open question 5): same name, different domain → "possible customer – review" (30 companies). Contacting a customer is worse than losing a lead.
- Unknown country, industry or size are kept: the vendor decides in pass 2.
- Pre-filter trade-off: the vendor might have corrected a wrong CSV industry/size; switch off with `prefilter.csv_industry_size: false`.

**Live changes:** ICP size → `config.yaml: icp` · pre-filter → `prefilter.csv_industry_size` · new never-contact list → `exclusions` · reason wording → `csv_reason()` / `match_never_contact()`.

**Tests:** `tests/test_exclude.py`: every never-contact case (domain, name with a blank side, possible-customer review, different name kept, empty name); every ICP rule and its "unknown stays" twin; pre-filter off; real traps (CertiFlow comma domain, AutoData, BrandtTec short name, Autodata Handel kept); nothing deleted.

### `common/api_client.py` + `common/db.py`: vendor API client and cache

**What:** every vendor call goes through `fetch_json()`. It answers from the SQLite cache when it can; otherwise it calls the API at ≤4/s, retries temporary failures, stops on quota problems, caches final answers (200/400/404) and counts calls per stage. One bad answer returns `(None, None)` and a log warning; the run continues.
**Where:** used by enrich (lookups, domain recovery) and contacts (people). `make_client()` is created once per run in `accounts.py`.
**Checked on the real API:** 6 lookups → 6 calls; the same 6 again → 0 calls, 6 from cache.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `db.connect` | file path | connection | opens/creates `gtm.sqlite` and the `api_cache` table | `make_client` |
| `db.load_cached` | conn, key, max age | (status, body) / None | cached answer if younger than the max age | `fetch_json` |
| `db.save_cached` | conn, key, status, body | – | upsert one answer, commit at once | `fetch_json` |
| `make_client` | cfg, refresh | client dict | reads the key from `.env`, sets up session, cache, counters | `accounts.py` |
| `wait_for_rate_limit` | client | – | sleeps so calls are ≥ 1/rate apart | `fetch_json` |
| `error_code` | response | e.g. "quota_exceeded" | reads `detail.error` from the vendor's error body | `fetch_json` |
| `stop` | client, why | – | blocks further calls, logs the reason once | `fetch_json` |
| `fetch_json` | client, path, params, stage | (status, body) / (None, None) | cache → quota guard → call with retries → cache | enrich, contacts |
| `log_summary` | client | – | logs calls + cache hits per stage and quota left | `accounts.py` |

**Data flow:** `fetch_json: cache hit? → return │ stopped? → (None, None) │ loop: wait_for_rate_limit → GET → quota header → 429 quota_exceeded: stop │ 429 rate_limited: wait Retry-After, retry │ 5xx/timeout: backoff, retry │ 401: stop │ 200/400/404: save_cached → low quota? stop → return`

**Non-obvious lines**
- `INSERT … ON CONFLICT(cache_key) DO UPDATE SET …`: an "upsert". Insert a new row, or overwrite the existing row with that key (after `--refresh` or expiry) instead of failing.
- `WHERE cache_key = ?`: `?` placeholders let SQLite insert values safely; never build SQL by gluing strings.
- `backoff_seconds * 2 ** attempt`: 1, 2, 4, 8 s, doubling after each failure.
- `urlencode(sorted(params.items()))`: the cache key is the same whatever order the params were given in.
- `quota_exceeded` → `return` without retrying (no `Retry-After`; retrying would only waste time). `rate_limited` → `continue` after waiting `Retry-After`.
- Failures are not cached, so the next run tries those companies again.

**Rules and assumptions**
- RULE (README): Bearer auth; 5/s (we use 4); 10k/day; 503s and slow answers expected.
- Stop below 300 remaining calls (`min_quota_remaining`) to keep room for next week's run.
- A 401 (bad key) stops all calls at once instead of failing 1,600 times.
- Client = dict + functions, not a class (CLAUDE.md rule).

**Live changes:** rate limit → `config.yaml: api.rate_per_second` · retries → `api.max_retries`, `api.backoff_seconds` · quota margin → `api.min_quota_remaining` · cache lifetime → `api.cache_max_age_days` · ignore cache → `make_client(cfg, refresh=True)` (later `--refresh`).

**Tests:** `tests/test_api_client.py` (fake session, no real calls, no real sleeping): second call from cache; 404 cached; 503 retried with 1 s, 2 s waits; `rate_limited` waits `Retry-After`; `quota_exceeded` stops with no retry and no later calls; give up after max retries and don't cache; timeout retried; low quota stops but keeps the answer; refresh ignores the cache; cache expiry; missing key → clear error.

### `gtm/enrich.py`: step 4, lookup + domain recovery

**What:** asks the vendor about every company still kept after exclude (csv). With a domain: `/lookup`, following "moved" once. Without one: tries up to 3 guessed domains and keeps the first whose vendor company has the same name (and city). Vendor values go into `vendor_*` columns; merge decides later which value wins.
**Where:** `exclude (csv) → enrich → exclude (vendor) → merge`
**Checked on the real API:** `--limit 50` twice → 28 calls, then 0. Full run: 1,596 kept → 1,570 found, 26 no domain found; 118 of 144 missing domains recovered; 23 moved; 61 random 503s all retried; 1,709 calls (quota left 8,252).

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `lookup_domain` | client, domain, stage | (status, company, moved_to) | `/lookup`; on "moved" asks once more for the new domain | `run`, `recover_domain` |
| `candidate_domains` | company row, cfg | ≤3 domains | stems (LinkedIn slug, name slug, first word) × country TLD, then × `.com .io .cloud .tech` | `recover_domain` |
| `is_same_company` | vendor company, our row, legal forms | bool | vendor name matches one of our names, cities don't disagree | `recover_domain` |
| `recover_domain` | client, row, cfg | (domain, status, company, moved_to) | tries candidates in order, stops at the first verified one | `run` |
| `vendor_columns` | vendor company / None | dict of `vendor_*` | flattens the answer; lists → "; "-joined text | `run` |
| `run` | companies, cfg, client | + `lookup_status`, `moved_to`, `vendor_*` | loops over kept companies; logs progress every 100 | `accounts.py` |

**Data flow:** `run → for each kept company: domain? lookup_domain : recover_domain (candidate_domains → lookup_domain → is_same_company) → vendor_columns → columns joined back by row index`

**Non-obvious lines**
- `if status == 200 and body["status"] == "moved"`: "moved" is a *successful* HTTP 200 answer with `new_domain`, not an error; we ask once more, never twice (`moved_again`).
- `candidates = [stem.country_tld …] + [stem.tld for tld for stem]`: order measured on the 2,448 known domains: name slug 81%, first word 18%; country TLD 61%, others ~7% each. So the 3 tries are: full name + country TLD → first word + country TLD → full name + `.com`.
- `df[column].astype(object)`: a column holding only blanks is stored as numbers; pandas 3 refuses to write text into it. `object` = any value allowed.
- `pd.DataFrame.from_dict(results, orient="index")`: turns {row index: {column: value}} into a table, so results go back onto the right rows.

**Rules and assumptions**
- RULE: follow `moved` once and record the new domain (`moved_to`).
- RULE: a guessed domain counts only after the vendor confirms the same company (name, plus city if both known). `domain_source = "derived+vendor_verified"`.
- RULE: excluded companies are not looked up (saves calls).
- No web search: the kit companies are fictional, so a search would find nothing or a wrong real company.

**Live changes:** guesses per company → `config.yaml: domain_recovery.max_tries` · endings tried → `domain_recovery.tlds` · "same company" rule → `is_same_company()` · vendor fields kept → `vendor_columns()` · ignore cache → `--refresh`.

**Tests:** `tests/test_enrich.py` (fake vendor): ok; moved followed once; moved twice not followed; failed / invalid_domain / not_found; candidate order for slug, other slug, AT, unknown country, one-word names; first verified match wins; another company with that domain rejected; same name in another city rejected; max 3 tries; excluded rows make no call; vendor columns filled; recovered domain recorded. `tests/test_accounts.py` fakes the vendor too.

### `gtm/merge.py`: step 6, merge

**What:** picks one final value per field: vendor first, CSV as fallback, and records the source. Before a field is overwritten, its CSV value is copied to `<field>_csv`, so nothing is lost.
**Where:** `exclude (vendor) → merge → score`
**Result (kept companies):** 1,479 values from the vendor, 26 from the CSV (vendor didn't find them); 5 with unknown size.

| Field | Order of preference | Source column |
|---|---|---|
| company_name | vendor name → CSV name | `name_source` |
| domain | moved_to → vendor domain → CSV/twin/derived domain | `domain_source` |
| country_code | vendor → CSV → domain ending (.de/.at/.ch) → "unknown" | `country_source` |
| city | vendor → CSV | `city_source` |
| employees_min/max | vendor exact count → CSV number or range → unknown | `employees_source` |
| industry + industry_group | vendor label if mapped → CSV label if mapped → whichever label exists, group "unknown" | `industry_source` |

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `first_known` | (value, source) pairs | (value, source) | first non-blank pair, else (None, "unknown") | `merge_row` |
| `merge_row` | one company, cfg | dict of final values + sources | applies the table above | `run` |
| `run` | companies, cfg | same rows, final values | copies `<field>_csv`, writes final values, logs sources | `accounts.py` |

**Data flow:** `run → copy MERGED_FIELDS to <field>_csv → merge_row per company (first_known …) → overwrite working columns → log sources`

**Non-obvious lines**
- `first_known((row[C.MOVED_TO], "vendor (moved)"), (row[C.VENDOR_DOMAIN], "vendor"), …)`: the order of the pairs *is* the rule; to change which source wins, reorder them.
- `df[f"{column}_csv"] = df[column]` before overwriting: the "never delete data silently" rule, applied to every merged field.
- `industry_group(row[C.VENDOR_INDUSTRY], …) != "unknown"`: an unmapped vendor label doesn't override a mapped CSV label.

**Rules and assumptions**
- RULE (open question 3): the vendor wins; the CSV is the fallback; the source is recorded.
- RULE (traps): blank country → vendor → TLD → "unknown" (kept; flagged in score).
- Trade-off: the vendor can disagree with the name (Nordcore Security UG → vendor "Construction" → excluded in pass 2); the reason is visible in excluded.csv.

**Live changes:** which source wins → order of candidates in `merge_row()` · add a merged field → `merge_row()` + `MERGED_FIELDS` in `common/columns.py`.

**Tests:** `tests/test_merge.py`: vendor wins with sources; CSV fills when the vendor has nothing; country order (vendor, TLD, unknown); moved domain; unmapped vendor label falls back to CSV; nothing mapped keeps the label as unknown; CSV copies kept. `tests/test_exclude.py` (vendor stage): PL, Construction, unmapped label not excluded, too small/large, 10 and 500 kept, moved to a competitor, recovered domain = customer, vendor name = customer, not-found skipped, first reason kept.

### `gtm/score.py`: step 7, score + reason + rank

**What:** gives every kept company points from `config.yaml: scoring`, a plain-words `reason`, BDR `flags`, a `likely_need`, an A/B/C `priority` and a `rank` (1 = contact first). Excluded companies get no score or rank. No API calls: the signals come from vendor fields enrich already saved.
**Where:** `merge → score → contacts`
**Real run:** 1,505 ranked; A 16 / B 250 / C 1,239; median 35, rank 300 = 43. Brandtwerk Software GmbH ranks #1 (93).

**The scoring (weights in `config.yaml`, agreed 9 Dec, an assumption for the README)**

| Component | Points | Where the data comes from |
|---|---|---|
| Industry tech / tech-near | +25 / +20 | final `industry_group` (merge) |
| Size known (10–500) | +10 | final `employees_min` (vendor or CSV) |
| Funding ≤ 12 months | +20 | vendor `last_funding.months_ago` |
| Security hiring | +20 | vendor `open_roles`, title contains a `security_role_keywords` word |
| Automotive without TISAX | +20 | final `industry` contains an `automotive_keywords` word; "TISAX" not in vendor `certifications` |
| Has ISO 27001 | −15 | vendor `certifications` |
| Notes: hot lead (old) / call back Q1 / not interested 2024 | +5 / +5 / −5 | CSV `notes` |
| Source: Messe it-sa 2025 / Webinar | +3 / +2 | CSV `source` |
| Priority | A ≥ 70, B ≥ 50, else C | `scoring.priority_bands` |

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `split_list` | "; "-joined cell | list | "ISO 27001; TISAX" → 2 items | `find_signals` |
| `matches_any` | text, keywords | bool | case-insensitive "contains any" | `find_signals` |
| `find_signals` | one company, cfg | facts dict | funding, security roles, automotive, TISAX, ISO, notes, sources, size | `score_company` |
| `signal_names` | facts | list | the ICP signals that fired, fixed order | `score_points`, `score_company` |
| `score_points` | facts, cfg | (score, detail) | adds up weights; detail like "tech +25; funding +20" | `score_company` |
| `describe_size` / `describe_money` | facts / euros | text | "85 staff", "51-200 staff (CSV)" / "€6.0M", "€750k" | `build_reason` |
| `build_reason` | facts | text | the BDR's one-line reason, fixed order | `score_company` |
| `build_flags` | facts | text | notes, "already has ISO?" vs vendor, size unknown, not found, domain guessed | `score_company` |
| `likely_need` | facts | text | TISAX (likely AL2) / ISO 27001 / check renewal | `score_company` |
| `priority` | score, bands | A/B/C | score bands from config | `score_company` |
| `score_company` | one company, cfg | dict | all of the above for one company | `run` |
| `run` | companies, cfg | sorted table + score columns | scores kept companies, ranks with tie-breaks, joins back | `accounts.py` |

**Data flow:** `run → score_company per kept company (find_signals → score_points, signal_names, build_reason, build_flags, likely_need, priority) → sort + rank → join onto all rows`

**Non-obvious lines**
- `matches_any(r, settings["security_role_keywords"])`: a substring check, so "IT Security Manager (m/w/d)" and "Informationssicherheitsbeauftragter" both count, "Senior Backend Engineer" doesn't.
- `f"{label} {points:+d}"`: `+d` prints the sign, so the detail reads "+20" and "-15".
- `sort_values([SCORE, SIGNAL_COUNT, "_funding_months", COMPANY_ID], ascending=[False, False, True, True])`: score high → low, then more signals, then more recent funding, then ID, so the order is identical on every run.
- `df.join(scored)`: adds the score columns by row index; excluded rows get blanks.

**Rules and assumptions**
- RULE (ICP.md): the three signals; ISO 27001 = lower priority, never excluded.
- RULE (CLAUDE.md): only security titles count; notes are flags (never facts); "already has ISO?" is checked against the vendor; the reason is deterministic.
- ASSUMPTION: all weights; TISAX AL2 as the usual level for suppliers.
- The vendor's industry wins even when the name suggests otherwise ("BauWerk GmbH" = Automotive Supplier).

**Live changes:** add a scoring signal → `config.yaml: scoring.signals` + `find_signals()` + `signal_names()` + `build_reason()` · change a weight or band → `config.yaml: scoring` · funding window / keywords → `config.yaml: signals`.

**Tests:** `tests/test_score.py`: base company; all three signals with exact reason; each signal edge (12 vs 13 months, backend role, German security title, German automotive label, has TISAX); ISO lowers not excludes; notes nudge + flag; "already has ISO?" vs vendor; source nudge; unknown size + CSV range; deterministic reason; rank order with tie-breaks and excluded rows unranked.

### `gtm/contacts.py`: step 8, contacts

**What:** walks down the ranked list from rank 1 and, for each account, reads the vendor's people page by page, maps each title to a persona, drops unusable people, and picks the best 1–3. No usable contact → `no_contact` and the next account takes the slot. Stops when capacity (3 × 25 × 4 = 300) is filled, or after `people.max_accounts` tries.
**Where:** `score → contacts → export`. Returns two tables: accounts (+ `account_status`, `contact_count`) and contacts (one row per person).
**Real run:** 325 tried → 300 assigned, 25 no_contact, rest backlog; 553 contacts; 505 calls; rerun 0 calls. Brandtwerk Software → CEO, CTO, Head of IT.

**Title → persona (`config.yaml: title_rules`)**
1. `normalize_title`: lowercase, remove "(m/w/d)", `& / - ,` → spaces, umlauts → ae/oe/ue, German feminine → masculine ("Geschäftsführerin" → "geschaeftsfuehrer").
2. `exclude` first: "Assistant to the CEO" and "Working Student IT" contain persona words, so exclusions must win.
3. Personas top to bottom, most specific first: `security` before `it` ("IT Security Manager" contains "IT Manager").
4. `not_personas` (CFO, COO, engineers, Datenschutzbeauftragter, …) → "not_persona".
5. Anything else → "unmapped", logged as a WARNING with counts so a rule can be added.
Matching is **whole words** (`\b`): "cto" must not match "director".

**Which persona order (personas.md, `config.yaml: people`)**: ≤100 employees → exec, tech, it. Larger → security, it, tech, quality. Within that: email verified > catch_all/unknown > no email (LinkedIn only), then most recently verified.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `normalize_title` | title | normalized text | the cleaning in step 1 above | `map_title` |
| `has_keyword` | title, keywords | bool | whole-word match | `map_title` |
| `map_title` | title, rules | persona / excluded / not_persona / unmapped | steps 2–5 above | `usable_contacts`, tests |
| `persona_order` | employees, cfg | persona list | ≤100 vs larger | `pick_contacts` |
| `usable_contacts` | people, cfg, Counter | usable people + persona | drops left, invalid email, non-personas, no email+no LinkedIn; counts unmapped | `fetch_contacts` |
| `pick_contacts` | usable, employees, cfg | ≤3 people | sorts by persona order, email, recency | `fetch_contacts` |
| `fetch_contacts` | client, vendor_id, … | contacts / None | page by page until 3 matches or last page; None = API problem | `run` |
| `contact_row` | person, company_id, rank | dict | one contact-table row; `phone` always blank | `run` |
| `capacity` | cfg | int | bdrs × accounts_per_day × days | `run` |
| `run` | ranked companies, cfg, client | (accounts, contacts) | fills the slots; no_contact → next account | `accounts.py` |

**Data flow:** `run → for each ranked account until 300 assigned: fetch_contacts (fetch page → usable_contacts (map_title) → pick_contacts → next page?) → assigned / no_contact → contact_row`

**Non-obvious lines**
- `re.search(rf"\b{re.escape(keyword)}\b", title)`: `\b` = word boundary; `re.escape` makes characters like "." literal.
- `re.sub(r"\(\s*[mwfd](\s*/\s*[mwfd])*\s*\)", " ", value)`: removes "(m/w/d)", "(w/m/d)", "(f/m/d)".
- `(r"erin\b", "er")`: "leiterin" → "leiter", only at the end of a word.
- `while page and len(pick_contacts(...)) < max_contacts`: keep reading pages until there are 3 good matches; `next_page` is None on the last page.
- `if chosen is None: continue`: an API problem leaves the account in the backlog (not cached, retried next run) instead of wrongly calling it "no contact".

**Rules and assumptions**
- RULE (personas.md): 1–3 contacts, persona order by size, not useful: assistants, students, interns, sales, marketing, HR, people who left.
- RULE (CLAUDE.md): exclusions first; drop invalid emails; verified > catch_all/unknown, then recency; people calls only for this week's accounts; unmapped titles logged.
- RULE (brief): phone column blank (the vendor has none) → README gap + next step.
- ASSUMPTION: CFO, COO, Datenschutzbeauftragter, engineers, product, ops are not personas; "Co-Founder & CTO" → exec; unknown size → small-company order.

**Live changes:** BDR capacity → `config.yaml: capacity` · add a persona title → `config.yaml: title_rules.personas` (and the expected persona in `tests/fixtures/vendor_titles.yaml`) · persona order / size cut → `config.yaml: people`.

**Tests:** `tests/test_contacts.py`: normalization; ~30 titles incl. traps (assistant to the CEO, working student IT, director ≠ CTO); dropping left/invalid/unreachable/non-personas; pick order for small and large companies; reading past page 1; no-contact account replaced by the next; API failure → backlog. `tests/test_contacts_titles.py`: all 42 real vendor titles (table in `tests/fixtures/vendor_titles.yaml`) + a check that the local cache has no title missing from that table.

### `gtm/export.py` (+ `common/db.py` upsert helpers): step 9, export + weekly upsert

**What:** gives this week's new accounts a BDR and a day, upserts accounts and contacts into SQLite (the history), marks departed contacts inactive, and writes `accounts.csv`, `contacts.csv`, `excluded.csv` from the database.
**Where:** `contacts → export` (last step). `accounts.py` first calls `load_assigned_before()` so `contacts.run()` knows which accounts are from earlier weeks.
**Real run (2026-W50):** 1,505 accounts (300 assigned: 25 per BDR per day), 553 contacts, 1,197 excluded; rerun → 0 calls, identical CSVs.

**How the weekly update treats each column**

| Kind | Columns | Next week |
|---|---|---|
| state | status, rank, priority, score, reason, signals, likely_need, flags, contact_count, exclude_reason; contact status/rank | always replaced |
| data | company_name, domain, country, city, employees, industry, sources, …; contact name, title, email, … | new non-blank value wins; a blank never erases |
| keep-first | assigned_week, bdr, day | set once, never changed |
| BDR-owned | bdr_status, bdr_notes (accounts); bdr_notes (contacts) | never written by the pipeline |

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `db.ensure_table` | conn, table, key, columns | – | creates the table; adds columns a newer version introduced | `run` |
| `db.upsert_rows` | conn, table, key, rows, state, keep-first | – | one `INSERT … ON CONFLICT DO UPDATE` per row with the rules above | `run` |
| `db.table_exists` | conn, table | bool | checks `sqlite_master` | `load_assigned_before` |
| `describe_employees` | min, max | "85" / "51-200" | one CRM cell | `account_rows` |
| `assign_bdr_and_day` | accounts, cfg, week, earlier ids | + assigned_week, bdr, day | rank order, round-robin over BDRs, 75 per day | `run` |
| `to_python` | value | value | pandas blanks → None, numpy numbers → int/float (SQLite can't store numpy types) | row builders |
| `account_rows` / `contact_rows` | table, week | list of dicts | CRM column names; excluded → status "excluded"; contacts → "active" | `run` |
| `mark_inactive` | conn, checked ids, picked ids, week | count | active contacts at re-checked companies that weren't picked → inactive + reason | `run` |
| `load_assigned_before` | conn, week | set of ids | accounts assigned in an EARLIER week | `accounts.py` |
| `write_csvs` | conn, output dir | – | three CSVs from the DB, BDR work order, whole numbers | `run` |
| `run` | accounts, contacts, cfg, conn, week, out, earlier ids | – | assign → upsert → inactive → CSVs | `accounts.py` |

**Data flow:** `load_assigned_before → (contacts.run) → assign_bdr_and_day → account_rows / contact_rows → ensure_table → upsert_rows → mark_inactive → write_csvs`

**Non-obvious lines**
- `COALESCE(excluded."x", accounts."x")`: in an upsert, SQLite calls the incoming row `excluded` (nothing to do with our exclude step). `COALESCE` returns the first non-blank, so a blank never overwrites. For keep-first columns the order is flipped: the old value wins.
- `assigned_week < ?`: weeks are text like "2026-W50"; zero-padding ("W09") makes text order = time order. Only EARLIER weeks count, so rerunning a week is idempotent.
- `slot % bdrs + 1` / `slot // (bdrs * per_day) + 1`: BDR 1, 2, 3, 1, …; day 1 for the first 75 slots, day 2 for the next 75.
- `CREATE TEMP TABLE checked / picked`: holds the id lists so the `UPDATE … WHERE company_id IN (SELECT …) AND person_id NOT IN (SELECT …)` stays short.
- `.astype("Int64")` before writing CSVs: blanks would otherwise turn 1 into 1.0.

**Rules and assumptions**
- RULE (brief): one row per company, stable `company_id`; next week adds/updates without duplicates or overwriting good data; outputs committed.
- RULE (CLAUDE.md): departed contacts inactive, not deleted; BDR-edited fields kept; phone column present and empty.
- ASSUMPTION: BDR-owned fields + a CRM sync that writes them back; 300 NEW accounts each week; a blank never erases (trade-off: a value the vendor removed stays until replaced).

**Live changes:** CRM column names/order → `ACCOUNT_COLUMNS` / `CONTACT_COLUMNS` · BDR-owned fields → `BDR_FIELDS` · BDR/day split → `assign_bdr_and_day()` · capacity → `config.yaml: capacity`.

**Tests:** `tests/test_export.py` (temp DB, made-up rows): week 1 → BDR edits → week 2 with a size change, old CEO gone + new CEO, a failed refresh, a newly assigned account, a blank domain: no duplicates; size updated; blank doesn't erase; BDR fields and assignment kept; departed contact inactive with reason; new CEO active; un-checked company untouched; earlier-week ids; excluded.csv; phone column blank; same-week rerun identical; BDR/day split.

### `common/llm.py` + `gtm/ai_fill.py` + `gtm/ai_research.py` + `gtm/ai_reasons.py`: step 11, optional Claude layer

**What:** only with `--ai`. Fills gaps plain code and the vendor left (domains, industries), adds sourced web signals (off by default) and BDR talking points. With it off, the output is identical (the 5 AI columns stay blank).
`enrich → ai_fill → exclude (vendor) → merge → score → contacts → ai_research → ai_reasons → export`

**Terms**
- **Batching:** one request carries `ai.batch_size` companies (10), so the instructions are paid once per 10 companies, not once each.
- **Parallel:** `ThreadPoolExecutor` sends `ai.max_workers` requests (4) at the same time; the program waits for the whole "wave", saves, then sends the next one.
- **Structured output:** `client.beta.messages.parse(output_format=PydanticModel)` makes Claude's answer match the schema; pydantic checks it again.
- **Effort:** how hard Claude thinks; `low` is enough for classification and costs fewer (output-billed) thinking tokens.
- **Fallbacks:** `fallbacks="default"`: if the model declines a request, the API reruns it on another model in the same call.

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `llm.make_llm` | cfg, conn | llm dict | Claude client (SDK retries 429/5xx/timeouts `max_retries` times) + counters | `accounts.py` |
| `llm.plain` | value | JSON-safe value | NaN → None, numpy → Python | `ask_each`, `ai_reasons` |
| `llm.cache_key` | task, model, prompt, item | "llm:task:sha1" | new prompt/model/data → new key | `ask_each` |
| `llm.request_cost` | usage, settings | USD | tokens × price + searches × price | `ask_batch` |
| `llm.parse_json_text` | text, schema | model or None | JSON from plain text (web search can't use structured output) | `ask_batch` |
| `llm.ask_batch` | llm, prompt, items, schema, sites | answers, cost, outcome | one request; errors → logged, never raised; bad credentials stop the AI layer | `ask_each` |
| `llm.ask_each` | llm, task, prompt, items, schema | {id: answer} | cache → batches → parallel waves → save each answer → cost cap | AI steps |
| `ai_fill.verify_domains` | client, row, guesses, cfg | domain, conf, company, moved | vendor `/lookup` + name/city match per guess | `ai_fill.run` |
| `ai_fill.run` | df, cfg, client, llm, limit | + domain_confidence, ai_industry_group, industry_confidence | domain fallback for `no_domain_found`; industry for labels nobody maps | `accounts.py` |
| `ai_research.is_trusted_finding` | finding, row, registries, forms | bool | own domain, or registry + our name + city/domain in the quote | `ai_research.run` |
| `ai_research.run` | df, cfg, llm, limit | + web_findings, web_checked_at | web search on own domain + registries only (assigned accounts) | `accounts.py` |
| `ai_reasons.check_point` | bullet, item, allowed | bool | drop unknown field, number or capitalized name | `ai_reasons.run` |
| `ai_reasons.account_item` | row, top contact | dict | the only fields Claude may use | `ai_reasons.run` |
| `ai_reasons.run` | df, people, cfg, llm, limit | + talking_points | 2-3 checked bullets per assigned account | `accounts.py` |

**Data flow (per task):** `items → ask_each: cache hits | batches → ask_batch (×4 parallel) → save each answer → plain-code check → columns`

**Non-obvious lines**
- `create_model("Batch", results=(list[schema], ...))`: builds the wrapper schema `{"results": [...]}` on the fly, so one request can answer many companies.
- `pool.map(lambda batch: ask_batch(...), wave)`: runs one batch per thread; results come back in order. Saving happens afterwards in the main thread because one SQLite connection must stay in one thread.
- `if answer["id"] in asked`: an id Claude invented is ignored; an id it skipped isn't cached, so it's asked again next run (nothing paid is wasted, nothing missing is cached).
- `confidence >= cfg["ai"]["min_confidence"]` in `merge_row`: the only place an AI value can change the ranking.
- `set(NUMBER.findall(text)) <= set(NUMBER.findall(data))`: `<=` on sets means "is a subset of": every number in the bullet must be in the data.

**Rules and assumptions**
- RULE (CLAUDE.md): AI never overwrites CSV/vendor values; own columns with source + confidence; AI domains need a vendor name match; never AI-estimated sizes or certifications; tests never call Claude.
- ASSUMPTION: web findings are display-only (not scored), flagged "web – verify"; web search price $10 / 1,000 searches; trusted registries list (enx.com, iaf.nu, certipedia.com) to confirm.
- Cost: Opus 5.5 at $4 / $20 per 1M tokens; `ai.max_cost_usd` (5) stops new requests mid-run.

**Live changes:** model / effort / batch size / workers / cost cap → `config.yaml: ai` · new check on AI output → `ai_reasons.check_point()` · trusted sites → `ai.trusted_registries` · turn a task on/off → `ai.domain_fallback`, `ai.classify_industry`, `ai.talking_points`, `ai.web_research`.

**Tests:** `tests/test_ai.py` (all mocked): batching + cached rerun 0 calls + unanswered not cached; AI domain only after vendor name match; low-confidence industry ignored; talking point with unknown number/name dropped; web identity check.

## Task 2: follow-up tool (module maps)

### Task 2 outline

**Goal:** after any first call, any AE gets a ready-to-send email + one-pager PDF, reviews it and approves. Nothing invented, nothing internal, open points marked `[AE to confirm: …]`.
**Commands (modules 9–10):** `python -m followup --transcript <file> --company <domain> [--approve]` · `streamlit run followup/app.py`.
**How the steps connect, the data between them and the database:** [GUIDE.md sections 11, 12 and 14](GUIDE.md#11-how-the-functions-connect).

| # | Step | File | Who | Input → output | Status |
|---|---|---|---|---|---|
| 1 | transcript | `followup/transcript.py` | code | any export → numbered turns `tr` | done |
| 2 | extract | `followup/extract.py` (+ `models.py`, `prompts/extract.md`) | Claude | `tr` → call brief (`Extraction`), every fact with turn + quote | done |
| 3 | fields | `followup/fields.py` | code | brief + company + AE input → `resolved` (value, source, status per field) | done |
| 4 | dates | `followup/dates.py` | code | `resolved` → `dated` (verified dates, kit formats, timeline frame) | done |
| 5 | company | `followup/company.py` | code + vendor | domain → customer-safe `company`, logo, people; `task1` panel | done |
| 6 | write | `followup/write.py` (+ `playbook.yaml`, `prompts/write.md`) | Claude + code | everything → `written` (email + one-pager JSON) | done |
| 7 | checks | `followup/checks.py` (+ `prompts/leak_review.md`) | code (+ optional Claude) | `written` → 16 checks, `blocking()` | done |
| 8 | render | `followup/render.py` (kit `render.py` unchanged) | code | `written` → JSON, PDF, email.txt/.eml, .ics + 2 layout checks | done |
| 9 | pipeline + CLI | `followup/pipeline.py`, `followup/__main__.py` | code | runs 1–8; one automatic "shorten" retry when the page overflows; approve | done |
| 10 | app | `followup/app.py` | code | the AE's review screen (`pipeline.recheck` after edits) | done |

**Where Task 2 data lives**

| What | Where | Written by |
|---|---|---|
| Transcripts | anywhere (`data/call_transcript.md`, `tests/fixtures/*`); pasted into the app | the AE |
| Claude answers (brief, draft, leak review) | `output/gtm.sqlite → api_cache`, keys `llm:followup_*:<hash>` | `extract.py`, `write.py`, `checks.py` via `common/db.py` |
| Vendor answers (lookup, people, logo) | `output/gtm.sqlite → api_cache`, keys `/v1/companies/…` | `common/api_client.py` |
| Task 1 account (AE-only panel) | `output/gtm.sqlite → accounts` (read-only) | Task 1 `gtm/export.py` |
| Secfix content | `playbook.yaml` | edited by hand |
| Outputs | `output/<company>/` onepager.json/.pdf, onepager_preview.png, email.txt/.eml, next_step.ics | `render.py` |
| Approval record | `output/<company>/approved/` (copies of the final files + approval.json: who, when, override note; a new draft never touches it) | `pipeline.approve` |
| Run logs | `output/followup_logs/run_<time>.log` (git-ignored) | `followup/__main__.py` |

### `followup/transcript.py`: step 1, transcript

**What:** turns any call export into numbered speaker turns (`[T07] Tobias: …`), the text Claude reads. Code fixes the shape only; Claude reads the content (header, names, dates) in the next step.
**Where:** `AE pastes/uploads text → transcript → extract (Claude) → fields → …`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `detect_format` | lines | "vtt" / "kit_md" / "timestamped" / "labels" / "paragraphs" | first match wins; labels need ≥3 lines and ≥50% of lines | `normalize` |
| `parse_vtt` | lines | turns | drops cue ids + timings, reads `<v Name>`, joins back-to-back cues of one speaker, decodes `&amp;` | `normalize` |
| `match_turn` | line, format | (speaker, text, ts) / None | one regex per labelled format | `parse_labelled` |
| `parse_labelled` | lines, format | (header lines, turns) | lines before the first turn = header; other non-turn lines join the turn above | `normalize` |
| `parse_paragraphs` | text | turns | fallback: one paragraph (or line) = one turn, speaker unknown | `normalize` |
| `normalize` | raw text | {format, header, turns with ids} | cleans line ends, picks the parser, numbers T01, T02, … | `run` |
| `number_turns` | turns | text | `[T01] Lena: Hi` (no label when the speaker is unknown) | `run` |
| `is_generic` | label | bool | "Speaker 1", "Sprecher 2", "Guest" → True | `run` |
| `problem_message` | words, min | message / None | empty or under `followup.min_words` → plain AE message | `run` |
| `run` | text, cfg | format, header, turns, text, speakers, generic_speakers, words, problem | the entry point | extract, app |

**Data flow:** `run → normalize → detect_format → parse_vtt | parse_labelled → match_turn | parse_paragraphs → number_turns → problem_message`

**Non-obvious lines**
- `LABEL = r"([A-ZÄÖÜ][\w.'’-]*(?: [A-ZÄÖÜ0-9][\w.'’-]*){0,3})"`: a speaker label is 1–4 words that each start with a capital or a digit ("Dr. Jana Kessler", "Speaker 1"). "Our plan has three parts:" has lowercase words, so a sentence with a colon is not a speaker.
- `is_cue_id = TIMING.match(next_line) and " " not in line`: in VTT the cue id is the line right before the timing line; Teams ids look like `6f1d…/12-0`. Requiring "no spaces" means real speech is never thrown away as an id.
- `if turns and turns[-1]["speaker"] == speaker: … += " " + text`: Teams cuts one answer into many 3-second cues; this glues them back into one turn.
- `rf"…\d{{1,2}}…{LABEL}…"`: in an f-string, `{{1,2}}` is a literal `{1,2}` for the regex, while `{LABEL}` inserts the label pattern.

**Rules:** CLAUDE.md "Any transcript format", "Not usable" (empty / under 150 words → plain message, no LLM call). Timestamps stay metadata, never in Claude's text.

**Live changes:** minimum length → `config.yaml: followup.min_words` · a new recorder format → a pattern + a branch in `detect_format()` / `normalize()` · more placeholder labels → `GENERIC_LABEL`.

**Tests:** `tests/test_followup_transcript.py` + fixtures `tests/fixtures/call_*.{md,vtt,txt}` with `expected/*.yaml` (counts checked with grep/awk, not with this code): every format, sequential ids, VTT joining + start time, SRT commas + `Name:` cues, speech before a timing line kept, `[10:02]` stamps, continuation lines, colon-in-sentence stays prose, single block → lines, `\r\n` + nbsp, T100, generic labels, empty/short messages.

### `followup/models.py` + `followup/prompts/extract.md` + `followup/extract.py`: step 2, extract (LLM call 1)

**What:** Claude reads the numbered transcript and writes the **call brief**: header facts, situation, framework, deadline, next step, promises, open questions, timeline statements, and a separate `internal` list (budget, money, revenue share, competitors). **Every item has `turn` + an exact `quote`.**
**Where:** `transcript → extract → fields → dates → company → write → checks → render`

| Function / file | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `models.Extraction` (+ Fact, Person, ResolvedDate, Promise, NextStep, TimelineStatement, InternalItem, Framework) | – | the brief's shape | pydantic: fields, types, allowed values (frameworks only "ISO 27001" / "TISAX AL2" / "SOC 2") | extract, later steps |
| `prompts/extract.md` | – | instructions | rules: exact quotes, never guess, field guide, date rules, two invented examples | `load_instructions` |
| `load_instructions` | – | text | the prompt file + the JSON schema from `models.py` | `run` |
| `build_user_message` | transcript dict, AE facts | text | header + numbered turns (+ facts the AE confirmed) | `run` |
| `request_args` | settings, instructions, text | dict | model, system (marked for prompt caching), messages | `run` |
| `ask_claude` | llm, args | (brief, message, cost, tokens) | `count_tokens` → limit check → one call → JSON → pydantic; every error → a plain AE message | `run` |
| `run` | transcript dict, llm, AE facts | {brief, problem, cached, tokens, cost} | SQLite cache first (rerun = 0 calls), else `ask_claude`, then save | pipeline, app |

**Data flow:** `run → build_user_message → cache_key → load_cached? → ask_claude (count_tokens → messages.create → parse_json_text) → save_cached`

**Non-obvious lines**
- `cache_key(TASK, model, instructions, {"user": user_text})`: a hash of everything that changes the answer. Same transcript + prompt + model → same key → the cached brief, 0 calls. Edit the prompt and every brief is made fresh once.
- `"cache_control": {"type": "ephemeral"}`: a different cache, on Anthropic's side. The long instructions are kept for a few minutes, so a second call soon after (e.g. after the AE entered the call date) pays ~10% for them.
- `count_tokens(...)`: a free API call that measures the request; above `single_pass_max_tokens` the AE gets a message and nothing is paid.
- `"".join(block.text for block in response.content if block.type == "text")`: Opus 5.5 always thinks first; the answer is in the text block(s) after the thinking block.
- `import datetime as dt`: a field is called `date`, which would hide the `date` type inside the class.

**Why not the API's structured output:** the first real call failed with `400 The compiled grammar is too large`, because the schema is too big for it. Validating the JSON with pydantic in code is just as strict: invalid → rejected, never half-used.

**Real results (10 Dec):** about 9k input tokens and $0.14–0.16 per call. Every quote matched its turn. Brandtwerk and FeinCore facts all right, including KW 14 → 30 March.

**Live changes:** what to extract → `prompts/extract.md` (+ a field in `models.py` for something new) · model / effort / limit → `config.yaml: followup_llm` · AE messages → `extract.MESSAGES` · new promise type → `models.PromiseKind`.

**Tests:** `tests/test_followup_extract.py` (fake client, fixtures `extract_brandtwerk.json` / `extract_feincore.json`): fixture quotes are in the cited turns; framework spelling enforced; header + turns sent, instructions cached, schema in the prompt; AE facts change the key; cached rerun = 0 calls; too long → no call; cut-off / refused / not-JSON / wrong-field → message, nothing cached; 401 / 400 / connection error → plain messages; empty transcript → no call; not a sales call → warning with the brief kept.

### `followup/fields.py`: step 3, fields

**What:** decides the value, source and status of every field the writer needs: from the AE's input, the call brief and our data (Task 1 / vendor). A gap is handled by the field's level in `config.yaml`. Nothing is guessed.
**Where:** `transcript → extract → fields → dates → write → checks → render`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `name_key` | name | key | strips Dr./Frau/…, lowercase, ä → ae | `match_person` |
| `match_person` | name, people | person / None | full-name match; a first name alone only if unique | `resolve_recipients`, `find_ae` |
| `number_in` | text | int / None | "rund 140 Leute" → 140 (for the vendor conflict note) | `resolve` |
| `level_of` | field, cfg | required / important / optional | reads `followup.fields` | `entry` |
| `marker` | field, language, cfg | "[AE to confirm: Frist]" | wording from `followup.marker_labels` | `entry` |
| `entry` | field, value, source, … | record | a value → "ok"; missing → "form" / "marker" / "omitted" by level | `resolve` |
| `find_ae` | name, cfg | {name, email} / None | AE directory lookup | `resolve` |
| `resolve_recipients` | brief, company | recipients, note | attendees + vendor emails | `resolve` |
| `resolve` | brief, company, AE input, cfg | {language, fields, warnings} | the entry point | pipeline, app |
| `warnings` | brief, fields | sentences | thin "heard", no promises, typical timeline | `resolve` |
| `required_missing` | resolved | field names | drives the AE form | pipeline, app |
| `data_used_rows` / `display` | resolved | rows | the "Data used" panel | app |

**Data flow:** `resolve → found{field: (value, source, note)} → AE input wins → entry() per field → speaker/email/timeline special cases → warnings`

**Statuses:**
- `ok`: has a value.
- `form`: the AE must fill it in.
- `marker`: shows "[AE to confirm: …]" and blocks Approve.
- `omitted`: left out, with a note.
- `playbook`: the typical timeline is used, with a warning.

**Non-obvious lines**
- `if value not in (None, [], "")`: an empty list (no stack) counts as missing, just like None.
- `name = person["name"] if person and " " not in attendee.name.strip() else attendee.name`: keep the name as said ("Dr. Jana Kessler"), but use the vendor's full name when the call only gave a first name ("Torben" → "Torben Jähn").
- `if brief.speaker_map and not (…speakers_confirmed…)`: with generic labels, the recipients are Claude's proposal, so the AE must confirm them before anything is written.

**Live changes:** make a field required / marker / optional → `config.yaml: followup.fields` (one line) · marker wording → `followup.marker_labels` · add an AE → `followup.ae_directory`.

**Tests:** `tests/test_followup_fields.py`: 5 calls, driven by `tests/fixtures/expected/*.yaml`. Covered: German marker wording, a level changed in config, an unknown AE, a missing email, no company yet, the vendor filling a gap, name matching (title, umlaut, unique / ambiguous first name), and the Data used rows.

### `followup/dates.py`: step 4, dates

**What:** checks every date Claude resolved against its own words and the calendar, writes dates in the kit's two formats (EN/DE), and computes the timeline frame the writer builds on. A date that fails becomes `[AE to confirm: …]`.
**Where:** `extract → fields → dates → company → write → checks → render`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `day_numbers` | text | {12} | "the 12th", "den 17.", "3 March", "March 12" | `verify_date` |
| `times_in` | text | {"10:00"} | "10:00", "10 Uhr", "2 pm" | `verify_date` |
| `verify_date` | ResolvedDate, call date | problems | weekday, day, month, Q, KW, year, ISO date, time, after the call | `run` |
| `format_long` | date, time, lang | "Thursday, 12 March, 10:00" / "Dienstag, 17. März, um 10:00 Uhr" | email format | `run` |
| `format_short` | date, time, lang | "Thu, 12 March, 10:00" / "Di, 17. März, 10:00" | one-pager format | `run` |
| `add_months` | date, n | date | month maths, 30 June − 4 → 28 Feb | `timeline_frame` |
| `deadline_label` | date, phrase, lang | "June" / "End of Q3" | last timeline label | `timeline_frame` |
| `timeline_frame` | today, deadline, AE statements, playbook months, lang | frame dict | kickoff, prep window, kickoff needed by, tight | `run` |
| `label_months` | "April–June" | (4, 6) / None | parses a timeline label | `check_timeline_labels` |
| `check_timeline_labels` | items, frame | problems | 3–5 items, months only, in order, by the deadline | write, checks |
| `run` | resolved fields, today, playbook, cfg | {call_date, today, next_step, deadline, frame} | entry point | pipeline, app |

**Data flow:** `run → verify_date(next_step) → format_long/short or marker → verify_date(deadline) → drop unverified start points → timeline_frame`

**Non-obvious lines**
- `DE_DAY_RE = r"\b(\d{1,2})\.(?!\d)"`: "den 17." is a day, but "30.000 €" and "10.30" aren't (`(?!\d)` = no digit may follow the dot).
- `MONTH_RE` is case-sensitive: "March" is a month, "we march on" isn't.
- `position = (month - today.month) % 12`: counts months from today, so a plan from November into February still sorts correctly.
- `kickoff_needed_by` is set only when `prep_source != "playbook"` (CLAUDE.md: only when it follows from the AE's statements).

**Live changes:** typical durations → `playbook.yaml frameworks.<name>.typical_prep_months` · date wording → `WEEKDAYS` / `MONTHS` / `format_long` / `format_short` · a new phrase to check → a regex + one line in `verify_date`.

**Tests:** `tests/test_followup_dates.py` (35): the 12th-vs-5th trap; one failing case per calendar check; correct EN/DE dates pass; money isn't a day; kit formats EN/DE; both kit timelines pass the label check; out-of-order / past-deadline / full-date labels fail; Brandtwerk, FeinCore and minimal `run()`; a wrong next-step date becomes a marker.

### `followup/company.py`: step 5, company

**What:** gets what we know about the company on the call: customer-safe vendor facts, the logo, the people (for the recipients' titles and emails), and the AE-only Task 1 panel. If the company can't be found, the AE gets a plain message and fills the fields in.
**Where:** `extract → fields → dates → company → write → checks → render` (the pipeline calls it before `fields.resolve`, which needs the company)

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `short_name` | name, legal forms | "Brandtwerk Software" | drops GmbH/AG/…, keeps the spelling | `run` |
| `load_task1_account` | conn, domain | panel dict / None | reads the Task 1 `accounts` row (read-only) | `run` |
| `search_task1` | conn, text | [{company_name, domain, city, status}] | the app's company picker | app |
| `lookup_company` | client, domain | (vendor company, problem) | `/lookup`, follows `moved` once | `run` |
| `fetch_people` | client, vendor id, max pages | [{name, title, email}] | pages through people; skips who left; invalid email → None | `run` |
| `fetch_logo` | client, logo_url | data: URL / None | the PNG once, cached; null or 404 → None | `run` |
| `run` | domain input, client, cfg | {company, task1, problem} | entry point | pipeline, app |

Also changed: `common/api_client.fetch_json(..., binary=False)` + `data_url()`: with `binary=True` a 200 answer is stored as `{"data_url": "data:image/png;base64,…"}`.

**Data flow:** `clean_domain → load_task1_account (panel) → lookup_company → CUSTOMER_SAFE fields + short_name → fetch_logo → fetch_people`

**Non-obvious lines**
- `company = {field: vendor.get(field) for field in CUSTOMER_SAFE}`: a whitelist, so a new vendor field never reaches the writer by accident.
- `for _ in range(2)`: the first lookup + at most one `moved` (API README: follow it once).
- `urlparse(logo_url).path`: `logo_url` is a full link; `fetch_json` wants only the path.
- `base64.b64encode(response.content)` (in `api_client`): writes the PNG bytes as plain text, so the cache and the one-pager JSON can hold them.

**Live changes:** what the writer may use → `CUSTOMER_SAFE` · what the AE panel shows → `PANEL_COLUMNS` · people pages → `config.yaml followup.max_people_pages`.

**Tests:** `tests/test_followup_company.py` (15, fake vendor + temp SQLite): messy domain cleaned; customer-safe fields only (funding, roles, score, reason, notes kept out, but shown in the panel); rerun = 0 calls; no logo URL → no call; dead logo → None; moved followed; not found / vendor down / no domain → plain message; excluded → warning; picker search. `tests/test_api_client.py`: logo cached as a data URL; logo 404 stays JSON.

### `playbook.yaml` + `followup/write.py`: step 6, write (LLM call 2)

**What:** Claude writes the prose (`models.Draft`). Code builds the kit layout around it: the email (To, subject, greeting, "What we heard", next step with the long date, promise sentence + markers, sign-off) and the one-pager JSON (`models.OnePager`, the kit's `render.py` contract). `playbook.yaml` holds Secfix's own content: phases per framework, the 3 step themes, supported integrations, labels, email words and length limits, all in EN and DE.
**Where:** `extract → fields → dates → company → write → checks → render`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `plain_name` / `first_name` | "Dr. Jana Kessler" | "Jana Kessler" / "Jana" | drops honorifics | several |
| `greeting` | recipients, formal forms, lang | "Hi Lea, hi Felix," / "Hallo Herr Huber," + note | never guesses Herr/Frau | `context` |
| `main_contact` | recipients, cfg | "Jana" | most senior title (`followup.seniority`) | `context` |
| `match_tools` | stack, integrations | (supported, other) | only supported tools may be named in the steps | `writer_facts` |
| `context` | brief, resolved, dated, company | ctx dict | everything assembly needs, worked out once | `run` |
| `fixed_email_words` | ctx | int | words code adds, so Claude gets 150 − this | `writer_facts` |
| `writer_facts` | ctx, … | facts JSON | the ONLY input Claude sees (no internal items) | `run` |
| `load_instructions` | language | text | prompt + kit example in that language + schema | `run` |
| `markers` | draft, ctx | (promise markers, open questions) | one marker per check promise; + questions; + price | assemble_* |
| `assemble_email` | draft, ctx | {to, subject, body, text} | the kit email layout | `run` |
| `assemble_onepager` | draft, ctx, playbook | OnePager | the kit JSON | `run` |
| `keep_as_question` | marker, AE, lang | "Price range for your scope (Lena)" | review rewrite (kit JSON style) | app |
| `run` | brief, resolved, dated, company, llm, cfg, playbook, attempt | {email, onepager, draft, facts, problems, problem, cached, cost} | entry point | pipeline, app |

**Data flow:** `required_missing? → context → writer_facts → cache or ask_claude(Draft) → assemble_email + assemble_onepager → timeline label check`

**Non-obvious lines**
- `DEADLINE_PREFIX`: "by the end of June" → "end of June", because the template already writes "… by {{ deadline }}".
- `promise = " ".join(part for part in [draft.promise_sentence, *promise_markers] if part)`: part 4 is the sentence + its markers, and disappears when both are empty (0 promises).
- `min(recipients, key=rank)`: `min` returns the first of equals, so a tie keeps the call's order.
- `date_word` (not `on`) in playbook.yaml: YAML reads a bare `on:` key as `True`.

**Live changes:** email wording / labels / limits → `playbook.yaml` · add a supported tool → `playbook.yaml integrations` · writing rules → `prompts/write.md` · main contact order → `config.yaml followup.seniority`.

**Tests:** `tests/test_followup_write.py` (21, fake Claude): Kleefeld email == kit text and one-pager == kit JSON; Medivio email == kit text and German one-pager parts; Brandtwerk recipients, date, three markers in both outputs, main contact; Claude's input holds no internal item; stack split; minimal call (no part 4, next-step and deadline markers, price question); German greeting note; required fields missing → no call; rerun cached, Regenerate asks again; invalid answer → message, nothing cached; bad timeline labels reported; missing marker label falls back; helpers.

### `followup/checks.py`: step 7, checks

**What:** plain-code checks on everything the AI produced, run after writing and again after every AE edit. Each returns `{name, ok, level, detail}`. A red `error` blocks Approve (unless the AE overrides with a note); a `warning` is only shown. Open `[AE to confirm: …]` markers also block. Optional: Claude looks for reworded leaks (a warning only).
**Where:** `write → checks → render → review in the app`

| Function | What it checks | Level |
|---|---|---|
| `check_quotes` | every brief item's quote is in its cited turn (else: in another turn → warning; nowhere → error) | error / warning |
| `check_numbers` | every number in the customer text is in the writer's facts or the dates | error |
| `check_internal` | leak words (config `leak_patterns`), competitor + customer names (kit CSVs), the Task 1 CSV note | error |
| `check_frameworks` | "ISO 27001", "TISAX AL2", "SOC 2" exactly | error |
| `check_tools` | the steps name only supported tools | error |
| `check_people` | no vendor contact named who wasn't in the call | error |
| `check_email` | ≤150 words; greeting, 2-sentence intro, heading + 2–3 bullets, next step, promise markers, sign-off; to everyone; | error (+ warning if only 1 fact heard) |
| `check_onepager` | 7 sections, deadline without "by/bis", length limits per language | error |
| `check_promises` | every promise marker in the email is also under open questions | error |
| `check_next_step` | date verified, after today, same in both outputs (long / short) | error |
| `check_language` | transcript (by code) = Claude's reading = email language | error |
| `leak_review` | Claude: reworded leaks (cached; off via config) | warning |
| `open_markers` / `blocking` | the reasons Approve is blocked | |

Helpers: `normalize` / `quote_found` (typography-proof, "…" may skip words), `sourced_items` (walks the brief), `customer_prose` (all customer-facing text), `detect_language` (common words), `load_names` (kit CSVs).

**Data flow:** `run → check_* (code) → leak_review (optional, Claude) → blocking = red errors + open markers`

**Non-obvious lines**
- `NUMBER = (?<![A-Za-z\d])\d+(?:[.,]\d+)*`: "AL2" and "Q3" aren't numbers (a letter comes first); "30.000" is one number.
- `facts = {k: v … if k not in ("limits", "email_words_left")}`: our own settings aren't customer facts (an invented "90" once matched the word budget).
- `re.sub(r"\[AE to confirm:[^\]]*\]", " ", text)` before the leak check: "[AE to confirm: price range]" is the AE's note, removed before sending.
- `WRONG_FRAMEWORK` finds near-spellings ("ISO27001", "TISAX level 2", "SOC2"); a hit equal to the exact name is allowed.

**Live changes:** a new check → a `check_*` function + one line in `run()` · leak words → `config.yaml followup.leak_patterns` · limits → `playbook.yaml limits` · Claude review on/off → `followup.leak_review`.

**Tests:** `tests/test_followup_checks.py` (42): good Brandtwerk (EN) and FeinCore (DE) drafts pass everything; one failing case per check, including the kit's internal bait in EN and DE (budget, other offers, revenue share, 45k, CertiFlow, a customer name, our notes, 40 Prozent, 30.000 €, Komplio, 38 Tsd.); framework misspellings; the Approve gate; leak review (finding = warning, cached, no internal → no call, failure = warning).

### `followup/render.py`: step 8, render (+ the layout checks)

**What:** writes every output file and checks that the one-pager really fits. The kit's `render.py` stays unchanged and makes the PDF (run as a command; it can't be imported because it renders on load). Our code fills the same template in a headless browser only to **measure** it.
**Where:** `write → checks → render → review in the app`

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `folder_name` | "Brandtwerk Software" | "brandtwerk-software" | safe folder name | `run` |
| `data_url` | file | "data:image/png;base64,…" | an image inside the HTML | `template_html` |
| `template_html` | one-pager JSON | HTML | the kit template filled like the kit's render.py (base screenshot, same size) | `check_layout` |
| `check_layout` | HTML | check | browser measures every section vs the footer and the page | `run` |
| `render_pdf` | JSON path, PDF path | None / message | runs the kit's `render.py` with this same Python | `run` |
| `check_one_page` | PDF | check | pypdf counts the pages | `run` |
| `email_html` | body | HTML | `**bold**` → `<b>`, bullets → `<ul>`, text escaped | `write_email_files` |
| `write_email_files` | email, AE, folder, PDF | [email.txt, email.eml] | the kit text + a real email with the PDF attached | `run` |
| `write_ics` | dated next step, title, email, AE | next_step.ics / None | calendar invite (60 min) if the date was verified | `run` |
| `run` | written, dated, folder | {folder, files, checks, problem} | entry point | pipeline, app |

**Data flow:** `run → onepager.json → template_html → check_layout → render_pdf (kit) → check_one_page → write_email_files → write_ics`

**The layout rule (measured on the kit's own page):** the kit puts the footer's bottom exactly on the 11 mm bottom margin.
- a section overlapping the footer, or the footer pushed past the page edge → **error** (text hidden or on page 2); names the sections below the footer line;
- footer pushed into the bottom margin, still on the page → **warning** ("the page is full", nothing lost);
- otherwise OK. The kit example: OK. Real Brandtwerk draft: warning (30 px into the 42 px margin). First real FeinCore draft: error, 2 pages ("Nächste Schritte" and "Offene Fragen" cut off).

**Non-obvious lines**
- `box.top + el.scrollHeight` (in `LAYOUT_JS`): where a section's content *needs* to end, even if the fixed page squeezed its box.
- `page.emulate_media(media="print")`: measure the print layout, the one the PDF uses.
- `subprocess.run([sys.executable, …render.py…])`: `sys.executable` is this same `.venv` Python, so the kit script finds jinja2, pillow and playwright.
- `"\r\n".join(lines)` in `write_ics`: the calendar format requires Windows line ends.

**Live changes:** meeting length → `MEETING_MINUTES` · output folder → `OUTPUT_DIR` · text limits → `playbook.yaml limits`.

**Tests:** `tests/test_followup_render.py` (11, real headless browser, temp folders): the kit JSON fits and makes 1 page; too much text → error naming the sections and 2 pages; 4 → 5 → 7 open questions = OK → warning → error; no logo → name chip; a full run writes every file; email.txt = kit text; email.eml has plain + HTML bold + the PDF; the .ics has 18 March 15:00–16:00; no .ics without a verified date.

### `followup/pipeline.py` + `followup/__main__.py`: step 9, pipeline + CLI

**What:** runs steps 1–8 in order and stops early when the AE has to act. If the page doesn't fit, it asks the writer once to shorten, then re-checks. `approve()` is the gate before sending. The CLI is a thin shell around both.
**Where:** CLI / app → **pipeline** → transcript … render

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `today_for` | resolved, today | date | "today" = given date, else call date + 1 (ASSUMPTION) | `run` |
| `layout_feedback` | render checks | text / None | turns a red layout check into an instruction for the writer ("make every field ~25% shorter …") | `run` |
| `run` | transcript text, domain, cfg, playbook, client, llm, ae_input, today, attempt, folder | state dict: `stage` (problem / form / draft), message, written, checks, blocking, warnings, files | the whole flow | CLI, app, tests |
| `approve` | state, override note | state with stage "approved" or a message | blocked while `blocking` is non-empty, unless a note is given; writes `approval.json` | CLI, app |
| `parse_args` / `ae_input` (CLI) | argv | options / AE form dict | `--today`, `--call-date`, `--ae`, `--language`, `--framework` fill the "AE form" from the command line | `main` |
| `report` (CLI) | state | printed summary | stage, files, OK/ERR/WARN checks, blockers | `main` |
| `main` (CLI) | argv | exit code | logging, clients, `run`, optional `approve`; 0 = draft/approved, 1 = problem, 2 = form | `python -m followup` |

**Data flow:** `transcript.run → extract.run → company.run → fields.resolve → (form?) → dates.run → [write.run → checks.run → render.run → layout_feedback] ×(1 + shorten_retries) → state → approve`

**Non-obvious lines**
- the write loop: `feedback` goes into the writer's input, so the shortened draft gets its own cache key and the original stays cached.
- `stage == "form"`: the writer never runs with a missing required field (call date, AE, recipients…); the CLI exits with 2 so a script can tell.
- `approve()` refuses without a note while any check is red or a `[AE to confirm: …]` remains; with a note it records `overridden: true`.

**Live changes:** number of automatic rewrites → `config.yaml followup.shorten_retries` · the "today" rule → `today_for` · new CLI option → `parse_args` + `ae_input`.

**Tests:** `tests/test_followup_pipeline.py` (10, fake Claude + fake vendor): Brandtwerk end to end; rerun = 0 calls; unusable transcript; missing call date → form, then AE input → draft; overflow → 2 writes with feedback; approve blocked, then allowed with a note; `layout_feedback`; CLI draft (exit 0) and form (exit 2).

**Real run:** `python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de` → 16 checks OK, "page is full" warning, 1 page, 119 words, $0.106; second run 0 API + 0 Claude calls.

### `followup/app.py`: step 10, the AE's review screen (Streamlit)

**What:** the screen an AE uses: transcript + company in, review and edit, approve, download. It calls the same `pipeline` functions as the CLI. Streamlit reruns the whole file on every click; `st.session_state` keeps the pipeline state, the inputs and every edited field between clicks.
**Where:** AE's browser → **app** → `pipeline.run` / `pipeline.recheck` / `pipeline.approve` → steps 1–8

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `highlight` | email body | markdown | markers on an orange background, line breaks kept | `review_screen` |
| `badge` | check | "✅ **name**: detail" | one check line (✅ / ❌ / ⚠️) | `review_screen` |
| `edited_written` | written, edited email, edited one-pager, words | new written | puts the AE's edits in, rebuilds email.txt text (`write.email_text`) | `apply_edits` |
| `clients` | cfg | vendor + Claude clients | opened per click (SQLite can't cross threads) | actions |
| `act` | action, log file | state in session | runs an action; plain message on failure, details to the log | every button |
| `create` | cfg, playbook | state | `pipeline.run` with the saved inputs, AE form answers and attempt | Create / form / Regenerate |
| `seed` / `apply_edits` | widget keys | written | edit fields start from the draft; read back on Check again / Approve | `review_screen` |
| `keep_question` | field key | — | "Keep as question": `write.keep_as_question` in the kit wording | button callback |
| `input_screen` / `form_screen` / `review_screen` | state | screen | sidebar inputs · AE form for missing required fields · review | `main` |
| `main` | — | screen | picks the screen by `stage` (none / problem / form / draft / approved) | `streamlit run` |

**Data flow:** `Create draft → create → pipeline.run → (form → create) → review_screen → [edit → Check again → pipeline.recheck] → Approve → recheck → pipeline.approve → approval.json`

**Non-obvious lines**
- `sys.path.insert(0, project root)`: `streamlit run followup/app.py` puts `followup/` on the path, not the root.
- `seed(key, value)`: a field gets its start value once; passing `value=` again would overwrite what the AE typed on every rerun. The `version` in each key changes with a new draft, so a regenerated draft gets fresh fields.
- Approve = `approve(recheck(edits))`: what's approved is exactly what was checked.
- `st.image(onepager_preview.png)`: a PDF inside Streamlit's sandboxed frame shows a broken icon in Chrome; the PNG comes from the layout check's browser.

**Also changed:** `pipeline.recheck(state, cfg, playbook, llm)` (checks + render on the edited draft, no writer call); `checks.run(..., reviewed=True)` turns "promises marked in both" into a yellow reminder after review and stops `check_email` requiring the promise markers the AE answered; `render.check_layout(html, png_path)` saves the preview picture; `write.email_text()` shared by the writer and the app.

**Live changes:** screen wording → the `st.*` lines in `*_screen` · AE form field → `form_screen` · plain error text → `PLAIN_ERROR`.

**Tests:** `tests/test_followup_app.py` (9; AppTest clicks the real screen with the fake Claude/vendor): helpers; recheck after answering a marker (3 left, no new draft); draft blocked → Approve refused → approved with a note (approval.json); Keep as question → Check again → one marker fewer; missing call date → form → date → draft (brief from cache); a crash → plain message with the log path. Plus `test_promise_answered_at_review_is_only_a_warning` in test_followup_checks.py.

**Checked live:** `streamlit run followup/app.py` on Brandtwerk (cached, $0): blockers on top, email + one-pager picture side by side, 16 green + 1 yellow check.

