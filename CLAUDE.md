# CLAUDE.md — Secfix GTM Engineer take-home

Read this whole file at the start of every session. It's the project brief, the build plan and the working rules.

## 1. Who you're working with and how

- I'm Dash, applying for a GTM Engineer role at Secfix. I know GTM and automation well, but **Python, pandas, SQLite, Streamlit, pytest and VS Code are new to me.**
- The goal is a working submission **and** being able to explain and change any part of it live in the interview. Secfix allows AI use, including during the live changes, but I still have to understand every line.
- **Teach while you build:**
  - Work **one small step at a time** (one file or one function). Stop after each step and wait for me to say "next".
  - Before you write code, say in 2–3 lines what you'll build and why. Use Plan mode for anything bigger than one function.
  - After you write code, explain it in plain words: what each block does, what each new library call or flag does, and what could go wrong.
  - Every new concept (venv, `python -m`, a regex, an upsert, a pytest fixture) gets a one-line definition the first time it comes up.
  - After each file, ask me one short question to check I understood it, and suggest one function I should rewrite myself.
  - When something fails, show me how to **read the error message** first. Don't jump straight to a fix.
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
  followup/     # Task 2: extract, write, checks, render, app.py (Streamlit)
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
- **Plain code** for all of Task 1 and for every check in Task 2. **An LLM (Claude API)** only for: transcript extraction (strict JSON, each fact with a source quote or data field), email and one-pager drafting, and a cached fallback that maps unknown job titles to personas.
- A rerun with the same inputs makes **zero** API or LLM calls (SQLite cache).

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
- The page is a fixed A4 with no automatic overflow. Long text gets cut off or spills onto a second page. **Check:** the rendered PDF has exactly 1 page, and each field stays under a length limit set in `config.yaml`.
- Markers: drafts keep `[AE to confirm: …]` exactly as the brief says. In review, the AE either fills in each answer or keeps it as an open question. The kit's own example phrases those for the customer (e.g. "Price range for your scope (Lena)"). Approve stays blocked while raw markers remain in the email, unless the AE overrides it. This is an assumption to note in the README and to ask Secfix about.

Checks: every fact is traceable to a transcript quote or a data field · email ≤150 words and all 5 parts present · all 7 one-pager sections present and it fits on one page · framework names spelled exactly · nothing internal (budget, € amounts, revenue share, competitor names or opinions, CSV notes) · every promise appears as `[AE to confirm: …]` in both outputs · the email goes to all attendees and is signed by the AE · the next-step date is real, after "today", with a matching weekday · the output language matches the call · the title follows the format. The Approve button stays blocked while any check is red, unless the AE overrides it with a note.

Error messages in the app are written for a non-technical AE (what went wrong and what to do), never a stack trace.

## 5. Build rules (so live changes are easy and safe)

- **One rule lives in one place.** Weights, thresholds, personas, title and industry maps and BDR capacity go in `config.yaml`. Logic goes in small, clearly named functions. A live change should be one edit.
- **Small pure functions.** Parsing and scoring functions take values and return values, with no file or network access inside them, so they're easy to test.
- **Type hints and short docstrings** on every function.
- **Log, don't print.** Use the `logging` module (INFO/WARNING/ERROR) and write a run log to `output/`.
- **Never delete data silently.** Excluded rows keep a reason, and merged rows keep their source rows.
- **Don't over-engineer.** No classes, frameworks or abstractions unless a step clearly needs them. Ask me first.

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

## 11. Keep NOTES.md updated

After each step, add one or two lines to `NOTES.md`: the decision made and why, plus any bug hit and how it was fixed. This becomes the README's decisions section and my interview script.

Also update the **Status** section at the top of `NOTES.md` (done / exact next action / open questions). It's the handoff note when I switch to GitHub Copilot (which reads `.github/copilot-instructions.md`), so it must always be enough to resume without this chat.
