# CLAUDE.md — Secfix GTM Engineer take-home

Read this whole file at the start of every session. It's the project brief, the build plan and the working rules.

## 1. Who you're working with and how

- I'm Dash, applying for a GTM Engineer role at Secfix. I know GTM and automation well, but **Python, pandas, SQLite, Streamlit, pytest and VS Code are new to me.**
- The goal is a working submission **and** being able to explain and change any part of it live in the interview. Secfix allows AI use, including during the live changes, but I still have to understand every line.
- **Build fast, teach the structure (not line by line):**
  - Work **one module (file) at a time**. Write it in one go, run it, run its tests, then stop. No pausing after every function.
  - **Minimal code, detailed comments.** Only the lines the requirement needs: no speculative options, no defensive code for cases that can't happen, no classes or abstractions unless asked. Comments explain everything, following the "Code comments" standard in section 5.
  - After each module, give a compact **module map** instead of a line-by-line walkthrough:
    1. One line on what the module does and where it sits in the pipeline (input → output).
    2. A table: function | input | output | what it does (one line) | called by.
    3. The data flow as one arrow chain (e.g. `load_csv → clean_row → dedupe → exclude → enrich`).
    4. The 1–3 non-obvious lines (a regex, an upsert, a retry), explained briefly.
    5. Where to edit for the likely live changes (the config key or function name).
  - New concepts get a one-line definition the first time only.
  - Go line by line only when I ask ("explain <function>").
  - When something fails, quote the key error line and say what it means, then fix it.
- Keep replies short and token-light: no recaps of earlier steps, no repeating code that's already in the file, and diffs instead of full files when editing.
- Don't guess at file names, column names or API fields. Check them by reading the file, running `ls`, or `head` on the CSV, and show me how you checked.
- Before each task, re-read the brief in `data/` and confirm we're building what was asked, nothing more.
- Keep replies short. I'll ask for more if I need it.

## 2. Environment

- Mac, VS Code. The system Python is 3.15, which is very new; the kit's packages (playwright, pillow) may not have 3.15 builds yet. Create the venv with Python 3.12 or 3.13 if 3.15 fails to install them (`brew install python@3.12`, then `python3.12 -m venv .venv`).
- The kit's own `requirements.txt` (fastapi, uvicorn, faker, jinja2, playwright, pillow) runs the vendor API and renders the PDF. Install it, then run `playwright install chromium` once.
- Start the vendor API in a second terminal: `uvicorn enrichment_api.app:app --port 8000`, run from the starter-kit folder. Check that it's up at `http://localhost:8000/v1/health`.
- Virtual env: `.venv` in the project root. Activate it with `source .venv/bin/activate`, and tell me when it needs to be active.
- Dependencies are pinned in `requirements.txt`. Add a package only when a step needs it, and tell me why.
- Secrets go in `.env` (loaded with `python-dotenv`). `.env` is in `.gitignore`, and `.env.example` lists the variable names with no values. Never print or commit a key.

## 3. The assignment (due Fri 11 Dec 2026)

The official brief is `BRIEF.md` in the project root, and it wins over everything in this file. The starter kit is in `data/`. **Treat the kit files as the source of truth for every rule and number.** The numbers below were checked against the kit on 8 Dec; re-check them if a file changes. Each rule in the code should be traceable to a kit file (note which one in a comment or in `config.yaml`).

**The vendor API is a black box.** Use only its HTTP endpoints. Never read or decode `vendor_db.bin` or rely on `app.py` internals in the code, just as you couldn't with a real vendor.

Which kit file is the source for what:

| Kit file | Source of truth for |
|---|---|
| `ICP.md` | Fit: 10–500 employees; DE/AT/CH; tech (software, SaaS, IT services, cybersecurity, fintech) and tech-near (automotive suppliers, machinery/manufacturing, medical devices, electronics); not certified yet (has ISO 27001 = **lower priority, not excluded**). Not a fit: <10 or >500, outside DACH, other industries (construction, retail, agencies, consulting firms, hospitals, banks/insurance, education). Signals: funding in last 12 months, hiring for security roles, automotive supplier without TISAX. Never contact: customers, competitors |
| `personas.md` | 1–3 contacts. Up to ~100 employees: CEO/Founder/Managing Director → CTO → Head of IT. Larger: CISO/Information Security Officer → Head of IT → CTO → Head of Quality or Compliance. Not useful: assistants, working students, interns, sales, marketing, HR, people no longer at the company |
| `customers.csv` (60 rows, 11 without a domain), `competitors.csv` (6 rows) | Exclusions |
| `enrichment_api/README.md` | Endpoints, auth, limits, errors. Read it before writing `api_client` |
| `followup_brief.md` | Email and one-pager contents and rules (summarised under "Task 2 checks" below) |
| `followup_examples/` (one English, one German) | Tone, structure and length of a good follow-up. Style references only; never copy facts from them |
| `call_transcript.md` | The Brandtwerk test case |
| `onepager_template/` | The one-pager design: `onepager_template.html` (Jinja2, A4), `example_kleefeld_data.json` (the JSON contract), `render.py`, `platform_home_base.png`, `secfix_logo.png`, `fonts/`, and an example PDF. Fill it in; don't redesign it (details under "One-pager JSON" below) |

- **Task 1: account and contact base.** Goal: BDRs open one list on Monday morning and know exactly whom to contact first.
  - Clean `companies.csv` (about 2,978 rows, `;`-separated): **one row per real company, ready to import into a CRM** (clean column names, one stable company ID, no merged or messy values).
  - Exclude customers, competitors, and companies outside the ICP. Enrich via the API, and find contacts that match `personas.md`.
  - Prioritize by ICP fit, with **the reason in plain words** for each company.
  - Export a Monday list sized for 3 BDRs × 25 new accounts/day × 4 days = 300 a week.
  - BDRs run a multi-step sequence (email, LinkedIn, call). Each contact row carries email, email status and LinkedIn URL, with blanks where the vendor has none. **The vendor has no phone field.** Leave the phone column empty and say so in the README as a known gap and a "next step".
  - Next week's file **adds and updates without duplicates and without overwriting good data.**
  - Outputs: the account list and the contact list (CSV), committed to the repo.
- **Task 2: follow-up tool for AEs.** Goal: after any first call, **any AE can make a ready-to-send email and one-pager without my help.** AEs are not technical.
  - Simple interface: the AE puts in the transcript and the company, and gets back the email and the one-pager (PDF).
  - Works for **any** call, not only Brandtwerk. In the interview they'll give a new transcript and an AE will try it live. Hardcode nothing about Brandtwerk, Lena or the language.
  - The one-pager is **as personalised as possible** (company data, their framework, deadline, pains, stack, next step, logo).
  - **Nothing made up:** every fact comes from the transcript or our data. **Open points are marked for the AE** (promises and open questions alike).
  - Automated checks on what the AI writes, plus a review step where the AE approves before anything is sent.
  - Test case: Brandtwerk call; assume "today" = **4 March 2026** (the day after the call). Outputs: the email and the PDF, committed to the repo.
