"""Tests run against a tiny hand-made world.db, so they need no downloads or network."""
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp())
os.environ["FUSSBALL_DB"] = str(TMP / "world.db")

ROWS = [
    ("w", None, "world", "Fusstopia", 3000000, None, None, None, None, None),
    ("as", "w", "continent", "Asia", 3000000, None, None, None, None, None),
    ("ID", "as", "nation", "Indonesia", 3000000, None, None, None, "ID", "id,en|MY,PG", 17660),
    ("ID.30", "ID", "province", "West Java", 2600000, None, None, None, "ID", None),
    ("c1", "ID.30", "city", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d1", "c1", "district", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d2", "c1", "district", "Lembang", 90000, -6.81, 107.62, 1300, "ID", None),
    ("c2", "ID.30", "city", "Cimahi", 100000, -6.87, 107.54, 260, "ID", None),
]
con = sqlite3.connect(os.environ["FUSSBALL_DB"])
con.execute("""CREATE TABLE region (id TEXT PRIMARY KEY, parent TEXT, level TEXT, name TEXT, population INTEGER,
               lat REAL, lon REAL, elevation INTEGER, country TEXT, langs TEXT, gdp REAL, src TEXT DEFAULT 'geonames')""")
for row in ROWS:
    con.execute(f"INSERT INTO region VALUES ({','.join('?' * len(row))}{',NULL' * (11 - len(row))},'geonames')", row)
con.commit()
con.close()

from world import build_db, gen  # noqa: E402  (must import after the env vars are set)

S = "test"


def test_hierarchy_and_names():
    assert gen.region(S, "w").name == "Fusstopia"
    assert [a.name for a in gen.ancestors(S, "d2")] == ["Fusstopia", "Asia", "Indonesia", "West Java", "Bandung"]
    assert [c.name for c in gen.children(S, "c1")] == ["Bandung", "Lembang"]


def test_stats_deterministic_and_bounded():
    a = gen.region(S, "d2")
    gen.region.cache_clear()
    assert gen.region(S, "d2") == a
    assert gen.region("other", "d2").football_culture != a.football_culture or gen.region("other", "d2").wealth != a.wealth
    assert 1 <= a.football_culture <= 99 and 1 <= a.wealth <= 99


def test_real_traits():
    lembang = gen.region(S, "d2")
    assert lembang.climate == "tropical" and lembang.terrain == "highland" and lembang.locale == "id_ID"
    assert gen.region(S, "c1").urban > gen.region(S, "c2").urban


def test_people_and_clubs():
    people = gen.locals_sample(S, "d2")
    assert len(people) == 12 and all(" " in p["name"] for p in people)
    assert people == gen.locals_sample(S, "d2")
    assert all("Lembang" in c for c in gen.club_names(S, "d2"))


@pytest.mark.parametrize("bad", ["", "x", "w.0", "c999"])
def test_unknown_ids_raise(bad):
    with pytest.raises(KeyError):
        gen.region(S, bad)


def test_wealth_follows_gdp():
    assert gen.region(S, "ID").wealth == gen.wealth_for(17660) == 52
    assert gen.wealth_for(1000) < gen.wealth_for(10000) < gen.wealth_for(100000)


def test_osm_districts_assigned_to_nearest_city(tmp_path, monkeypatch):
    lines = [
        ("a10", -6.90, 107.61, "macrohood", "Coblong", ""),
        ("a11", -6.93, 107.60, "neighborhood", "Sumur Bandung", "36000"),
        ("a12", -6.875, 107.53, "neighborhood", "Cimahi Tengah", ""),  # nearer Cimahi
        ("a13", -6.91, 107.62, "locality", "Desa Kecil", ""),     # only used when suburbs are scarce
        ("a14", -6.91, 107.60, "neighborhood", "Lembang", ""),         # already a GeoNames district
        ("a15", -8.50, 110.00, "neighborhood", "Far Away", ""),        # no city nearby
    ]
    csv = "\n".join(f"{i}\t{lat}\t{lon}\t{kind}\t{name}\t\t{pop}" for i, lat, lon, kind, name, pop in lines)
    (tmp_path / "districts.csv").write_text(csv, encoding="utf-8")
    monkeypatch.setattr(build_db, "RAW", tmp_path)
    cities = [("1", "Bandung", -6.92, 107.6, "ID", "ID.30", 2500000, 768),
              ("2", "Cimahi", -6.87, 107.54, "ID", "ID.30", 100000, 260)]
    rows = build_db.osm_districts(cities, {"c1": {"lembang"}})
    by_city = {}
    for r in rows:
        by_city.setdefault(r[1], []).append(r)
    assert sorted(r[2] for r in by_city["c1"]) == ["Coblong", "Desa Kecil", "Sumur Bandung"]
    assert [r[2] for r in by_city["c2"]] == ["Cimahi Tengah"]
    pops = {r[2]: r[3] for r in rows}
    assert pops["Sumur Bandung"] == 36000 and pops["Coblong"] == (2500000 - 36000) // 2


def test_web_pages():
    from fastapi.testclient import TestClient
    from world.web import app
    c = TestClient(app)
    assert "Fusstopia" in c.get("/w/demo").text
    lembang = c.get("/w/demo/d2").text
    assert "sky-tropical.svg" in lembang and "terrain-highland.svg" in lembang and "flora-tropical.svg" in lembang
    assert "sky-night.svg" in c.get("/w/demo").text  # no climate above city level
    assert c.get("/w/demo/c2").status_code == 200
    assert c.get("/w/demo/nope").status_code == 404
    assert c.get("/w/bad%20seed").status_code == 400
