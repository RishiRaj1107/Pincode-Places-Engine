import json
from pathlib import Path
from getpass import getpass

import psycopg
from psycopg.types.json import Jsonb

url = getpass("Enter External Database URL: ")

path = Path("data/pincode_boundaries.geojson")
data = json.loads(path.read_text(encoding="utf-8"))

with psycopg.connect(url, sslmode="require") as conn:
    with conn.cursor() as cur:

        cur.execute("""
            CREATE TABLE boundaries (
                id BIGSERIAL PRIMARY KEY,
                pincode VARCHAR(6) NOT NULL,
                geometry JSONB NOT NULL
            )
        """)

        rows = []

        for feature in data["features"]:
            properties = feature["properties"]
            properties = {
                k.lower(): v for k, v in properties.items()
            }

            pincode = str(properties["pincode"])

            rows.append(
                (pincode, Jsonb(feature["geometry"]))
            )

        cur.executemany(
            "INSERT INTO boundaries (pincode, geometry) VALUES (%s, %s)",
            rows
        )

        cur.execute("""
            CREATE INDEX idx_pincode
            ON boundaries(pincode)
        """)

        print(f"Successfully imported {len(rows)} boundaries")