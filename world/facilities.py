"""Facilities, construction and club businesses.

Every facility sits on land the club holds (owned or leased), needs floor or ground area and the right zoning,
is built by a contractor over several weeks (30% deposit, the rest paid every Monday while work goes on),
and once open costs maintenance, utilities and insurance every week and loses value (depreciation, non-cash).

Costs are in years of local income, so a pitch costs about the same share of local wealth everywhere.
Club businesses (shop, bar, events hall) sell to members and locals, need business staff, and can lose money.
"""
import sqlite3

from world import finance, game, gen
from world.game import GameError, round5

SPORT, ANY = ("sports",), ("sports", "commercial")
# type -> label, zones, requires (another facility open), levels: (name, area m², cost in years of local income,
#   build weeks, life in years, utilities per year in years of local income, reputation points)
CATALOGUE = {
    "pitch": ("Main pitch", SPORT, None, [
        ("Dirt pitch", 7500, 0.6, 4, 15, 0.05, 2), ("Natural grass pitch", 7500, 4, 12, 15, 0.3, 5),
        ("Hybrid grass pitch", 7500, 9, 14, 15, 0.35, 7), ("Artificial turf pitch", 7500, 12, 8, 10, 0.1, 7)]),
    "floodlights": ("Floodlights", SPORT, "pitch", [
        ("Basic floodlights", 0, 2, 4, 20, 0.15, 1), ("Full floodlights", 0, 5, 6, 20, 0.3, 3)]),
    "stands": ("Stands", SPORT, "pitch", [
        ("Standing banks (200)", 600, 1.5, 6, 40, 0.02, 2), ("Seated stand (500)", 1200, 6, 12, 40, 0.05, 4),
        ("Covered stands (1,500)", 3000, 20, 20, 40, 0.15, 8), ("Stadium bowl (5,000)", 9000, 80, 40, 50, 0.4, 15)]),
    "changing": ("Changing rooms", ANY, None, [
        ("Basic changing rooms", 120, 2, 10, 30, 0.08, 2), ("Standard changing rooms", 250, 5, 16, 30, 0.15, 4),
        ("Modern changing rooms", 500, 12, 26, 30, 0.3, 7)]),
    "training": ("Training pitches", SPORT, None, [
        ("One training pitch", 6000, 3, 12, 15, 0.25, 2), ("Two training pitches", 12000, 6, 14, 15, 0.5, 3),
        ("Three training pitches", 18000, 9, 16, 15, 0.75, 4)]),
    "gym": ("Gym", ANY, None, [
        ("Small gym", 100, 1.5, 4, 15, 0.05, 1), ("Gym", 250, 3, 6, 15, 0.1, 2), ("Performance centre", 600, 6, 8, 20, 0.25, 4)]),
    "medical": ("Medical", ANY, None, [
        ("First-aid room", 40, 1, 4, 20, 0.03, 1), ("Treatment room", 120, 3, 8, 20, 0.08, 2),
        ("Medical centre", 400, 8, 12, 25, 0.2, 4)]),
    "analysis": ("Analysis room", ANY, None, [("Video room", 60, 1, 4, 15, 0.03, 1), ("Analysis suite", 150, 3, 6, 15, 0.06, 2)]),
    "offices": ("Offices", ANY, None, [
        ("Small office", 60, 1, 6, 30, 0.05, 1), ("Offices", 200, 3, 10, 30, 0.1, 2), ("Admin block", 500, 7, 16, 30, 0.2, 3)]),
    "clubhouse": ("Club house", ANY, None, [
        ("Club room", 150, 3, 12, 30, 0.1, 3), ("Club house", 400, 6, 20, 30, 0.2, 6), ("Large club house", 900, 12, 30, 30, 0.4, 10)]),
    "car_park": ("Car park", SPORT + ("commercial",), None, [
        ("Car park (50 spaces)", 1250, 0.8, 4, 25, 0.01, 1), ("Car park (150 spaces)", 3750, 2.2, 6, 25, 0.02, 1),
        ("Car park (400 spaces)", 10000, 5, 8, 25, 0.04, 2)]),
    "academy": ("Youth academy", SPORT, None, [
        ("Category 4 academy", 2000, 6, 20, 30, 0.3, 2), ("Category 3 academy", 5000, 15, 30, 30, 0.8, 4),
        ("Category 2 academy", 12000, 35, 40, 30, 2, 7), ("Category 1 academy", 25000, 80, 52, 30, 5, 12)]),
    "shop": ("Club shop", ANY, None, [("Club shop", 80, 1.2, 6, 20, 0.05, 1), ("Megastore", 400, 5, 12, 20, 0.15, 2)]),
    "bar": ("Bar", ANY, "clubhouse", [("Bar", 100, 1.5, 6, 20, 0.08, 1), ("Bar and café", 250, 3.5, 10, 20, 0.15, 2)]),
    "events": ("Events hall", ANY, "clubhouse", [("Events room", 250, 3, 10, 30, 0.08, 1), ("Events hall", 700, 8, 18, 30, 0.2, 2)]),
}
EFFECTS = {
    "pitch": "The club's own ground: no more renting the public pitch. Surface affects injuries and play once matches start.",
    "floodlights": "Evening training all year and evening matches.",
    "stands": "Spectator capacity for matchday income (once matches start); adds to reputation.",
    "changing": "Player morale; higher leagues will require them.",
    "training": "More and better training sessions (training comes in a later phase).",
    "gym": "Strength and fitness training, faster injury recovery (later phases).",
    "medical": "Faster injury diagnosis and recovery (later phases).",
    "analysis": "Video analysis sessions and scouting accuracy (later phases).",
    "offices": "Room for staff: 4, 10 or 25 people (staff come in a later phase).",
    "clubhouse": "A home for members (more join) and space for a bar and events.",
    "car_park": "Matchday parking income and bigger crowds (once matches start).",
    "academy": "Youth intake and development (academy phase).",
    "shop": "Sells kits and merchandise to members and locals.",
    "bar": "Food and drink for members and visitors.",
    "events": "Hire out for weddings, meetings and parties.",
}
OFFICE_STAFF = [0, 4, 10, 25]
# business -> (customers per staff member a week, share of a week's local income spent per visit, cost of goods)
BUSINESS = {"shop": (120, 0.15, 0.5), "bar": (200, 0.06, 0.35), "events": (1, 6.0, 0.25)}
PRICES = {"cheap": (0.8, 1.25), "normal": (1.0, 1.0), "premium": (1.3, 0.75)}  # price multiplier, demand multiplier
DEPOSIT, UPGRADE_CREDIT, DEMOLISH_COST, INSURANCE_RATE, MAINTENANCE_RATE = 0.3, 0.5, 0.1, 0.003, 0.02


