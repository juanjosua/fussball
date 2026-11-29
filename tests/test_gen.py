"""Tests run against a tiny hand-made world.db, so they need no downloads or network."""
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp())
os.environ["FUSSBALL_DB"] = str(TMP / "world.db")
os.environ["FUSSBALL_GAME_DB"] = str(TMP / "game.db")

ROWS = [
    ("w", None, "world", "Fusstopia", 3000000, None, None, None, None, None),
    ("as", "w", "continent", "Asia", 3000000, None, None, None, None, None),
    ("ID", "as", "nation", "Indonesia", 3000000, None, None, None, "ID", "id,en|MY,PG", 17660),
    ("ID.30", "ID", "province", "West Java", 2600000, None, None, None, "ID", None),
    ("c1", "ID.30", "city", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d1", "c1", "district", "Bandung", 2500000, -6.92, 107.6, 768, "ID", None),
    ("d2", "c1", "district", "Lembang", 90000, -6.81, 107.62, 1300, "ID", None),
    ("c2", "ID.30", "city", "Cimahi", 100000, -6.87, 107.54, 260, "ID", None),
    ("d3", "c2", "district", "Cimahi", 100000, -6.87, 107.54, 260, "ID", None),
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


def test_footballers_and_clubs():
    people = gen.footballers(S, "d1")
    assert len(people) == 40 and all(" " in p["name"] for p in people)  # big district hits the cap
    assert all(6 <= len(gen.footballers(S, d)) <= 40 for d in ("d2", "d3"))
    gen.footballers.cache_clear()
    assert gen.footballers(S, "d1") == people
    p = gen.footballer(S, "d1~3")
    assert p["position"] in gen.WEIGHTS and p["potential"] >= p["overall"] and 16 <= p["age"] <= 34
    assert gen.footballers(S, "c1") == ()
    for bad in ["d1~999", "d1~x", "d1"]:
        with pytest.raises(KeyError):
            gen.footballer(S, bad)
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


def test_estimates_contain_truth_and_narrow():
    from world import game
    for true in (1, 37, 99):
        widths = []
        for looks in range(1, game.MAX_LOOKS + 1):
            lo, hi = game.estimate(true, looks, ("k", true))
            assert lo <= true <= hi
            widths.append(hi - lo)
        assert widths[-1] < widths[0]


def test_scouting_flow():
    from fastapi.testclient import TestClient
    from world import game
    from world.web import app
    c = TestClient(app)
    assert c.post("/w/demo/d2/scout").status_code == 400  # no club yet
    assert c.post("/w/demo/d2/found", data={"name": "x"}).status_code == 400  # name too short
    r = c.post("/w/demo/d2/found", data={"name": "PS Lembang"}, follow_redirects=False)
    assert r.status_code == 303 and "club" in r.cookies
    assert "PS Lembang" in c.get("/club").text
    total = len(gen.footballers("demo", "d2"))
    c.post("/w/demo/d2/scout")
    found = min(total, game.FOUND_PER_VISIT)
    page = c.get("/w/demo/d2").text
    assert f"Found {found} of {total}" in page
    assert c.post("/w/demo/d3/scout").status_code == 400  # another city
    pid = game.reports(game.club(c.cookies["club"]), "d2")[0]["id"]
    assert c.get(f"/w/demo/p/{pid}").status_code == 200
    unseen = next(p["id"] for p in gen.footballers("demo", "d1") if game.looks_at(game.club(c.cookies["club"]), p["id"]) == 0)
    assert c.get(f"/w/demo/p/{unseen}").status_code == 404  # not scouted yet
    c.post(f"/w/demo/p/{pid}/watch")
    me = game.club(c.cookies["club"])
    assert game.looks_at(me, pid) == 2 and me["scout_days"] == game.SCOUT_DAYS - 2
    c.post("/w/demo/d1/scout")
    assert c.post("/w/demo/d1/scout").status_code == 400  # out of days
    c.post("/club/next-week")
    me = game.club(c.cookies["club"])
    assert me["week"] == 2 and me["scout_days"] == game.SCOUT_DAYS
    other = TestClient(app)
    assert other.get(f"/w/demo/p/{pid}").status_code == 404  # scouting knowledge is per club


def test_signing():
    from fastapi.testclient import TestClient
    from world import game
    from world.web import app
    a, b = TestClient(app), TestClient(app)
    a.post("/w/demo/d1/found", data={"name": "Bandung Utama"})
    b.post("/w/demo/d1/found", data={"name": "Bandung Raya"})
    a.post("/w/demo/d1/scout")
    b.post("/w/demo/d1/scout")
    ca, cb = game.club(a.cookies["club"]), game.club(b.cookies["club"])
    budget = ca["budget"]
    assert budget == game.start_budget("demo", "d1")
    seen_a = {p["id"] for p in game.reports(ca)}
    both = [pid for pid in seen_a if game.looks_at(cb, pid)]
    pid = max(both or seen_a, key=lambda x: gen.footballer("demo", x)["overall"])
    p = gen.footballer("demo", pid)
    ask = game.wage_ask(ca, p)
    lo, hi = game.ask_hint(ca, p, 1)
    assert lo <= ask <= hi
    if ask:  # low offer is refused, and he won't talk again this week
        assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask - 5}).status_code == 400
        assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask}).status_code == 400
        a.post("/club/next-week")
        ca = game.club(a.cookies["club"])
    r = a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask}, follow_redirects=False)
    assert r.status_code == 303 and game.signed_by("demo", pid)["club"] == ca["id"]
    assert p["name"] in a.get("/club").text and str(p["overall"]) in a.get(f"/w/demo/p/{pid}").text
    if game.looks_at(cb, pid):  # the other manager can't sign him now
        assert b.post(f"/w/demo/p/{pid}/offer", data={"wage": 10**5}).status_code == 400
    before = game.club(a.cookies["club"])["budget"]
    a.post("/club/next-week")
    ca = game.club(a.cookies["club"])
    assert ca["budget"] == before + game.weekly_income(ca) - ask
    a.post(f"/w/demo/p/{pid}/release")
    assert game.signed_by("demo", pid) is None
    assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": 10**7}).status_code == 400  # out of range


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
