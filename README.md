# Pincode Places Engine

Type a keyword (e.g. "medical shop") and a 6-digit pincode in the browser. The app finds the pincode area,
retrieves its boundary from an indexed SQLite database, scans it with Google Places in a grid, and lists name, address, phone, available business email, rating, opening hours and location.

## Application preview

![Browser interface](images/browser.png)

*Earlier screenshot; the current app also shows an Email column and the number of exportable places.*

## Run (Windows PowerShell, from this folder)
    python -m pip install -r requirements.txt
    python run.py

`run.py` opens http://127.0.0.1:8000 in your browser. Enter your Google API key in the password field. The key is sent in a request header, not the URL, and is not persisted or shared between requests. Use HTTPS if deploying remotely. No .env file is needed. Python 3.12 or newer is recommended (Linux CI uses 3.12).

Tests: `python -m pytest`

Demo without Google (fake data): `$env:PLACE_PROVIDER="mock"; python run.py`

## Contact filtering, email and ranking

Both CSV and JSON export **only** places with a usable phone number, a published
email address, or both. Places with neither are omitted. The browser continues
to show all search results and shows the number eligible for export. Any
name/address/contact filter or high-confidence filter in the browser still
applies to the downloaded rows.

Exports and the initial browser list rank by match confidence (high, then
medium, then unknown), rating (highest first within each group, unrated last),
review count (highest first), then name. Manual browser sorting does not
override this export ranking. Existing phone columns are retained.

Google Places API (New) does **not** provide an email field. Website
lookup requests the listed website URL and checks published clickable email
links and plain-text email addresses on the HTTPS homepage and up to two
same-site contact pages. This is category-independent, including pharmacies
and medical shops. Emails are best-effort and may be shared chain addresses,
not branch-specific; deliverability is not verified. The Email source column
records the page where a published address was found. No address is guessed.
Third-party listing, delivery and social websites are skipped.

Email lookup is enabled by default in this version at the user's request.
No additional API key or library installation is needed. You may set
`EMAIL_LOOKUP_ENABLED=false` locally or in Render to disable extra website
requests. For example, test an official website separately without Google:

```powershell
python -m app.adapters.contacts.website_email https://example.org/
```

The command reports response statuses and skip reasons and prints an email
and source URL, or None. The lookup never sends the Google key to websites.
It uses public IPv4 pinned for the connection, verified HTTPS, no proxies,
limited same-site redirects with destination robots checks, bounded response
sizes and up to three concurrent lookups per search (sharing the worker
limiter). It uses at most 30 seconds for enrichment within the overall search
deadline, configurable with `EMAIL_LOOKUP_TIMEOUT_S`. The website requests
are not included in the Google API attempt counter. Inaccessible, blocked,
unpublished or time-limited emails remain blank; all normal search results
are preserved. No external email requests are made in mock mode.

