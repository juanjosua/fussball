"""Tests run against a tiny hand-made world.db, so they need no downloads or network."""
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp())
os.environ["FUSSBALL_DB"] = str(TMP / "world.db")
os.environ["FUSSBALL_GAME_DB"] = str(TMP / "game.db")
os.environ["FUSSBALL_SEED"] = "demo"  # the main world in the tests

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
import itertools  # noqa: E402
from world import game as _game  # noqa: E402

_tokens = itertools.count(1)
_game.secrets.token_urlsafe = lambda n=24: f"test-token-{next(_tokens)}"  # random-looking outcomes, same every run

S = "test"


def web_for(tok):
    """A test browser logged in as the person with this token."""
    from fastapi.testclient import TestClient
    from world import accounts, game
    from world.web import app
    pid = game.person(tok)["id"]
    return TestClient(app, cookies={"session": accounts.new_session(pid)})


_users = itertools.count(1)


def signed_up():
    """A test browser with a fresh account."""
    from fastapi.testclient import TestClient
    from world.web import app
    c = TestClient(app)
    r = c.post("/signup", data={"username": f"user{next(_users)}", "password": "secret123", "password2": "secret123"},
               follow_redirects=False)
    assert r.status_code == 303
    return c


def tok_of(c):
    from world import accounts
    return accounts.person_for_session(c.cookies["session"])["token"]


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
        for looks in range(1, game.MAX_LOOKS + 1):
            for judging in (1, 10, 20):
                lo, hi = game.estimate(true, looks, ("k", true), judging=judging)
                assert lo <= true <= hi
    width = lambda looks, j: (lambda r: r[1] - r[0])(game.estimate(50, looks, ("k",), judging=j))
    assert width(4, 10) < width(1, 10) and width(1, 20) < width(1, 1)


def test_scouting_flow():
    from fastapi.testclient import TestClient
    from world import game
    from world.web import app
    c = signed_up()
    assert c.post("/w/demo/d2/scout").status_code == 400  # no club yet
    assert c.post("/w/demo/d2/found", data={"name": "x"}).status_code == 400  # name too short
    r = c.post("/w/demo/d2/found", data={"name": "PS Lembang"}, follow_redirects=False)
    assert r.status_code == 303 and game.club(tok_of(c))["name"] == "PS Lembang"
    assert "PS Lembang" in c.get("/club").text
    total = len(gen.footballers("demo", "d2"))
    c.post("/w/demo/d2/scout")
    found = min(total, game.FOUND_PER_VISIT)
    page = c.get("/w/demo/d2").text
    assert f"Found {found} of {total}" in page
    assert c.post("/w/demo/d3/scout").status_code == 400  # another city
    pid = game.reports(game.club(tok_of(c)), "d2")[0]["id"]
    assert c.get(f"/w/demo/p/{pid}").status_code == 200
    unseen = next(p["id"] for p in gen.footballers("demo", "d1") if game.looks_at(game.club(tok_of(c)), p["id"]) == 0)
    assert c.get(f"/w/demo/p/{unseen}").status_code == 404  # not scouted yet
    c.post(f"/w/demo/p/{pid}/watch")
    me = game.club(tok_of(c))
    assert game.looks_at(me, pid) == 2 and me["scout_days"] == game.SCOUT_DAYS - 2
    for _ in range(game.SCOUT_DAYS - 2):  # the manager's other days
        c.post("/w/demo/d1/scout")
    assert c.post("/w/demo/d1/scout").status_code == 400  # out of days
    finance.next_week(game.club(tok_of(c)))  # a new club has no money...
    me = game.club(tok_of(c))
    assert me["credit"] < 600 and any("BOUNCED" in d["text"] for d in finance.diary_for(me, 1))  # ...so bills bounce
    me = game.club(tok_of(c))
    assert me["week"] == 2 and me["scout_days"] == game.SCOUT_DAYS
    other = TestClient(app)
    assert other.get(f"/w/demo/p/{pid}").status_code == 404  # scouting knowledge is per club


def test_signing():
    from fastapi.testclient import TestClient
    from world import game, players
    from world.web import app
    a, b = signed_up(), signed_up()
    a.post("/w/demo/d1/found", data={"name": "Bandung Utama"})
    b.post("/w/demo/d1/found", data={"name": "Bandung Raya"})
    a.post("/club/business/money", data={"kind": "equity", "amount": "3000"})
    a.post("/w/demo/d1/scout")
    b.post("/w/demo/d1/scout")
    ca, cb = game.club(tok_of(a)), game.club(tok_of(b))
    seen_a = {p["id"] for p in game.reports(ca)}
    both = [pid for pid in seen_a if game.looks_at(cb, pid)]
    pid = max(both or seen_a, key=lambda x: gen.footballer("demo", x)["overall"])
    p = players.true_player("demo", pid)
    ask = game.wage_ask(ca, p)
    lo, hi = game.ask_hint(ca, p, 1)
    assert lo <= ask <= hi and ask % 500 == 0
    kind = players.wanted_type(ca, p)
    living = game.round5(game.local_income("demo", "d1") / 52 * 100)
    need = players.needed(ca, p, {"type": kind, "weeks": 52, "release_clause": None, "promo_rise": 0})[0] or 0
    wage = 0 if kind == "amateur" else max(game.round5(need + 499), living if kind == "pro" else 500)
    terms = lambda w: {"type": kind, "wage": w / 100, "weeks": "52"}
    a.post("/club/business/budgets", data={"wage_budget": "0", "transfer_budget": "0"})
    if wage:
        assert a.post(f"/w/demo/p/{pid}/offer", data=terms(wage)).status_code == 400  # over budget
    a.post("/club/business/budgets", data={"wage_budget": str(wage / 100 + 50), "transfer_budget": "0"})
    if ask > 2000 and kind != "pro":  # low offer is refused, and he won't talk again this week
        assert a.post(f"/w/demo/p/{pid}/offer", data=terms(ask - 1500)).status_code == 400
        assert a.post(f"/w/demo/p/{pid}/offer", data=terms(wage)).status_code == 400
        finance.next_week(game.club(tok_of(a)))
        ca = game.club(tok_of(a))
    r = a.post(f"/w/demo/p/{pid}/offer", data=terms(wage), follow_redirects=False)
    assert r.status_code == 303 and game.signed_by("demo", pid)["club"] == ca["id"]
    assert game.signed_by("demo", pid)["type"] == kind and players.state("demo", pid)
    from world.web import surname_first
    assert surname_first(p["name"]) in a.get("/club/team").text and str(p["overall"]) in a.get(f"/w/demo/p/{pid}").text
    if game.looks_at(cb, pid):  # the other manager can't sign him now
        assert b.post(f"/w/demo/p/{pid}/offer", data={"type": "pro", "wage": "1000", "weeks": "52"}).status_code == 400
    ca = game.club(tok_of(a))
    expected = ca["balance"] + sum(i[2] for i in finance.weekly_items(ca))
    finance.next_week(game.club(tok_of(a)))
    ca = game.club(tok_of(a))
    assert ca["balance"] == expected
    assert finance.totals(ca, ca["week"] - 1, ca["week"] - 1).get("player_wages", 0) == -wage
    cost = players.release_cost(ca, pid)
    a.post(f"/w/demo/p/{pid}/release")
    assert game.signed_by("demo", pid) is None
    if cost:
        assert finance.totals(game.club(tok_of(a)), 1, 10 ** 6)["player_compensation"] == -cost


def test_contract_terms_and_mood():
    from world import game, players
    tok = rich_club("Contracts FC")
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    game.visit(game.club(tok), "d2")
    c = game.club(tok)
    pid = max((r["id"] for r in game.reports(c)), key=lambda x: players.true_player("demo", x)["overall"])
    p = players.true_player("demo", pid)
    living = game.round5(game.local_income("demo", "d1") / 52 * 100)
    base = {"type": "semi-pro", "wage": 0, "weeks": 52, "signing_fee": 0, "app_bonus": 0, "goal_bonus": 0, "cs_bonus": 0,
            "win_bonus": 0, "release_clause": None, "promo_rise": 0}
    for bad in ({"type": "amateur", "wage": 500}, {"type": "semi-pro", "wage": 0}, {"type": "pro", "wage": living - 500},
                {"weeks": 30}):
        with pytest.raises(game.GameError):
            players.offer(c, pid, {**base, "wage": 500, **bad})
    # a big signing-on fee can stand in for wages
    ask = game.wage_ask(c, p)
    t = {**base, "type": "pro", "wage": living, "signing_fee": int(ask * 52 * 2)}
    assert players.offer(c, pid, t)
    c = game.club(tok)
    assert finance.totals(c, 1, c["week"])["signing_fees"] == -t["signing_fee"]
    k = game.signed_by("demo", pid)
    assert k["end_week"] == c["week"] + 52 and k["type"] == "pro"
    # renewal on the same player
    assert players.offer(c, pid, {**t, "weeks": 104, "signing_fee": 0, "wage": living * 3})
    assert game.signed_by("demo", pid)["end_week"] == c["week"] + 104
    # unpaid wages make players unhappy
    s0 = players.state("demo", pid)["happiness"]
    players.end_of_week(game.club(tok), wages_bounced=True)
    assert players.state("demo", pid)["happiness"] == max(1, s0 - 4)
    # injuries heal
    game.run("UPDATE player_state SET injury = 'sprained ankle', injury_weeks = 1 WHERE seed = 'demo' AND player = ?", (pid,))
    finance.next_week(game.club(tok))
    st = players.state("demo", pid)
    assert st["injury"] is None and st["injury_weeks"] == 0
    # contracts run out and the player becomes a free agent
    game.run("UPDATE signed SET end_week = ? WHERE seed = 'demo' AND player = ?", (game.club(tok)["week"] + 1, pid))
    finance.next_week(game.club(tok))
    assert game.signed_by("demo", pid) is None and players.state("demo", pid)  # his state stays with him
    from fastapi.testclient import TestClient
    from world.web import app
    assert web_for(tok).get(f"/w/demo/p/{pid}").status_code == 200


def test_owner_money_and_ledger():
    from fastapi.testclient import TestClient
    from world import game
    from world.web import app
    c = signed_up()
    c.post("/w/demo/d3/found", data={"name": "Cimahi FC"})
    club, me = game.club(tok_of(c)), game.person(tok_of(c))
    assert club["balance"] == 0 and me["cash"] == game.round5(game.local_income("demo", "d3") * 300)
    assert club["members"] > 0 and club["member_fee"] == finance.default_member_fee("demo", "d3")
    assert c.post("/club/business/money", data={"kind": "equity", "amount": str(me["cash"] / 100 + 1)}).status_code == 400
    c.post("/club/business/money", data={"kind": "equity", "amount": "500"})
    c.post("/club/business/money", data={"kind": "loan", "amount": "1000"})
    c.post("/club/business/owner-rate", data={"rate": "5"})
    club = game.club(tok_of(c))
    assert club["balance"] == 150000 and club["owner_debt"] == 100000 and club["owner_rate"] == 500
    assert game.person(tok_of(c))["cash"] == me["cash"] - 150000
    assert c.post("/club/business/money", data={"kind": "repay", "amount": "1001"}).status_code == 400  # owes 1000
    assert c.post("/club/business/money", data={"kind": "dividend", "amount": "1"}).status_code == 400  # no profit yet
    c.post("/club/business/money", data={"kind": "repay", "amount": "200"})
    for _ in range(3):
        finance.next_week(game.club(tok_of(c)))
    club = game.club(tok_of(c))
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


def rich_club(name: str, district: str = "d1"):
    """A club whose owner has put a lot of money in (owner cash topped up first, so the ledger still adds up)."""
    from world import game
    tok = game.found_club("demo", district, name)
    game.run("UPDATE person SET cash = cash + 500000000 WHERE token = ?", (tok,))
    finance.put_in(game.club(tok), 500000000, as_loan=False)
    return tok


def test_bank_deposits_loans_overdraft():
    from world import bank, game
    tok = rich_club("Bank Test")
    c = game.club(tok)
    bank.open_deposit(c, 100000, 0)
    bank.open_deposit(c, 200000, 4)
    with pytest.raises(game.GameError):
        bank.open_deposit(game.club(tok), 100, 5)  # not a term the bank offers
    assert game.club(tok)["balance"] == 500000000 - 300000
    q = bank.quote(game.club(tok), 10 ** 12, 52, None)
    assert not q["approved"] and "income" in q["reason"]
    small = max(10000, bank.avg_weekly_income(game.club(tok)) * 2)
    q = bank.quote(game.club(tok), small, 52, None)
    assert q["approved"] and q["payment"] * 52 >= small
    bank.take_loan(game.club(tok), small, 52)
    for _ in range(5):  # opened in week 1, the 4-week term matures on Monday of week 5
        finance.next_week(game.club(tok))
    c = game.club(tok)
    loan = bank.loans(c)[0]
    assert loan["paid"] == 5 and loan["balance"] < small
    assert [d["kind"] for d in bank.deposits(c)] == ["savings"]  # the term deposit matured
    t = finance.totals(c, 1, c["week"])
    assert t["interest_received"] > 0 and t["interest_paid"] < 0 and t["deposit_out"] == 200000
    bank.withdraw(c, bank.deposits(c)[0]["id"])
    bank.repay_early(game.club(tok), loan["id"])
    assert not bank.loans(game.club(tok)) and not bank.deposits(game.club(tok))
    with pytest.raises(game.GameError):
        bank.set_overdraft(game.club(tok), 10 ** 12)
    bank.set_overdraft(game.club(tok), 10000)
    c = game.club(tok)
    assert c["overdraft"] == 10000 and c["credit"] > 600
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]


