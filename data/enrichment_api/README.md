# DataNest Enrichment API (fictional)

A small local stand-in for a real B2B data vendor. All companies and people are made up.
Treat it like any external API: use the endpoints, don't read or change the files in this folder.

## Run

```bash
pip install -r requirements.txt
uvicorn enrichment_api.app:app --port 8000      # run from the starter_kit folder
```

Interactive docs: http://localhost:8000/docs

## Authentication

Every call needs `Authorization: Bearer <key>`. Any key starting with `dn_test_` works. In the interactive docs, click **Authorize** and paste the key (without "Bearer").

## Endpoints

| Method | Path | What it returns |
| --- | --- | --- |
| GET | `/v1/health` | `{"status": "ok"}` (no auth, no quota) |
| GET | `/v1/companies/lookup?domain=example.de` | Company profile for a **bare domain** |
| GET | `/v1/companies/{company_id}/people?page=1` | People at the company, 10 per page |
| GET | `/v1/companies/{company_id}/logo` | Company logo as PNG (the link is in `logo_url` of the company profile) |

`/lookup` answers:
- `{"status": "ok", "company": {...}}`
- `{"status": "moved", "new_domain": "..."}` when the company now uses another domain
- `400 invalid_domain` for anything that isn't a bare domain, `404 not_found` if the vendor doesn't know it

`logo_url` is `null` when the vendor has no logo, and like real vendor data some links don't work (`404`). Logo calls count against your limits too.

People have `title`, `email`, `email_status` (`verified`, `catch_all`, `invalid`, `unknown`), `linkedin_url`, `still_at_company` and `last_verified_days_ago`. Like real vendor data, not every person is useful or current.

## Limits (like a real vendor)

- **5 requests per second** per key. Above that: `429 rate_limited` with a `Retry-After` header.
- **10,000 requests per day** per key (resets when you restart the server). Above that: `429 quota_exceeded`. Remaining quota is in the `X-Quota-Remaining` header. Plan your calls.
- The vendor is not perfectly reliable: expect occasional `503` errors and slow responses.
