# Pincode Places Engine

A geospatial business discovery engine built with Python and FastAPI. It finds businesses and points of interest within Indian PIN code boundaries using Google Places API (New), GeoJSON or PostgreSQL boundaries and adaptive grid searching.

## Features

- Search using a six-digit PIN code and a keyword (e.g. medical shop, restaurant or mall).
- Accept a Google API key directly in the browser through a masked input.
- Search actual geographical PIN code polygons from a nationwide dataset.
- Adaptively subdivide saturated search cells, deduplicate results and filter by boundary.
- Display business names, addresses, phone numbers, ratings, opening hours and map links.
- Show search statistics, including the number of API calls used.
- Filter and sort results, then download the displayed rows as CSV or JSON without additional place searches.

## Tech Stack

**Backend:** Python, FastAPI, Uvicorn, Pydantic, HTTPX  
**Frontend:** HTML, CSS, JavaScript  
**Geospatial:** Shapely, GeoJSON  
**Database:** PostgreSQL (Psycopg), optional for memory-efficient hosting  
**Configuration and testing:** PyYAML, Pydantic Settings, Pytest

## Search Flow

```mermaid
flowchart TD
    A["Browser: PIN code, keyword, API key"] --> B["FastAPI routes"]
    B --> C["Search service"]
    C --> D["Boundary provider (PostgreSQL / GeoJSON)"]
    C --> E["Category mapper"]
    D --> F["Adaptive grid engine"]
    E --> F
    F <-->|Search cells| G["Google Places API"]
    F --> H["Deduplicate and filter by boundary"]
    H --> I["Browser results and statistics"]
    I --> J["CSV / JSON export"]
```

## Run Locally

Use Python 3.12 or newer. From the project root:

```powershell
python -m pip install -r requirements.txt
python run.py
```

Open <http://127.0.0.1:8000>, enter a keyword, PIN code and Google Places API key, then click **Search**.

## Deploy on a Linux Server

The same application runs on Linux without modifying the frontend or core search logic.

From the project root on the Linux server (with Python 3.12+ and virtual environment support installed):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export PLACE_PROVIDER=google
export BOUNDARY_PROVIDER=geojson
# On low-memory servers use postgres and set DATABASE_URL securely instead.

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Verify the server locally:

```bash
curl http://127.0.0.1:8000/health
```

Expected response: `{"status":"ok"}`.

For public hosting, run Uvicorn under a process supervisor such as systemd and configure a reverse proxy (e.g. Nginx) with HTTPS and access controls. Keep the application behind the proxy so users do not transmit API keys over unencrypted connections.

## Deploy on Render (Free Demo Hosting)

1. Push the project to a GitHub repository approved for sharing.
2. Go to the [Render Dashboard](https://dashboard.render.com/) and create a **Web Service** connected to that repository.
3. Select the **Python 3** runtime and **Free** instance type.
4. Use the following settings:

| Setting | Value |
| --- | --- |
| Branch | `main` (or your deployment branch) |
| Root directory | Leave blank if `app/` and `requirements.txt` are at the repository root |
| Build command | `python -m pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` |
| Health check path | `/health` |

Environment variables:

| Key | Value |
| --- | --- |
| `PYTHON_VERSION` | `3.14.10` |
| `PLACE_PROVIDER` | `google` |
| `BOUNDARY_PROVIDER` | `postgres` |
| `DATABASE_URL` | Internal Database URL of your Render Postgres instance (secret) |

No server-side Google API key is required. Users supply their own keys in the browser. Click **Deploy Web Service** and open the HTTPS URL assigned by Render.

See the official [FastAPI deployment guide](https://render.com/docs/deploy-fastapi) and [free hosting limitations](https://render.com/docs/free).

### PostgreSQL setup for Render

- Use a PostgreSQL database in the same region as the web service.
- **Already imported the 19,312 boundaries? Do not run the import script again.** The application works with your existing `boundaries(id, pincode, geometry)` table and `idx_pincode` index.
- Only for a new, empty database: run `python import_boundaries.py` from your laptop and paste the External Database URL when prompted. The script creates the table, imports polygons and adds an index. It refuses to overwrite an existing table.
- In Render, configure the web service environment with `BOUNDARY_PROVIDER=postgres` and `DATABASE_URL` (Internal Database URL). Do not put credentials in GitHub or the browser.
- Save and redeploy. Check `/health`, `/api/status` (boundary provider should be `postgres`), and perform a real search. Monitor peak RAM in Render Metrics.

The PostgreSQL provider retrieves only matching PIN code rows using the index; it does not load the nationwide GeoJSON file into RAM. The existing dataset in this archive contains 19,312 unique PIN codes and no per-feature source fields, so no source migration is needed. The provider also accepts an optional source field for future imports. The local GeoJSON provider still works as before.

The free Render PostgreSQL instance expires after 30 days. Free web hosting has resource limits and cold starts; use it for demos, not production. Keep the original GeoJSON file for local use and database recreation. It is not read or required for PostgreSQL-mode serving.

## Configuration

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `PLACE_PROVIDER` | `google` | Business search provider |
| `BOUNDARY_PROVIDER` | `geojson` | PIN code boundary provider (use `postgres` for Render) |
| `DATABASE_URL` | Empty | PostgreSQL connection URL (secret, required in postgres mode) |
| `DEFAULT_MAX_CALLS` | `150` | Internal grid-search budget |
| `MAX_API_CALLS` | `300` | Maximum configured grid-search budget |
| `MAX_CONCURRENCY` | `5` | Concurrent provider searches per scan |

The grid-search budget is internal; it is not an input or maximum-limit banner in the browser. The displayed call count excludes individual retries and optional geocoding requests. Search results may be incomplete when the budget or provider limits are reached.

## Project Structure

```text
app/
├── adapters/       # Place and boundary provider implementations
├── api/            # FastAPI routes
├── core/           # Settings, models, categories and utilities
├── ports/          # Provider interfaces
├── services/       # Grid search, clipping, deduplication and export
├── static/         # Browser interface
├── factory.py      # Provider construction
└── main.py         # FastAPI entry point
config/             # YAML category mappings
data/               # Nationwide PIN code boundaries
tests/              # Automated tests
requirements.txt    # Python dependencies
run.py              # Local launcher
import_boundaries.py # One-time import for new databases only
```
## Screenshots

### Web Application
![Web Application](images/browser.png)

### CSV Export
![CSV Export](images/csv.png)

### JSON Export
![JSON Export](images/json.png)


## Testing

```bash
python -m pytest
```

Run an offline demo on Linux with fake place and boundary data:

```bash
PLACE_PROVIDER=mock BOUNDARY_PROVIDER=mock python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Security and Usage

- API keys are supplied in the `X-Google-API-Key` request header and are not persisted by the application.
- Never commit database URLs, actual API keys, `.env` files, virtual environments or generated caches.
- Use HTTPS for hosted deployments and avoid logging secrets.
- Google API usage is subject to the user's own quota, billing account and data-use terms.
- Before a production launch, configure authentication or access controls, request throttling and resource monitoring.