- **Task 3: launch to AEs.** A Slack message (**≤500 characters**: what the tool does, why it helps, what to do now) and a Loom (**≤3 minutes**) showing how an AE goes from a call to a ready-to-send email and one-pager. Both speak to AEs, not to Secfix's reviewers, in plain non-technical words.
- **Overall guidelines (apply to every task):**
  - **One command** runs each task. A colleague can run and maintain it without me.
  - **Running it twice in a row** gives no duplicates and no unnecessary API **or LLM** calls.
  - **When the API fails or rate-limits,** the pipeline keeps going and logs what happened. One bad company never stops the run.
  - Python. A Git repo on GitHub or GitLab with no secrets in it.
  - Say where an LLM is used, where plain code is used instead, and why.
  - **Depth beats breadth.** If time runs short, finish what matters most and write down what's next.
  - All data is fictional. Never add real personal data.
- **Submit:** the repo (private with lilian@secfix.com invited with read access, or public). The README must cover: how to run each task, an architecture overview (a Mermaid diagram), decisions and trade-offs including what was left out and why, assumptions, what breaks at 50,000 companies and how to fix it, what to build next and its impact on the pipeline, and which AI tools were used for which part. Also: the Task 1 CSVs, the Task 2 email and PDF, and the Slack message and Loom link (in the README or a Notion page).
- Questions go as a reply to the Secfix email. If there's no answer in time, make an assumption and write it down in the README.

### Traps in the kit (reviewers check these)

| Area | Trap | Rule |
|---|---|---|
`companies.csv` columns: `Company Name;Website;Country;City;Employees;Industry;Source;Notes`. It has 2,978 rows.

