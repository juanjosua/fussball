"""Download district candidates (macrohoods, neighbourhoods, microhoods, localities) worldwide from the
Overture Maps divisions theme, which is built mostly from OpenStreetMap, into data/raw/districts.csv.

    python -m world.fetch_districts

DuckDB reads only the needed columns straight from Overture's public bucket (a few minutes).
Data: Overture Maps Foundation; (c) OpenStreetMap contributors (ODbL) and other open sources.
"""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "districts.csv"
RELEASE = "2026-11-18.0"  # newest at https://docs.overturemaps.org/release/latest/
SRC = f"s3://overturemaps-us-west-2/release/{RELEASE}/theme=divisions/type=division/*"


def run():
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
    con.execute(f"""
        COPY (
            SELECT id, (bbox.ymin + bbox.ymax) / 2 AS lat, (bbox.xmin + bbox.xmax) / 2 AS lon, subtype,
                   names.primary AS name, names.common['en'] AS name_en, population
            FROM read_parquet('{SRC}')
            WHERE subtype IN ('macrohood', 'neighborhood', 'microhood', 'locality') AND names.primary IS NOT NULL
        ) TO '{OUT.as_posix()}' (HEADER false, DELIMITER '\t')""")
    print("rows:", con.execute(f"SELECT count(*) FROM read_csv('{OUT.as_posix()}', delim='\t', header=false)").fetchone()[0])


if __name__ == "__main__":
    run()