Google Places [policies](https://developers.google.com/maps/documentation/places/web-service/policies)
restrict extraction/export of Maps content for use outside Google services
and certain derived uses, including point-in-polygon analysis. The existing
Google-based search/export architecture requires appropriate permission
or licensing before real deployment or lead-list use. Use a provider that
permits the intended collection and exports. Respect website access rules
and applicable privacy laws. Disable website lookup in publicly hosted
services until the operator has reviewed access permissions and configured
appropriate outbound network restrictions.

## Layout
- images/                          browser and export screenshots
- data/pincode_boundaries.db       portable, indexed SQLite database (default)
- data/pincode_boundaries.geojson  original nationwide boundary polygons (fallback)
- convert_to_sqlite.py             one-time streaming conversion utility
- config/categories.yaml           keyword -> provider type mapping (edit to add categories)
- app/ports/                       the two interfaces the core depends on (PlaceProvider, BoundaryProvider)
- app/adapters/                    vendor code only: google_places.py, mock_provider.py, sqlite_boundary.py, geojson_boundary.py, geocoding_bbox.py
- app/services/                    core logic (grid, dedupe, clipping, request counting); never imports a vendor
- app/factory.py                   picks adapters from settings (PLACE_PROVIDER, BOUNDARY_PROVIDER)
- app/static/index.html            the browser UI

## Swap the places provider tomorrow
1. Add app/adapters/places/<vendor>.py implementing PlaceProvider.search(cell, query) -> list[Place].
2. Register it in app/factory.py and add its key to config/categories.yaml.
3. Set PLACE_PROVIDER=<vendor>. Services, API and UI stay unchanged.

## Boundary storage (SQLite)

The bundled database contains 19,312 unique PIN codes. It uses the same polygon coordinates as the GeoJSON source. The indexed lookup reads only the matching PIN code's geometry, and the database is opened in read-only mode. No database server, credentials, or separate SQLite installation is required with a standard Python build.

The default settings are:

| Environment variable | Value |
| --- | --- |
| `BOUNDARY_PROVIDER` | `sqlite` |
| `SQLITE_PATH` | `data/pincode_boundaries.db` |

The database is already included. Run the converter only to rebuild it or generate it from a new GeoJSON file. Install requirements first.

```bash
python convert_to_sqlite.py --replace
```

The converter streams features one at a time using ijson. It creates an indexed SQLite database without changing the source file. GeoJSON remains supported via `BOUNDARY_PROVIDER=geojson`. The fallback streams features, retaining only matching polygons, but must scan the file for each lookup. SQLite is the faster default.

## Search reliability and configuration

The UI still displays only the number of API calls used, with no cost estimate.
For Google, this counter includes each attempted HTTP request (including failed
attempts, retries and optional Google Geocoding). Mock mode counts simulated
place requests. This is a client-side attempt count, not Google's billing record.
There is no fixed total API request cap. Search continues until the scan
finishes, Google stops accepting requests, a terminal error occurs or the
search deadline is reached. Large searches may consume significant Google
API quota and incur charges. Configure quota limits in the user's Google
Cloud project if needed. The former max_calls query parameter and stats
field have been removed; old request-cap environment settings have no effect.

| Environment variable | Default | Purpose |
| --- | ---: | --- |
| `MAX_CONCURRENCY` | 5 | Maximum concurrent provider operations per server worker (also per search) |
| `REQUEST_TIMEOUT_S` | 15 | HTTP client timeout (per network phase) |
| `SEARCH_TIMEOUT_S` | 90 | Cooperative deadline for boundary lookup and grid scan, including waits and retries |

The grid schedules bounded batches and scans coarse cells before subdividing.
Temporary network failures, HTTP 429 and selected 5xx responses can be retried
up to three attempts, with exponential backoff, jitter and Retry-After support.
If a retry delay would exceed ten seconds, the search stops rather than
retrying sooner than instructed. Permanent request/authentication failures are
not retried.

When a rate limit, temporary provider failure or search deadline stops an
otherwise successful scan, already collected places are returned with a
warning. If no cell completed, a terminal provider failure or timeout is
reported as an HTTP error. A stopped scan may be incomplete even when it
contains zero places. In-flight requests already started may still count.
The deadline is cooperative: synchronous geometry work and cleanup may
extend total response time.

| HTTP status | Meaning |
| --- | --- |
| 400 | Invalid search input or missing API key |
| 403 | Provider denied the key or access |
| 404 | Pincode boundary unavailable |
| 429 | Provider quota or rate limit reached with no completed scan |
| 502 | Upstream provider rejected the request or returned an invalid response |
| 503 | Provider temporarily unavailable or app configuration error |
| 504 | Search deadline exceeded before usable scan results |

The application logs search duration, attempted request count and stop/failure
reason. It does not log API key headers, raw upstream errors or HTTP client
wire logs. Never enable unredacted request/header logging in a reverse proxy
or external monitoring tool. Keep the Google key scoped to the relevant APIs
and restrict access to the hosted service. Google usage may incur charges;
the attempt count does not determine billing.

Concurrency control is per Uvicorn worker, not a distributed quota system.
If you run multiple workers/replicas, aggregate concurrency can be higher.
For a public deployment, use access control and configure request/rate limits
at the reverse proxy. No automatic bypass of Google's quota is attempted.

## Linux server

Copy the project including `data/pincode_boundaries.db` to the server. From the project root, create a Python virtual environment, install dependencies and start:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export BOUNDARY_PROVIDER=sqlite
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

For public use, configure HTTPS through a reverse proxy and server access controls. Set proxy timeouts consistent with the search deadline; consider Uvicorn’s `--limit-concurrency` to bound accepted work. Run the process under systemd or an equivalent supervisor. A single worker is recommended for an initial low-memory deployment. The database is read-only and ships with the app, so persistent storage for runtime database writes is unnecessary. Verify `/health`, `/api/status` (provider should be sqlite), and a representative search.

## Features
- API key: enter it in the browser.
- Download CSV / JSON buttons export contactable rows from the currently shown results (`POST /export`, no provider call). Layout is defined once in `app/services/exporter.py`.
- Phones are normalised to E.164 in `app/core/phone.py` (default country code 91, `DEFAULT_COUNTRY_CODE`).

## Verify Linux compatibility (no Google API key needed)

Run these commands from the project root after installing requirements:

```bash
python -m pytest
python linux_check.py
```

The smoke check starts a temporary Uvicorn server locally, verifies the bundled
SQLite database, serves the frontend, searches using real PIN-code polygons
and fake (mock) places, exercises CSV and JSON export, tests invalid/unknown
PIN codes, and confirms the database is unchanged. On Linux it also reports
the server's peak resident memory. It shuts down the temporary server after testing.
No live Google requests are made, and the normal Google provider configuration
is unaffected.

The included GitHub Actions workflow (`.github/workflows/linux-test.yml`) runs
these same checks on Ubuntu when the main branch is updated or when manually
triggered from the Actions tab. Commit `data/pincode_boundaries.db` to the
repository so that the tests can access the data. The original GeoJSON is
optional for SQLite deployment; its bundled-file test skips when it is absent.
The automated suite also simulates rate limits, invalid keys, network failures,
request accounting, searches exceeding the former request cap, partial results, deadlines and simultaneous searches,
without making billable Google requests.

## Export screenshots

*Earlier export examples, before the new Email column and contact-only sorting were added.*

### CSV export

![CSV export for PIN code 412307](images/csv-412307.png)

### JSON export

![JSON export for PIN code 412307](images/json-412307.png)
