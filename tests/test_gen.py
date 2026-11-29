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

from world import build_db, finance, gen  # noqa: E402  (must import after the env vars are set)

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
    assert c.post("/club/next-week").status_code == 400  # a new club has no money for the bills
    c.post("/club/business/money", data={"kind": "equity", "amount": "1000"})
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
    a.post("/club/business/money", data={"kind": "equity", "amount": "3000"})
    a.post("/w/demo/d1/scout")
    b.post("/w/demo/d1/scout")
    ca, cb = game.club(a.cookies["club"]), game.club(b.cookies["club"])
    seen_a = {p["id"] for p in game.reports(ca)}
    both = [pid for pid in seen_a if game.looks_at(cb, pid)]
    pid = max(both or seen_a, key=lambda x: gen.footballer("demo", x)["overall"])
    p = gen.footballer("demo", pid)
    ask = game.wage_ask(ca, p)
    lo, hi = game.ask_hint(ca, p, 1)
    assert lo <= ask <= hi and ask % 500 == 0
    a.post("/club/business/budgets", data={"wage_budget": "0", "transfer_budget": "0"})
    if ask:
        assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask / 100}).status_code == 400  # over budget
    a.post("/club/business/budgets", data={"wage_budget": str(ask / 100 + 50), "transfer_budget": "0"})
    if ask:  # low offer is refused, and he won't talk again this week
        assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": (ask - 500) / 100}).status_code == 400
        assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask / 100}).status_code == 400
        a.post("/club/next-week")
        ca = game.club(a.cookies["club"])
    r = a.post(f"/w/demo/p/{pid}/offer", data={"wage": ask / 100}, follow_redirects=False)
    assert r.status_code == 303 and game.signed_by("demo", pid)["club"] == ca["id"]
    assert p["name"] in a.get("/club/team").text and str(p["overall"]) in a.get(f"/w/demo/p/{pid}").text
    if game.looks_at(cb, pid):  # the other manager can't sign him now
        assert b.post(f"/w/demo/p/{pid}/offer", data={"wage": "1000"}).status_code == 400
    ca = game.club(a.cookies["club"])
    expected = ca["balance"] + sum(i[2] for i in finance.weekly_items(ca))
    a.post("/club/next-week")
    ca = game.club(a.cookies["club"])
    assert ca["balance"] == expected
    wages = finance.totals(ca, ca["week"] - 1, ca["week"] - 1).get("player_wages", 0)
    assert wages == -ask
    a.post(f"/w/demo/p/{pid}/release")
    assert game.signed_by("demo", pid) is None
    assert a.post(f"/w/demo/p/{pid}/offer", data={"wage": "10000000"}).status_code == 400  # out of range


def test_owner_money_and_ledger():
    from fastapi.testclient import TestClient
    from world import game
    from world.web import app
    c = TestClient(app)
    c.post("/w/demo/d3/found", data={"name": "Cimahi FC"})
    club, me = game.club(c.cookies["club"]), game.person(c.cookies["club"])
    assert club["balance"] == 0 and me["cash"] == game.round5(game.local_income("demo", "d3") * 300)
    assert club["members"] > 0 and club["member_fee"] == finance.default_member_fee("demo", "d3")
    assert c.post("/club/business/money", data={"kind": "equity", "amount": str(me["cash"] / 100 + 1)}).status_code == 400
    c.post("/club/business/money", data={"kind": "equity", "amount": "500"})
    c.post("/club/business/money", data={"kind": "loan", "amount": "1000"})
    c.post("/club/business/owner-rate", data={"rate": "5"})
    club = game.club(c.cookies["club"])
    assert club["balance"] == 150000 and club["owner_debt"] == 100000 and club["owner_rate"] == 500
    assert game.person(c.cookies["club"])["cash"] == me["cash"] - 150000
    assert c.post("/club/business/money", data={"kind": "repay", "amount": "1001"}).status_code == 400  # owes 1000
    assert c.post("/club/business/money", data={"kind": "dividend", "amount": "1"}).status_code == 400  # no profit yet
    c.post("/club/business/money", data={"kind": "repay", "amount": "200"})
    for _ in range(3):
        assert c.post("/club/next-week", follow_redirects=False).status_code == 303
    club = game.club(c.cookies["club"])
    rows = finance.ledger(club, 1000)
    assert rows[0]["balance"] == club["balance"]  # the ledger explains the balance
    assert sum(r["amount"] for r in rows) == club["balance"]
    cats = {r["category"] for r in rows}
    assert {"owner_equity", "owner_loan", "owner_repayment", "ground_rent", "grant", "membership",
            "affiliation", "interest_paid"} <= cats
    assert club["week"] == 4 and finance.diary_for(club, 3)
    assert "Profit and loss" in c.get("/club/business").text
    other = TestClient(app)
    assert other.get("/club/business", follow_redirects=False).status_code == 303  # not the owner


def test_members_respond_to_fee():
    from world import game
    tok = game.found_club("demo", "d1", "Fee Test")
    club = game.club(tok)
    cheap = finance.member_target(club)
    finance.set_member_fee(club, club["member_fee"] * 3)
    assert finance.member_target(game.club(tok)) < cheap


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


def test_migrates_clubs_from_before_finance(tmp_path):
    import sqlite3 as sq
    from world import game
    old = tmp_path / "old.db"
    con = sq.connect(old)
    con.executescript(game.SCHEMA + "ALTER TABLE club ADD COLUMN budget INTEGER NOT NULL DEFAULT 5000;")
    con.execute("INSERT INTO club (token, seed, district, name) VALUES ('tok', 'demo', 'd2', 'Old FC')")
    con.execute("INSERT INTO signed VALUES ('demo', 'd2~0', 1, 185, 1)")
    con.commit()
    con.close()
    saved = game._con, game.GAME_DB
    game._con, game.GAME_DB = None, old
    try:
        c = game.club("tok")  # the old cookie still finds the club
        assert c["balance"] == 500000 and c["owner"] and c["member_fee"] > 0 and c["members"] > 0
        assert c["wage_budget"] >= 18500 and game.wage_bill(c) == 18500
        assert sum(r["amount"] for r in finance.ledger(c)) == c["balance"]
        assert "owner" in game.roles(c, "tok") and "manager" in game.roles(c, "tok")
    finally:
        game._con.close()
        game._con, game.GAME_DB = saved
