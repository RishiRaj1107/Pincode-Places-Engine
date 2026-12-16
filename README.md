# Pincode Places Engine

A geospatial business discovery engine built with Python and FastAPI. It finds businesses and points of interest within Indian PIN code boundaries using Google Places API (New), GeoJSON and adaptive grid searching.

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
**Configuration and testing:** PyYAML, Pydantic Settings, Pytest

## Search Flow

```mermaid
flowchart TD
    A["Browser: PIN code, keyword, API key"] --> B["FastAPI routes"]
    B --> C["Search service"]
    C --> D["GeoJSON boundary provider"]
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
| `BOUNDARY_PROVIDER` | `geojson` |

No server-side Google API key is required. Users supply their own keys in the browser. Click **Deploy Web Service** and open the HTTPS URL assigned by Render.

See the official [FastAPI deployment guide](https://render.com/docs/deploy-fastapi) and [free hosting limitations](https://render.com/docs/free).

**Deployment note:** Include `data/pincode_boundaries.geojson` in the repository. The nationwide dataset is approximately 90 MB on disk and may require substantially more memory when parsed. Use a single worker initially, monitor memory usage and validate a representative search before sharing the URL. The free tier is intended for demos, not production; it may sleep or suspend under resource limits.

## Configuration

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `PLACE_PROVIDER` | `google` | Business search provider |
| `BOUNDARY_PROVIDER` | `geojson` | PIN code boundary provider |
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
- Never commit actual API keys, `.env` files, virtual environments or generated caches.
- Use HTTPS for hosted deployments and avoid logging secrets.
- Google API usage is subject to the user's own quota, billing account and data-use terms.
- Before a production launch, configure authentication or access controls, request throttling and resource monitoring.
