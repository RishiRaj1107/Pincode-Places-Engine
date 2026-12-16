"""One-time import into a NEW PostgreSQL database. Do not run on existing data."""
import json
from pathlib import Path
from getpass import getpass

import psycopg
from psycopg.types.json import Jsonb


def main():
    url = getpass("Enter External Database URL: ").strip()
    path = Path(__file__).resolve().parent / "data" / "pincode_boundaries.geojson"
    data = json.loads(path.read_text(encoding="utf-8"))

    with psycopg.connect(url, sslmode="require", connect_timeout=15) as conn:
        with conn.cursor() as cur:
            # CREATE TABLE is intentionally not IF NOT EXISTS: avoid duplicates and
            # protect existing imports. No records are deleted or overwritten.
            cur.execute("""
                CREATE TABLE boundaries (
                    id BIGSERIAL PRIMARY KEY,
                    pincode VARCHAR(6) NOT NULL,
                    geometry JSONB NOT NULL,
                    source TEXT
                )
            """)
            with cur.copy(
                "COPY boundaries (pincode, geometry, source) FROM STDIN"
            ) as copy:
                count = 0
                for feature in data["features"]:
                    props = {k.lower(): v for k, v in feature["properties"].items()}
                    code = str(props["pincode"]).strip()
                    if len(code) != 6 or not code.isascii() or not code.isdigit():
                        raise ValueError("Invalid PIN code in dataset")
                    copy.write_row((code, Jsonb(feature["geometry"]), props.get("source")))
                    count += 1
            cur.execute("CREATE INDEX idx_pincode ON boundaries(pincode)")
    print(f"Successfully imported {count} boundaries")


if __name__ == "__main__":
    main()