def test_property_and_default():
    from world import bank, estate, game
    tok = rich_club("Land Test")
    c = game.club(tok)
    market = estate.market(c)
    assert len(market) == estate.PLOTS_PER_CITY and all(p["value"] > 0 for p in market)
    cheap = min(market, key=lambda p: p["value"])
    estate.buy(c, cheap["id"])
    with pytest.raises(game.GameError):
        estate.buy(game.club(rich_club("Rival", "d2")), cheap["id"])  # already held
    prop = estate.holdings(game.club(tok))[0]
    estate.set_letting(game.club(tok), prop["id"], True)
    for _ in range(12):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    assert estate.owned(c, prop["id"])["tenant_rent"] > 0 and finance.totals(c, 1, c["week"])["rent_received"] > 0
    lease = next(p for p in estate.market(c) if not p["holder"])
    estate.lease(c, lease["id"])
    assert any(i[1] == "lease_rent" for i in finance.weekly_items(game.club(tok)))
    estate.give_up(game.club(tok), estate.holdings(game.club(tok))[1]["id"])
    # a secured loan that goes unpaid: the bank takes the land
    c = game.club(tok)
    game.run("""INSERT INTO loan (club, principal, balance, rate, weeks, payment, opened, missed, security)
                VALUES (?, 10000000000, 10000000000, 1000, 52, 1000000000, ?, 3, ?)""", (c["id"], c["week"], prop["id"]))
    bank.open_deposit(c, c["balance"], 52)  # lock all the cash away so the payment bounces
    finance.next_week(game.club(tok))
    c = game.club(tok)
    assert not estate.owned(c, prop["id"]) and c["credit"] == 300
    assert any("repossessed" in d["text"] for d in finance.diary_for(c, c["week"] - 1))
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]


def test_facilities_and_businesses():
    from world import estate, facilities, game
    tok = rich_club("Builders FC")
    c = game.club(tok)
    sports = min((p for p in estate.market(c) if p["zone"] == "sports" and p["area"] >= 8500 and not p["holder"]),
                 key=lambda p: p["lease"])
    estate.lease(c, sports["id"])
    prop = estate.holdings(game.club(tok))[0]["id"]
    assert facilities.quote(game.club(tok), "floodlights", prop)["reason"].startswith("Needs an open main pitch")
    assert any(i[1] == "ground_rent" for i in finance.weekly_items(game.club(tok)))
    facilities.build(game.club(tok), "pitch", prop)
    q = facilities.quote(game.club(tok), "pitch")
    assert q["reason"] == "Work is already going on."
    weeks = facilities.level_info("pitch", 1)["weeks"]
    for _ in range(weeks):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    assert facilities.has_pitch(c) and facilities.get(c, "pitch")["paid"] == facilities.get(c, "pitch")["cost"]
    items = {i[1] for i in finance.weekly_items(c)}
    assert "ground_rent" not in items and {"maintenance", "utilities", "insurance"} <= items
    with pytest.raises(game.GameError):
        facilities.build(c, "training", prop)  # 7,500 m² pitch leaves too little room for 6,000 more
    facilities.build(c, "clubhouse", prop)
    for _ in range(facilities.level_info("clubhouse", 1)["weeks"]):
        finance.next_week(game.club(tok))
    facilities.build(game.club(tok), "bar", prop)
    for _ in range(facilities.level_info("bar", 1)["weeks"]):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    bar = facilities.get(c, "bar")
    facilities.set_business(c, bar["id"], "normal", 2)
    finance.next_week(game.club(tok))
    c = game.club(tok)
    t = finance.totals(c, c["week"] - 1, c["week"] - 1)
    assert t["business_revenue"] > 0 and t["business_costs"] < 0 and t["business_wages"] < 0
    assert t["depreciation"] < 0  # non-cash, but in profit
    assert game.run("SELECT customers FROM business_week WHERE facility = ?", (bar["id"],))[0][0] > 0
    assert c["reputation"] > 10 and facilities.rep_target(c) > 10
    with pytest.raises(game.GameError):
        facilities.demolish(c, facilities.get(c, "clubhouse")["id"])  # the bar depends on it
    facilities.demolish(c, bar["id"])
    assert facilities.get(game.club(tok), "bar") is None
    assert finance.totals(game.club(tok), 1, 10 ** 6)["writeoff"] < 0
    with pytest.raises(game.GameError):
        estate.give_up(game.club(tok), prop)  # facilities stand on it
    c = game.club(tok)
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]
    assert bank_sheet_ok(c)
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    for page in ("", "/bank", "/property", "/facilities"):
        r = web.get("/club/business" + page)
        assert r.status_code == 200, page
    assert "Natural grass pitch" in web.get("/club/business/facilities").text
    assert web.post("/club/business/build", data={"kind": "shop", "prop": str(prop)}).status_code in (200, 303, 400)


def bank_sheet_ok(c):
    from world import bank, facilities
    sheet = bank.balance_sheet(c)
    return sheet["buildings"] == facilities.buildings_value(c) > 0


def test_sponsorship():
    from world import game, sponsors
    tok = rich_club("Sponsored FC")
    c = game.club(tok)
    pool = sponsors.companies("demo", "c1")
    assert len(pool) == sponsors.COMPANIES_PER_CITY and sum(co["sector"] == "sportswear" for co in pool) >= 2
    assert pool == sponsors.companies("demo", "c1") and all(co["name"] for co in pool)
    bank_co = next(co for co in pool if co["sector"] != "sportswear")
    assert sponsors.can_sponsor(c, bank_co, "kit_supplier") == "Only sportswear companies supply kits."
    assert "pitch" in sponsors.can_sponsor(c, bank_co, "board")
    sponsors.make_offer(c, bank_co, "shirt_front", gen.rng("t", 1))
    o = sponsors.offers(game.club(tok))[0]
    assert sponsors.counter(game.club(tok), o["id"], o["max_fee"]).endswith("Accept to sign.")
    with pytest.raises(game.GameError):
        sponsors.counter(game.club(tok), o["id"], o["max_fee"] + 500)  # once a week
    clash = next((co for co in pool if co["sector"] == bank_co["sector"] and co["id"] != bank_co["id"]), None)
    if clash:  # a same-sector rival's offer is withdrawn once the deal is signed
        sponsors.make_offer(game.club(tok), clash, "sleeve", gen.rng("t", 3))
    sponsors.accept(game.club(tok), o["id"])
    assert all(sponsors.company("demo", x["company"])["sector"] != bank_co["sector"] for x in sponsors.offers(game.club(tok)))
    assert all(not x["blocked"] for x in sponsors.overview(game.club(tok))["offers"])
    deal = sponsors.deals(game.club(tok))[0]
    assert deal["fee"] == o["max_fee"] and deal["end_week"] == deal["start"] + o["weeks"]
    rival = next(co for co in pool if co["sector"] == bank_co["sector"] and co["id"] != bank_co["id"]) \
        if sum(co["sector"] == bank_co["sector"] for co in pool) > 1 else None
    if rival:
        assert "Exclusivity" in sponsors.can_sponsor(game.club(tok), rival, "sleeve")
    sponsors.pitch(game.club(tok), pool[0]["id"], "kit_supplier")
    with pytest.raises(game.GameError):
        sponsors.pitch(game.club(tok), pool[0]["id"], "kit_supplier")  # once a week per company
    for _ in range(8):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    t = finance.totals(c, 1, c["week"])
    assert t["sponsorship"] == deal["fee"] * 8
    made = game.run("SELECT COUNT(*) FROM sponsor_offer WHERE club = ?", (c["id"],))[0][0]
    assert made > 1  # offers keep coming
    sponsors.terminate(c, deal["id"])
    c = game.club(tok)
    assert not any(d["id"] == deal["id"] for d in sponsors.deals(c))
    assert finance.totals(c, 1, c["week"])["sponsor_exit"] == -round(deal["fee"] * (deal["end_week"] - c["week"]) * 0.25)
    # counters that ask far too much end the talks
    sponsors.make_offer(c, pool[5], "shorts", gen.rng("t", 2))
    o = [x for x in sponsors.offers(game.club(tok)) if x["company"] == pool[5]["id"]][-1]
    assert "walked away" in sponsors.counter(game.club(tok), o["id"], o["max_fee"] * 2)
    from fastapi.testclient import TestClient
    from world.web import app
    assert web_for(tok).get("/club/business/sponsors").status_code == 200
    assert sum(r["amount"] for r in finance.ledger(game.club(tok), 10 ** 6)) == game.club(tok)["balance"]


def test_kits_bought_each_season_without_supplier():
    from world import game
    tok = rich_club("Kit FC")
    c = game.club(tok)
    pid = gen.footballers("demo", "d3")[-1]["id"]  # nobody else signs Cimahi players in the tests
    game.run("INSERT INTO signed (seed, player, club, wage, since) VALUES ('demo', ?, ?, 0, 1)", (pid, c["id"]))
    assert any(i[1] == "kit" for i in finance.weekly_items(game.club(tok)))


def test_stock_market():
    from world import game, market
    tok = rich_club("Investors FC")
    c = game.club(tok)
    rows = market.listings("demo", "ID")
    assert 12 <= len(rows) <= 50 and len({x["ticker"] for x in rows}) == len(rows)
    t = rows[0]["ticker"]
    assert market.paths("demo", "ID", 0)[t][0] == rows[0]["ipo"]
    market._paths.clear()
    p30 = market.price("demo", "ID", t, 30)
    market._paths.clear()
    assert market.price("demo", "ID", t, 30) == p30  # same world, same prices
    before = c["balance"]
    market.trade(c, "club", t, 100, buying=True)
    c = game.club(tok)
    cost = market.price("demo", "ID", t, c["week"]) * 100
    assert c["balance"] == before - cost - market.fees(cost, True)
    with pytest.raises(game.GameError):
        market.trade(c, "club", t, 101, buying=False)  # only 100 held
    me = game.person(tok)
    market.trade(c, "person", t, 10, buying=True)
    assert game.person(tok)["cash"] < me["cash"]
    for _ in range(14):  # past a dividend week
        finance.next_week(game.club(tok))
    c = game.club(tok)
    tot = finance.totals(c, 1, c["week"])
    if rows[0]["yield"] > 0:
        assert tot["dividends_received"] > 0
        assert game.run("SELECT COUNT(*) FROM person_ledger WHERE person = ? AND kind = 'dividend'", (c["owner"],))[0][0]
    from world import bank
    assert bank.balance_sheet(c)["shares"] == market.value(c, "club") > 0
    market.trade(c, "club", t, 100, buying=False)
    c = game.club(tok)
    assert not market.portfolio(c, "club") and "investment_gain" in finance.totals(c, 1, c["week"])
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]
    from fastapi.testclient import TestClient
    from world.web import app
    assert web_for(tok).get("/club/business/market").status_code == 200


def test_staff_hiring_and_scouts():
    from world import game, staff
    tok = rich_club("Staffed FC")
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    c = game.club(tok)
    assert staff.limit(c) == staff.BASE_STAFF
    staff.post_advert(c, "scout", staff.market_wage(c, 14), "none")
    with pytest.raises(game.GameError):
        staff.post_advert(game.club(tok), "scout", 0, "none")  # one advert per role
    for _ in range(2):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    advert = staff.adverts(c)[0]
    apps = staff.applicants(c, advert["id"])
    assert apps, "a city of 2.5 million should bring applicants"
    a = apps[0]
    lo, hi = a["shown_rating"]
    staff.interview(c, a["id"])
    a2 = next(x for x in staff.applicants(game.club(tok), advert["id"]) if x["id"] == a["id"])
    assert a2["interviewed"] and a2["shown_rating"][1] - a2["shown_rating"][0] <= hi - lo
    assert game.club(tok)["scout_days"] == game.SCOUT_DAYS - 1  # the interview took a day
    hired = None
    for s in staff.applicants(game.club(tok), advert["id"]):
        if not staff.too_big(game.club(tok), s) and staff.offer(game.club(tok), s["id"], staff.ask(game.club(tok), s) + 100, 52):
            hired = s
            break
    assert hired, "someone should take an offer at their asking wage"
    c = game.club(tok)
    team = staff.team(c)
    assert len(team) == 1 and team[0]["days_left"] == staff.SCOUT_DAYS["scout"]
    assert not staff.adverts(c)  # filled
    # the scout scouts: their judging is recorded on what they find
    game.visit(c, "d2", team[0]["id"])
    rows = game.run("SELECT judging_ability FROM seen WHERE club = ? AND district = 'd2'", (c["id"],))
    assert rows and all(r[0] == max(10, team[0]["attrs"]["judging_ability"]) for r in rows)
    assert staff.team(game.club(tok))[0]["days_left"] == staff.SCOUT_DAYS["scout"] - 1
    staff.assign_city(game.club(tok), team[0]["id"], "c2")
    with pytest.raises(game.GameError):
        game.visit(game.club(tok), "d1", team[0]["id"])  # now posted to Cimahi
    game.visit(game.club(tok), "d3", team[0]["id"])  # away trip: travel costs
    assert finance.totals(game.club(tok), 1, 10 ** 6)["scouting"] < 0
    finance.next_week(game.club(tok))
    c = game.club(tok)
    assert finance.totals(c, c["week"] - 1, c["week"] - 1).get("staff_wages", 0) == -team[0]["wage"]
    assert staff.team(c)[0]["days_left"] == staff.SCOUT_DAYS["scout"]
    staff.fire(c, team[0]["id"])
    assert not staff.team(game.club(tok))
    assert finance.totals(game.club(tok), 1, 10 ** 6)["staff_compensation"] < 0
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get("/club/team/staff").status_code == 200 and web.get("/club/team").status_code == 200
    assert sum(r["amount"] for r in finance.ledger(game.club(tok), 10 ** 6)) == game.club(tok)["balance"]


