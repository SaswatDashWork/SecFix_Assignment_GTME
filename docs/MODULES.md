# Project guide: outline and module maps

Dash's reference for explaining and changing the code. Updated after every module.
Rules and numbers come from CLAUDE.md and the kit in `data/`; decisions are in `NOTES.md`.

## Project outline (Task 1)

**Goal:** BDRs open one list on Monday and know whom to contact first (300 accounts a week = 3 BDRs × 25 × 4 days).

**One command:** `python -m gtm.accounts --input data/companies.csv` (`--limit N` for quick runs).

| # | Step | File | Input → output | Status |
|---|---|---|---|---|
| 1 | clean | `gtm/clean.py` | raw CSV → one clean row per CSV line | done |
| 2 | dedupe (+ twin match) | `gtm/dedupe.py` | clean rows → one row per company | todo |
| 3 | exclude pass 1 (no API) | `gtm/exclude.py` (`stage="csv"`) | customers, competitors, non-DACH, CSV pre-filter | todo |
| 4 | domain recovery + lookup | `gtm/enrich.py` | candidate domains, `/lookup`, follow `moved` once | todo |
| 5 | exclude pass 2 (vendor data) | `gtm/exclude.py` (`stage="vendor"`) | vendor domain/name vs customers; vendor country/size/industry vs ICP | todo |
| 6 | merge | `gtm/merge.py` | vendor wins, CSV fallback, `<field>_source` | todo |
| 7 | score + reason | `gtm/score.py` | points + plain-words reason, ranked | todo |
| 8 | contacts | `gtm/contacts.py` | top N only: title → persona, 1–3 contacts; no contact → backlog | todo |
| 9 | export + weekly upsert | `gtm/export.py` | `output/accounts.csv`, `contacts.csv`, `excluded.csv` | todo |
| – | orchestrator | `gtm/accounts.py` | runs steps 1–9 in order | todo |
| – | shared code | `common/` | config, columns, logging, SQLite cache, API client | partly |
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
