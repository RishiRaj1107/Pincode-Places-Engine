"""Build a portable SQLite boundary database from a GeoJSON FeatureCollection."""

import argparse
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import ijson

from app.adapters.boundaries.geojson_boundary import _pin_from_props

ROOT = Path(__file__).resolve().parent
PIN_OK = re.compile(r"[1-9][0-9]{5}")


def convert(source: Path, destination: Path, replace: bool = False) -> int:
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise ValueError("Input GeoJSON and output database must be different files.")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists() and not replace:
        raise FileExistsError(f"{destination} already exists. Use --replace to rebuild it.")
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Build in a temporary file and publish only a complete database.
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        building = Path(temp) / "boundaries.db"
        with closing(sqlite3.connect(building)) as conn, conn:
            conn.execute("""
                CREATE TABLE boundaries (
                    id INTEGER PRIMARY KEY,
                    pincode TEXT NOT NULL,
                    geometry TEXT NOT NULL,
                    source TEXT
                )
            """)

            count = 0
            with source.open("rb") as stream:
                # Only one feature is decoded in memory at a time.
                for feature in ijson.items(stream, "features.item", use_float=True):
                    props = feature.get("properties") or {}
                    code = _pin_from_props(props)
                    geometry = feature.get("geometry")
                    if not code or not PIN_OK.fullmatch(code) or not geometry:
                        raise ValueError(f"Invalid PIN code or missing geometry in feature {count + 1}")
                    if geometry.get("type") not in ("Polygon", "MultiPolygon"):
                        raise ValueError(f"Unsupported geometry for PIN code {code}")
                    conn.execute(
                        "INSERT INTO boundaries (pincode, geometry, source) VALUES (?, ?, ?)",
                        (code, json.dumps(geometry, separators=(",", ":"), allow_nan=False),
                         props.get("source")),
                    )
                    count += 1

            if not count:
                raise ValueError("No boundary features found in the GeoJSON file.")
            conn.execute("CREATE INDEX idx_pincode ON boundaries(pincode)")
            conn.execute("ANALYZE")

        # Do not replace an existing destination unless explicitly requested.
        if destination.exists() and not replace:
            raise FileExistsError(destination)
        building.replace(destination)

    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/pincode_boundaries.geojson")
    parser.add_argument("--output", type=Path, default=ROOT / "data/pincode_boundaries.db")
    parser.add_argument("--replace", action="store_true", help="Rebuild an existing database.")
    args = parser.parse_args()
    count = convert(args.input, args.output, args.replace)
    print(f"Converted {count:,} boundary features to {args.output}")


if __name__ == "__main__":
    main()