def sign_direct(tok, pid, kind="pro"):
    from world import game, players
    c = game.club(tok)
    game.run("""INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES ('demo', ?, ?, 0, ?, ?, ?)""",
             (pid, c["id"], c["week"], kind, c["week"] + 500))
    players.ensure_state("demo", pid)


def test_training_develops_and_respects_contracts():
    from world import game, players, training
    tok = rich_club("Trainers FC")
    pool = sorted(gen.footballers("demo", "d3")[:-1], key=lambda p: p["age"])  # Cimahi: no other test trains these
    young = next(p for p in pool if p["potential"] - p["overall"] >= 8)
    amateur = next(p for p in pool if p["id"] != young["id"])
    sign_direct(tok, young["id"], "pro")
    sign_direct(tok, amateur["id"], "amateur")
    c = game.club(tok)
    assert training.session_count(c) == 3 and training.pitch_rent(c) == 3 * game.round5(finance.week_income(c) * 0.2)
    weekday_mornings = {(d, 0): ("technique", "high") for d in range(5)}
    full = {**{(d, s): ("none", "normal") for d in range(7) for s in range(3)}, **weekday_mornings,
            **{(d, 1): ("passing", "normal") for d in range(5)}, (6, 0): ("rest", "low")}
    training.set_plan(c, full)
    before = dict(players.true_player("demo", young["id"])["attrs"])
    for _ in range(20):
        finance.next_week(game.club(tok))
    after = players.true_player("demo", young["id"])["attrs"]
    assert after["technique"] > before["technique"] or after["passing"] > before["passing"]
    assert players.state("demo", amateur["id"])["last_sessions"] <= 1  # only the Sunday rest: no weekday daytime for amateurs
    assert players.state("demo", young["id"])["last_sessions"] > 0
    with pytest.raises(game.GameError):
        training.set_plan(game.club(tok), {(0, 0): ("strength", "normal")})  # no gym
    training.set_focus(game.club(tok), young["id"], "position:GK" if young["position"] != "GK" else "position:DF")
    assert players.state("demo", young["id"])["focus"].startswith("position:")
    # ageing at the start of a season
    age = players.true_player("demo", young["id"])["age"]
    game.run("UPDATE club SET week = 53 WHERE id = ?", (game.club(tok)["id"],))
    finance.next_week(game.club(tok))
    assert players.true_player("demo", young["id"])["age"] == age + 1
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get("/club/team/training").status_code == 200
    form = {f"s{d}{s}": "none" for d in range(7) for s in range(3)} | {"s12": "technique", "i12": "high"}
    assert web.post("/club/training/plan", data=form, follow_redirects=False).status_code == 303
    assert training.plan(game.club(tok))[(1, 2)] == ("technique", "high")


def test_dark_evenings_need_floodlights():
    from world import game, training
    c = game.club(rich_club("Dark FC"))
    assert training.dark_evenings(c, 1)  # Bandung is tropical: dark after work all year
    assert training.can_attend("amateur", 1, 2) == 1.0 and training.can_attend("amateur", 1, 0) == 0.0
    assert training.can_attend("semi-pro", 1, 1) == 0.5 and training.can_attend("amateur", 5, 0) == 1.0


def test_tactics():
    from world import game, players, tactics, training
    tok = rich_club("Tacticians FC")
    pool = [p for d in ("d3", "d2", "d1") for p in gen.footballers("demo", d) if not game.signed_by("demo", p["id"])]
    for p in pool[:14]:
        sign_direct(tok, p["id"], "pro")
    c = game.club(tok)
    ts = tactics.tactics(c)
    assert len(ts) == 1 and ts[0]["active"] and ts[0]["formation"] == "4-4-2"
    t = ts[0]
    tactics.pick_best(c, t["id"])
    t = tactics.get(c, t["id"])
    assert len(t["lineup"]) == 11 and len(set(t["lineup"].values())) == 11 and len(t["bench"]) == 3
    a = tactics.assessment(c, t)
    assert a["strength"] > 0 and any("captain" in n for n in a["notes"])
    # familiarity: tactics training raises it, changes cost it
    game.run("UPDATE tactic SET familiarity = 0.5 WHERE id = ?", (t["id"],))
    form = {"formation": "4-4-2", "mentality": "attacking", "pressing": "high", "captain": t["lineup"]["GK"]}
    form |= {f"player_{k}": v for k, v in t["lineup"].items()}
    tactics.save(c, t["id"], form)
    t2 = tactics.get(c, t["id"])
    assert t2["instructions"]["mentality"] == "attacking" and t2["setpieces"]["captain"] == t["lineup"]["GK"]
    assert abs(t2["familiarity"] - (0.5 - 2 * tactics.INSTRUCTION_COST)) < 1e-9
    tactics.save(c, t["id"], {**form, "formation": "3-5-2"})
    assert tactics.get(c, t["id"])["formation"] == "3-5-2" and tactics.get(c, t["id"])["familiarity"] < 0.15
    with pytest.raises(game.GameError):
        tactics.save(c, t["id"], {"formation": "3-5-2", "player_GK": "d1~0"})  # not our player
    dup = tactics.duplicate(c, t["id"])
    with pytest.raises(game.GameError):
        tactics.delete(c, t["id"])  # the main tactic
    tactics.make_active(c, dup)
    tactics.delete(game.club(tok), t["id"])
    assert [x["id"] for x in tactics.tactics(game.club(tok))] == [dup]
    before = tactics.get(game.club(tok), dup)["familiarity"]
    training.set_plan(game.club(tok), {(d, 0): ("tactics", "normal") for d in range(5)})
    finance.next_week(game.club(tok))
    assert tactics.get(game.club(tok), dup)["familiarity"] > before
    # a released player leaves every tactic
    gone = tactics.get(game.club(tok), dup)["lineup"].get("GK") or next(iter(tactics.get(game.club(tok), dup)["lineup"].values()))
    players.release(game.club(tok), gone)
    assert gone not in tactics.get(game.club(tok), dup)["lineup"].values()
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get("/club/team/tactics").status_code == 200
    r = web.post("/club/tactics/save", data={"tid": str(dup), "formation": "4-3-3", "width": "wide"}, follow_redirects=False)
    assert r.status_code == 303 and tactics.get(game.club(tok), dup)["formation"] == "4-3-3"


