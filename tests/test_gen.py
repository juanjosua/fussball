"""Tests run against a tiny hand-made world.db, so they need no downloads or network."""
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp())
os.environ["FUSSBALL_DB"] = str(TMP / "world.db")
os.environ["FUSSBALL_CACHE"] = str(TMP / "cache.db")

ROWS = [
    ("w", None, "world", "Fusstopia", 3000000, None, None, None, None, None),
    ("as", "w", "continent", "Asia", 3000000, None, None, None, None, None),
    ("ID", "as", "nation", "Indonesia", 3000000, None, None, None, "ID", "id,en|MY,PG"),
    ("ID.30", "ID", "province", "West Java", 2600000, None, None, None, "ID", None),
    ("c1", "ID.30", "city", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d1", "c1", "district", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d2", "c1", "district", "Lembang", 90000, -6.81, 107.62, 1300, "ID", None),
    ("c2", "ID.30", "city", "Cimahi", 100000, -6.87, 107.54, 260, "ID", None),
]
con = sqlite3.connect(os.environ["FUSSBALL_DB"])
con.execute("""CREATE TABLE region (id TEXT PRIMARY KEY, parent TEXT, level TEXT, name TEXT, population INTEGER,
               lat REAL, lon REAL, elevation INTEGER, country TEXT, langs TEXT)""")
con.executemany("INSERT INTO region VALUES (?,?,?,?,?,?,?,?,?,?)", ROWS)
con.commit()
con.close()

from world import gen, osm  # noqa: E402  (must import after the env vars are set)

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


def test_osm_districts_replace_placeholder(monkeypatch):
    nodes = [{"id": 10, "lat": -6.90, "lon": 107.61, "tags": {"name": "Coblong", "place": "suburb"}},
             {"id": 11, "lat": -6.93, "lon": 107.60, "tags": {"name": "Sumur Bandung", "place": "quarter", "population": "36000"}},
             {"id": 12, "lat": -6.875, "lon": 107.53, "tags": {"name": "Cimahi Tengah", "place": "suburb"}}]  # nearer Cimahi: skipped
    monkeypatch.setattr(osm, "fetch", lambda *a: nodes)
    osm._store(gen.region(S, "c1"))
    names = [c.name for c in gen.children(S, "c1")]
    assert "Coblong" in names and "Sumur Bandung" in names and "Lembang" in names
    assert "Cimahi Tengah" not in names and "Bandung" not in names
    assert osm.ensure_districts(gen.region(S, "c1")) == "done"


def test_web_pages(monkeypatch):
    from fastapi.testclient import TestClient
    from world.web import app
    monkeypatch.setattr(osm, "ensure_districts", lambda city: "done")
    c = TestClient(app)
    assert "Fusstopia" in c.get("/w/demo").text
    assert c.get("/w/demo/d2").status_code == 200
    assert c.get("/w/demo/c2").status_code == 200
    assert c.get("/w/demo/nope").status_code == 404
    assert c.get("/w/bad%20seed").status_code == 400
