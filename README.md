# Downdetector API Notes

This directory contains a minimal example for calling the official Downdetector API.

## Files

- `ddapi_official_example.js`
  - Minimal Node.js example for:
    - `POST /v2/tokens?grant_type=client_credentials`
    - `GET /v2/companies/{company_id}/status`
    - `GET /v2/companies/{company_id}/messages/current`
- `extract_downdetector_embedded_stats.py`
  - Extracts `status`, latest `reportsValue`, and latest `baselineValue` from the HTML payload of `https://downdetector.com/status/<slug>/`
  - This does not use the official API
  - It depends on the page returning normal HTML instead of a Cloudflare challenge page
  - It prefers local `curl-impersonate-chrome`, keeps a cookie jar, and caches successful HTML for 5 minutes
  - If impersonation is unavailable or still blocked, it retries with normal `requests`
- `downdetector-api/`
  - Older unofficial scraper library that opens `downdetector.com/status/<company>/` with Puppeteer and parses chart data from page HTML.
  - This is different from the official `downdetectorapi.com` API.

## What was confirmed

- `https://downdetector.com/status/cloudflare/` is protected by Cloudflare challenge.
- Loading the page JavaScript alone is not enough to reliably access the site content in headless tooling.
- `https://downdetectorapi.com/` is a separate API service with documentation at:
  - `https://downdetectorapi.com/v2/docs/`
- The current docs describe an authenticated Enterprise API using:
  - `Basic` auth for token creation
  - `Bearer` auth for API calls

## Environment

Use one of these authentication methods:

1. Existing bearer token
2. Client credentials that can mint a bearer token

Required environment variables:

- `DD_API_BEARER_TOKEN`
  - Use this if you already have a bearer token.

or

- `DD_API_CLIENT_ID`
- `DD_API_CLIENT_SECRET`

Optional:

- `DD_COMPANY_ID`
  - Defaults to `32542`

## Usage

With an existing bearer token:

```bash
DD_API_BEARER_TOKEN='...' \
DD_COMPANY_ID='32542' \
node ddapi_official_example.js
```

With client credentials:

```bash
DD_API_CLIENT_ID='...' \
DD_API_CLIENT_SECRET='...' \
DD_COMPANY_ID='32542' \
node ddapi_official_example.js
```

Extract embedded recent report stats from the public page:

```bash
python3 extract_downdetector_embedded_stats.py cloudflare
```

Example output:

```json
{
  "slug": "cloudflare",
  "status": "success",
  "points_count": 96,
  "latest": {
    "__typename": "ChartDataPointType",
    "timestampUtc": "2026-03-24T21:40:28+00:00",
    "reportsValue": 2,
    "baselineValue": 2
  },
  "previous": {
    "__typename": "ChartDataPointType",
    "timestampUtc": "2026-03-24T21:25:28+00:00",
    "reportsValue": 1,
    "baselineValue": 2
  }
}
```

## Output

The script prints JSON like:

```json
{
  "companyId": "32542",
  "status": {},
  "currentMessages": []
}
```

## Notes

- The public docs mark company and message endpoints as authenticated.
- In ad-hoc testing, `messages/current` sometimes returned `200` without a token, but that should not be treated as a stable contract.
- If you want a production integration, use the documented token flow and assume authentication is required.
- For `reportsValue` / `baselineValue`, the most reliable path found here was extracting the embedded chart payload from the public HTML page.
- That extraction can fail whenever `downdetector.com` returns a Cloudflare challenge page.
- If installed, `curl-impersonate-chrome` is used first because plain `requests` often gets `429` from Cloudflare.
- Successful HTML is cached locally for 5 minutes to reduce repeat requests and avoid rate limiting during repeated runs.