def test_academy():
    import json as _json
    from world import academy, estate, game, players, staff
    tok = rich_club("Academy FC")
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    c = game.club(tok)
    assert academy.level(c) == 0 and academy.category(c) == "none"
    plot = next(p for p in estate.market(c) if p["zone"] == "sports" and not p["holder"])
    estate.lease(c, plot["id"])
    prop = estate.holdings(game.club(tok))[0]["id"]
    game.run("""INSERT INTO facility (club, prop, type, level, target, status, started, ready_week, cost, paid, payment, value)
                VALUES (?, ?, 'academy', 2, 2, 'ready', 1, 1, 0, 0, 0, 0)""", (c["id"], prop))
    assert academy.level(game.club(tok)) == 0  # buildings alone don't run an academy
    attrs = {a: 12 for a in staff.ATTRS} | {"youngsters": 16}
    for role in ("youth_coach", "head_youth"):
        game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end,
                    joined, city, days_left) VALUES ('demo', ?, ?, 'Coach', 40, ?, 'B', 10, 10, 0, 999, 1, 'c1', 0)""",
                 (c["id"], role, _json.dumps(attrs)))
    c = game.club(tok)
    assert academy.staff_level(c) == 2 and academy.level(c) == 2 and academy.category(c) == "Category 3"
    finance.next_week(c)  # the first intake comes when the academy first works
    c = game.club(tok)
    boys = academy.youths(c)
    assert boys and all(14 <= b["age"] <= 16 for b in boys)
    assert any("Youth intake" in d["text"] for d in finance.diary_for(c, c["week"] - 1))
    assert any(i[1] == "academy" for i in finance.weekly_items(c))
    before = sum(b["attrs"][a] for b in boys for a in gen.ATTRS)
    for _ in range(10):
        finance.next_week(game.club(tok))
    c = game.club(tok)
    assert sum(b["attrs"][a] for b in academy.youths(c) for a in gen.ATTRS) > before
    boy = academy.youths(c)[0]
    terms = {"type": "amateur", "wage": 0, "weeks": 104, "signing_fee": 0, "app_bonus": 0, "goal_bonus": 0, "cs_bonus": 0,
             "win_bonus": 0, "release_clause": None, "promo_rise": 0}
    if not academy.promote(c, boy["id"], terms):  # a keen boy may want paying even as a graduate
        game.run("DELETE FROM refused")
        assert academy.promote(game.club(tok), boy["id"], {**terms, "type": "pro", "wage": game.round5(finance.week_income(c) * 3)})
    c = game.club(tok)
    assert any(p["id"] == boy["id"] for p in game.squad(c)) and players.true_player("demo", boy["id"])["name"] == boy["name"]
    assert boy["id"] not in [b["id"] for b in academy.youths(c)]
    other = academy.youths(c)[0]
    from world import players as pl
    boys = academy.overview(game.club(tok))["boys"]
    assert boys and all(b["foot"] == pl.true_player("demo", b["id"])["foot"] for b in boys)  # the academy shows his real foot
    academy.release(c, other["id"])
    assert other["id"] not in [b["id"] for b in academy.youths(game.club(tok))]
    # boys leave at 19
    game.run("UPDATE youth SET age = 19 WHERE club = ? AND status = 'academy'", (c["id"],))
    finance.next_week(game.club(tok))
    assert not academy.youths(game.club(tok))
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get("/club/team/academy").status_code == 200 and web.get(f"/w/demo/p/{boy['id']}").status_code == 200
    assert web.get("/club/team").status_code == 200 and web.get("/club/team/tactics").status_code == 200


def test_world_clock():
    from datetime import datetime, timedelta, timezone
    from world import game, tick
    seed = "clockworld"  # its own world, so other tests' clubs don't move
    a = game.club(game.found_club(seed, "d1", "Clock A"))
    assert a["week"] == 1 == tick.world_week(seed)
    tick.tick(seed)
    assert tick.world_week(seed) == 2 and game.club_by_id(a["id"])["week"] == 2
    b = game.club(game.found_club(seed, "d2", "Clock B"))
    assert b["week"] == 2  # joins at the world's week
    game.run("UPDATE club SET week = 1 WHERE id = ?", (b["id"],))  # fell behind (a failed tick, say)
    r = tick.tick(seed)
    assert r["clubs"] == 2 and game.club_by_id(b["id"])["week"] == 3 == game.club_by_id(a["id"])["week"]
    game.run("UPDATE world SET ticking = ? WHERE seed = ?", (__import__("time").time(), seed))
    assert tick.tick(seed).get("skipped")  # one tick at a time
    game.run("UPDATE world SET ticking = NULL WHERE seed = ?", (seed,))
    # a week runs out after WEEK_HOURS even if not everyone is ready
    assert seed not in [r["seed"] for r in tick.tick_due()]  # just moved on: not due
    game.run("UPDATE world SET last_tick = ? WHERE seed = ?",
             ((datetime.now(timezone.utc) - timedelta(hours=tick.WEEK_HOURS + 1)).isoformat(timespec="seconds"), seed))
    before = tick.world_week(seed)
    assert seed in [r["seed"] for r in tick.tick_due()] and tick.world_week(seed) == before + 1
    assert tick.deadline(seed) > datetime.now(timezone.utc)
    from fastapi.testclient import TestClient
    from world.web import app
    assert TestClient(app).post("/club/next-week", follow_redirects=False).status_code == 303  # log in first
    assert web_for(game.club_by_id(a["id"])["token"] and game.run("SELECT token FROM person WHERE id = ?", (a["owner"],))[0][0]).post(
        "/club/next-week").status_code == 404  # no manual weeks outside development


def test_leagues_and_fixtures():
    from world import game, league, tick
    seed = "leagueworld"
    tok = game.found_club(seed, "d1", "League Hopefuls")
    c = game.club(tok)
    assert league.club_league(c) is None
    tick.tick(seed)  # pre-season tick: the club is entered
    c = game.club(tok)
    lg = league.club_league(c)
    assert lg and lg["tier"] == "district" and lg["area"] == "d1"
    clubs = league.members(lg["id"], 1)
    assert len(clubs) == 10 and sum(1 for k in clubs if k["ai"]) == 9
    names = [k["name"] for k in clubs]
    assert len(set(names)) == 10
    first_ai = next(k for k in clubs if k["ai"])
    assert game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (first_ai["id"],))[0][0] > 0
    fx = league.fixtures(lg["id"], 1)
    assert len(fx) == 90 and min(f["week"] for f in fx) == 7 and max(f["week"] for f in fx) <= 44
    for k in clubs:  # everyone plays everyone home and away
        assert sum(1 for f in fx if f["home"] == k["id"]) == 9 and sum(1 for f in fx if f["away"] == k["id"]) == 9
    assert all(t["pts"] == 0 for t in league.table(lg["id"], 1))
    assert league.next_fixture(c)["week"] == 7
    # a second human club in the same district takes an AI club's place
    tok2 = game.found_club(seed, "d1", "Second Hopefuls")
    tick.tick(seed)
    assert league.club_league(game.club(tok2))["id"] == lg["id"]
    clubs = league.members(lg["id"], 1)
    assert len(clubs) == 10 and sum(1 for k in clubs if not k["ai"]) == 2
    assert len(league.fixtures(lg["id"], 1)) == 90
    # entries close after pre-season
    game.run("UPDATE world SET week = 10 WHERE seed = ?", (seed,))
    late = game.club(game.found_club(seed, "d2", "Late Club"))
    tick.tick(seed)
    assert league.club_league(game.club_by_id(late["id"])) is None
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get(f"/w/{seed}/league/{lg['id']}").status_code == 200
    assert web.get(f"/w/{seed}/club/{first_ai['id']}").status_code == 200
    assert lg["name"] in web.get(f"/w/{seed}/d1").text and lg["name"] in web.get("/club").text
    assert game.club(tok)["ai"] == 0


def test_match_engine():
    from world import engine, game, league, tick
    seed = "matchworld"
    tok = game.found_club(seed, "d1", "Engine Testers")
    tick.tick(seed)
    lg = league.club_league(game.club(tok))
    size = lambda k: game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (k["id"],))[0][0]
    ais = sorted((k for k in league.members(lg["id"], 1) if k["ai"]), key=size, reverse=True)  # the tiny test world runs short of players
    home, away = ais[0], ais[1]
    assert size(home) >= 11 and size(away) >= 11
    m1 = engine.simulate(home, away, "t:1")
    assert m1 == engine.simulate(home, away, "t:1")  # the same key replays the same match
    for side in ("home", "away"):
        s = m1[side]
        assert s["goals"] == sum(1 for e in m1["events"] if e["type"] == "goal" and e["side"] == (0 if side == "home" else 1))
        assert s["stats"]["on_target"] <= s["stats"]["shots"] and 0 <= s["stats"]["possession"] <= 100
        assert sum(p["goals"] for p in s["players"]) == s["goals"]
        assert all(3.0 <= p["rating"] <= 10.0 for p in s["players"])
        assert sum(1 for p in s["players"] if p["started"]) <= 11
    assert m1["home"]["stats"]["possession"] + m1["away"]["stats"]["possession"] in (99, 100, 101)
    goals = [engine.simulate(home, away, f"t:{i}")["home"]["goals"] + engine.simulate(home, away, f"t:{i}")["away"]["goals"]
             for i in range(40)]
    assert 1.0 < sum(goals) / len(goals) < 5.0
    mid = engine.save(seed, 5, "friendly", m1)
    assert engine.load(mid)["data"]["home"]["goals"] == m1["home"]["goals"] and engine.recent(home["id"])
    from fastapi.testclient import TestClient
    from world.web import app
    assert TestClient(app).get(f"/w/{seed}/match/{mid}").status_code == 200
    api_m = TestClient(app).get(f"/api/match/{mid}").json()  # the viewer's line-ups carry each player's foot
    assert all(p["foot"] in ("right", "left", "both") for side in ("home", "away") for p in api_m[side]["players"])
    assert all(sp["foot"] in ("right", "left", "both") for side in ("home", "away") for sp in api_m[side]["spots"])
    assert api_m["scores"] == [] and api_m["table"] == []  # a friendly has no round or table


def test_matchday_on_the_tick():
    from world import game, league, matchday, players, tick
    seed = "seasonworld"
    tok = game.found_club(seed, "d1", "Matchday FC")
    game.run("UPDATE person SET cash = cash + 500000000 WHERE token = ?", (tok,))
    finance.put_in(game.club(tok), 500000000, as_loan=False)
    tick.tick(seed)
    c = game.club(tok)
    lg = league.club_league(c)
    # give the human club a squad (free players of the area), with match bonuses
    free = [p for d in ("d1", "d2", "d3") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:16]
    for p in free:
        game.run("""INSERT INTO signed (seed, player, club, wage, since, type, end_week, app_bonus) VALUES (?,?,?,0,?, 'amateur', ?, 500)""",
                 (seed, p["id"], c["id"], c["week"], c["week"] + 300))
        players.ensure_state(seed, p["id"])
    while game.club(tok)["week"] < 20:
        tick.tick(seed)
    c = game.club(tok)
    played = [f for f in league.fixtures(lg["id"], 1) if f["played"]]
    assert played and all(f["week"] < 20 for f in played)
    t = league.table(lg["id"], 1)
    assert sum(x["p"] for x in t) == 2 * len(played)
    assert sum(x["pts"] for x in t) == sum(3 if f["home_goals"] != f["away_goals"] else 2 for f in played)
    mine = [f for f in played if c["id"] in (f["home"], f["away"])]
    assert mine and all(f["match"] for f in mine)
    tot = finance.totals(c, 1, c["week"])
    assert tot.get("player_bonuses", 0) < 0 and tot.get("match_costs", 0) < 0
    if any(f["home"] == c["id"] for f in mine):
        assert tot.get("matchday", 0) > 0
    stats = [matchday.season_stats(seed, p["id"], 1) for p in free]
    assert any(s and s["apps"] for s in stats)
    assert matchday.form(c) and set(matchday.form(c)) <= {"W", "D", "L"}
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]


def test_suspensions_and_forfeits():
    import random as _r
    from world import game, matchday, players
    tok = rich_club("Discipline FC")
    c = game.club(tok)
    pool = [p for d in ("d3", "d2", "d1") for p in gen.footballers("demo", d) if not game.signed_by("demo", p["id"])][:6]
    for p in pool:
        sign_direct(tok, p["id"], "amateur")
    assert len(matchday.available(c)) == 6 < matchday.MIN_PLAYERS  # would forfeit
    pid = pool[0]["id"]
    side = {"players": [{"id": pid, "name": "X", "position": "DF", "minutes": 90, "rating": 5.0, "goals": 0, "assists": 0,
                         "yellow": 2, "red": True, "injured": False, "energy": 40, "started": True}]}
    matchday.apply_player_effects(c, side, -1, _r.Random(1), c["week"])
    st = players.state("demo", pid)
    assert st["banned"] == 1 and st["fatigue"] >= 36 and st["sharpness"] > 50
    matchday.apply_player_effects(c, {"players": []}, 0, _r.Random(2), c["week"])  # he sits one out
    assert players.state("demo", pid)["banned"] == 0
    game.run("UPDATE player_state SET yellows = 4 WHERE seed = 'demo' AND player = ?", (pid,))
    side["players"][0].update(yellow=1, red=False)
    matchday.apply_player_effects(c, side, 1, _r.Random(3), c["week"])
    assert players.state("demo", pid)["banned"] == 1 and players.state("demo", pid)["yellows"] == 0


def test_season_end_promotion_and_qualifier():
    from world import game, league, players, season as sm, tick
    seed = "promoworld"
    tok = game.found_club(seed, "d1", "Promotion Chasers")
    game.run("UPDATE person SET cash = cash + 900000000 WHERE token = ?", (tok,))
    finance.put_in(game.club(tok), 900000000, as_loan=False)
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    tick.tick(seed)
    c = game.club(tok)
    lg = league.club_league(c)
    free = [p for d in ("d1", "d2", "d3") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:18]
    for p in free:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,100,?, 'pro', 999)",
                 (seed, p["id"], c["id"], c["week"]))
        players.ensure_state(seed, p["id"])
    # the chasers win every league match (marked played before matchday comes)
    game.run("""UPDATE fixture SET played = 1, home_goals = CASE WHEN home = ? THEN 3 ELSE 0 END,
                away_goals = CASE WHEN away = ? THEN 3 ELSE 0 END WHERE league = ? AND season = 1 AND (home = ? OR away = ?)""",
             (c["id"], c["id"], lg["id"], c["id"], c["id"]))
    while tick.world_week(seed) <= 52 + 7:
        tick.tick(seed)
    res = {r["club"]: r for r in game.run("SELECT * FROM season_result WHERE league = ? AND season = 1", (lg["id"],))}
    assert len(res) == 10 and res[c["id"]]["outcome"] == "champion"
    assert sum(1 for r in res.values() if r["outcome"] == "qualifier") == 2
    assert finance.totals(game.club(tok), 1, 999).get("prize_money", 0) > 0
    po = game.run("SELECT * FROM tie WHERE seed = ? AND season = 1 AND kind = 'playoff'", (seed,))
    assert po and any(c["id"] in (t["home"], t["away"]) for t in po) and all(t["winner"] for t in po)
    up = league.league_by_id(po[0]["target"])
    assert up["tier"] == "city"
    now = league.club_league(game.club(tok), 2)
    promoted = c["id"] in sm.winners(seed, 1, "playoff", up["id"])
    assert now["id"] == (up["id"] if promoted else lg["id"])
    # the bottom two had to re-qualify against hopefuls; two places were filled
    q = game.run("SELECT * FROM tie WHERE seed = ? AND season = 2 AND kind = 'qualifier' AND target = ?", (seed, lg["id"]))
    if promoted:  # no human club is left in the district league: it isn't simulated any more
        assert not q and not league.members(lg["id"], 2)
        assert len(league.members(up["id"], 2)) == up["size"] and league.fixtures(up["id"], 2)
    else:
        assert len(q) == 2 and all(t["winner"] for t in q)
        assert len(league.members(lg["id"], 2)) == 10 and league.fixtures(lg["id"], 2)
        for t in q:
            assert t["winner"] in [k["id"] for k in league.members(lg["id"], 2)]
    from fastapi.testclient import TestClient
    from world.web import app
    web = web_for(tok)
    assert web.get(f"/w/{seed}/league/{lg['id']}?season=1").status_code == 200
    assert web.get(f"/w/{seed}/league/{lg['id']}?season=2").status_code == 200
    assert web.get(f"/w/{seed}/league/{up['id']}?season=1").status_code == 200


def test_bottom_club_must_requalify():
    from world import game, league, players, tick
    seed = "requalworld"
    tok = game.found_club(seed, "d1", "Strugglers")
    game.run("UPDATE person SET cash = cash + 900000000 WHERE token = ?", (tok,))
    finance.put_in(game.club(tok), 900000000, as_loan=False)
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    tick.tick(seed)
    c = game.club(tok)
    lg = league.club_league(c)
    free = [p for d in ("d1", "d2", "d3") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:16]
    for p in free:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,100,?, 'pro', 999)",
                 (seed, p["id"], c["id"], c["week"]))
        players.ensure_state(seed, p["id"])
    game.run("""UPDATE fixture SET played = 1, home_goals = CASE WHEN home = ? THEN 0 ELSE 5 END,
                away_goals = CASE WHEN away = ? THEN 0 ELSE 5 END WHERE league = ? AND season = 1 AND (home = ? OR away = ?)""",
             (c["id"], c["id"], lg["id"], c["id"], c["id"]))
    while tick.world_week(seed) <= 52 + 7:
        tick.tick(seed)
    r = game.run("SELECT * FROM season_result WHERE league = ? AND season = 1 AND club = ?", (lg["id"], c["id"]))[0]
    assert r["outcome"] == "qualifier" and r["position"] == 10
    q = game.run("SELECT * FROM tie WHERE seed = ? AND season = 2 AND kind = 'qualifier' AND target = ?", (seed, lg["id"]))
    assert len(q) == 2 and any(c["id"] in (t["home"], t["away"]) for t in q) and all(t["winner"] for t in q)
    in_league = league.club_league(game.club(tok), 2)
    won = any(t["winner"] == c["id"] for t in q)
    assert bool(in_league) == won and len(league.members(lg["id"], 2)) == (10 if won else 0)  # no human left: not simulated


def test_ai_clubs_train_renew_and_sign():
    from world import ai, game, league, players, tick, training
    seed = "aiworld"
    tok = game.found_club(seed, "d1", "Human Neighbours")
    tick.tick(seed)
    lg = league.club_league(game.club(tok))
    size = lambda k: game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (k["id"],))[0][0]
    club = max((k for k in league.members(lg["id"], 1) if k["ai"]), key=size)
    c = game.club_by_id(club["id"])
    ai.ensure_plan(c)
    assert training.plan(c)[(1, 2)][0] == "technique" and ai.contract_type(c) == "amateur"
    sq = ai.squad(c)
    young = min(sq, key=lambda p: p["age"])
    old = max(sq, key=lambda p: (p["age"], -p["overall"]))
    game.run("UPDATE player_state SET age = 34 WHERE seed = ? AND player = ?", (seed, old["id"]))
    week = c["week"]
    game.run("UPDATE signed SET end_week = ? WHERE seed = ? AND player IN (?, ?)", (week, seed, young["id"], old["id"]))
    ai.contracts(c, week)
    assert game.signed_by(seed, young["id"])["end_week"] > week + 50  # kept
    assert game.signed_by(seed, old["id"]) is None  # let go: a free agent
    # a gap in the squad is filled in the pre-season window
    before = size(c)
    game.run("UPDATE club SET week = 2 WHERE id = ?", (c["id"],))
    n = ai.signings(game.club_by_id(c["id"]), 2)
    if ai.pool(c) or ai.pool(c, wide=True):
        assert n >= 1 and size(c) >= before
    # a week of training: the amateurs turn up in the evenings
    training.run_week(game.club_by_id(c["id"]))
    assert any(players.state(seed, p["id"])["last_sessions"] > 0 for p in ai.squad(c))
    # the tick runs AI upkeep without errors
    r = tick.tick(seed)
    assert r["failed"] == 0


def test_accounts_sessions_and_one_club():
    from fastapi.testclient import TestClient
    from world import accounts, game
    from world.web import app
    anon = TestClient(app)
    assert anon.get("/club", follow_redirects=False).headers["location"].startswith("/login")
    assert anon.post("/w/demo/d1/found", data={"name": "Nope FC"}, follow_redirects=False).headers["location"].startswith("/signup")
    # sign up, found a club, then log in from a second device and see the same club
    phone = TestClient(app)
    assert phone.post("/signup", data={"username": "Juan_1", "password": "longenough", "password2": "longenough"},
                      follow_redirects=False).status_code == 303
    assert phone.post("/w/demo/d2/found", data={"name": "Same Club FC"}, follow_redirects=False).status_code == 303
    pc = TestClient(app)
    assert pc.post("/login", data={"username": "juan_1", "password": "wrong-one"}).status_code == 400
    assert pc.post("/login", data={"username": "juan_1", "password": "longenough"}, follow_redirects=False).status_code == 303
    assert "Same Club FC" in pc.get("/club").text
    assert TestClient(app).post("/signup", data={"username": "juan_1", "password": "longenough", "password2": "longenough"}).status_code == 400
    # one club per account
    assert pc.post("/w/demo/d1/found", data={"name": "Second Club"}).status_code == 400
    p = accounts.by_username("juan_1")
    assert p["pw"].startswith("scrypt$") and "longenough" not in p["pw"]
    # selling a club that never got going: it is wound up, nobody is paid, the name is free again
    c = game.club(p["token"])
    cash = p["cash"]
    assert accounts.untouched(c["id"])
    assert "wound up" in pc.post("/account/sell").text
    assert not game.run("SELECT 1 FROM club WHERE id = ?", (c["id"],)) and game.club(p["token"]) is None
    assert accounts.by_username("juan_1")["cash"] == cash
    value = 0
    assert pc.post("/w/demo/d3/found", data={"name": "Next Club"}, follow_redirects=False).status_code == 303
    assert accounts.by_username("juan_1")["cash"] == cash + value  # no second founder's savings after a sale
    # fresh start: everything goes, the next club gets founder's savings again
    pc.post("/account/fresh")
    assert accounts.by_username("juan_1")["cash"] == 0 and accounts.by_username("juan_1")["had_club"] == 0
    # logging out ends the session
    pc.post("/logout")
    assert pc.get("/club", follow_redirects=False).status_code == 303
    # a browser from before accounts keeps its club by signing up
    legacy = game.found_club("demo", "d1", "Legacy FC")
    old = TestClient(app, cookies={"club": legacy})
    old.post("/signup", data={"username": "oldtimer", "password": "longenough", "password2": "longenough"})
    assert game.club(accounts.by_username("oldtimer")["token"])["name"] == "Legacy FC"
    # lockout after too many wrong passwords
    for _ in range(accounts.MAX_FAILED):
        TestClient(app).post("/login", data={"username": "oldtimer", "password": "nope-nope"})
    assert "Too many" in TestClient(app).post("/login", data={"username": "oldtimer", "password": "longenough"}).text


def test_ready_up_and_admin():
    from fastapi.testclient import TestClient
    from world import accounts, game, tick
    from world.web import app
    seed = "readyworld"
    a, b = signed_up(), signed_up()
    for x in (a, b):  # only admins found clubs outside the main world
        accounts.make_admin(accounts.person_for_session(x.cookies["session"])["username"])
    a.post(f"/w/{seed}/d1/found", data={"name": "Ready A"})
    b.post(f"/w/{seed}/d2/found", data={"name": "Ready B"})
    week = tick.world_week(seed)
    a.post("/club/ready", data={"on": "1"})
    assert tick.world_week(seed) == week and "Waiting for: Ready B" in a.get("/club").text
    b.post("/club/ready", data={"on": "1"})
    assert tick.world_week(seed) == week + 1  # everyone ready: the week was played
    assert all(not m["ready"] for m in tick.managers(seed))
    # admin
    accounts.make_admin(accounts.person_for_session(a.cookies["session"])["username"], False)
    assert a.get("/admin").status_code == 404
    accounts.make_admin(accounts.person_for_session(a.cookies["session"])["username"])
    page = a.get("/admin")
    assert page.status_code == 200 and "Ready A" in page.text and "Ready B" in page.text
    a.post("/admin/tick", data={"seed": seed})
    assert tick.world_week(seed) == week + 2
    b_user = accounts.person_for_session(b.cookies["session"])["username"]
    a.post("/admin/password", data={"username": b_user, "password": "brandnewpw"})
    assert b.get("/club", follow_redirects=False).status_code == 303  # logged out everywhere
    assert TestClient(app).post("/login", data={"username": b_user, "password": "brandnewpw"}, follow_redirects=False).status_code == 303


def transfer_ready_club(seed, district, name):
    from world import game
    tok = game.found_club(seed, district, name)
    game.run("UPDATE person SET cash = cash + 900000000 WHERE token = ?", (tok,))
    finance.put_in(game.club(tok), 900000000, as_loan=False)
    finance.set_budgets(game.club(tok), 10 ** 9, 10 ** 9)
    return tok


def test_transfers_from_ai_and_release_clause():
    from world import game, league, players, tactics, tick, transfers
    seed = "transferworld"
    tok = transfer_ready_club(seed, "d1", "Buyers FC")
    tick.tick(seed)
    c = game.club(tok)
    lg = league.club_league(c)
    ai_club = max((k for k in league.members(lg["id"], 1) if k["ai"]),
                  key=lambda k: game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (k["id"],))[0][0])
    target = max((s["player"] for s in game.run("SELECT player FROM signed WHERE club = ?", (ai_club["id"],))),
                 key=lambda pid: players.true_player(seed, pid)["overall"])
    with pytest.raises(game.GameError):
        transfers.bid(c, target, 100000)  # not scouted yet
    game.run("INSERT INTO seen (club, player, district, looks) VALUES (?,?,?,4)", (c["id"], target, players.base(seed, target)["district"]))
    ask = transfers.asking(ai_club, target)
    assert transfers.bid(c, target, ask // 5)["status"] == "rejected"
    b = transfers.bid(game.club(tok), target, round(ask * 0.8))
    assert b["status"] == "countered" and b["asking"] == ask
    assert transfers.bid(game.club(tok), target, ask)["status"] == "accepted"
    living = game.round5(game.local_income(seed, "d1") / 52 * 100)
    terms = {"type": "pro", "wage": living * 6, "weeks": 104, "signing_fee": 0, "app_bonus": 0, "goal_bonus": 0, "cs_bonus": 0,
             "win_bonus": 0, "release_clause": None, "promo_rise": 0}
    assert transfers.personal_terms(game.club(tok), target, terms)
    c = game.club(tok)
    assert game.signed_by(seed, target)["club"] == c["id"]
    assert finance.totals(c, 1, 99).get("transfer_fees") == -ask and transfers.spent(c) == ask
    assert target not in tactics.active(game.club_by_id(ai_club["id"]))["lineup"].values()
    assert sum(r["amount"] for r in finance.ledger(c, 10 ** 6)) == c["balance"]
    # a release clause forces the sale
    other = next(s["player"] for s in game.run("SELECT player FROM signed WHERE club = ?", (ai_club["id"],)))
    game.run("UPDATE signed SET release_clause = 50000 WHERE seed = ? AND player = ?", (seed, other))
    game.run("INSERT INTO seen (club, player, district, looks) VALUES (?,?,?,4)", (c["id"], other, players.base(seed, other)["district"]))
    assert transfers.bid(game.club(tok), other, 50000)["status"] == "accepted"
    # the window closes
    game.run("UPDATE club SET week = 10 WHERE id = ?", (c["id"],))
    with pytest.raises(game.GameError):
        transfers.bid(game.club(tok), other, 60000)


def test_transfers_between_humans_and_ai_bids():
    from fastapi.testclient import TestClient
    from world import game, league, players, tick, transfers
    from world.web import app
    seed = "marketworld"
    seller_tok = transfer_ready_club(seed, "d1", "Sellers FC")
    buyer_tok = transfer_ready_club(seed, "d2", "Buyers United")
    tick.tick(seed)
    seller, buyer = game.club(seller_tok), game.club(buyer_tok)
    free = [p for d in ("d3", "d2", "d1") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:12]
    for p in free:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,100,?, 'pro', 999)",
                 (seed, p["id"], seller["id"], seller["week"]))
        players.ensure_state(seed, p["id"])
    star = max(free, key=lambda p: p["overall"])["id"]
    game.run("INSERT INTO seen (club, player, district, looks) VALUES (?,?,?,4)", (buyer["id"], star, players.base(seed, star)["district"]))
    b = transfers.bid(buyer, star, 100000)
    assert b["status"] == "open" and transfers.incoming(game.club(seller_tok))
    transfers.respond(game.club(seller_tok), b["id"], "counter", 300000)
    assert transfers.bid(game.club(buyer_tok), star, 250000)["status"] == "open"  # below their price: they decide again
    open_b = transfers.incoming(game.club(seller_tok))[0]
    transfers.respond(game.club(seller_tok), open_b["id"], "accept")
    living = game.round5(game.local_income(seed, "d2") / 52 * 100)
    terms = {"type": "pro", "wage": living * 8, "weeks": 104, "signing_fee": 0, "app_bonus": 0, "goal_bonus": 0, "cs_bonus": 0,
             "win_bonus": 0, "release_clause": None, "promo_rise": 0}
    assert transfers.personal_terms(game.club(buyer_tok), star, terms)
    assert game.signed_by(seed, star)["club"] == buyer["id"]
    assert finance.totals(game.club(seller_tok), 1, 99)["transfer_income"] == 250000
    # AI clubs bid for players a human club lists
    for p in free:
        if game.signed_by(seed, p["id"]) and game.signed_by(seed, p["id"])["club"] == seller["id"]:
            transfers.set_listed(game.club(seller_tok), p["id"], True)
    for w in range(3, 7):
        transfers.ai_bids(seed, w)
    bids = [x for x in transfers.incoming(game.club(seller_tok)) if game.club_by_id(x["buyer"])["ai"]]
    assert bids, "listed players should draw AI bids in the window"
    x = bids[0]
    transfers.respond(game.club(seller_tok), x["id"], "accept")
    assert game.signed_by(seed, x["player"])["club"] == x["buyer"]
    web = web_for(seller_tok)
    assert web.get("/club/team/transfers").status_code == 200
    assert web_for(buyer_tok).get(f"/w/{seed}/p/{star}").status_code == 200


def test_ai_clubs_trade_with_each_other():
    from world import game, league, transfers, tick
    seed = "aitradeworld"
    tok = game.found_club(seed, "d1", "Spectators FC")
    tick.tick(seed)
    lg = league.club_league(game.club(tok))
    import json as _json
    from world import players
    size = lambda k: game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (k["id"],))[0][0]
    ais = sorted((k for k in league.members(lg["id"], 1) if k["ai"]), key=size, reverse=True)
    seller = ais[0]  # the tiny test world runs short of players: make one club deep, with a star
    for p in [p for d in ("d3", "d2", "d1") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:max(0, 18 - size(seller))]:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,0,1,'amateur',999)", (seed, p["id"], seller["id"]))
        players.ensure_state(seed, p["id"])
    star = game.run("SELECT player FROM signed WHERE club = ? LIMIT 1", (seller["id"],))[0][0]
    game.run("UPDATE player_state SET attrs = ? WHERE seed = ? AND player = ?", (_json.dumps({a: 85 for a in gen.ATTRS}), seed, star))
    before = {k["id"]: {s["player"] for s in game.run("SELECT player FROM signed WHERE club = ?", (k["id"],))} for k in ais}
    first = game.run("SELECT COALESCE(MAX(id), 0) FROM transfer_bid")[0][0]  # the tick may already have done business
    for w in list(range(1, 7)) + list(range(22, 27)):  # both windows
        transfers.ai_bids(seed, w)
    moves = game.run("""SELECT b.* FROM transfer_bid b JOIN club x ON x.id = b.buyer JOIN club y ON y.id = b.seller
                        WHERE b.seed = ? AND b.status = 'completed' AND x.ai = 1 AND y.ai = 1 AND b.id > ?""", (seed, first))
    assert moves, "AI clubs should do some business with each other in the window"
    by_player = {}
    for m in moves:  # a player can move more than once across the two windows
        by_player.setdefault(m["player"], []).append(m)
    for pid, ms in by_player.items():
        ms.sort(key=lambda m: m["id"])
        assert pid in before[ms[0]["seller"]] and game.signed_by(seed, pid)["club"] == ms[-1]["buyer"]
    for m in moves:
        assert game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (m["seller"],))[0][0] >= 15
    game.run("UPDATE world SET week = 10 WHERE seed = ?", (seed,))
    count = lambda: game.run("SELECT COUNT(*) FROM transfer_bid WHERE seed = ?", (seed,))[0][0]
    n = count()
    transfers.ai_bids(seed, 10)  # window closed: nothing happens
    assert count() == n


def test_cup_friendlies_leaders_and_history():
    from world import cups, game, league, players, tick
    seed = "cupworld"
    tok = transfer_ready_club(seed, "d1", "Cup Hopefuls")
    tick.tick(seed)
    c = game.club(tok)
    free = [p for d in ("d3", "d2", "d1") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:16]
    for p in free:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,100,?, 'pro', 999)",
                 (seed, p["id"], c["id"], c["week"]))
        players.ensure_state(seed, p["id"])
    opponent = cups.friendly_options(game.club(tok))[0]
    cups.arrange_friendly(game.club(tok), opponent["id"], True)
    with pytest.raises(game.GameError):
        cups.arrange_friendly(game.club(tok), opponent["id"], False)  # one friendly a week
    tick.tick(seed)
    f = cups.friendlies(game.club(tok))[0]
    assert f["match"] and not game.run("SELECT 1 FROM player_season WHERE club = ? AND seed = ?", (c["id"], seed))
    while tick.world_week(seed) <= 46:
        tick.tick(seed)
    u = cups.club_cup(game.club(tok)) or game.run("SELECT * FROM cup WHERE seed = ?", (seed,))[0]
    ts = cups.ties(u["id"])
    assert ts and all(t["winner"] for t in ts) and game.run("SELECT winner FROM cup WHERE id = ?", (u["id"],))[0][0]
    lg = league.club_league(game.club(tok), 1)
    lead = league.leaders(lg["id"], 1)
    assert lead["goals"] and lead["goals"][0]["goals"] >= lead["goals"][-1]["goals"]
    assert league.history(c["id"]) and league.history(c["id"])[0]["season"] == 1
    from world import season as sm
    aw = {a["award"]: a for a in sm.season_awards(lg["id"], 1)}
    assert "scorer" in aw and aw["scorer"]["value"] == lead["goals"][0]["goals"] and "player" in aw
    web = web_for(tok)
    assert web.get(f"/w/{seed}/cup/{u['id']}").status_code == 200
    assert "Season leaders" in web.get(f"/w/{seed}/league/{lg['id']}?season=1").text
    assert "Season by season" in web.get(f"/w/{seed}/club/{c['id']}").text
    assert web.get("/guide").status_code == 200


def test_news_and_chat():
    from fastapi.testclient import TestClient
    from world import accounts, social
    from world.web import app
    c = signed_up()
    assert c.post("/w/demo/chat", data={"text": "  hello   <b>managers</b> "}, follow_redirects=False).status_code == 303
    page = c.get("/w/demo/news").text
    assert "hello &lt;b&gt;managers&lt;/b&gt;" in page  # shown as text, not HTML
    assert c.post("/w/demo/chat", data={"text": "again"}).status_code == 400  # too quick
    assert c.post("/w/demo/chat", data={"text": "x" * 600}).status_code == 400
    assert TestClient(app).post("/w/demo/chat", data={"text": "hi"}, follow_redirects=False).headers["location"].startswith("/login")
    mid = social.messages("demo")[0]["id"]
    assert c.post("/w/demo/chat/delete", data={"id": str(mid)}).status_code == 404  # admins only
    accounts.make_admin(accounts.person_for_session(c.cookies["session"])["username"])
    c.post("/w/demo/chat/delete", data={"id": str(mid)})
    assert not any(m["id"] == mid for m in social.messages("demo"))
    assert isinstance(social.news("demo"), list) and TestClient(app).get("/w/demo/news").status_code == 200


def test_notifications_calendar_and_talks():
    from world import finance as fin, game, league, players, schedule, tick
    seed = "noteworld"
    tok = transfer_ready_club(seed, "d1", "Noted FC")
    c = game.club(tok)
    tick.tick(seed)
    assert fin.unread(c["id"]) >= 1  # "a new week has started"
    web = web_for(tok)
    assert "🔔" in web.get("/club").text
    assert web.get("/club/notifications").status_code == 200 and fin.unread(c["id"]) == 0
    evs = schedule.events(game.club(tok), 20)
    kinds = {e["kind"] for e in evs}
    assert "match" in kinds and "season" in kinds and any("League season starts" in e["text"] for e in evs)
    assert evs == sorted(evs, key=lambda e: (e["week"], e["day"]))
    assert web.get("/club/calendar").status_code == 200
    # talking to a player
    free = [p for d in ("d3", "d2") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:1]
    game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,0,1,'amateur',999)", (seed, free[0]["id"], c["id"]))
    game.run("INSERT INTO seen (club, player, district, looks) VALUES (?,?,?,4)", (c["id"], free[0]["id"], free[0]["district"]))
    players.ensure_state(seed, free[0]["id"])
    m0 = players.state(seed, free[0]["id"])["morale"]
    said = players.talk(game.club(tok), free[0]["id"], "encourage")
    assert said and players.state(seed, free[0]["id"])["last_talk"] == game.club(tok)["week"]
    with pytest.raises(game.GameError):
        players.talk(game.club(tok), free[0]["id"], "praise")  # once a week
    assert players.state(seed, free[0]["id"])["morale"] >= m0 - 2
    assert web.post(f"/w/{seed}/p/{free[0]['id']}/talk", data={"kind": "praise"}).status_code == 400


def test_loans_transfer_list_and_map():
    from world import game, league, players, tick, transfers
    seed = "loanworld"
    tok = transfer_ready_club(seed, "d1", "Borrowers FC")
    tick.tick(seed)
    c = game.club(tok)
    lg = league.club_league(c)
    size = lambda k: game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (k["id"],))[0][0]
    ai_club = max((k for k in league.members(lg["id"], 1) if k["ai"]), key=size)
    for p in [p for d in ("d3", "d2", "d1") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:max(0, 19 - size(ai_club))]:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,500,1,'amateur',999)", (seed, p["id"], ai_club["id"]))
        players.ensure_state(seed, p["id"])
    fringe = min((s["player"] for s in game.run("SELECT player FROM signed WHERE club = ?", (ai_club["id"],))),
                 key=lambda pid: players.true_player(seed, pid)["overall"])
    # a public transfer list: AI clubs with big squads list their weakest
    from world import ai
    ai.listings(game.club_by_id(ai_club["id"]), game.club(tok)["week"])
    listed = transfers.transfer_list(seed)
    assert listed and all(game.signed_by(seed, x["id"])["listed"] and x["foot"] in ("right", "left", "both") for x in listed)
    # scouting a single player straight from the list
    game.scout_player(game.club(tok), fringe)
    assert game.looks_at(game.club(tok), fringe) == 1
    with pytest.raises(game.GameError):
        game.scout_player(game.club(tok), fringe)
    # borrowing him from the AI club
    b = transfers.ask_loan(game.club(tok), fringe, 13, transfers.value(seed, fringe), 100)
    assert b["status"] == "completed"
    loan = transfers.on_loan(seed, fringe)
    assert loan and game.signed_by(seed, fringe)["club"] == c["id"] and loan["parent"] == ai_club["id"]
    with pytest.raises(game.GameError):
        players.release(game.club(tok), fringe)  # not ours to release
    # it ends and he goes home
    transfers.end_loans(seed, loan["until"])
    assert transfers.on_loan(seed, fringe) is None and game.signed_by(seed, fringe)["club"] == ai_club["id"]
    web = web_for(tok)
    assert web.get(f"/w/{seed}/transfer-list").status_code == 200
    page = web.get(f"/w/{seed}/map")
    assert page.status_code == 200 and "Borrowers FC" in page.text


def test_identity_odds_profiles_and_history():
    from world import accounts, game, identity, league, odds, tick
    seed = "identityworld"
    c = signed_up()
    accounts.make_admin(accounts.person_for_session(c.cookies["session"])["username"])  # to found outside the main world
    c.post(f"/w/{seed}/d1/found", data={"name": "Colour Club FC"})
    tok = tok_of(c)
    club = game.club(tok)
    svg = str(identity.crest(club))
    assert svg.startswith("<svg") and "CC" in svg
    with pytest.raises(game.GameError):
        identity.set_colours(club, "red", "#ffffff", "shield")
    c.post("/club/colours", data={"main": "#112233", "second": "#ffffff", "shape": "round"})
    assert identity.colours(game.club(tok)) == ("#112233", "#ffffff", "round")
    assert identity.initials("PS Bojong Rawalumbu") == "BR"
    tick.tick(seed)
    lg = league.club_league(game.club(tok))
    ms = league.members(lg["id"], 1)
    same = [k for k in ms if k["district"] == club["district"] and k["id"] != club["id"]]
    if same:
        assert identity.is_derby(game.club(tok), same[0])
    o = odds.match_odds(ms[0], ms[1])
    assert 98 <= o["home"] + o["draw"] + o["away"] <= 102 and all(v >= 0 for v in o.values())
    power = odds.power(lg["id"], 1)
    assert len(power) == len(ms) and power[0]["strength"] >= power[-1]["strength"]
    # manager profile and rankings, and the tenure ends when the club is sold
    user = accounts.person_for_session(c.cookies["session"])["username"]
    assert "Colour Club FC" in c.get(f"/u/{user}").text
    assert user in c.get(f"/w/{seed}/rankings").text
    finance.put_in(game.club(tok), 100000, as_loan=False)
    tick.tick(seed)
    assert finance.balance_history(game.club(tok))
    assert "Club balance over the last year" in c.get("/club/business").text
    c.post("/account/sell")
    t = game.run("SELECT * FROM tenure WHERE club = ?", (club["id"],))[0]
    assert t["end"] is not None
    assert c.get(f"/w/{seed}/league/{lg['id']}").status_code == 200


def test_compare_and_planner():
    import json
    from world import game, tactics
    tok = rich_club("Planner FC")
    game.visit(game.club(tok), "d2")
    c = game.club(tok)
    reps = game.reports(c)
    assert len(reps) >= 2
    data = tactics.planner(c, game.squad(c), reps)
    scouted = {p["id"]: p for p in data["players"] if not p["mine"]}
    for r in reps:  # scouted players carry the estimate ranges, never the true attributes
        s = scouted[r["id"]]
        assert all(s["lo"][a] == r["est_attrs"][a][0] and s["hi"][a] == r["est_attrs"][a][1] for a in r["attrs"])
    json.dumps(data)
    web = web_for(tok)
    sc = web.get("/api/scouting").json()
    got = {p["id"]: p for p in sc["players"]}
    for r in reps:  # the scouting screen sends estimates, foot and district, never true attributes
        g = got[r["id"]]
        assert not g["mine"] and g["lo"] == {a: v[0] for a, v in r["est_attrs"].items()} and g["foot"] in ("right", "left", "both")
        assert g["pot"] == list(r["est_potential"]) and g["district_name"]
    assert sc["formation"] in sc["formations"] and "xi_now" in sc


def test_app_api_and_fragments():
    from world import api
    tok = rich_club("Shell FC")
    web = web_for(tok)
    me = web.get("/api/me").json()
    assert me["club"]["name"] == "Shell FC" and "manager" in me["club"]["roles"]
    p = web.get("/api/portal").json()
    assert p["club"]["name"] == "Shell FC" and isinstance(p["squad"], list) and p["checklist"]
    frag = web.get("/club/team", headers={"X-Fragment": "1"}).text
    assert frag.lstrip().startswith('<div class="frag"') and "<html" not in frag
    full = web.get("/club/team").text
    assert "<html" in full  # non-browser requests still get whole pages
    side = {"formation": "4-3-3", "players": [{"id": f"p{i}", "name": f"P {i}", "position": pos, "started": True}
                                              for i, pos in enumerate(["GK"] + ["DF"] * 4 + ["MF"] * 3 + ["FW"] * 3)]}
    spots = api.lineup_spots(side)
    assert len(spots) == 11 and spots[0]["group"] == "GK" and len({s["key"] for s in spots}) == 11
    assert web.get("/api/match/999999").status_code == 404


def test_staff_applicants_after_advert_closes():
    """Staff ids are reused once old applicants are cleared: a new advert's applicants must still be interviewable."""
    from world import game, staff
    tok = rich_club("Readvert FC")
    finance.set_budgets(game.club(tok), 10 ** 9, 0)
    for _ in range(2):
        staff.post_advert(game.club(tok), "coach", staff.market_wage(game.club(tok), 14), "none")
        finance.next_week(game.club(tok))
        advert = staff.adverts(game.club(tok))[0]
        assert staff.applicants(game.club(tok), advert["id"])
        staff.withdraw_advert(game.club(tok), advert["id"])
    staff.post_advert(game.club(tok), "coach", staff.market_wage(game.club(tok), 14), "none")
    finance.next_week(game.club(tok))
    advert = staff.adverts(game.club(tok))[0]
    apps = staff.applicants(game.club(tok), advert["id"])
    assert apps
    staff.interview(game.club(tok), apps[0]["id"])  # used to say "No such applicant."


