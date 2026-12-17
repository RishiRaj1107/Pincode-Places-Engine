"""Check the bundled database and a running FastAPI server without Google API calls."""

import hashlib
import os
import platform
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "pincode_boundaries.db"


def check_database():
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        count = conn.execute("SELECT COUNT(DISTINCT pincode) FROM boundaries").fetchone()[0]
        assert count == 19312, f"Unexpected number of PIN codes: {count}"
        print(f"PASS: SQLite integrity check; {count:,} unique PIN codes", flush=True)
    return database_hash()


def database_hash():
    with DB.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def wait_for_server(client, server):
    until = time.monotonic() + 30
    while time.monotonic() < until:
        if server.poll() is not None:
            raise RuntimeError(f"Uvicorn stopped with exit code {server.returncode}")
        try:
            if client.get("/health").status_code == 200:
                return
        except httpx.RequestError:
            pass
        time.sleep(0.2)
    raise RuntimeError("FastAPI did not start within 30 seconds")


def check_endpoints(client):
    response = client.get("/")
    response.raise_for_status()
    assert "Pincode Places" in response.text
    assert client.get("/health").json() == {"status": "ok"}
    status = client.get("/api/status")
    status.raise_for_status()
    assert status.json()["boundary_provider"] == "sqlite"
    assert status.json()["place_provider"] == "mock"
    print("PASS: frontend, health and provider status", flush=True)

    params = {"pincode": "226010", "keyword": "medical shop"}
    response = client.get("/search", params=params)
    response.raise_for_status()
    result = response.json()
    assert result["pincode"] == params["pincode"]
    assert result["boundary"]["source"] == "sqlite_file"
    assert result["boundary"]["geometry"]["coordinates"]
    assert result["provider"] == "mock"
    assert result["places"], "Expected mock places"
    assert result["stats"]["api_calls"] > 0
    assert "max_calls" not in result["stats"]
    print(f"PASS: actual SQLite boundary search; {len(result['places'])} mock places", flush=True)

    for fmt, mime in (("csv", "text/csv"), ("json", "application/json")):
        exported = client.post("/export", json={
            "format": fmt, "places": result["places"],
            "pincode": params["pincode"], "query": params["keyword"], "provider": "mock",
        })
        exported.raise_for_status()
        assert exported.content
        assert exported.headers["content-type"].startswith(mime)
        assert "attachment" in exported.headers["content-disposition"]
    print("PASS: CSV and JSON downloads", flush=True)

    for pin, expected in (("123", 400), ("999999", 404)):
        assert client.get("/search", params={**params, "pincode": pin}).status_code == expected
    print("PASS: invalid and unknown PIN handling", flush=True)


def main():
    print(f"OS: {platform.platform()}", flush=True)
    print(f"Python: {platform.python_version()}, SQLite: {sqlite3.sqlite_version}", flush=True)
    original_hash = check_database()

    # Override only the child server settings. Production defaults remain unchanged.
    env = dict(os.environ, PLACE_PROVIDER="mock", BOUNDARY_PROVIDER="sqlite",
               SQLITE_PATH=str(DB), GEOJSON_PATH=str(ROOT / "missing-smoke-test.geojson"),
               CATEGORIES_PATH=str(ROOT / "config" / "categories.yaml"),
               GOOGLE_API_KEY="")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env,
    )
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as client:
            wait_for_server(client, server)
            check_endpoints(client)
        if platform.system() == "Linux":
            proc_status = Path(f"/proc/{server.pid}/status")
            if proc_status.exists():
                for line in proc_status.read_text().splitlines():
                    if line.startswith("VmHWM:"):
                        print(f"Server peak resident memory: {int(line.split()[1]) / 1024:.1f} MiB", flush=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()

    assert database_hash() == original_hash, "Database changed during the test"
    print("PASS: database unchanged. All smoke checks passed; no live Google requests.", flush=True)


if __name__ == "__main__":
    main()
