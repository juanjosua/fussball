"""The youth academy: category, the yearly youth intake, development, costs, promotion and release.

Category (4 lowest .. 1 highest) is the lower of what the academy buildings allow and what the youth staff can
run: a youth coach for category 4, a head of youth development rated 10+ for category 3, two youth coaches for
category 2, and a head of youth rated 14+ for category 1.

Every season on week 1 (and when an academy first opens) boys aged 14-16 join from the club's catchment area:
the home city for categories 4-3, the province for category 2, the nation's big cities for category 1. Better
academies and a better head of youth bring more and better boys. They train in the academy's own programme
(more sessions in better academies, quality from the youth coaches), cost money every week, and leave at 19
unless promoted to the first team, where they sign a contract like anyone else (graduates ask less: it's their club).
"""
import json
import sqlite3

from world import facilities, finance, game, gen, players, staff
from world.game import GameError, round5

LEAVE_AGE = 19
SESSIONS_BY_LEVEL = [0, 3, 4, 5, 6]


def staff_level(c: sqlite3.Row) -> int:
    team = staff.team(c)
    coaches = [s for s in team if s["role"] == "youth_coach"]
    head = max((s["rating"] for s in team if s["role"] == "head_youth"), default=0)
    level = 0
    if coaches:
        level = 1
        if head >= 10:
            level = 2
            if len(coaches) >= 2:
                level = 3
                if head >= 14:
                    level = 4
    return level


def level(c: sqlite3.Row) -> int:
    """Effective academy level 0-4 (category = 5 - level)."""
    return min(facilities.open_level(c, "academy"), staff_level(c))


def category(c: sqlite3.Row) -> str:
    lv = level(c)
    return f"Category {5 - lv}" if lv else "none"


def catchment(c: sqlite3.Row) -> list[str]:
    """Districts boys can come from."""
    lv = level(c)
    city = game.city_of(c["seed"], c["district"])
    if lv <= 2:
        cities = [city]
    elif lv == 3:
        cities = [r["id"] for r in gen.query("SELECT id FROM region WHERE parent = ?", (gen.region(c["seed"], city).parent_id,))]
    else:
        cities = [r["id"] for r in gen.query("SELECT id FROM region WHERE level = 'city' AND country = ? ORDER BY population DESC LIMIT 40",
                                             (finance.nation_of(c),))]
    out = [r["id"] for x in cities for r in gen.query("SELECT id FROM region WHERE parent = ?", (x,))]
    return out or [c["district"]]


def youths(c: sqlite3.Row) -> list[dict]:
    return [load(r) for r in game.run("SELECT * FROM youth WHERE club = ? AND status = 'academy' ORDER BY age DESC, id", (c["id"],))]


def load(row: sqlite3.Row) -> dict:
    p = dict(row)
    p["attrs"] = json.loads(row["attrs"])
    p["id"] = f"Y{row['id']}"
    p["overall"] = gen.overall(p["position"], p["attrs"])
    p.update(json.loads(row["personality"]))
    return p


def record(seed: str, pid: str) -> dict | None:
    """A youth (or academy graduate) as a footballer dict, for players.base."""
    if not pid.startswith("Y") or not pid[1:].isdigit():
        return None
    rows = game.run("SELECT * FROM youth WHERE id = ? AND seed = ?", (int(pid[1:]), seed))
    if not rows:
        return None
    p = load(rows[0])
    p["job"] = "student"
    return p


def intake(c: sqlite3.Row) -> int:
    """Bring in this season's boys. Returns how many came."""
    lv = level(c)
    if not lv:
        return 0
    week = c["week"]
    r = gen.rng(c["token"], "intake", week)
    head = max((s for s in staff.team(c) if s["role"] == "head_youth"), key=lambda s: s["rating"], default=None)
    head_bonus = head["attrs"]["youngsters"] / 4 if head else 0
    pool = catchment(c)
    n = max(1, round(r.gauss(4 + 2 * lv, 1.5)))
    best = None
    for _ in range(n):
        district = r.choice(pool)
        reg = gen.region(c["seed"], district)
        age = r.randint(14, 16)
        position = r.choices(["GK", "DF", "MF", "FW"], [10, 35, 35, 20])[0]
        potential = r.gauss(32 + 7 * lv + reg.football_culture / 8 + head_bonus, 9)
        if r.random() < 0.01 * lv:  # a rare gem
            potential += 20
        potential = max(20, min(95, round(potential)))
        now = max(5, potential - (24 - age) * r.uniform(3, 5.5) - r.uniform(0, 8))
        attrs = {}
        for a in gen.ATTRS:
            v = now + r.gauss(0, 7) + (6 if a in gen.WEIGHTS[position] else 0) + (5 if a in reg.talent_bias else 0)
            attrs[a] = max(1, min(99, round(v)))
        traits = {t: max(1, min(20, round(r.gauss(11, 4)))) for t in players.TRAITS}
        name = gen.person_name(r, reg.locale)
        game.run("""INSERT INTO youth (seed, club, name, district, age, position, attrs, potential, personality, joined, status)
                    VALUES (?,?,?,?,?,?,?,?,?,?,'academy')""",
                 (c["seed"], c["id"], name, district, age, position, json.dumps(attrs), potential, json.dumps(traits), week))
        if not best or potential > best[1]:
            best = (name, potential, position)
    if best:
        lo, hi = game.estimate(best[1], game.MAX_LOOKS, (c["token"], "intake", week), spread=1.6,
                               judging=staff.potential_judge(c))
        finance.diary(c["id"], week, 1, f"Youth intake: {n} boys joined the academy. The staff rate {best[0]} "
                                        f"({best[2]}) highest, potential around {lo}-{hi}.")
    game.run("UPDATE club SET last_intake = ? WHERE id = ?", (finance.season_of(week), c["id"]))
    return n