def test_foot_on_the_flanks():
    from world import tactics
    p = {"position": "DF", "foot": "left", "attrs": {a: 60 for a in gen.ATTRS}}
    assert tactics.foot_fit(p, "FB", "full_back", 12) == 1.0  # left-footer at left-back
    assert tactics.foot_fit(p, "FB", "full_back", 88) == tactics.WRONG_FOOT  # ...on the right he's on the wrong side
    assert tactics.foot_fit(p, "FB", "inverted_fb", 88) == 1.0  # unless he's meant to come inside
    assert tactics.foot_fit(p, "CB", "centre_back", 12) == 1.0 and tactics.foot_fit({**p, "foot": "both"}, "FB", "full_back", 88) == 1.0
    assert tactics.role_rating(p, "FB", "full_back", 88) < tactics.role_rating(p, "FB", "full_back", 12)


def test_own_player_page_without_scouting():
    """Players who joined without being scouted (academy, transfers) still have a profile for their club, with foot."""
    from world import gen as g
    tok = rich_club("Profile FC")
    from world import game
    pid = next(f["id"] for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"]))  # never scouted by this club
    web = web_for(tok)
    assert web.get(f"/w/demo/p/{pid}").status_code == 404
    sign_direct(tok, pid)
    r = web.get(f"/w/demo/p/{pid}")
    assert r.status_code == 200 and "Stronger foot" in r.text


def test_set_piece_foot():
    from world import engine
    right, left, both = ({"foot": f, "attrs": {"passing": 50}} for f in ("right", "left", "both"))
    assert engine.swing(right, "left") == engine.SWING_GOOD > engine.swing(right, "right") == engine.SWING_BAD  # inswinger
    assert engine.swing(left, "right") == engine.SWING_GOOD and engine.swing(both, "right") == engine.SWING_GOOD
    assert engine.swing(right, None) == 1.0  # a central free kick
    assert 0.95 < engine.delivery(right) < 1.05


def test_search_and_opposition():
    from world import game
    tok = rich_club("Searchable FC")
    web = web_for(tok)
    r = web.get("/api/search", params={"q": "Searchable"}).json()
    assert any(k["name"] == "Searchable FC" for k in r["clubs"])
    game.visit(game.club(tok), "d2")
    rep = game.reports(game.club(tok))[0]
    hit = web.get("/api/search", params={"q": rep["name"].split()[0]}).json()["players"]
    assert any(p["id"] == rep["id"] and not p["mine"] for p in hit)  # scouted players are searchable
    assert web.get("/api/search", params={"q": "x"}).json()["clubs"] == []  # too short


def test_team_talks():
    from world import game, matchday
    assert matchday.talk_effect("motivate", 25, False) == 2 and matchday.talk_effect("motivate", 75, False) == -1
    assert matchday.talk_effect("demand", 75, False) == 2 and matchday.talk_effect("demand", 25, False) == -2
    assert matchday.talk_effect("calm", 45, False) == 1 and matchday.talk_effect("calm", 80, True) == 1
    assert matchday.talk_effect("none", 50, True) == 0
    tok = rich_club("Talkers FC")
    with pytest.raises(game.GameError):
        matchday.set_talk(game.club(tok), "motivate")  # no match coming up yet
    with pytest.raises(game.GameError):
        matchday.set_talk(game.club(tok), "shout")
    other = rich_club("Listeners FC", "d2")
    week = game.club(tok)["week"]
    game.run("UPDATE club SET talk = 'calm', talk_week = ? WHERE id = ?", (week, game.club(tok)["id"]))
    matchday.give_talks(game.club(tok), game.club(other), week, derby=True)
    assert any("Team talk (calm them down)" in n["text"] for n in finance.notifications(game.club(tok)["id"]))
    assert not any("Team talk" in n["text"] for n in finance.notifications(game.club(other)["id"]))  # he said nothing


def test_player_progress_history():
    from world import game, gen as g
    tok = rich_club("Progress FC")
    pid = next(f["id"] for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"]))
    sign_direct(tok, pid)
    for _ in range(3):
        finance.next_week(game.club(tok))
    rows = game.run("SELECT * FROM player_history WHERE player = ?", (pid,))
    assert len(rows) == 3  # one snapshot a week
    assert "Progress at your club" in web_for(tok).get(f"/w/demo/p/{pid}").text


def test_bad_form_input_is_refused_not_a_crash():
    from fastapi.testclient import TestClient
    from world import game, sponsors
    from world.web import app
    tok = rich_club("Typo FC")
    from world import accounts
    web = TestClient(app, raise_server_exceptions=False, cookies={"session": accounts.new_session(game.person(tok)["id"])})
    for path, data in [("/club/tactics/save", {"tid": "abc"}), ("/club/business/owner-rate", {"rate": "1e400"}),
                       ("/club/business/pitch", {"company": "nonsense", "slot": "sleeve"}),
                       ("/club/business/deposit", {"amount": "5", "weeks": "lots"})]:
        assert web.post(path, data=data).status_code == 400, path
    with pytest.raises(game.GameError):
        sponsors.company("demo", "abc")


def test_forfeit_match_in_the_viewer_api():
    from fastapi.testclient import TestClient
    from world import engine, game, matchday
    from world.web import app
    a, b = game.club(rich_club("Ghost FC")), game.club(rich_club("Present FC", "d2"))
    mid = engine.save("demo", a["week"], "league", matchday.forfeit_result(a, b, True, False))
    j = TestClient(app).get(f"/api/match/{mid}").json()
    assert j["forfeit"] and j["away"]["goals"] == 3 and j["home"]["spots"] == []


def test_portal_contracts_gains_h2h():
    from world import game, gen as g
    tok = rich_club("Report FC")
    pid = next(f["id"] for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"]))
    sign_direct(tok, pid)
    for _ in range(3):
        finance.next_week(game.club(tok))
    j = web_for(tok).get("/api/portal").json()
    me = next(p for p in j["squad"] if p["id"] == pid)
    assert me["ends"] > j["week"] and me["contract"] == "pro"
    assert all(set(x) >= {"id", "changes", "delta"} for x in j["gains"])  # gains come from the weekly snapshots


def test_scout_brief():
    from world import game, gen as g
    tok = rich_club("Brief FC")
    pool = g.footballers("demo", "d2")
    fw = [p for p in pool if p["position"] == "FW"]
    n = game.visit(game.club(tok), "d2", 0, "FW")
    got = [r for r in game.reports(game.club(tok), "d2")]
    assert n == len(got) and sum(p["position"] == "FW" for p in got) == min(len(fw), n)  # forwards first
    web = web_for(tok)
    assert web.post("/w/demo/d2/scout", data={"position": "XX"}).status_code == 400


def test_objectives_records_and_moods():
    from world import game, season
    tok = rich_club("Ambition FC")
    web = web_for(tok)
    assert web.post("/club/objective", data={"objective": "nonsense"}).status_code == 400
    web.post("/club/objective", data={"objective": "top_half"})
    c = game.club(tok)
    assert c["objective"] == "top_half" and web.get("/api/portal").json()["objective"] == "top_half"
    rep = c["reputation"]
    season.judge_objective(c, 3, 10, c["week"])
    assert game.club(tok)["reputation"] == min(99, rep + 1)
    season.judge_objective(game.club(tok), 9, 10, c["week"])
    assert game.club(tok)["reputation"] == min(99, rep + 1) - 1
    assert any("Season objective" in n["text"] for n in finance.notifications(c["id"]))
    page = web.get(f"/w/demo/club/{c['id']}").text  # records only appear once competitive matches exist
    assert "Ambition FC" in page


def test_goodwill_builds_over_a_season():
    from world import accounts, game
    tok = rich_club("Goodwill FC")
    c = game.club(tok)
    game.run("UPDATE club SET reputation = 40, members = 300 WHERE id = ?", (c["id"],))
    now = accounts.sale_value(game.club(tok))
    game.run("UPDATE club SET week = week + ? WHERE id = ?", (accounts.GOODWILL_WEEKS, c["id"]))
    later = accounts.sale_value(game.club(tok))
    assert later > now  # the same club is worth more once the owner has run it for a season


def test_sold_club_plays_on_and_keeps_its_name():
    from world import accounts, game
    tok = rich_club("Going Concern FC")  # money has been put in: the club got going
    p = game.person(tok)
    c = game.club(tok)
    assert not accounts.untouched(c["id"])
    value = accounts.sale_value(c)
    assert accounts.sell(p) == value
    assert game.club_by_id(c["id"])["ai"] == 1  # it plays on, run by the game
    with pytest.raises(game.GameError):
        game.found_club("demo", "d2", "going concern fc", tok)  # so its name stays taken


def test_auto_scouting():
    import json
    from world import game, staff
    tok = rich_club("Auto Scout FC")
    c = game.club(tok)
    city = game.city_of("demo", c["district"])
    attrs = {a: 12 for a in staff.ATTRS}
    game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end, joined, city,
                days_left, advert) VALUES ('demo', ?, 'scout', 'Sam Scout', 40, ?, 'none', 10, 10, 0, ?, ?, ?, 3, NULL)""",
             (c["id"], json.dumps(attrs), c["week"] + 50, c["week"], city))
    before = len(game.reports(game.club(tok)))
    finance.next_week(game.club(tok))  # nobody sent him: he goes on his own
    after = game.reports(game.club(tok))
    assert len(after) > before
    assert any("on his own" in n["text"] for n in finance.notifications(c["id"]))
    sid = staff.team(game.club(tok))[0]["id"]
    staff.set_auto(game.club(tok), sid, False)
    n = len(game.reports(game.club(tok)))
    finance.next_week(game.club(tok))
    assert len(game.reports(game.club(tok))) == n  # switched off: he waits to be sent
    assert staff.scouting_need(game.club(tok)) == "GK"  # no players at all: a keeper first


def test_assistant_training_proposal():
    import json
    from world import game, gen as g, staff, training
    tok = rich_club("Planned FC")
    assert training.propose(game.club(tok)) is None  # no assistant, no proposal
    web = web_for(tok)
    assert web.post("/club/training/proposal").status_code == 400
    for f in [f for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"])][:12]:
        sign_direct(tok, f["id"], "amateur")
    c = game.club(tok)
    attrs = {a: 12 for a in staff.ATTRS}
    game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end, joined, city,
                days_left, advert) VALUES ('demo', ?, 'assistant', 'Ada Assistant', 45, ?, 'none', 10, 10, 0, ?, ?, NULL, 0, NULL)""",
             (c["id"], json.dumps(attrs), c["week"] + 50, c["week"]))
    prop = training.propose(game.club(tok))
    assert prop and prop["reasons"]
    sessions = {k: v for k, v in prop["plan"].items() if v[0] in training.PITCH_SESSIONS}
    assert sessions and all(s == 2 or d >= 5 for d, s in sessions)  # amateurs: evenings and weekends only
    assert prop["plan"][(6, 0)][0] in ("recovery", "rest")
    assert "suggests" in web.get("/club/team/training").text
    assert web.post("/club/training/proposal").status_code == 200
    assert training.plan(game.club(tok)) == prop["plan"]


def test_district_says_when_everyone_is_found():
    from world import game, gen as g
    tok = rich_club("Thorough FC")
    total = len(g.footballers("demo", "d2"))
    while len(game.reports(game.club(tok), "d2")) < total:
        if game.club(tok)["scout_days"] < 1:
            finance.next_week(game.club(tok))
        game.visit(game.club(tok), "d2")
    web = web_for(tok)
    page = web.get("/w/demo/d2", headers={"X-Fragment": "1"}).text
    assert f"found all {total} footballers" in page and "Scout here (1 day)" not in page
    city = web.get("/w/demo/c1", headers={"X-Fragment": "1"}).text
    assert f"all {total} found" in city


def test_inbox_kinds_week_review_and_form():
    from world import game, tick, web as w
    tok = rich_club("Review FC")
    c = game.club(tok)
    line = tick.week_review(c, c["week"])
    assert line.startswith("Week ") and "money" in line and "balance F$" in line
    assert w.inbox_kind({"link": "/w/demo/match/5", "text": "Matchday: A 1-0 B"}) == "matches"
    assert w.inbox_kind({"link": "/club/scouting", "text": "Sam scouted Kemang on his own"}) == "scouting"
    assert w.inbox_kind({"link": "/club/business/sponsors", "text": "An offer"}) == "money"
    finance.alert(c["id"], c["week"], 1, "A test line.", "/club")
    page = web_for(tok).get("/club/notifications", headers={"X-Fragment": "1"}).text
    assert 'id="inbox-tabs"' in page and 'data-k="club"' in page


def test_planner_save():
    import json
    from world import game, tactics
    tok = rich_club("Planner Save FC")
    game.visit(game.club(tok), "d2")
    rep = game.reports(game.club(tok))[0]
    web = web_for(tok)
    keys = [k for k, *_ in tactics.FORMATIONS["4-3-3"]]
    plan = {"formation": "4-3-3", "roles": {"ST": "target_man"}, "lineup": {"ST": rep["id"]}}
    assert web.post("/api/planner", data={"data": json.dumps(plan)}).status_code == 200
    saved = web.get("/api/scouting").json()["saved"]
    assert saved["lineup"] == {"ST": rep["id"]} and saved["roles"]["ST"] == "target_man"
    for bad in ({**plan, "formation": "1-1-1"}, {**plan, "roles": {"ST": "goalkeeper"}}, {**plan, "lineup": {"ST": "nobody~1"}},
                {**plan, "lineup": {keys[1]: rep["id"], keys[2]: rep["id"]}}):
        assert web.post("/api/planner", data={"data": json.dumps(bad)}).status_code == 400
    assert web.post("/api/planner", data={"data": "not json"}).status_code == 400


def test_surname_first():
    from world.web import surname_first
    assert surname_first("Erik Pranowo") == "Pranowo, Erik"
    assert surname_first("Ahmad Budi Santoso") == "Santoso, Ahmad Budi"
    assert surname_first("Pele") == "Pele" and surname_first("") == ""


def test_menu_badges():
    from world import api, game
    assert api.page_for("/club/team/transfers") == "/club/team/transfers" and api.page_for("/w/demo/transfer-list") == "/club/team/transfers"
    assert api.page_for("/club/business/sponsors") == "/club/business/sponsors" and api.page_for("/club/business") == "/club/business"
    assert api.page_for("/w/demo/p/d1~3") == "/club/team" and api.page_for("/w/demo/match/4") == "/club"
    tok = rich_club("Badges FC")
    c = game.club(tok)
    finance.alert(c["id"], c["week"], 1, "Training note", "/club/team/training")
    web = web_for(tok)
    assert web.get("/api/me").json()["club"]["badges"].get("/club/team/training") == 1
    assert web.post("/api/seen", data={"path": "/club/team/training"}).json()["read"] == 1
    assert "/club/team/training" not in web.get("/api/me").json()["club"]["badges"]


def test_scouting_shows_club_status():
    from world import game
    tok = rich_club("Status FC")
    game.visit(game.club(tok), "d2")
    reps = [p for p in game.reports(game.club(tok)) if not game.signed_by("demo", p["id"])]
    other = rich_club("Holder FC", "d2")
    sign_direct(other, reps[0]["id"])
    got = {p["id"]: p for p in web_for(tok).get("/api/scouting").json()["players"]}
    assert got[reps[0]["id"]]["club"]["name"] == "Holder FC" and got[reps[0]["id"]]["club"]["listed"] is False
    assert got[reps[1]["id"]]["club"] is None  # a free agent


def test_planner_to_tactic():
    import json
    from world import game, gen as g, tactics
    tok = rich_club("Apply FC")
    mine = [f["id"] for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"])][:2]
    for pid in mine:
        sign_direct(tok, pid)
    web = web_for(tok)
    plan = {"formation": "4-3-3", "roles": {"ST": "target_man"}, "lineup": {"ST": mine[0], "GK": mine[1]}}
    r = web.post("/api/planner/apply", data={"data": json.dumps(plan)})
    assert r.status_code == 200
    t = tactics.active(game.club(tok))
    assert t["formation"] == "4-3-3" and t["lineup"]["ST"] == mine[0] and t["roles"]["ST"][0] == "target_man"
    game.visit(game.club(tok), "d2")
    stranger = game.reports(game.club(tok))[0]["id"]
    bad = {**plan, "lineup": {"ST": stranger}}
    assert web.post("/api/planner/apply", data={"data": json.dumps(bad)}).status_code == 400  # not his player yet
    for junk in ({**plan, "roles": []}, {**plan, "lineup": None}, {**plan, "lineup": {"ST": 5}}):
        assert web.post("/api/planner/apply", data={"data": json.dumps(junk)}).status_code == 400


def test_squad_api():
    from world import game, gen as g
    tok = rich_club("Squad Screen FC")
    pid = next(f["id"] for f in g.footballers("demo", "d3") if not game.signed_by("demo", f["id"]))
    sign_direct(tok, pid)
    j = web_for(tok).get("/api/squad").json()
    p = next(x for x in j["players"] if x["id"] == pid)
    assert p["mine"] and p["lo"] == p["hi"] and p["contract"] == "pro" and p["ends_when"].startswith("S")
    assert j["squad_max"] and "roles" in j and "natural" in j


def test_player_page_radar():
    from world import game
    from world.web import radar_svg
    tok = rich_club("Radar Page FC")
    game.visit(game.club(tok), "d2")
    rep = game.reports(game.club(tok))[0]
    page = web_for(tok).get(f"/w/demo/p/{rep['id']}").text
    assert 'aria-label="Attribute radar"' in page and "stroke-dasharray" in page  # estimates: dashed, with a band
    exact = str(radar_svg({"pace": 50, "stamina": 60, "strength": 40}))
    assert "stroke-dasharray" not in exact and "evenodd" not in exact


def test_staff_focus_and_training_report():
    import json
    from world import game, gen as g, players, staff, training
    tok = rich_club("Focus FC")
    free = [f for d in ("d1", "d2", "d3") for f in g.footballers("demo", d) if not game.signed_by("demo", f["id"])]
    for f in free[:4]:
        sign_direct(tok, f["id"])
    c = game.club(tok)
    assert training.suggest_focus(c) is None
    web = web_for(tok)
    assert web.post("/club/training/staff-focus").status_code == 400
    game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end, joined, city,
                days_left, advert) VALUES ('demo', ?, 'coach', 'Cora Coach', 45, ?, 'none', 10, 10, 0, ?, ?, NULL, 0, NULL)""",
             (c["id"], json.dumps({a: 14 for a in staff.ATTRS}), c["week"] + 50, c["week"]))
    sug = training.suggest_focus(game.club(tok))
    assert sug and all(x["focus"] in g.WEIGHTS[game.squad(game.club(tok))[0]["position"]] or x["focus"] in g.ATTRS
                       for x in sug["players"].values())
    assert web.post("/club/training/staff-focus").status_code == 200
    pid, x = next(iter(sug["players"].items()))
    assert players.state("demo", pid)["focus"] == x["focus"]
    web.post("/club/training/focus-auto", data={"on": "1"})
    assert game.club(tok)["focus_auto"] == 1
    for _ in range(2):
        finance.next_week(game.club(tok))
    rep = training.report(game.club(tok))
    assert len(rep["rows"]) == 4 and "Training report" in web.get("/club/team/training").text


def test_match_review_and_club_compare():
    import json
    from world import game, matchday, staff, training
    tok = rich_club("Reviewed FC")
    c = game.club(tok)
    st = lambda **k: {"possession": 50, "shots": 8, "on_target": 3, "xg": 1.0, "corners": 2, "fouls": 5, "yellow": 0, "red": 0,
                      "offsides": 0, "saves": 2, **k}
    mine = {"name": "Reviewed FC", "goals": 0, "stats": st(possession=35, shots=4, on_target=1, xg=0.4)}
    theirs = {"name": "Rivals", "goals": 2, "stats": st(shots=15, xg=2.1)}
    events = [{"type": "goal", "side": 1, "minute": 80}]
    assert matchday.review(c, mine, theirs, events, 0) is None  # nobody to give it
    game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end, joined, city,
                days_left, advert) VALUES ('demo', ?, 'assistant', 'Ana Assist', 45, ?, 'none', 10, 10, 0, ?, ?, NULL, 0, NULL)""",
             (c["id"], json.dumps({a: 14 for a in staff.ATTRS}), c["week"] + 50, c["week"]))
    rv = matchday.review(game.club(tok), mine, theirs, events, 0)
    assert rv["result"] == "lost" and "endurance" in rv["work"] or "attacking" in rv["work"]
    assert any("faded late" in w for w in rv["why"]) and any("15 shots" in w for w in rv["why"])
    game.run("UPDATE club SET review = ? WHERE id = ?", (json.dumps(rv), c["id"]))
    prop = training.propose(game.club(tok))
    assert prop["reasons"][0].startswith("After we lost 0-2 v Rivals")
    other = rich_club("Compared FC", "d2")
    page = web_for(tok).get(f"/w/demo/club/{game.club(other)['id']}", headers={"X-Fragment": "1"}).text
    assert 'id="versus"' in page and "Team strength" in page
    assert 'id="versus"' not in web_for(tok).get(f"/w/demo/club/{c['id']}", headers={"X-Fragment": "1"}).text  # not against yourself


