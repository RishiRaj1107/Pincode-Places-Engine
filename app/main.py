import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app.api.routes import router

# Keep application logs useful without enabling HTTP client wire/URL logging.
# Geocoding (optional) carries its key in the upstream query string.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.CRITICAL + 1)
logging.getLogger("httpcore").setLevel(logging.CRITICAL + 1)

app = FastAPI(title="Pincode Places", version="0.2.0")
app.include_router(router)

STATIC = Path(__file__).parent / "static"


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC / "index.html")
