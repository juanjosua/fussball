"""Property and land: plots for sale or lease in the club's city, buying, leasing, letting out, selling, values.

Plots are generated per city from the seed (nothing stored until someone buys or leases one). Land prices
follow local income and how urban the place is; a city land-price index drifts week to week.
"""
import math
import sqlite3

from world import finance, game, gen
from world.game import GameError, round5

PLOTS_PER_CITY = 14
ZONES = {  # zoning -> (count per city, area range m², price multiplier, yearly rental yield)
    "sports": (4, (6000, 20000), 0.6, 0.045),
    "commercial": (5, (200, 2000), 1.5, 0.065),
    "residential": (5, (150, 1000), 1.2, 0.05),
}
BUY_FEES, SELL_FEES, LEASE_YIELD = 0.04, 0.03, 0.055


def price_m2(seed: str, district: str) -> float:
    """Land price per m² in F$: a share of local yearly income, much higher in dense urban places. A small
    place inside a big city still counts as fairly urban (land there sits in the city's market)."""
    reg = gen.region(seed, district)
    city = gen.region(seed, reg.parent_id) if reg.level == "district" else reg
    urban = max(reg.urban or 30, (city.urban or 30) * 0.7)
    return game.local_income(seed, district) * 0.015 * (urban / 50) ** 2


def land_index(seed: str, city: str, week: int) -> float:
    """City land prices: ~3% a year growth, a five-year property cycle and a small seasonal wobble."""
    r = gen.rng(seed, city, "land-index")
    return (1.03 ** (week / 52) * (1 + 0.06 * math.sin(2 * math.pi * week / 260 + r.uniform(0, 6.3)))
            * (1 + 0.01 * math.sin(2 * math.pi * week / 13 + r.uniform(0, 6.3))))


def plots(seed: str, city: str) -> list[dict]:
    r = gen.rng(seed, city, "plots")
    districts = [d.id for d in gen.children(seed, city)] or [city]
    out = []
    for zone, (count, (lo, hi), mult, _) in ZONES.items():
        for _ in range(count):
            d = r.choice(districts)
            out.append({"id": f"{city}#{len(out)}", "district": d, "zone": zone, "area": round(r.uniform(lo, hi), -1),
                        "m2": price_m2(seed, d) * mult * r.uniform(0.8, 1.25)})
    return out


def plot(seed: str, pid: str) -> dict:
    city = pid.partition("#")[0]
    for p in plots(seed, city):
        if p["id"] == pid:
            return p
    raise GameError("No such plot.")


def plot_value(seed: str, pid: str, week: int) -> int:
    p = plot(seed, pid)
    return round5(p["area"] * p["m2"] * land_index(seed, pid.partition("#")[0], week) * 100)


def value_of(c: sqlite3.Row, prop: sqlite3.Row) -> int:
    return plot_value(c["seed"], prop["plot"], c["week"])


def lease_cost(seed: str, pid: str, week: int) -> int:
    return round5(plot_value(seed, pid, week) * LEASE_YIELD / 52)


def market_rent(seed: str, pid: str, week: int) -> int:
    return round5(plot_value(seed, pid, week) * ZONES[plot(seed, pid)["zone"]][3] / 52)