def yearly(c: sqlite3.Row) -> float:
    """Local yearly income in cents."""
    return game.local_income(c["seed"], c["district"]) * 100


def level_info(kind: str, level: int) -> dict:
    name, area, cost, weeks, life, utilities, rep = CATALOGUE[kind][3][level - 1]
    return {"name": name, "area": area, "cost_years": cost, "weeks": weeks, "life": life, "utilities": utilities, "rep": rep}


def build_cost(c: sqlite3.Row, kind: str, level: int) -> int:
    return round5(yearly(c) * level_info(kind, level)["cost_years"])


def facilities(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM facility WHERE club = ? AND demolished IS NULL ORDER BY id", (c["id"],))


def get(c: sqlite3.Row, kind: str) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM facility WHERE club = ? AND type = ? AND demolished IS NULL", (c["id"], kind))
    return rows[0] if rows else None


def open_level(c: sqlite3.Row, kind: str) -> int:
    """The level of a facility that is open for use (0 if none; an upgrade in progress keeps the old level open)."""
    f = get(c, kind)
    return f["level"] if f else 0


def used_area(prop_id: int) -> float:
    total = 0
    for f in game.run("SELECT * FROM facility WHERE prop = ? AND demolished IS NULL", (prop_id,)):
        total += level_info(f["type"], max(f["level"], f["target"]))["area"]
    return total


def quote(c: sqlite3.Row, kind: str, prop_id: int | None = None) -> dict:
    """What building (or upgrading to) the next level would take, and whether it's allowed."""
    from world import estate
    if kind not in CATALOGUE:
        raise GameError("No such facility.")
    label, zones, requires, levels = CATALOGUE[kind]
    f = get(c, kind)
    level = (max(f["level"], f["target"]) if f else 0) + 1
    out = {"kind": kind, "label": label, "level": level, "reason": None}
    if level > len(levels):
        return {**out, "reason": "Already at the top level."}
    info = level_info(kind, level)
    cost = build_cost(c, kind, level)
    if f:  # upgrades reuse part of what's there
        cost = max(round5(cost * 0.3), cost - round5(build_cost(c, kind, f["level"] or 1) * UPGRADE_CREDIT))
        prop_id = f["prop"]
    out.update(info, cost=cost, deposit=round5(cost * DEPOSIT), prop=prop_id)
    if f and f["status"] == "building":
        out["reason"] = "Work is already going on."
    elif requires and not open_level(c, requires):
        out["reason"] = f"Needs an open {CATALOGUE[requires][0].lower()} first."
    elif not prop_id:
        out["reason"] = "Choose a plot to build on."
    else:
        prop = estate.owned(c, prop_id)
        if not prop:
            out["reason"] = "The club doesn't hold that plot."
        else:
            zone = estate.plot(c["seed"], prop["plot"])["zone"]
            free = estate.plot(c["seed"], prop["plot"])["area"] - used_area(prop_id)
            extra = info["area"] - (level_info(kind, f["level"])["area"] if f and f["level"] else 0)
            if zone not in zones:
                out["reason"] = f"{label} needs land zoned {' or '.join(zones)} (this plot is {zone})."
            elif prop["let_out"]:
                out["reason"] = "That plot is let out. Stop letting it first."
            elif extra > free:
                out["reason"] = f"Needs {extra:,.0f} m² more; the plot has {free:,.0f} m² free."
    return out


def build(c: sqlite3.Row, kind: str, prop_id: int | None = None) -> None:
    q = quote(c, kind, prop_id)
    if q["reason"]:
        raise GameError(q["reason"])
    with game.transaction():
        c = game.club_by_id(c["id"])
        if q["deposit"] > c["balance"] + c["overdraft"]:
            raise GameError("The club can't pay the contractor's 30% deposit.")
        weeks = q["weeks"]
        payment = -(-(q["cost"] - q["deposit"]) // weeks)
        f = get(c, kind)
        if f:
            game.run("""UPDATE facility SET target = ?, status = 'building', started = ?, ready_week = ?, cost = ?,
                        paid = ?, payment = ? WHERE id = ?""",
                     (q["level"], c["week"], c["week"] + weeks, q["cost"], q["deposit"], payment, f["id"]))
            fid = f["id"]
        else:
            game.run("""INSERT INTO facility (club, prop, type, level, target, status, started, ready_week, cost, paid,
                        payment) VALUES (?,?,?,0,?,'building',?,?,?,?,?)""",
                     (c["id"], q["prop"], kind, q["level"], c["week"], c["week"] + weeks, q["cost"], q["deposit"], payment))
            fid = game.run("SELECT last_insert_rowid()")[0][0]
        game.run("UPDATE facility SET value = value + ? WHERE id = ?", (q["deposit"], fid))
        finance.post(c["id"], "construction", -q["deposit"], f"{q['name']}: contractor's deposit")


def demolish(c: sqlite3.Row, fid: int) -> None:
    """Knock a facility down (costs 10% of its build price); whatever value is left is written off."""
    with game.transaction():
        c = game.club_by_id(c["id"])
        rows = game.run("SELECT * FROM facility WHERE id = ? AND club = ? AND demolished IS NULL", (fid, c["id"]))
        if not rows:
            raise GameError("No such facility.")
        f = rows[0]
        if f["status"] == "building":
            raise GameError("Wait until the contractor has finished.")
        dependants = [k for k, v in CATALOGUE.items() if v[2] == f["type"] and get(c, k)]
        if dependants:
            raise GameError(f"Demolish the {CATALOGUE[dependants[0]][0].lower()} first.")
        game.run("UPDATE facility SET demolished = ?, value = 0 WHERE id = ?", (c["week"], fid))
        finance.post(c["id"], "demolition", -round5(build_cost(c, f["type"], f["level"]) * DEMOLISH_COST),
                     level_info(f["type"], f["level"])["name"])
        if f["value"]:
            finance.noncash(c["id"], "writeoff", -f["value"], f"{level_info(f['type'], f['level'])['name']} demolished")


def set_business(c: sqlite3.Row, fid: int, price: str, staff: int) -> None:
    rows = game.run("SELECT * FROM facility WHERE id = ? AND club = ? AND demolished IS NULL", (fid, c["id"]))
    if not rows or rows[0]["type"] not in BUSINESS:
        raise GameError("That isn't a club business.")
    if price not in PRICES:
        raise GameError("Pick a price level.")
    if not 0 <= staff <= 20:
        raise GameError("Staff: 0 to 20.")
    game.run("UPDATE facility SET price = ?, staff = ? WHERE id = ?", (price, staff, fid))


def staff_wage(c: sqlite3.Row) -> int:
    """Weekly wage of one business staff member: 90% of average local income."""
    return round5(yearly(c) / 52 * 0.9)


def has_pitch(c: sqlite3.Row) -> bool:
    return open_level(c, "pitch") > 0


def office_capacity(c: sqlite3.Row) -> int:
    return OFFICE_STAFF[open_level(c, "offices")]


TIER_REP = {"district": 0, "city": 6, "province": 14, "nation": 24, "continent": 34, "world": 45}


def rep_target(c: sqlite3.Row) -> int:
    """Reputation the club drifts toward: a base of 10, its open facilities and the level it plays at."""
    from world import league
    lg = league.club_league(c)
    tier = TIER_REP[lg["tier"]] if lg else 0
    last = game.run("""SELECT s.position, s.outcome, (SELECT COUNT(*) FROM season_result x WHERE x.league = s.league AND x.season = s.season) n
                       FROM season_result s WHERE s.club = ? ORDER BY s.season DESC LIMIT 1""", (c["id"],))
    results = 0
    if last:  # how the club did last season: up to 10 points, 5 more for a title
        results = round(10 * (last[0]["n"] - last[0]["position"]) / max(1, last[0]["n"] - 1)) + (5 if last[0]["outcome"] == "champion" else 0)
    return min(99, 10 + tier + results + sum(level_info(f["type"], f["level"])["rep"] for f in facilities(c) if f["level"]))


def demand(c: sqlite3.Row, f: sqlite3.Row, week: int, noise: bool) -> dict:
    """A business's week: customers (or bookings), revenue and cost of goods."""
    per_staff, spend, cogs = BUSINESS[f["type"]]
    reg = gen.region(c["seed"], c["district"])
    price_mult, demand_mult = PRICES[f["price"]]
    quality = 1 + 1.5 * (f["level"] - 1)
    rep = 0.5 + c["reputation"] / 100
    local = reg.population * reg.wealth / 50
    want = {"shop": c["members"] * 0.5 + local * 0.0005, "bar": c["members"] * 1.2 + local * 0.001,
            "events": local / 20000}[f["type"]] * rep * quality * demand_mult
    if noise:
        want *= gen.rng(c["token"], f["id"], week, "demand").uniform(0.85, 1.15)
    customers = int(min(want, f["staff"] * per_staff * (1 + 0.5 * (f["level"] - 1))))
    revenue = round(customers * yearly(c) / 52 * spend * price_mult * (quality if f["type"] == "events" else 1))
    return {"customers": customers, "revenue": revenue, "cogs": round(revenue * cogs), "wanted": round(want)}


# ---- the week ----

def items(c: sqlite3.Row, week: int, forecast: bool = False) -> list[tuple]:
    from world import staff as staff_mod
    out, rate = [], finance.payroll_rate(c["seed"], finance.nation_of(c))
    wage, staff = staff_wage(c), 0
    for f in facilities(c):
        name = level_info(f["type"], max(f["level"], f["target"]))["name"]
        if f["status"] == "building" and f["started"] <= week < f["ready_week"]:
            left = f["cost"] - f["paid"]
            if left > 0:
                out.append((1, "construction", -min(f["payment"], left), f"{name}: progress payment", ("build", f["id"])))
        if f["level"]:
            info = level_info(f["type"], f["level"])
            built = build_cost(c, f["type"], f["level"])
            saving = staff_mod.groundsman_saving(c) if f["type"] in ("pitch", "training") else 0
            out.append((1, "maintenance", -round(built * MAINTENANCE_RATE / 52 * (1 - saving)), info["name"], None))
            out.append((1, "utilities", -round(yearly(c) * info["utilities"] / 52), info["name"], None))
            out.append((1, "insurance", -round(built * INSURANCE_RATE / 52), info["name"], None))
            if f["type"] in BUSINESS and f["staff"]:
                staff += f["staff"]
                d = demand(c, f, week, noise=not forecast)
                out.append((7, "business_revenue", d["revenue"], f"{info['name']}: {d['customers']} "
                            + ("bookings" if f["type"] == "events" else "customers"), ("biz", f["id"])))
                out.append((7, "business_costs", -d["cogs"], f"{info['name']}: cost of goods", None))
    if staff:
        out.append((5, "business_wages", -staff * wage, f"{staff} business staff", None))
        out.append((5, "employer_contrib", -round(staff * wage * rate / 100), f"{rate}% of business wages", None))
    return [i for i in out if i[2]]


def apply(c: sqlite3.Row, item: tuple, day: int) -> None:
    kind, fid = item[4]
    finance.post(c["id"], item[1], item[2], item[3], day)
    if kind == "build":
        game.run("UPDATE facility SET paid = paid - ?, value = value - ? WHERE id = ?", (item[2], item[2], fid))
    elif kind == "biz":
        f = game.run("SELECT * FROM facility WHERE id = ?", (fid,))[0]
        d = demand(c, f, c["week"], noise=True)
        game.run("INSERT OR REPLACE INTO business_week (facility, week, customers, revenue, cogs, wanted) VALUES (?,?,?,?,?,?)",
                 (fid, c["week"], d["customers"], d["revenue"], d["cogs"], d["wanted"]))


def bounce(c: sqlite3.Row, item: tuple, day: int) -> None:
    if item[4] and item[4][0] == "build":
        game.run("UPDATE facility SET ready_week = ready_week + 1 WHERE id = ?", (item[4][1],))
        finance.diary(c["id"], c["week"], day, f"The contractor stopped work for a week: {item[3]} wasn't paid.")


def end_of_week(c: sqlite3.Row) -> None:
    """Sunday: finished work opens (anything still owed is settled first), buildings depreciate, reputation
    drifts toward what the club's facilities deserve."""
    c = game.club_by_id(c["id"])
    for f in facilities(c):
        if f["status"] == "building" and c["week"] + 1 >= f["ready_week"]:
            if f["paid"] < f["cost"]:  # unpaid progress payments hold the handover
                game.run("UPDATE facility SET ready_week = ready_week + 1 WHERE id = ?", (f["id"],))
                continue
            info = level_info(f["type"], f["target"])
            game.run("UPDATE facility SET level = target, status = 'ready', dep = ? WHERE id = ?",
                     (round(f["value"] / (info["life"] * 52)), f["id"]))
            finance.diary(c["id"], c["week"], 7, f"{info['name']} is finished and open.")
        elif f["level"] and f["status"] == "ready" and f["value"] > 0:
            dep = min(f["value"], f["dep"])
            game.run("UPDATE facility SET value = value - ? WHERE id = ?", (dep, f["id"]))
            finance.noncash(c["id"], "depreciation", -dep, level_info(f["type"], f["level"])["name"])
    target = rep_target(c)
    if target != c["reputation"]:
        step = max(1, round(abs(target - c["reputation"]) * 0.05))
        new = c["reputation"] + (step if target > c["reputation"] else -step)
        game.run("UPDATE club SET reputation = ? WHERE id = ?", (new, c["id"]))


def buildings_value(c: sqlite3.Row) -> int:
    return sum(f["value"] for f in facilities(c))


def overview(c: sqlite3.Row) -> list[dict]:
    """Every facility type with what the club has and what it could build next."""
    out = []
    for kind, (label, zones, requires, levels) in CATALOGUE.items():
        f = get(c, kind)
        last = None
        if f and f["type"] in BUSINESS:
            rows = game.run("SELECT * FROM business_week WHERE facility = ? ORDER BY week DESC LIMIT 1", (f["id"],))
            last = rows[0] if rows else None
        out.append({"kind": kind, "label": label, "zones": zones, "requires": requires, "f": f, "effects": EFFECTS[kind],
                    "current": level_info(kind, f["level"])["name"] if f and f["level"] else None,
                    "next": quote(c, kind, f["prop"] if f else None), "levels": len(levels), "last": last,
                    "business": kind in BUSINESS})
    return out