def test_other_clubs_players_have_a_public_page():
    from world import game, gen as g
    tok = rich_club("Curious FC")
    other = rich_club("Owners FC", "d3")
    free_ids = [f["id"] for d in ("d1", "d2", "d3") for f in g.footballers("demo", d) if not game.signed_by("demo", f["id"])]
    pid = free_ids[0]
    sign_direct(other, pid)
    web = web_for(tok)
    page = web.get(f"/w/demo/p/{pid}")
    assert page.status_code == 200 and "Owners FC" in page.text and "haven't watched him" in page.text
    assert "Estimate" not in page.text  # nothing about his ability
    profile = web.get(f"/w/demo/club/{game.club(other)['id']}").text
    assert f"/w/demo/p/{pid}" in profile  # every name links
    free = next(f for f in free_ids[1:] if not game.looks_at(game.club(tok), f))
    assert web.get(f"/w/demo/p/{free}").status_code == 404  # free agents still need scouting first


def test_ai_buyers_answer_asking_prices():
    from world import game, players, tick, transfers
    seed = "counterworld"
    tok = transfer_ready_club(seed, "d1", "Askers FC")
    tick.tick(seed)
    me = game.club(tok)
    ai = game.run("SELECT * FROM club WHERE seed = ? AND ai = 1 LIMIT 1", (seed,))[0]
    free = [p["id"] for d in ("d3", "d2", "d1") for p in gen.footballers(seed, d) if not game.signed_by(seed, p["id"])][:3]
    for pid in free:
        game.run("INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,100,?, 'pro', 999)", (seed, pid, me["id"], me["week"]))
        players.ensure_state(seed, pid)
    def put(pid, ask_x, rounds=0):
        v = max(500, transfers.value(seed, pid))
        game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires, asking, rounds)
                    VALUES (?,?,?,?,?, 'countered', ?, ?, ?, ?)""", (seed, pid, ai["id"], me["id"], max(500, v // 2), me["week"], me["week"] + 5,
                                                                    round(v * ask_x), rounds))
        return game.run("SELECT id FROM transfer_bid WHERE id = last_insert_rowid()")[0][0]
    fair, high, silly = put(free[0], 1.1), put(free[1], 1.5), put(free[2], 3.0)
    transfers.ai_answer_counters(seed, me["week"])
    st = lambda i: game.run("SELECT status, rounds FROM transfer_bid WHERE id = ?", (i,))[0]
    assert st(fair)["status"] == "completed" and game.signed_by(seed, free[0])["club"] == ai["id"]
    assert st(high)["status"] == "open" and st(high)["rounds"] == 1  # came back halfway
    assert st(silly)["status"] == "withdrawn"
    texts = [n["text"] for n in finance.notifications(me["id"])]
    assert any("agreed to pay" in t for t in texts) and any("came back with" in t for t in texts) and any("walked away" in t for t in texts)
    assert "History of bids" in web_for(tok).get("/club/team/transfers").text
