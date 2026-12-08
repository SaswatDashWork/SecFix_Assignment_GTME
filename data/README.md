# Secfix GTM Engineer Challenge – Starter Kit

Everything you need for the take-home challenge. **All companies, people and the call are fictional.**
Please don't use real personal data and don't pay for any tool.

| File | What it is |
| --- | --- |
| `ICP.md` | Who we sell to and why |
| `personas.md` | Who our BDRs want to reach |
| `companies.csv` | ~3,000 companies from our market (semicolon-separated, messy like real data) |
| `customers.csv` | Our existing customers |
| `competitors.csv` | Our competitors |
| `enrichment_api/` | A local data vendor API ("DataNest"): company details and people. See its README |
| `call_transcript.md` | First call between our AE and one company from the list |
| `followup_brief.md` | What the follow-up email and one-pager must contain |
| `followup_examples/` | Two follow-ups from earlier calls |
| `onepager_template/` | Our one-pager design (HTML → PDF) with a rendered example |
| `.env.example` | Environment variables you'll need |

## Start the enrichment API (Python 3.9 or newer)

```bash
pip install -r requirements.txt
playwright install chromium   # once, needed to render the one-pager PDF
uvicorn enrichment_api.app:app --port 8000
```

Then open http://localhost:8000/docs. Your API key: any value starting with `dn_test_`.

Good luck, and reply to the email if anything is unclear.
