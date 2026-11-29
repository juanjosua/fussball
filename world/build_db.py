"""Build data/world.db from the downloads in data/raw.

    python -m world.build_db

Sources: GeoNames (CC BY 4.0) for places, World Bank GDP per capita (PPP, CC BY 4.0) for wealth,
Overture Maps divisions (mostly OpenStreetMap, ODbL; downloaded by world/fetch_districts.py) for districts.

Hierarchy: continent > nation (countryInfo) > province (admin1) > city (place with 15,000+ people)
> district: smaller GeoNames places within 30 km of a city in the same province, plus the city's
Overture macrohoods/neighbourhoods (or microhoods/localities where scarce). A city with no districts
keeps a single central one.
"""
import heapq
import os
import json
import re
import math
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DB = Path(os.environ.get("FUSSBALL_DB", ROOT / "data" / "world.db"))
CONTINENTS = {"AF": "Africa", "AS": "Asia", "EU": "Europe", "NA": "North America", "OC": "Oceania", "SA": "South America"}
CITY_MIN_POP = 15_000
DISTRICT_KM = 30
MAX_OSM_DISTRICTS = 80
BIG_PLACES = {"macrohood", "neighborhood"}
# block/unit labels like "RT 01", "RW 3", "Blok A", "Sector 12" are not districts anyone would name a club after
JUNK_NAME = re.compile(r"^(rt|rw|blok|block|sector|sektor|zone|zona|lot|phase|unit)\b|^[\W\d_]+$", re.I)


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

    nations, iso3 = {}, {}
    for c in rows("countryInfo.txt"):
        iso3[c[1]] = c[0]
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

    taken = defaultdict(set)  # district names per city, so OSM doesn't repeat a GeoNames place
    for r in out:
        if r[2] == "district":
            taken[r[1]].add(r[3].lower())
    osm = osm_districts(cities, taken)

    DB.unlink(missing_ok=True)
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE region (id TEXT PRIMARY KEY, parent TEXT, level TEXT, name TEXT, population INTEGER,
                   lat REAL, lon REAL, elevation INTEGER, country TEXT, langs TEXT, gdp REAL, src TEXT DEFAULT 'geonames')""")
    cols = "id, parent, level, name, population, lat, lon, elevation, country, langs"
    con.executemany(f"INSERT INTO region ({cols}) VALUES (?,?,?,?,?,?,?,?,?,?)", out)
    con.executemany(f"INSERT INTO region ({cols}, src) VALUES (?,?,'district',?,?,?,?,?,?,NULL,'osm')", osm)
    # the whole-city placeholder district goes away once a city has real OSM districts
    con.execute("""DELETE FROM region WHERE level = 'district' AND src = 'geonames' AND id = 'd' || substr(parent, 2)
                   AND parent IN (SELECT parent FROM region WHERE src = 'osm')""")
    con.executemany("UPDATE region SET gdp = ? WHERE id = ?", gdp_by_nation(iso3))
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


def gdp_by_nation(iso3: dict) -> list:
    """Latest GDP per capita (PPP, current international $) per nation, from the World Bank API dump."""
    path = RAW / "gdp_ppp.json"
    if not path.exists():
        return []
    _, data = json.loads(path.read_text(encoding="utf-8"))
    return [(r["value"], iso3[r["countryiso3code"]]) for r in data if r["value"] and r["countryiso3code"] in iso3]


def osm_districts(cities: list, taken: dict) -> list:
    """Assign each Overture place to its nearest city if it lies within that city's radius, keep the
    closest MAX_OSM_DISTRICTS per city (neighbourhoods first), and spread unknown populations."""
    path = RAW / "districts.csv"
    if not path.exists():
        return []
    radius = {c[0]: min(25, max(4, math.sqrt(c[6]) / 150)) for c in cities}  # km, grows with city size
    grid = defaultdict(list)
    for c in cities:
        grid[(int(c[2] * 2), int(c[3] * 2))].append(c)
    heaps = defaultdict(lambda: ([], []))  # city -> (big places, small places), max-heaps on distance
    counts = defaultdict(lambda: [0, 0])  # how many of each kind lie in the city's radius
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")  # id, lat, lon, subtype, name, name_en, population
            name = len(p) >= 7 and (p[5] or p[4])
            if not name or JUNK_NAME.search(name) or len(name) > 40 or any(ch.isdigit() for ch in name):
                continue
            if name.isupper() and len(name) > 4:  # some sources shout: "BURACÃO" -> "Buracão"
                name = name.title()
            lat, lon = float(p[1]), float(p[2])
            gy, gx = int(lat * 2), int(lon * 2)
            near = [c for dy in (-1, 0, 1) for dx in (-1, 0, 1) for c in grid.get((gy + dy, gx + dx), ())]
            if not near:
                continue
            best = min(near, key=lambda c: (c[2] - lat) ** 2 + ((c[3] - lon) * math.cos(math.radians(lat))) ** 2)
            d = km((lat, lon), (best[2], best[3]))
            if d > radius[best[0]]:
                continue
            pop = p[6].strip()
            kind = 0 if p[3] in BIG_PLACES else 1
            counts[best[0]][kind] += 1
            heap = heaps[best[0]][kind]
            item = (-d, p[0], name, int(pop) if pop.isdigit() else None, lat, lon)
            if len(heap) < MAX_OSM_DISTRICTS * 2:  # extra room for names dropped as duplicates later
                heapq.heappush(heap, item)
            elif item > heap[0]:
                heapq.heapreplace(heap, item)

    by_city = {c[0]: c for c in cities}
    out = []
    for gid, (big, small) in heaps.items():
        names, picked = set(taken.get(f"c{gid}", ())), []
        # countries map their real wards differently (London: neighbourhoods, Jakarta: localities, where
        # "neighbourhoods" are housing estates), so lead with whichever kind the city has more of
        tiers = (big, small) if counts[gid][0] >= counts[gid][1] else (small, big)
        for tier in tiers:
            if tier is tiers[1] and len(picked) >= 8:
                break
            for _, nid, name, pop, lat, lon in sorted(tier, reverse=True):
                if len(picked) < MAX_OSM_DISTRICTS and name.lower() not in names:
                    names.add(name.lower())
                    picked.append([f"o{nid}", f"c{gid}", name, pop, lat, lon])
        city = by_city[gid]
        unknown = [r for r in picked if r[3] is None]
        if unknown:  # spread the rest of the city's people over districts with no population tag
            rest = max(len(unknown) * 1000, city[6] - sum(r[3] for r in picked if r[3]))
            for r in unknown:
                r[3] = rest // len(unknown)
        out += [(r[0], r[1], r[2], r[3], r[4], r[5], None, city[4]) for r in picked]
    return out


if __name__ == "__main__":
    build()