| Area | What's in the data (verified) | Rule |
|---|---|---|
| Countries | 25 spellings plus 127 blanks. DACH: Germany, `Germany ` (trailing space), germany, GER, DE, Deutschland, Austria, austria, Österreich, AT, Switzerland, Schweiz, Suisse, CH. Non-DACH: NL, Netherlands, France, FR, UK, United Kingdom, PL, Poland, US, USA, United States | Map to DE/AT/CH or a non-DACH code. Blank → fill from the vendor's `country_code`, else the domain TLD (.de/.at/.ch), else "unknown" (keep it, flag it). Non-DACH → excluded with a reason |
| Websites | 1,566 bare, 535 http(s), 481 www, 126 emails, 116 LinkedIn, 154 empty. Also **76 with a comma instead of a dot** (`prismaworks,de`, `netflow,co,uk`), 140 with capitals, 292 with a path | Lowercase, trim, replace commas with dots, strip protocol, www, path and the email local part. LinkedIn or empty → no domain |
| Duplicates | 234 domains repeat (468 rows), giving 2,474 unique domains. Brandtwerk: 5 rows → 3 companies (brandtwerk-software.de ×2 Ingolstadt, brandtwerk.de ×2 Nürnberg, brandtwerkdigital.io). Duplicate rows disagree (e.g. "51-200" vs "114" employees, one industry blank) | Key = clean domain; with no domain, normalized name (legal forms stripped, lowercase) + city. Never name alone. Merge keeps the best value per field and lists every source row |
| Employees | Integers, ranges ("1-10", "11-50", "51-200", "201-500"), "ca. N", "N Mitarbeiter", "N employees", "-", "unknown", "n/a", blank | Parse to min/max (a single number → min = max). Unknown → keep and let the vendor decide. The vendor value wins |
| Industry | 60 labels + 258 blank, German and English (Softwareentwicklung, Systemhaus, Maschinenbau, Fahrzeugbau, Automobilzulieferer, Medizintechnik, Bau, Einzelhandel, Werbeagentur, Krankenhaus, Versicherung, Hochschule, Logistik…) | `config.yaml` maps each label to an ICP group: tech / tech-near / not-fit / unknown. Unclear ones (IT Consulting, Logistik, Transport) are assumptions → README |
| Notes | Exactly 5 values: "not interested 2024", "hot lead (old)", "wrong contact", "call back Q1", "already has ISO?" | Flags shown to BDRs, never exclusions or facts. "already has ISO?" gets checked against vendor `certifications` |
| Source | Partner list, LinkedIn Sales Nav export, Old CRM export, Webinar, Messe it-sa 2025, blank | Keep all sources of merged rows; optional small priority signal |
| CSV vs vendor | They disagree on employees and industry | The vendor wins, with the CSV as fallback. Record `<field>_source` |
| Customers/competitors | 53 rows match by domain; 52 more match only by normalized name, often with a **different** domain (AutoData GmbH `autodata.tech` vs customer `autodata.com`; IsarWorks `isarworks.io` vs `isarworks.de`). Competitors also appear in the list (CertiFlow `certiflow,io`) | Exclude on a domain match, or a name match where either side has no domain. Name match + different domain → exclude as "possible customer – review" (contacting a customer is worse than losing one lead). Question for Secfix; note in README |
| Enrichment API | Auth: `Authorization: Bearer dn_test_…`. `/lookup?domain=` → `status: ok` (company), `status: moved` (`new_domain`, **HTTP 200**), 400 `invalid_domain` (anything with `/ : @ space`, `www.`, or no dot), 404 `not_found`. 5 req/s → 429 `rate_limited` **with** `Retry-After`. 10k/day → 429 `quota_exceeded` **without** Retry-After (stop, don't retry). ~3% random 503. ~1% responses take 4 s. `X-Quota-Remaining` header on every response. Logo calls count against the quota; ~20% `logo_url` null, ~5% links 404 | Token bucket at ≤4 req/s. Timeout ≥10 s. Retry 503 and `rate_limited` with backoff (max 3–5). On `quota_exceeded` or a low `X-Quota-Remaining`, stop calling and finish with what's cached. Follow `moved` once and record the new domain. Cache every final response, **404s included**, in SQLite |
| Company fields | `id, name, domain, country_code, city, employee_count, industry, founded_year, certifications, last_funding{months_ago, amount_eur}, logo_url, open_roles` | `open_roles` mixes security and non-security roles ("IT Security Manager (m/w/d)" vs "Senior Backend Engineer"). Only security titles count as the hiring signal. Automotive + no TISAX in `certifications` = signal |
| People endpoint | `/companies/{id}/people?page=N`, 10 per page with `next_page`. Fields: first/last name, title, email (sometimes null), `email_status` (verified, catch_all, invalid, unknown), linkedin_url (sometimes null), `still_at_company`, `last_verified_days_ago` (1–400) | Title map in `config.yaml` covers German/English variants (Geschäftsführer/in, Co-Founder & CEO, IT-Leiter, Leiter IT, Teamlead IT, Informationssicherheitsbeauftragter, Qualitätsmanager, Quality & Compliance Manager…). Drop: not at company, invalid email, excluded roles. Rank verified > catch_all/unknown, then recency. Non-persona roles (CFO, COO, Datenschutzbeauftragter, Software Engineer, Product Manager…) are not contacts unless `personas.md` says so |
| Next week's file | The API has a data release setting `DATANEST_SNAPSHOT` (1 = now, 2 = next week). In snapshot 2 some employee counts change and some CEOs leave (old CEO `still_at_company=false`, new CEO added) | Test the weekly upsert with snapshot 2: updated vendor fields refresh, departed contacts are marked inactive (not deleted), new ones are added, nothing duplicates, BDR-edited fields stay. Re-enrichment needs a cache expiry (or a `--refresh` flag) so the cache doesn't hide new data |
| Transcript | Promises: Jira integration, price range, automotive reference call. Next step: demo with CEO Michael Brandt, **Thursday 12 March 2026, 10:00** (Lena sends the invite). Deadline "end of June" → June 2026. Framework said as "TISAX, assessment level 2" | Promises → `[AE to confirm: …]`. Write "TISAX AL2". Email goes to Jana and Tobias (the attendees), not Michael |
| Transcript (internal) | "budget approved", consultancy quote ~€45k / six months, "roughly a third of our revenue", opinion of CertiFlow | **Never** in the email or one-pager. An automated check enforces it |
| Transcript vs data | The transcript says "around 85 people"; the CSV says "ca. 80"; the vendor may say something else | The one-pager uses one value with a known source. When sources disagree, prefer the transcript (newest, first-hand) and show the conflict to the AE |

## 4. Architecture

```
secfix-gtme/
  gtm/          # Task 1: clean, dedupe, exclude, enrich, merge, score, contacts, export
                #   + ai_fill.py (optional AI gap-filling) + ai_reasons.py (optional AI talking points)
  followup/     # Task 2: transcript, extract, fields, dates, company, write, checks, render, pipeline.py, app.py (Streamlit)
  playbook.yaml # Task 2: Secfix phases, supported integrations, EN/DE labels
  common/       # api_client (rate limit, retry, cache), db, config, logging
  config.yaml   # ICP weights, signals, personas, title map, industry map, BDR capacity
  data/         # starter-kit inputs
  output/       # accounts.csv, contacts.csv, excluded.csv, email + PDF
  tests/        # one test per tricky rule
  NOTES.md      # decision and bug log -> becomes the README decisions section
  .env.example
  README.md
```

- Task 1 runs with `python -m gtm.accounts --input data/companies.csv` (supports `--limit N` for quick runs).
- Task 2 runs with `streamlit run followup/app.py`, and the CLI is `python -m followup --transcript ... --company ...`.
- **Plain code** is the core of Task 1 and every check in Task 2. **An LLM (Claude API)** is used for: transcript extraction (strict JSON, each fact with a source quote or data field), email and one-pager drafting, a cached fallback that maps unknown job titles to personas, and the two **optional** Task 1 add-ons below.
- A rerun with the same inputs makes **zero** API or LLM calls (SQLite cache).

### Task 1 pipeline order

1. **clean**: normalize every field.
2. **dedupe**: one row per company.
3. **exclude pass 1 (no API):** customers/competitors by CSV domain and name, known non-DACH, and the optional CSV pre-filter.
4. **domain recovery**: twin match, then candidates, then optional AI, each verified by `/lookup`.
5. **lookup**: follow `moved` once.
6. **exclude pass 2 (vendor data):** customers/competitors checked again against the **vendor domain, the `moved` new domain and the vendor name** (a recovered or moved domain can turn out to be a customer), plus vendor country, size and industry against the ICP.
7. **merge**, then **score + reason**, then **rank**.
8. **people, for the top N only:** title → persona, filter, pick 1–3.
9. **No usable contact** → the account is flagged "no contact" and moves to the backlog. The next-ranked account fills its slot, so the Monday list only holds accounts a BDR can actually start.
10. **export.**

### Title → persona mapping (`config.yaml` + `contacts.py`)

Don't list every permutation. **Normalize, then match keyword rules in order:**

- **Normalize:** lowercase; strip gender tags `(m/w/d)`, `(w/m/d)`, `(f/m/d)`; turn `&`, `/`, `-` and commas into spaces; handle German feminine endings (`geschäftsführerin` → `geschäftsführer`, `leiterin` → `leiter`); umlauts → both forms (`ä`/`ae`).
- **Excluded roles are checked first, because they win.** "Assistant to the CEO" contains "CEO" and "Working Student IT" contains "IT", but both are excluded. Keywords: assistant/assistenz, werkstudent/working student, intern/praktikant/trainee, sales/vertrieb/account executive/business development, marketing, hr/human resources/personal/recruiting, office manager.
- **Then personas, most specific first:**
  - security: ciso, chief information security, information security officer, informationssicherheitsbeauftragte(r), it security manager, isb
  - exec: ceo, geschäftsführer, managing director, founder/co-founder/gründer, inhaber, vorstand
  - tech: cto, chief technology, vp engineering, head of engineering, technischer leiter
  - it: head of it, it-leiter, leiter it, it manager, teamlead it, it-verantwortlicher
  - quality/compliance: head of quality, qualitätsmanager/qualitätsmanagement, quality & compliance, compliance manager
- Security must be checked before `it`, because "IT Security Manager" contains "IT Manager".
- **Persona order by vendor employee count** (`personas.md`): ≤100 → exec, tech, it. >100 → security, it, tech, quality/compliance.
- **Not personas** unless `personas.md` changes: CFO, COO, kaufmännischer leiter, datenschutzbeauftragter, security engineer, software engineer, product manager, customer success. These are assumptions to list in the README.
- **Unknown titles** → the cached LLM fallback (optional), else "unmapped". The run log lists every unmapped title with its count. Add a rule whenever a new one shows up.
- **Tests are data-driven:** collect the distinct titles from the cached people responses and assert each one maps to the expected persona or exclusion. Include the traps above.
- Contact ranking within a persona: `still_at_company` true (required) → email `verified` > `catch_all`/`unknown` (`invalid` dropped) → lower `last_verified_days_ago`.

### Task 1 optional AI layer (off by default, a complement to plain code)

Switched on with `ai.enabled` in `config.yaml` or `--ai` on the command line; `--ai-limit N` caps how many companies it touches. **With it off, the pipeline produces the full, correct output on its own.** The AI only fills gaps that plain code and the vendor couldn't, and it never overwrites a CSV or vendor value.

Flow per company, after clean → dedupe → exclude → enrich:

1. **Gap check (plain code):** decide which ICP inputs are still missing: domain, country, employees, industry.
2. **No domain (270 rows: LinkedIn URL or empty). Plain code first, always on** (in `clean.py` / `dedupe.py`, not the AI layer):
   - a. **Twin match:** another row with the same normalized name + city has a domain → use it (resolves 31 rows, 0 API calls).
   - b. **Candidate domains:** build stems from the LinkedIn company slug (`linkedin.com/company/holzwareanalytics` → `holzwareanalytics`), the full name slug (legal form stripped, umlauts → ae/oe/ue, non-alphanumerics removed; this matches 76% of known domains) and the first word of the name. Combine each stem with TLDs in order: the country TLD (.de/.at/.ch) first, then `.com .io .cloud .tech` (TLD list in `config.yaml`). Try them with `/lookup` and **stop at the first verified match**: the vendor company's normalized name matches (and the city, if known). `domain_source = "derived+vendor_verified"`. Cap the tries per company in config, and respect the quota guard.
   - c. **Optional AI (`--ai`):** only for companies still unresolved after (b). Claude suggests up to 3 domains with a confidence and a reason, and each is verified with `/lookup` the same way (`domain_source = "ai+vendor_verified"`). None verified → domain stays empty, flagged "no domain found".
3. **Still missing industry after the vendor** → Claude classifies the industry into an ICP group **from the company name and the CSV label only** (e.g. "…Maschinenbau SE" → tech-near), with a confidence.
4. **Never AI-estimate employee counts or certifications.** The companies are fictional and there's no source, so a number would be invented. Unknown size stays unknown and the account is flagged "size unknown – BDR to check".

Rules for every AI value:

- Stored in its own column with `<field>_source = "ai"` and `<field>_confidence` (0–1). Plain-code and vendor values always win.
- The score uses AI values only above `ai.min_confidence` (config), and the account is flagged "AI-assisted".
- Strict JSON output, validated with pydantic, cached in SQLite by input hash (a rerun costs 0 calls), cost logged per run.
- Vendor calls made to verify AI domains count against the quota guard like any other call.

### Vendor call budget (10,000/day)

Spend calls only where they can change the result:

- **Pre-filter before any lookup**, using only safe CSV facts: customers/competitors, and a known non-DACH country. Optional, in config (`prefilter.csv_industry_size`, default on): also skip rows whose CSV industry is clearly not-fit or whose CSV size is clearly outside 10–500. This cuts lookups from ~2,460 to ~1,600 unique domains. Trade-off for the README: the vendor might have corrected a wrong CSV value for some of these.
- **Domain recovery only for pre-filtered rows** (155 of the 239 unresolved), with at most 3 tries each (`domain_recovery.max_tries`), country TLD first, stopping at the first match.
- **People calls only for the top accounts** (this week's 300 plus a buffer), page by page, stopping once 3 persona matches are found.
- **Logos only in Task 2**, for the one company in the call.
- Everything is cached, **404s included**, so a rerun makes 0 calls. The run log prints calls used per stage and `X-Quota-Remaining`.
- Rough budget: ~1,600 lookups + ≤465 recovery tries + ~1,000 people pages ≈ 3,000 calls, leaving room for next week's file.

**No web search for domains.** All kit companies are fictional (kit README), so a web search finds nothing, or worse, a real company with a similar name ("AutoData", "Codesoft"). That would bring in a wrong real domain and real data, which the kit forbids. Any domain guess, AI or rule-based, still needs one vendor `/lookup` to confirm it, so the AI doesn't save calls; it only changes which candidates get tried.

### ICP reason: plain words + AI talking points

- `reason` (always, plain code): built from the score components, e.g. "Automotive supplier, 85 staff, raised €6M 11 months ago, hiring an IT Security Manager, no TISAX." Same inputs give the same text. It's testable and it's the source of truth.
- `talking_points` (optional, `ai.talking_points`): 2–3 short bullets a BDR can use in the first email or call, **written only from that account's fields** (vendor data, signals, CSV notes, persona of the top contact) — e.g. why TISAX matters for an automotive supplier, an angle on the open security role. No outside facts (the companies are fictional). Each bullet names the field it came from. A plain-code check drops any bullet that mentions a number or name not present in the account's data.
- Generate talking points only for the top 300 (this week's assigned list), not the backlog, to keep cost and time low.

### Running and testing the AI layer

- Tests **never call Claude or the vendor**. They use mocked responses and cover: domain accepted only after a vendor name match; low confidence is ignored in scoring; AI never overwrites vendor/CSV values; talking points with an unknown number or name are dropped; a cached rerun makes 0 calls; `ai.enabled: false` gives the same output as before.
- Smoke run on real APIs: `--ai --limit 20`. Full run: `--ai` with no limit (the run log shows calls, cache hits and cost).
- The README explains why: the AI fills gaps only where data is missing, is verified wherever a source exists (domains via the vendor), and is labelled and confidence-gated everywhere else.

### Task 2 checks (plain code, all must exist)

What `followup_brief.md` requires:

- **Email:** from the AE to **everyone on the call**, in the call's language, **≤150 words**, friendly and direct with no buzzwords. Structure: (1) thanks + one sentence on their situation, (2) 2–3 bullets on what we heard (goals, deadline, pain), (3) agreed next step with date and time, (4) what the AE promised to send or check, (5) sign-off with the AE's name. Subject line like the examples: `<Company> × Secfix: summary and next steps`.
- **One-pager:** max one page, PDF in the `onepager_template/` design. Logo top right if the vendor has a working one, else the company name. Sections: (1) title `<Company> × Secfix: <framework> by <deadline>`, (2) Your situation (company, location, employees, industry, what they do, where they stand), (3) Why now (trigger + deadline), (4) How we get you there (3 steps tailored to their tools, framework and team), (5) Timeline from today to the deadline based on what the AE said, (6) Next steps (who, what, when), (7) Open questions. In German calls the headings are German (see the Medivio example).
- **Rules:** only facts from the call or our data; anything unclear or promised (prices, integrations, references) → `[AE to confirm: …]`; nothing internal (their budget, revenue numbers, opinions of competitors, **our internal notes**, e.g. CSV notes like "hot lead (old)"); framework names exactly "ISO 27001", "TISAX AL2", "SOC 2".
- The examples put the price range under Open questions even when the email doesn't mention it. Follow that.

### One-pager JSON (the contract with `render.py`)

The LLM step produces this JSON, validated with pydantic before rendering. Fields, from `example_kleefeld_data.json`:

- `language` ("en"/"de"), `company` (full name), `company_short` (no legal form; used in the platform screenshot)
- `company_logo`: a file path **relative to the JSON file**, a `data:` URL, or `null` → the company name shows as a chip instead. Fill it from the vendor `logo_url`, fetched once with auth and cached. A 404 or a null logo gives `null`, never a crash.
- `contact_first_name`: the main contact (the most senior attendee). `render.py` writes "Hi <first name>!" on the platform screenshot.
- `framework` (exact spelling), `deadline` (as said, e.g. "end of June")
- `situation`, `why_now`: short paragraphs
- `steps`: exactly 3 × `{title, text}`
- `timeline`: 3–5 × `{when, what}`, from today to the deadline, based on what the AE said (e.g. "3–4 months from kickoff")
- `next_steps`: `{when, what}` items (who does what by when)
- `open_questions`: a list of strings
- `ae`: `{name, email}`. AE emails aren't in the transcript, so keep an AE directory in `config.yaml` (fictional, e.g. Lena Vogt → lena@secfix.example).
- `labels`: every heading. English values are in the example. **German calls need a German label set** in `config.yaml` (Ihre Ausgangslage, Warum jetzt, So kommen Sie ans Ziel, Zeitplan, Nächste Schritte, Offene Fragen, by → bis).

Rendering:

- `render.py` is a command-line script (`python render.py data.json out.pdf`) with no importable function. Keep the kit file unchanged and call it from our code, or write a small `render_onepager(data, out_path)` wrapper that uses the same template and assets. The kit README allows rendering differently "as long as the result looks like this".
- The page is a fixed A4 with no automatic overflow. Long text gets cut off or spills onto a second page. **Check:** the rendered PDF has exactly 1 page, the page content doesn't overlap the footer, and each field stays under a length limit (set in `playbook.yaml limits`, per language).
- Markers: drafts keep `[AE to confirm: …]` exactly as the brief says. In review, the AE either fills in each answer or keeps it as an open question. The kit's own example phrases those for the customer (e.g. "Price range for your scope (Lena)"). Approve stays blocked while raw markers remain in the email, unless the AE overrides it. This is an assumption to note in the README and to ask Secfix about.

Checks: every fact is traceable to a transcript quote or a data field · email ≤150 words and all 5 parts present · all 7 one-pager sections present and it fits on one page · framework names spelled exactly · nothing internal (budget, € amounts, revenue share, competitor names or opinions, CSV notes) · every promise appears as `[AE to confirm: …]` in both outputs · the email goes to all attendees and is signed by the AE · the next-step date is real, after "today", with a matching weekday · the output language matches the call · the title follows the format. The Approve button stays blocked while any check is red, unless the AE overrides it with a note.

Error messages in the app are written for a non-technical AE (what went wrong and what to do), never a stack trace.

### Task 2 design (decided 9 Dec, updated 10 Dec)

**Pipeline** (`followup/`, one step per file, each with `run(...)`, the orchestrator in `followup/pipeline.py`):

1. **`transcript.py` (code):** `normalize()` turns any export (kit markdown, `Name:`, timestamped, VTT/SRT, `Speaker 1:`, plain paragraphs) into turns; `number_turns()` gives `[T07] Name: text`, the text Claude reads. No header parsing in code: **Claude reads the header** (date, language, attendees, AE) in the extraction, and code checks the names/quotes are really in the transcript. Unusable input (empty, too short) → a plain AE message.
   **`fields.py` (code):** resolves every field in the order transcript → our data → AE → marker, at the level set in `config.yaml followup.fields` (required → AE form, important → marker, optional → omitted + note), and feeds the app's "Data used" panel.
2. **`company.py` (code):** get the company context.
   - The company is in the Task 1 DB → use the stored vendor data (0 new calls).
   - It isn't → `/lookup` by domain (entered by the AE, or taken from attendee emails), cached.
   - Logo: fetched once through `api_client.fetch_json(..., binary=True)`, cached as a `data:` URL; a 404 or null logo gives `null`, and the company name shows instead.
   - Only `CUSTOMER_SAFE` vendor fields (name, domain, city, country, employees, industry, founded, certifications) reach the writer; `last_funding` and `open_roles` stay out. People who left are skipped; an `invalid` email becomes blank (AE form). Pages capped by `followup.max_people_pages`.
   - People endpoint: match attendees by name to get their **titles and emails** for the email's To line.
   - Task 1 internal fields (score, reason, talking points, CSV notes) are **never** passed to the LLM writer. Only customer-safe vendor fields go in.
3. **`extract.py` (LLM call 1):** strict JSON, validated with pydantic: situation, what they do, pains, stack, frameworks (primary + later ones), deadline phrase, trigger, next step (who, what, **date phrase as said**, time), AE promises, open questions, AE timeline statements ("3–4 months from kickoff"). **Every item has `source`**: an exact transcript quote or `vendor.<field>`. Internal items (budget, money amounts, revenue share, competitor opinions) are extracted into a separate `internal` list, so the writer and the checks know what to keep out.
   **Answer format:** one JSON object in the reply, validated with pydantic (`models.Extraction`); the schema is appended to `prompts/extract.md`. Not the API's strict structured output: it rejects this schema ("compiled grammar is too large").
   **Single pass only:** `count_tokens` first (logged with the cost); above `followup.single_pass_max_tokens` → a plain AE message, no call. `max_tokens`/invalid JSON/refusal → a plain message, never a partial brief. Cached, so a rerun makes 0 calls. Chunking very long calls → README "build next".
4. **`dates.py` (code, verify + format only):** **Claude resolves** each date phrase to a real date (with the quote) in the extraction; code **verifies** it: after the call date, any weekday in the quote matches, any day number in the quote matches ("next Thursday… the 12th" said on Tue 3 March → 12 March; 5 March fails). Then it formats the dates in the kit styles. It checks month, quarter, KW, year and time too. **Timeline:** `timeline_frame()` computes verified anchors from the AE's own statements + today + the deadline (kickoff, preparation window, ready earliest/latest, deadline label, "kickoff needed by <date>" only when the duration came from the AE, a tight flag); with no AE duration it uses `playbook.yaml frameworks.<name>.typical_prep_months`. The **writer lays out the 3–5 milestones** on that frame (the kit examples don't follow one formula), and `check_timeline_labels()` verifies them: months or ranges only, in order, nothing after the deadline. A date that fails verification becomes the field's `[AE to confirm: …]` marker.
5. **`playbook.yaml` + `write.py` (LLM call 2):** draft the email and the one-pager JSON **from the extracted facts, resolved dates, company data and the playbook only**. Few-shot with the two kit examples for tone and length (EN or DE to match the call).
   - **Claude writes only the prose** (`models.Draft`: intro, heard bullets, next-step phrase, promise sentence, marker labels, situation, why_now, 3 steps, timeline, one-pager next-step lines). **Code assembles the layout** (subject, greeting, headings, both date formats, every marker, sign-off, `OnePager` JSON), so the format always matches the kit. Claude gets a `facts` JSON built in code: never the brief's `internal` list, Task 1 notes or funding.
   - Markers: each promise to check (kind ≠ `send_material`) → `[AE to confirm: <Claude's short label>]` after the promise sentence AND under open questions; the brief's open questions follow; the price range is added when no price promise exists. `keep_as_question()` rewrites a kept marker in the kit JSON style at review.
   - Main contact (`contact_first_name`) = the most senior attendee by `config.yaml followup.seniority` (exec > tech > security > it > quality). German greeting: Herr/Frau only as said in the call, else the full name + a note.
   - `attempt` (Regenerate) is part of the cache key; the Claude call reuses `extract.ask_claude` (schema + step name).
   - `playbook.yaml` (Secfix content, editable): per framework, the phases and wording, and the **supported integrations list** (Microsoft 365, Azure, Intune, Google Workspace, AWS, GitHub, as named in the kit). The 3 steps name only the customer's tools that are on the list. A tool they mentioned that isn't on it (e.g. Jira) becomes `[AE to confirm: <tool> integration]`.
   - Labels per language (EN/DE) for the template.
6. **`checks.py` (code):** every check listed above, plus: each fact's quote is really in the transcript (exact or near-exact match); each vendor fact matches the vendor value; no item from the `internal` list or any competitor name from `competitors.csv` appears; resolved dates match the email text; the PDF has exactly 1 page.
   - As built: each check returns `{name, ok, level, detail}`; level `error` blocks Approve (AE override with a note), `warning` doesn't. A quote found in another turn is a warning; nowhere in the transcript is an error. "Vendor fact matches" is enforced as **every number in the customer text must appear in the writer's facts or the formatted dates** (facts minus our own limits/word budget). Leak words live in `config.yaml followup.leak_patterns` (money, revenue, budget, other_offers, our_notes; EN + DE); competitor AND customer names come from the `exclusions` CSVs; the Task 1 CSV note is checked too. Also: only tools from `playbook.yaml integrations` may appear in the steps, and no vendor contact who wasn't in the call may be named. `blocking()` = red checks + open markers. The layout checks (overflow, exactly 1 page) need the rendered page, so they are built in `render.py` (module 8).
7. **Review (`app.py`, Streamlit):** the AE pastes or uploads the transcript and picks the company (search the Task 1 DB, or enter a domain). Screen layout: email on the left, one-pager preview on the right, checks as green/red badges, every field editable, `[AE to confirm]` markers highlighted. Approve is blocked while raw markers or red checks remain, unless the AE overrides with a note. "Regenerate" reruns only the writer, without re-extracting.
   - As built: "Check again" = `pipeline.recheck()` (checks + render on the AE's edits, no new draft); Approve always re-checks first. After review, a promise marker that's gone was answered, so `checks.run(reviewed=True)` makes "promises marked in both" a warning and drops the email's "one marker per promise" rule (open markers still block). The preview is `onepager_preview.png` (taken by `render.check_layout`): Chrome won't show a PDF in Streamlit's sandboxed frame, and embedding the HTML would run Claude's text with access to the app. Each click opens its own clients (SQLite connections can't cross Streamlit's threads).
8. **`render.py` wrapper + export:** PDF via the kit template; the email as `.txt` (To, Subject, body) and `.eml`; optional `.ics` for the next step (Lena promised the invite). All outputs go to `output/<company>/`.
   - As built (`followup/render.py`): the kit `render.py` runs **unchanged** as a subprocess (it can't be imported: it renders on load). `check_layout` fills the same template in headless Chromium (print media) and measures each section against the footer. The rule comes from the kit's own page, where the footer's bottom sits exactly on the 11 mm margin: overlap or footer past the page edge → **error** naming the sections below the footer line; footer in the bottom margin but on the page → **warning** ("page is full"). `check_one_page` counts pages with `pypdf`. `.eml` = plain + HTML (real bold) + the PDF attached; `.ics` only for a verified date, 60 min (ASSUMPTION).
   - The first real FeinCore draft spilled onto page 2 although every field was under its limit, so `playbook.yaml limits` are now set just above the kit examples. **Pipeline (module 9):** when the layout check is red, ask the writer once to shorten (a new attempt with the measured problem), then re-check; the AE sees the result either way.

**Task 1 link:** Task 2 reads the Task 1 database read-only and falls back to a vendor lookup when the company isn't there. Task 1's score, reason, talking points and notes appear only in an **AE-only side panel**, never in the email or one-pager. The panel shows a warning if Task 1 excluded the company (customer, competitor, outside the ICP).

**Leak review (optional, after the code checks):** Claude compares the draft against the extracted `internal` items and flags **reworded** leaks ("comparing us with another vendor", "a big share of their business") as a warning for the AE. It never passes anything automatically; the code checks stay the hard gate. As built: `checks.leak_review()`, switched by `config.yaml followup.leak_review`, cached per draft (~$0.01), prompt in `prompts/leak_review.md`. It is told not to flag the trigger as stated ("your biggest customer requires …"), only what it reveals beyond that.

**German is a first-class language, not a translation.** Every item below needs a test:
- **Header reading (Claude):** English and German labels (Date/Datum, Participants/Teilnehmer, held in/gehalten auf), or no header at all. The language check in code counts common German vs English words and must agree with Claude.
- **German date phrases (resolved by Claude, verified by `dates.py`):** "nächsten Donnerstag", "am 12.", "Donnerstag, den 12.", "Ende Juni", "Anfang/Mitte/Ende Q3", "KW 12", "in zwei Wochen", "um 10 Uhr", "10:00 Uhr". Output format per language: EN "Thu, 12 March, 10:00"; DE "Donnerstag, 12. März, um 10:00 Uhr" (as in the Medivio example).
- **Formal address:** German emails use "Sie" by default. Use "Herr/Frau <last name>" only if the call itself uses that form; otherwise use the full name or `[AE to confirm: Anrede]`. Never guess a gender.
- **Source quotes stay in the transcript's language**, never translated, and the quote check compares the original text.
- **Leak check** patterns cover German too: Budget, freigegeben, Umsatz, "ein Drittel", Angebot, money formats (`45.000 €`, `45k`, `EUR`, `Tsd.`).
- **Length limits per language** in config (German runs ~20–30% longer), plus the 1-page PDF check.
- **German template labels and German playbook wording** (Ihre Ausgangslage, Warum jetzt, So kommen Sie ans Ziel, Zeitplan, Nächste Schritte, Offene Fragen, "bis").
- Markers keep the format `[AE to confirm: <German content>]`, as in the Medivio example.
- The writer uses the example in the call's language as its few-shot (Kleefeld for EN, Medivio for DE).

**Output must match the kit examples' format exactly** (`followup_examples/`, `example_kleefeld_data.json`):
- **Two date formats per language:**
  - email (long): EN "Wednesday, 18 March, 15:00"; DE "Dienstag, 24. März, um 11:00 Uhr"
  - one-pager `next_steps.when` (short): EN "Wed, 18 March, 15:00"; DE "Di, 24. März, 11:00"
- **Email layout:**
  - `Subject:` line
  - greeting with a comma ("Hi Lea, hi Felix," / "Hallo Herr Huber,")
  - intro of 2 sentences: thanks + situation
  - heading "What we heard:" / "Was wir mitgenommen haben:" + 2–3 bullets
  - `**Next step:**` / `**Nächster Schritt:**` sentence with the long date
  - promise sentence ("As promised, I'll …" / "Wie besprochen kläre ich …") ending with the markers
  - sign-off "Best," / "Viele Grüße" (no comma), then the AE's **first name** only

  The `.txt` keeps the markdown bold; the `.eml` is sent as HTML with real bold plus a plain-text part.
- **One-pager prose patterns:**
  - situation: "<short name>, <city>, <N> employees, <what they do>. <where they stand today>."
  - why_now: "<trigger>. Your goal: <target> by <deadline>." / "… Ziel: …"
  - timeline `when`: months or ranges ("March", "April–June", "End of Q3"), never full dates
  - next_steps:
    - meeting: `when` = short date, `what` = "Demo with your CEO <first name> (<AE first name> sends the invite)"
    - a promise: `when` = "This week" / "Diese Woche", `what` = "<AE first name> sends …"
- **Open questions:** drafts show `[AE to confirm: price range]`. When the AE keeps one as an open question at review, the app rewrites it in the kit JSON style: "Price range for your scope (Lena)" / "Preisrahmen für Ihren Scope (Jonas)". The price range always appears under open questions when it wasn't settled in the call (as in both examples).
- **Format regression test:** a hand-written extraction fixture for Kleefeld (from example 1) goes through the code assembly (with the writer's prose mocked from the example), and the test asserts the subject, greeting, headings, bullet count, date formats, sign-off and one-pager JSON keys/labels match the kit example exactly. Same for Medivio in German.

**Any transcript format.** Claude reads the content; code only normalizes the shape:
- `transcript.normalize()` turns common exports into the same numbered turns `[T07] Name: text`:
  - kit markdown (`**Name:** text`)
  - `Name: text`
  - timestamped (`00:01:23 Name: text`, `[10:02] Name: text`)
  - Zoom/Teams **VTT/SRT** (cue numbers and timestamps removed, `<v Name>` tags read)
  - generic labels (`Speaker 1:`)
  - plain paragraphs with no labels (one paragraph = one turn)

  Timestamps are kept as metadata, never shown. Unknown formats still work, as paragraphs.
- **No header** (date, attendees, AE) is normal for other recorders. Claude extracts whatever the text reveals, and anything still unknown goes to the AE form (below).
- **Generic speaker labels** (`Speaker 1`): Claude proposes a mapping (who is the AE, who is the customer) with a quote as evidence. The AE confirms or fixes it in the app before writing.
- **Not usable:** empty, under ~150 words, not a sales call, or over the token limit → a plain message to the AE, no LLM write call.

**Missing data: three levels, decided per field in `config.yaml` (`followup.fields`):**

| Level | What happens | Fields |
|---|---|---|
| **Required → AE form** | The app shows a small form, pre-filled with what Claude found. The writer doesn't run until these are set | call date (every relative date depends on it), language, AE (dropdown from the AE directory), company, recipients (names + emails; vendor people match first, else typed in), primary framework |
| **Important → marker** | Filled with `[AE to confirm: …]` and highlighted. Approve is blocked until resolved | deadline (title becomes "… × Secfix: ISO 27001 by [AE to confirm: deadline]"), next step date/time, a promised item, location/employees when neither the transcript nor the vendor has them |
| **Optional → omit + note** | Left out quietly; the app notes it for the AE | stack (the steps stay generic, from the playbook), later frameworks, decision maker, logo (company name instead), pains/goals beyond what was said (the email needs ≥2 "heard" bullets; with fewer facts it uses what exists and shows a warning, never invents) |

Rules that apply everywhere:
- **Never fill a gap by guessing.** The order is transcript → our data (Task 1 / vendor) → AE input → marker. An AE entry in the form overrides the transcript (the form is pre-filled, so a change is a deliberate correction). Built in `followup/fields.py`; promises are not a field there: `write.py` turns each check-type promise into a marker.
- **Timeline with no AE statement:** use the playbook's typical duration for that framework, labelled "typical timeline (not discussed in the call)", with a yellow warning for the AE. It's Secfix's own content, not a customer fact.
- **No promises in the call:** email part 4 is dropped. The parts check accepts that when the extraction has 0 promises.
- **Several frameworks:** the primary one is the framework tied to the trigger or deadline; the others go to "later". If that's unclear → required field.
- Every gap and every source decision is shown in the app's "Data used" panel: field | value | source (turn / vendor / AE / marker).

Test fixtures (`tests/fixtures/`), one per format, each with expected output:
- `call_de.md` (German, kit format)
- `call_vtt.vtt` (Teams VTT, no header)
- `call_speakers.txt` (`Speaker 1/2/3`, timestamps)
- `call_plain.txt` (paragraphs, no labels, no date)
- `call_minimal.md` (no deadline, no next step, no stack, no promises)

Each test checks the format is normalized, the missing fields land at the right level, and nothing is invented.

**Conflicts:** when the transcript and the vendor disagree (e.g. 85 people vs a different vendor count), the transcript wins (newer, first-hand) and the app shows "vendor says X" to the AE.

**Optional extras (only after the above works):**
- **Reference suggestions, AE-only panel:** customers from `customers.csv` with the same framework, to help resolve the reference promise. Never in customer text.
- A "later" line for their other frameworks (e.g. "ISO 27001 next year") when the call mentions them.

**Not doing:** web research. The companies are fictional, and the brief allows only call or our data. It goes in the README as "build next", for real customers, as an AE-only context panel with sources.

**CLI (for tests and the submitted output):** `python -m followup --transcript data/call_transcript.md --company brandtwerk-software.de [--approve [--override "note"]]`, plus `--today`, `--call-date`, `--ae`, `--language`, `--framework`, `--regenerate N` to fill the AE form from the command line. As built (`followup/pipeline.py`): `run()` returns a state with `stage` problem / form / draft; `approve()` copies the final files into `output/<company>/approved/` with `approval.json` (a later draft never overwrites them) and is blocked by red checks or open markers unless a note is given. Exit codes 0 / 1 (problem) / 2 (form). A call with no date: once the AE gives it, `run()` reads the call again with that date (dates resolve); AE-typed values count as quote sources; a red `onepager_lengths` also gets the one shorten retry. "today" = call date + 1 unless `--today` (ASSUMPTION). Run logs go to `output/followup_logs/` (git-ignored).

**Tests (mocked LLM and API):**
- the Brandtwerk golden case: recipients, TISAX AL2, Thu 12 March 10:00, the three markers, no internal items
- a made-up **German** transcript for another company (`tests/fixtures/call_de.md`: ISO 27001, German dates, formal address, German internal "bait" like budget, revenue share and a competitor): German labels, German email, dates resolved, no leaks, 1 page
- each check, with one passing and one failing case
- date phrases: "next Thursday", "the 12th", "end of June", "Q3", "Ende September"
- a company not in the Task 1 DB → falls back to lookup
- a logo 404 → company name shown
- a cached rerun makes 0 LLM and API calls

## 5. Build rules (so live changes are easy and safe)

- **One rule lives in one place.** Weights, thresholds, personas, title and industry maps and BDR capacity go in `config.yaml`. Logic goes in small, clearly named functions. A live change should be one edit.
- **Small pure functions.** Parsing and scoring functions take values and return values, with no file or network access inside them, so they're easy to test.
- **Type hints** on every function.
- **Log, don't print.** Use the `logging` module (INFO/WARNING/ERROR) and write a run log to `output/`.
- **Never delete data silently.** Excluded rows keep a reason, and merged rows keep their source rows.
- **Don't over-engineer.** No classes, frameworks or abstractions unless a step clearly needs them. Ask me first.

### Structure (easy to learn, explain and change)

- **One pipeline step = one file**, named after the step (`clean.py`, `dedupe.py`, `exclude.py`, `enrich.py`, `merge.py`, `score.py`, `contacts.py`, `export.py`).
- Each step file has **one entry function, `run(df, cfg) -> df`**, plus small helper functions above it. The entry function is the only thing other files call.
- **One orchestrator** (`gtm/accounts.py`) lists the steps in order, so the whole pipeline reads top to bottom in ~15 lines:
  ```python
  df = clean.run(df, cfg)
  df = dedupe.run(df, cfg)
  df = exclude.run(df, cfg, stage="csv")
  ...
  ```
- Shared code (API client, database, config loading, logging) lives in `common/` only.
- **Predictable names:** `parse_*` (text → value), `normalize_*` (messy → clean), `is_*` / `has_*` (→ bool), `score_*` (→ points), `fetch_*` (API call), `load_*` / `save_*` (files, DB).
- **Column names are constants** at the top of each file or in `common/columns.py`, never typed by hand in several places.
- **Same order in every file:** module docstring → imports → constants → helper functions → `run()`.

### Code comments (detailed, aimed at a learner)

1. **Module header (docstring)** at the top of every file:
   - what this step does, in 2–3 plain sentences
   - where it sits: `previous step → THIS → next step`
   - input columns it needs and output columns it adds
   - the kit file or brief rule it implements (e.g. "ICP.md: 10–500 employees")
   - **LIVE CHANGES:** the config key or function to edit for likely interview changes
2. **Function docstring** on every function:
   - one line on what it does
   - `Args` and `Returns` in plain words
   - **an example**: `parse_employees("ca. 80") -> (80, 80)`
   - edge cases it handles (blank, "unknown", "n/a")
   - who calls it
3. **Block comments** above each logical block inside a function, explaining **why** the block exists, not what the syntax does. For example: `# Check exclusions before personas: "Assistant to the CEO" contains "CEO".`
4. **Explain the non-obvious line** right next to it: every regex (with an example match), every SQL upsert, retry/backoff, and pandas operations like `groupby`, `merge` and `apply`.
5. **Tags** that show up when searching the code:
   - `# LIVE CHANGE:` where an interview change would go
   - `# RULE (ICP.md):` / `# RULE (brief):` where a requirement is enforced
   - `# ASSUMPTION:` where we decided something the kit doesn't say (also listed in the README)
6. **Comment tests too:** each test's docstring says which rule or trap it proves.
7. Keep comments true. When code changes, update its comments in the same edit.

## 6. Change protocol (use this for every change, especially live ones)

1. **Restate** the requested change in one line and confirm it matches what was asked.
2. **Locate:** say which file and function, or which config key, will change. Read it before editing.
3. **Test first** where it fits: add or adjust a pytest test that fails without the change.
4. **Make the smallest edit,** shown as a diff I accept or reject.
5. **Verify:** run `pytest -q`, then a quick pipeline run with `--limit 50`, and show the relevant output.
6. **Explain** the change in 2–3 plain lines so I can say it out loud.
7. **Commit** with a clear message (`feat: add funding signal to score`) after I approve.

Practice drills I need to be able to do (treat these as the target for code structure): add a scoring signal · change BDR capacity · add a persona title · add a new check on AI output · run the tool on a German transcript · change the rate limit to 2/s.

## 7. Testing

- `pytest`, with tests in `tests/`. At minimum: country mapping, domain cleaning, employee parsing, Brandtwerk → 3 companies, customer exclusion by name, scoring reason text, the persona filter, each Task 2 check (one passing and one failing case each), and **a second run makes 0 API calls** (mock the client).
- A test that Task 2 works on a second, made-up transcript (a different company, in German), to prove nothing is hardcoded to Brandtwerk.
- A test that the pipeline keeps going and logs when the API returns 503, 429 or 404. Also: a `quota_exceeded` 429 stops calls without retrying; `moved` is followed once.
- Data-cleaning tests: comma domains (`prismaworks,de` → `prismaworks.de`), email → domain, LinkedIn → no domain, all 25 country spellings, every employee format.
- A weekly upsert test with snapshot 2: no duplicates, changed employee counts update, departed CEOs become inactive, the new CEO is added, BDR-edited fields are kept.
- Tests never call the real API or the LLM. Use cached fixtures or mocks.
- Run `pytest -q` before every commit.

## 8. Git

- Small commits per step, with conventional messages (`feat:`, `fix:`, `test:`, `docs:`).
- A branch for anything experimental. `main` should always run.
- Before the first push, check that `.env` isn't tracked (`git status`, `git log -p | grep -i key`).

## 9. Schedule

| Day | Goal | Done when |
|---|---|---|
| Tue 8 Dec | Setup + Task 1 steps 1–5 (clean, dedupe, exclude, enrich + cache) | Second run makes 0 API calls; Brandtwerk becomes 3 companies |
| Wed 9 Dec | Task 1 steps 6–8 (score, contacts, Monday list, weekly upsert) | accounts.csv and contacts.csv look right; a re-import creates no duplicates |
| Thu 10 Dec | Task 2 (extract, write, checks, Streamlit review, PDF) | Brandtwerk email and PDF pass every check; a second transcript also works |
| Fri 11 Dec | Task 3, README, tests, live-change rehearsal, submit | Repo shared; Slack message and Loom in the README |

If time runs short, cut in this order: Streamlit polish (keep the CLI + an approve prompt), then the LLM title fallback, then the logo fetch. **Never cut** the checks, the cache or the no-duplicates rerun test.

## 10. Open questions (assumptions until answered; log them in the README)

1. Is Monday's list the first 300 assigned, or the full ranked base? → Both: the top 300 assigned, the rest as backlog.
2. Do notes like "not interested 2024" exclude a company? → No: lower its priority and show a flag.
3. When the CSV and the vendor disagree, which wins? → The vendor, with the CSV as fallback and the source recorded.
4. Is the Claude API OK for Task 2? → Yes, and the README reports cost per run.
5. A company name matches a customer but the domain is different (e.g. AutoData GmbH `autodata.tech` vs customer `autodata.com`). Is it the same company? → Treat it as a possible customer: exclude it and flag it for review.
6. "Not a fit" industries and sizes: exclude them, or rank them low? → Exclude them with a reason. Companies of unknown size or industry stay until the vendor data decides.
7. The vendor has no phone numbers. Is email + LinkedIn enough for the call step? → Yes for now; phone enrichment goes under "build next".
8. Should `[AE to confirm: …]` markers stay in the sent version, or does the AE resolve them before sending? → The AE resolves or rephrases them during review, and Approve is blocked until no raw markers remain.
9. Can we guess domains for companies with no website (from the name and LinkedIn slug, verified by a vendor lookup), with an LLM as an optional last fallback? → Yes. Guessed domains are labelled with their source, and the vendor calls count against the quota.

## 11. Keep NOTES.md updated

After each step, add one or two lines to `NOTES.md`: the decision made and why, plus any bug hit and how it was fixed. This becomes the README's decisions section and my interview script.