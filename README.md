# Pincode Places Engine

Type a keyword (e.g. "medical shop") and a 6-digit pincode in the browser. The app finds the pincode area,
retrieves its boundary from an indexed SQLite database, scans it with Google Places in a grid, and lists name, address, phone, rating, opening hours and location.

## Run (Windows PowerShell, from this folder)
    python -m pip install -r requirements.txt
    python run.py

`run.py` opens http://127.0.0.1:8000 in your browser. Enter your Google API key in the password field. The key is sent in a request header, not the URL, and is not persisted or shared between requests. Use HTTPS if deploying remotely. No .env file is needed.

Tests: `python -m pytest`

Demo without Google (fake data): `$env:PLACE_PROVIDER="mock"; python run.py`

## Layout
- data/pincode_boundaries.db       portable, indexed SQLite database (default)
- data/pincode_boundaries.geojson  original nationwide boundary polygons (fallback)
- convert_to_sqlite.py             one-time streaming conversion utility
- config/categories.yaml           keyword -> provider type mapping (edit to add categories)
- app/ports/                       the two interfaces the core depends on (PlaceProvider, BoundaryProvider)
- app/adapters/                    vendor code only: google_places.py, mock_provider.py, sqlite_boundary.py, geojson_boundary.py, geocoding_bbox.py
- app/services/                    core logic (grid, dedupe, clipping, budget); never imports a vendor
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

The converter streams features one at a time using ijson. It creates an indexed SQLite database without changing the source file. GeoJSON remains supported via `BOUNDARY_PROVIDER=geojson`, but the existing fallback loads all polygons into memory and is unsuitable for low-memory instances.

## API request limits
The search engine retains an internal per-search grid budget (DEFAULT_MAX_CALLS and MAX_API_CALLS). The displayed API calls count completed grid searches; retries or geocoding can involve additional HTTP requests. Google API usage may incur charges, depending on the user's account and provider settings. Monitor quotas in your Google Cloud account.

## Linux server

Copy the project including `data/pincode_boundaries.db` to the server. From the project root, create a Python virtual environment, install dependencies and start:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export BOUNDARY_PROVIDER=sqlite
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For public use, configure HTTPS through a reverse proxy and server access controls. The database is read-only and ships with the app, so persistent storage for runtime database writes is unnecessary. Verify `/health`, `/api/status` (provider should be sqlite), and a representative search.

## Features
- API key: enter it in the browser.
- Download CSV / JSON buttons export the rows currently shown (`POST /export`, no provider call). Layout is defined once in `app/services/exporter.py`.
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
optional for SQLite deployment.
