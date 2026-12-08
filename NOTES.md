# NOTES

## Status (handoff: update after every step)

_Any assistant (Claude Code or Copilot) reads this first and updates it after each step._

- **Last updated:** 8 Dec 2026
- **Current:** Step 1, project setup (see CLAUDE.md §2)
- **Done:**
  - 1a. Kit moved to `data/`; `BRIEF.md` in the root
  - 1b. `.venv` created with Python 3.13.0
  - 1c. Kit packages installed; root `requirements.txt` pinned with `==`
  - 1d. `.gitignore`, `.env.example`, `.env` (key set, checked without printing), `NOTES.md`, `.github/copilot-instructions.md`
- **Next action:** 1e, `git init`.
- **Remaining in step 1:**
  - 1e. `git init -b main` → `git status` (confirm `.venv/` and `.env` are NOT listed) → first commit `chore: project setup and starter kit` only after Dash approves. Teach: working folder → staging → commit, branches, `git status`/`log`/`diff`, local vs remote.
  - 1f. In a second terminal: `source .venv/bin/activate && cd data && uvicorn enrichment_api.app:app --port 8000`. Verify `curl -s localhost:8000/v1/health` → `{"status":"ok"}`, then one lookup with `curl -i -H "Authorization: Bearer $DATANEST_API_KEY" "localhost:8000/v1/companies/lookup?domain=brandtwerk-software.de"` and read the status code, JSON and `X-Quota-Remaining`. Port must be 8000 (the vendor's `logo_url` hardcodes it). Teach: HTTP request/response, ports, status codes, Bearer auth.
- **After step 1:** Task 1 step 2, cleaning `companies.csv` (CLAUDE.md §3 "Traps" table, §9 schedule).
- **Open questions for Secfix:** is next week's file the full list again or only new/changed rows? (Assumption: either works, because we upsert by a stable key.)

## Decisions log (becomes the README "Decisions" section)

- **Python 3.13, not 3.15.** 3.15 is very new and prebuilt packages (pillow, playwright) may be missing. 3.13 was already installed. Note: `python3` points to different versions in different shells (pyenv 3.11.9 vs Homebrew 3.15), so always create the venv with `python3.13` explicitly.
- **Kit lives in `data/`**, not edited. Our pinned `requirements.txt` is in the root; the kit's file uses `>=` and covers only the kit.
- **"Next week's file"** ([BRIEF.md:35](BRIEF.md)) is a new raw CSV run through the same single command. The vendor's `DATANEST_SNAPSHOT=2` (found only in `app.py`, not documented) also changes vendor data. Test the weekly upsert with both a made-up week-2 CSV and snapshot 2.
- **Merge rule:** a blank or lower-trust value never overwrites a good one. The vendor beats the CSV; record `<field>_source`.
- **Kit vs CLAUDE.md mismatches found on 8 Dec:** BRIEF.md and data/ were missing (fixed); DATANEST_SNAPSHOT only in `app.py`; kit requirements not pinned; logo URLs hardcode port 8000.
- **AI tools:** Claude Code (main), GitHub Copilot as a fallback when Claude credits run out. Same rules for both via `.github/copilot-instructions.md`.
