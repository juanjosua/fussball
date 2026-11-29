"""Build data/world.db from GeoNames dumps in data/raw (CC BY 4.0, https://www.geonames.org).

    python -m world.build_db

Hierarchy: continent > nation (countryInfo) > province (admin1) > city (place with 15,000+ people)
> district (every smaller place or city section within 30 km of a city in the same province;
each city is also its own central district).
"""
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DB = ROOT / "data" / "world.db"
CONTINENTS = {"AF": "Africa", "AS": "Asia", "EU": "Europe", "NA": "North America", "OC": "Oceania", "SA": "South America"}
CITY_MIN_POP = 15_000
DISTRICT_KM = 30


def km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def rows(name):
    with open(RAW / name, encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                yield line.rstrip("\n").split("\t")


def build():
    out = []  # (id, parent, level, name, population, lat, lon, elevation, country, langs)
    out.append(("w", None, "world", "Fusstopia", 0, None, None, None, None, None))
    for code, name in CONTINENTS.items():
        out.append((code.lower(), "w", "continent", name, 0, None, None, None, None, None))

    nations = {}
    for c in rows("countryInfo.txt"):
        iso, name, pop, cont, langs, neighbours = c[0], c[4], int(c[7] or 0), c[8], c[15], c[17]
        if cont in CONTINENTS and pop > 0:
            nations[iso] = (iso, cont.lower(), "nation", name, pop, None, None, None, iso, f"{langs}|{neighbours}")

    provinces = {r[0]: r[2] for r in rows("admin1CodesASCII.txt")}

    cities, small = [], []
    for p in rows("cities500.txt"):
        gid, name, lat, lon, code, cc, a1, pop = p[0], p[2], float(p[4]), float(p[5]), p[7], p[8], p[10], int(p[14] or 0)
        if cc not in nations:
            continue
        elev = int(p[16]) if p[16].lstrip("-").isdigit() else None
        rec = (gid, name, lat, lon, cc, f"{cc}.{a1}", pop, elev)
        (cities if pop >= CITY_MIN_POP and code != "PPLX" else small).append(rec)

    grid = defaultdict(list)  # 0.5 degree cells (~55 km), so a 3x3 lookup covers 30 km
    for c in cities:
        grid[(int(c[2] * 2), int(c[3] * 2))].append(c)

    used_prov = set()
    for gid, name, lat, lon, cc, prov, pop, elev in cities:
        used_prov.add(prov)
        out.append((f"c{gid}", prov, "city", name, pop, lat, lon, elev, cc, None))
        out.append((f"d{gid}", f"c{gid}", "district", name, pop, lat, lon, elev, cc, None))

    dropped = 0
    for gid, name, lat, lon, cc, prov, pop, elev in small:
        gy, gx = int(lat * 2), int(lon * 2)
        near = [c for dy in (-1, 0, 1) for dx in (-1, 0, 1) for c in grid.get((gy + dy, gx + dx), ()) if c[5] == prov]
        best = min(near, key=lambda c: km((lat, lon), (c[2], c[3])), default=None)
        if best and km((lat, lon), (best[2], best[3])) <= DISTRICT_KM:
            out.append((f"d{gid}", f"c{best[0]}", "district", name, pop, lat, lon, elev, cc, None))
        else:
            dropped += 1

    used_nations = {p.split(".")[0] for p in used_prov}
    for prov in used_prov:
        out.append((prov, prov.split(".")[0], "province", provinces.get(prov, prov.split(".")[1]), 0, None, None, None,
                    prov.split(".")[0], None))
    out.extend(n for iso, n in nations.items() if iso in used_nations)

    DB.unlink(missing_ok=True)
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE region (id TEXT PRIMARY KEY, parent TEXT, level TEXT, name TEXT, population INTEGER,
                   lat REAL, lon REAL, elevation INTEGER, country TEXT, langs TEXT)""")
    con.executemany("INSERT INTO region VALUES (?,?,?,?,?,?,?,?,?,?)", out)
    con.execute("CREATE INDEX region_parent ON region(parent)")
    # provinces, continents and the world get the population of what sits under them
    con.execute("""UPDATE region SET population = (SELECT COALESCE(SUM(population), 0) FROM region c
                   WHERE c.parent = region.id AND c.level = 'city') WHERE level = 'province'""")
    con.execute("""UPDATE region SET population = (SELECT SUM(population) FROM region c WHERE c.parent = region.id)
                   WHERE level = 'continent'""")
    con.execute("UPDATE region SET population = (SELECT SUM(population) FROM region WHERE level = 'continent') WHERE id = 'w'")
    con.commit()
    counts = dict(con.execute("SELECT level, COUNT(*) FROM region GROUP BY level"))
    con.execute("VACUUM")
    con.close()
    print(counts, "places too far from any city:", dropped)


if __name__ == "__main__":
    build()