def holdings(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM property WHERE club = ? AND sold IS NULL ORDER BY id", (c["id"],))


def owned(c: sqlite3.Row, prop_id: int) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM property WHERE id = ? AND club = ? AND sold IS NULL", (prop_id, c["id"]))
    return rows[0] if rows else None


def market(c: sqlite3.Row) -> list[dict]:
    """Every plot in the club's city with its price, lease and who holds it."""
    city = game.city_of(c["seed"], c["district"])
    taken = {r["plot"]: r for r in game.run("""SELECT p.plot, p.club, k.name FROM property p JOIN club k ON k.id = p.club
                                                WHERE p.seed = ? AND p.sold IS NULL""", (c["seed"],))}
    out = []
    for p in plots(c["seed"], city):
        t = taken.get(p["id"])
        out.append({**p, "name": gen.region(c["seed"], p["district"]).name,
                    "value": plot_value(c["seed"], p["id"], c["week"]), "lease": lease_cost(c["seed"], p["id"], c["week"]),
                    "holder": t["name"] if t else None, "mine": bool(t and t["club"] == c["id"])})
    return out


def _check_free(c: sqlite3.Row, pid: str) -> None:
    if game.city_of(c["seed"], c["district"]) != pid.partition("#")[0]:
        raise GameError("You can only deal in land in your home city for now.")
    plot(c["seed"], pid)
    if game.run("SELECT 1 FROM property WHERE seed = ? AND plot = ? AND sold IS NULL", (c["seed"], pid)):
        raise GameError("Someone already holds that plot.")


def buy(c: sqlite3.Row, pid: str) -> None:
    with game.transaction():
        c = game.club_by_id(c["id"])
        _check_free(c, pid)
        price = plot_value(c["seed"], pid, c["week"])
        fees = round(price * BUY_FEES)
        if price + fees > c["balance"] + c["overdraft"]:
            raise GameError("The club can't afford it (price plus 4% transfer tax and legal fees).")
        game.run("INSERT INTO property (seed, plot, club, tenure, price, since) VALUES (?,?,?,'own',?,?)",
                 (c["seed"], pid, c["id"], price, c["week"]))
        finance.post(c["id"], "property_buy", -price, f"plot {pid.partition('#')[2]}")
        finance.post(c["id"], "property_fees", -fees, "transfer tax and legal fees")


def lease(c: sqlite3.Row, pid: str) -> None:
    with game.transaction():
        c = game.club_by_id(c["id"])
        _check_free(c, pid)
        game.run("INSERT INTO property (seed, plot, club, tenure, price, since) VALUES (?,?,?,'lease',0,?)",
                 (c["seed"], pid, c["id"], c["week"]))


def give_up(c: sqlite3.Row, prop_id: int) -> None:
    """End a lease, or sell owned land at today's value minus agent fees (book gain or loss recorded)."""
    with game.transaction():
        c = game.club_by_id(c["id"])
        p = owned(c, prop_id)
        if not p:
            raise GameError("The club doesn't hold that plot.")
        if game.run("SELECT 1 FROM loan WHERE security = ? AND closed IS NULL", (prop_id,)):
            raise GameError("That land is pledged to the bank. Repay the loan first.")
        if game.run("SELECT 1 FROM facility WHERE prop = ? AND demolished IS NULL", (prop_id,)):
            raise GameError("There are club facilities on that plot. Demolish them first.")
        game.run("UPDATE property SET sold = ? WHERE id = ?", (c["week"], prop_id))
        if p["tenure"] == "own":
            value = value_of(c, p)
            finance.post(c["id"], "property_sell", p["price"], f"plot {p['plot'].partition('#')[2]} (book value)")
            finance.post(c["id"], "property_gain", value - p["price"], "sale price minus purchase price")
            finance.post(c["id"], "property_fees", -round(value * SELL_FEES), "agent and legal fees")


def set_letting(c: sqlite3.Row, prop_id: int, on: bool) -> None:
    p = owned(c, prop_id)
    if not p or p["tenure"] != "own":
        raise GameError("You can only let out land the club owns.")
    if on and game.run("SELECT 1 FROM facility WHERE prop = ? AND demolished IS NULL", (prop_id,)):
        raise GameError("The club uses that plot for its facilities.")
    game.run("UPDATE property SET let_out = ?, tenant_rent = CASE WHEN ? THEN tenant_rent ELSE 0 END WHERE id = ?",
             (int(on), int(on), prop_id))


def seize(c: sqlite3.Row, prop_id: int, loan_id: int, day: int) -> None:
    """The bank takes pledged land after a default and sells it against the loan; any surplus comes back."""
    p = game.run("SELECT * FROM property WHERE id = ?", (prop_id,))[0]
    loan = game.run("SELECT * FROM loan WHERE id = ?", (loan_id,))[0]
    value = round(value_of(c, p) * 0.8)  # forced sale
    game.run("UPDATE property SET sold = ? WHERE id = ?", (c["week"], prop_id))
    finance.post(c["id"], "property_sell", p["price"], "repossessed by the bank (book value)", day)
    finance.post(c["id"], "property_gain", value - p["price"], "forced sale at 80% of value", day)
    finance.post(c["id"], "loan_principal", -min(value, loan["balance"]), f"loan #{loan_id} recovered from the sale", day)
    left = loan["balance"] - min(value, loan["balance"])
    game.run("UPDATE loan SET balance = ?, closed = CASE WHEN ? <= 0 THEN ? END WHERE id = ?",
             (left, left, c["week"], loan_id))
    finance.diary(c["id"], c["week"], day, f"The bank repossessed plot {p['plot'].partition('#')[2]} and sold it.")


def items(c: sqlite3.Row, week: int) -> list[tuple]:
    out = []
    for p in holdings(c):
        num = p["plot"].partition("#")[2]
        if p["tenure"] == "lease":
            out.append((1, "lease_rent", -lease_cost(c["seed"], p["plot"], week), f"lease on plot {num}", None))
        elif p["tenant_rent"]:
            out.append((1, "rent_received", p["tenant_rent"], f"tenant on plot {num}", None))
    return out


def end_of_week(c: sqlite3.Row) -> None:
    """Tenants come and go: a let plot finds a tenant about half the weeks it's vacant; tenants leave rarely."""
    for p in holdings(c):
        if p["tenure"] != "own" or not p["let_out"]:
            continue
        r = gen.rng(c["token"], p["id"], c["week"], "tenant")
        num = p["plot"].partition("#")[2]
        if not p["tenant_rent"] and r.random() < 0.5:
            rent = round5(market_rent(c["seed"], p["plot"], c["week"]) * r.uniform(0.9, 1.1))
            game.run("UPDATE property SET tenant_rent = ? WHERE id = ?", (rent, p["id"]))
            finance.diary(c["id"], c["week"], 7, f"A tenant took plot {num} at F$ {rent / 100:,.0f} a week.")
        elif p["tenant_rent"] and r.random() < 0.03:
            game.run("UPDATE property SET tenant_rent = 0 WHERE id = ?", (p["id"],))
            finance.diary(c["id"], c["week"], 7, f"The tenant on plot {num} moved out.")
