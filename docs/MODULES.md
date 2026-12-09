# Project guide: outline and module maps

Dash's reference for explaining and changing the code. Updated after every module.
Rules and numbers come from CLAUDE.md and the kit in `data/`; decisions are in `NOTES.md`.

## Project outline (Task 1)

**Goal:** BDRs open one list on Monday and know whom to contact first (300 accounts a week = 3 BDRs × 25 × 4 days).

**One command:** `python -m gtm.accounts --input data/companies.csv` (`--limit N` for quick runs).

| # | Step | File | Input → output | Status |
|---|---|---|---|---|
| 1 | clean | `gtm/clean.py` | raw CSV → one clean row per CSV line | done |
| 2 | dedupe (+ twin match) | `gtm/dedupe.py` | clean rows → one row per company | done (2,978 rows → 2,702 companies) |
| 3 | exclude pass 1 (no API) | `gtm/exclude.py` (`stage="csv"`) | customers, competitors, non-DACH, CSV pre-filter | done (1,106 excluded, 1,596 kept) |
| 4 | domain recovery + lookup | `gtm/enrich.py` | candidate domains, `/lookup`, follow `moved` once | todo |
| 5 | exclude pass 2 (vendor data) | `gtm/exclude.py` (`stage="vendor"`) | vendor domain/name vs customers; vendor country/size/industry vs ICP | todo |
| 6 | merge | `gtm/merge.py` | vendor wins, CSV fallback, `<field>_source` | todo |
| 7 | score + reason | `gtm/score.py` | points + plain-words reason, ranked | todo |
| 8 | contacts | `gtm/contacts.py` | top N only: title → persona, 1–3 contacts; no contact → backlog | todo |
| 9 | export + weekly upsert | `gtm/export.py` | `output/accounts.csv`, `contacts.csv`, `excluded.csv` | todo |
| – | orchestrator | `gtm/accounts.py` | runs steps 1–9 in order | done (runs clean; other steps added as built) |
| – | shared code | `common/` | config, columns, logging, SQLite cache, API client | config, columns, log done |
| – | optional AI layer | `gtm/ai_fill.py`, `gtm/ai_reasons.py` | gap filling + talking points (off by default) | todo |

**Where data lives**

| What | Where | Written by |
|---|---|---|
| Kit inputs (never changed) | `data/` | nobody: read only |
| Rows between steps | in memory (pandas DataFrames passed from step to step) | each `run()` |
| Vendor + LLM responses (cache, so reruns make 0 calls) | SQLite file in `output/` | `common/db.py` (step 5 of the plan) |
| Accounts/contacts history for the weekly upsert | same SQLite file | `gtm/export.py` |
| Final lists | `output/*.csv` (committed) | `gtm/export.py` |
| Run log | `output/run_<date>.log` | `common/log.py` |

**Terms**
- **DataFrame:** a pandas table (rows × named columns) held in memory.
- **`run(df, cfg)`:** every step's single entry function: takes the table and the config, returns a new table.
- **Pure function:** takes values, returns values, touches no file or network, so it's easy to test.
- **Regex:** a text pattern, e.g. `(\d+)-(\d+)` matches "51-200".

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
| `industry_group` | label, `industry_groups` | tech / tech_near / not_fit / unknown | config lookup, case-insensitive | `run`, merge |
| `read_companies` | path | raw DataFrame | read CSV, every cell as text | `accounts.py` |
| `run` | raw df, cfg | clean df | applies all of the above to every row | `accounts.py` |

**Data flow:** `read_companies → run → (normalize_country, clean_domain, parse_linkedin_slug, parse_employees, name_key, industry_group per row)`

**Non-obvious lines**
- `re.split(r"[/?#:]", value)[0]`: cut at the first `/ ? # :`, so path, query and port go in one step.
- `linkedin\.com/company/([^/?#]+)`: capture everything after `company/` up to the next `/`. All 116 LinkedIn values share this shape (checked with `cut | grep | sort | uniq -c`).
- `dtype="Int64"`: pandas' whole-number type that allows blanks; plain `int` can't hold "unknown".
- `keep_default_na=False` in `read_companies`: keeps "n/a" as the text "n/a" instead of a pandas missing value, so `parse_employees` sees exactly what the file says.

**Live changes:** new country spelling → `config.yaml: countries` · new industry label → `industry_groups` · new legal form → `legal_forms` · new employee format → `parse_employees()` + a test.

**Tests:** `tests/test_clean.py`: every country spelling, every employee format, every website shape, LinkedIn slugs, real-file checks (2,978 rows, 116 LinkedIn rows, Brandtwerk → 3 domains).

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

### `gtm/exclude.py`: steps 3 and 5, exclude

**What:** marks companies we must not contact (customers, competitors) or that aren't ICP (outside DACH, not-fit industry, size outside 10–500). Nothing is deleted: each excluded company keeps a plain-words `exclude_reason` and the `exclude_stage`; later steps skip them; export writes them to `excluded.csv`.
**Where:** `dedupe → exclude (csv) → enrich → exclude (vendor, step 7 of the plan) → merge`
**Result on the real file (stage csv):** 2,702 → 1,106 excluded, 1,596 kept (1,452 with a domain to look up, 144 without).

| Function | Input | Output | What it does | Called by |
|---|---|---|---|---|
| `load_never_contact` | cfg (`exclusions`) | list of {kind, name, name_key, domain} | reads customers.csv + competitors.csv, cleaned like our rows | `run` |
| `match_never_contact` | domain, all name keys, entries | reason / None | domain match → name match (one side blank) → "possible … – review" (both have different domains) | `csv_reason` |
| `csv_reason` | one company, entries, cfg | reason / None | never-contact → country → (pre-filter) industry → size; first reason wins | `run` |
| `run` | companies, cfg, stage | same rows + `exclude_reason`, `exclude_stage` | applies `csv_reason` to rows not excluded yet; logs counts per reason | `accounts.py` |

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