def player_cost(c: sqlite3.Row) -> int:
    """Weekly cost of one academy boy: food, kit, travel, schooling support."""
    return round5(finance.week_income(c) * 0.15)


def items(c: sqlite3.Row, week: int) -> list[tuple]:
    n = len(youths(c))
    return [(1, "academy", -n * player_cost(c), f"{n} academy players", None)] if n else []


def end_of_week(c: sqlite3.Row) -> None:
    """Academy training for the week, a new intake on week 1 of a season, birthdays and boys ageing out."""
    c = game.club_by_id(c["id"])
    week = c["week"]
    lv = level(c)
    first_season = finance.week_of_season(week) == 1
    if lv and (first_season and c["last_intake"] != finance.season_of(week) or c["last_intake"] is None):
        intake(c)
    coaches = [s for s in staff.team(c) if s["role"] in ("youth_coach", "head_youth")]
    quality = (max((s["attrs"]["youngsters"] for s in coaches), default=4) / 20) * (1 + 0.1 * facilities.open_level(c, "academy"))
    sessions = SESSIONS_BY_LEVEL[lv]
    for y in youths(c):
        if first_season and week > y["joined"]:
            game.run("UPDATE youth SET age = age + 1 WHERE id = ?", (int(y["id"][1:]),))
            y["age"] += 1
        if y["age"] >= LEAVE_AGE:
            game.run("UPDATE youth SET status = 'released' WHERE id = ?", (int(y["id"][1:]),))
            finance.diary(c["id"], week, 7, f"{y['name']} turned {y['age']} and left the academy without a contract.")
            continue
        progress = json.loads(y["progress"] or "{}")
        attrs = y["attrs"]
        prof = 0.6 + y["professionalism"] / 25
        headroom = max(0.0, min(1.0, (y["potential"] - y["overall"]) / 8))
        r = gen.rng(c["token"], y["id"], week, "academy")
        for _ in range(sessions):
            for a in r.sample(gen.ATTRS, 3):
                progress[a] = progress.get(a, 0.0) + 0.12 * quality * 1.3 * prof * headroom
        for a in list(progress):
            while progress[a] >= 1 and attrs[a] < 99:
                attrs[a] += 1
                progress[a] -= 1
        game.run("UPDATE youth SET attrs = ?, progress = ? WHERE id = ?",
                 (json.dumps(attrs), json.dumps({a: round(v, 4) for a, v in progress.items()}), int(y["id"][1:])))


def _mine(c: sqlite3.Row, pid: str) -> dict:
    rows = game.run("SELECT * FROM youth WHERE id = ? AND club = ? AND status = 'academy'",
                    (int(pid[1:]) if pid[1:].isdigit() else -1, c["id"]))
    if not rows:
        raise GameError("No such academy player.")
    return load(rows[0])


def promote(c: sqlite3.Row, pid: str, terms: dict) -> bool:
    """Offer an academy player his first contract; if he signs he joins the first-team squad."""
    y = _mine(c, pid)
    if not game.seen_row(c, pid):  # the club knows its own boys inside out
        game.run("INSERT INTO seen (club, player, district, looks, judging_ability, judging_potential) VALUES (?,?,?,?,20,?)",
                 (c["id"], pid, y["district"], game.MAX_LOOKS, staff.potential_judge(c)))
    ok = players.offer(c, pid, terms)
    if ok:
        game.run("UPDATE youth SET status = 'promoted' WHERE id = ?", (int(pid[1:]),))
        game.run("UPDATE player_state SET attrs = ?, age = ? WHERE seed = ? AND player = ?",
                 (json.dumps(y["attrs"]), y["age"], c["seed"], pid))
    return ok


def release(c: sqlite3.Row, pid: str) -> None:
    _mine(c, pid)
    game.run("UPDATE youth SET status = 'released' WHERE id = ?", (int(pid[1:]),))


def overview(c: sqlite3.Row) -> dict:
    judge = staff.potential_judge(c)
    boys = []
    for y in youths(c):
        lo, hi = game.estimate(y["potential"], game.MAX_LOOKS, (c["token"], y["id"], "potential"), spread=1.6, judging=judge)
        boys.append({**y, "foot": players.foot(c["seed"], y["id"]), "pot": (max(lo, y["overall"]), max(hi, y["overall"]))})
    lv, fac = level(c), facilities.open_level(c, "academy")
    return {"level": lv, "category": category(c), "facility_level": fac, "staff_level": staff_level(c), "boys": boys,
            "player_cost": player_cost(c), "sessions": SESSIONS_BY_LEVEL[lv], "catchment_size": len(catchment(c)) if lv else 0}
