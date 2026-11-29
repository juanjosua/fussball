"""Managers' saved state: their club and what their scouts have found out.

Lives in its own writable SQLite file (data/game.db, or env FUSSBALL_GAME_DB); the world itself stays
read-only and generated. A club is tied to a browser by a random token in a cookie (no accounts yet).
"""
import os
import secrets
import sqlite3
import threading
from pathlib import Path

from world import gen

GAME_DB = Path(os.environ.get("FUSSBALL_GAME_DB", gen.ROOT / "data" / "game.db"))
SCOUT_DAYS = 3          # per week
FOUND_PER_VISIT = 10    # footballers a scout finds in one day in a district
MAX_LOOKS = 4           # after this many looks the estimate stops narrowing
SQUAD_MAX = 25
CURRENCY = "F$"
SCHEMA = """
CREATE TABLE IF NOT EXISTS club (id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, seed TEXT NOT NULL,
    district TEXT NOT NULL, name TEXT NOT NULL, week INTEGER NOT NULL DEFAULT 1,
    scout_days INTEGER NOT NULL DEFAULT 3, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS seen (club INTEGER NOT NULL, player TEXT NOT NULL, district TEXT NOT NULL,
    looks INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (club, player));
CREATE INDEX IF NOT EXISTS seen_district ON seen(club, district);
CREATE TABLE IF NOT EXISTS signed (seed TEXT NOT NULL, player TEXT NOT NULL, club INTEGER NOT NULL,
    wage INTEGER NOT NULL, since INTEGER NOT NULL, PRIMARY KEY (seed, player));
CREATE TABLE IF NOT EXISTS refused (club INTEGER NOT NULL, player TEXT NOT NULL, week INTEGER NOT NULL,
    PRIMARY KEY (club, player));
"""

_lock = threading.Lock()
_con: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _con
    if _con is None:
        GAME_DB.parent.mkdir(parents=True, exist_ok=True)
        _con = sqlite3.connect(GAME_DB, check_same_thread=False)
        _con.row_factory = sqlite3.Row
        _con.executescript(SCHEMA)
        if "budget" not in {r[1] for r in _con.execute("PRAGMA table_info(club)")}:  # clubs from before signing
            _con.execute("ALTER TABLE club ADD COLUMN budget INTEGER NOT NULL DEFAULT 5000")
            _con.commit()
    return _con


def run(sql: str, args=()) -> list[sqlite3.Row]:
    with _lock:
        con = db()
        rows = con.execute(sql, args).fetchall()
        con.commit()
        return rows


def city_of(seed: str, rid: str) -> str | None:
    reg = gen.region(seed, rid)
    return reg.parent_id if reg.level == "district" else None


class GameError(ValueError):
    """A move the rules don't allow; the message is shown to the manager."""


def club(token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    rows = run("SELECT * FROM club WHERE token = ?", (token,))
    return rows[0] if rows else None


def found_club(seed: str, district: str, name: str) -> str:
    """Returns the new club's token."""
    name = " ".join(name.split())
    if not 3 <= len(name) <= 40:
        raise GameError("Club name: 3 to 40 characters.")
    if gen.region(seed, district).level != "district":
        raise GameError("Clubs are founded in a district.")
    token = secrets.token_urlsafe(24)
    run("INSERT INTO club (token, seed, district, name, scout_days, budget) VALUES (?,?,?,?,?,?)",
        (token, seed, district, name, SCOUT_DAYS, start_budget(seed, district)))
    return token


# ---- money: richer districts give more to start with and more each week, but players there ask more ----

def start_budget(seed: str, district: str) -> int:
    return 2000 + gen.region(seed, district).wealth * 60


def weekly_income(c: sqlite3.Row) -> int:
    return 100 + gen.region(c["seed"], c["district"]).wealth * 5


def wage_ask(c: sqlite3.Row, p: dict) -> int:
    """Weekly wage a footballer wants from this club. Weak amateurs play for free; locals take less."""
    wealth = gen.region(c["seed"], p["district"]).wealth
    base = max(0, p["overall"] - 30) ** 1.6 * (0.5 + wealth / 100)
    ambition = gen.rng(c["seed"], p["id"], "ambition").uniform(0.8, 1.5)
    home = 0.6 if p["district"] == c["district"] else 0.85 if can_scout(c, p["district"]) else 1.0
    return round(base * ambition * home / 5) * 5


def ask_hint(c: sqlite3.Row, p: dict, looks: int) -> tuple[int, int]:
    """The scouts' guess at the asking wage: a range containing it, narrower with more looks."""
    ask = wage_ask(c, p)
    if ask == 0:
        return 0, round(20 / looks)
    width = ask * 0.8 / looks
    below = gen.rng(c["token"], p["id"], "ask", looks).uniform(0, width)
    return max(0, round((ask - below) / 5) * 5), round((ask - below + width) / 5) * 5 + 5


def signed_by(seed: str, pid: str) -> sqlite3.Row | None:
    rows = run("SELECT s.*, c.name AS club_name FROM signed s JOIN club c ON c.id = s.club WHERE s.seed = ? AND s.player = ?",
               (seed, pid))
    return rows[0] if rows else None


def squad(c: sqlite3.Row) -> list[dict]:
    """The club's own players: it knows their attributes exactly (potential stays a best-scouted estimate)."""
    out = []
    for r in run("SELECT player, wage, since FROM signed WHERE club = ?", (c["id"],)):
        p = gen.footballer(c["seed"], r["player"])
        out.append({**report(c, p, MAX_LOOKS), "wage": r["wage"], "since": r["since"]})
    return sorted(out, key=lambda x: ("GK DF MF FW".index(x["position"]), -x["overall"]))


def wage_bill(c: sqlite3.Row) -> int:
    return run("SELECT COALESCE(SUM(wage), 0) FROM signed WHERE club = ?", (c["id"],))[0][0]


def offer(c: sqlite3.Row, pid: str, wage: int) -> bool:
    """Offer a weekly wage. True if the player signs; a refused player won't talk again until next week."""
    if not looks_at(c, pid):
        raise GameError("Your scouts haven't found this player yet.")
    if signed_by(c["seed"], pid):
        raise GameError("This player already has a club.")
    if run("SELECT 1 FROM refused WHERE club = ? AND player = ? AND week = ?", (c["id"], pid, c["week"])):
        raise GameError("He turned you down this week. Try again next week.")
    if not 0 <= wage <= 1_000_000:
        raise GameError("Wage must be between 0 and 1,000,000.")
    if run("SELECT COUNT(*) FROM signed WHERE club = ?", (c["id"],))[0][0] >= SQUAD_MAX:
        raise GameError(f"Your squad is full ({SQUAD_MAX}). Release someone first.")
    if wage > c["budget"]:
        raise GameError("You can't afford even one week of that wage.")
    if wage < wage_ask(c, gen.footballer(c["seed"], pid)):
        run("INSERT OR REPLACE INTO refused (club, player, week) VALUES (?,?,?)", (c["id"], pid, c["week"]))
        return False
    try:
        run("INSERT INTO signed (seed, player, club, wage, since) VALUES (?,?,?,?,?)", (c["seed"], pid, c["id"], wage, c["week"]))
    except sqlite3.IntegrityError:  # another manager signed him a moment ago
        raise GameError("This player already has a club.")
    return True


def release(c: sqlite3.Row, pid: str) -> None:
    run("DELETE FROM signed WHERE club = ? AND player = ?", (c["id"], pid))


def _spend_day(c: sqlite3.Row) -> None:
    if c["scout_days"] < 1:
        raise GameError("No scout days left this week. Start the next week.")
    run("UPDATE club SET scout_days = scout_days - 1 WHERE id = ?", (c["id"],))


def can_scout(c: sqlite3.Row, district: str) -> bool:
    """Scouts only cover the club's home city for now."""
    return city_of(c["seed"], district) == city_of(c["seed"], c["district"])


def visit(c: sqlite3.Row, district: str) -> int:
    """Spend a scout day in a district; returns how many new footballers were found."""
    if not can_scout(c, district):
        raise GameError("Your scouts only cover your home city.")
    seen = {r["player"] for r in run("SELECT player FROM seen WHERE club = ? AND district = ?", (c["id"], district))}
    people = [p["id"] for p in gen.footballers(c["seed"], district) if p["id"] not in seen]
    if not people:
        raise GameError("Your scouts have already found everyone who plays here.")
    _spend_day(c)
    gen.rng(c["token"], district, "order").shuffle(people)  # each club stumbles on people in its own order
    found = people[:FOUND_PER_VISIT]
    for pid in found:
        run("INSERT INTO seen (club, player, district) VALUES (?,?,?)", (c["id"], pid, district))
    return len(found)


def watch(c: sqlite3.Row, pid: str) -> None:
    """Spend a scout day watching one footballer again, narrowing the estimates."""
    rows = run("SELECT looks FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    if not rows:
        raise GameError("Your scouts haven't found this player yet.")
    if rows[0]["looks"] >= MAX_LOOKS:
        raise GameError("Your scouts already know this player as well as they can.")
    _spend_day(c)
    run("UPDATE seen SET looks = looks + 1 WHERE club = ? AND player = ?", (c["id"], pid))


def next_week(c: sqlite3.Row) -> None:
    """Pay wages, collect income, refill scout days."""
    budget = c["budget"] + weekly_income(c) - wage_bill(c)
    if budget < 0:
        raise GameError("You can't pay this week's wages. Release a player or lower your wage bill.")
    run("UPDATE club SET week = week + 1, scout_days = ?, budget = ? WHERE id = ?", (SCOUT_DAYS, budget, c["id"]))


def estimate(true: int, looks: int, key: tuple, spread: float = 1.0) -> tuple[int, int]:
    """A range that always contains the true value; narrower with more looks, placed off-centre at random
    so the middle of the range isn't the answer."""
    width = round(spread * 36 / (1 + looks))  # 18, 12, 9, 7 for 1-4 looks
    below = gen.rng(*map(str, key), looks).randint(0, width)
    return max(1, true - below), min(99, true - below + width)


def report(c: sqlite3.Row, p: dict, looks: int) -> dict:
    key = (c["token"], p["id"])
    ovr = estimate(p["overall"], looks, key + ("overall",))
    pot = estimate(p["potential"], looks, key + ("potential",), spread=1.6)  # hardest to judge
    return {**p, "looks": looks, "est_overall": ovr,
            "est_potential": (max(pot[0], ovr[0]), max(pot[1], ovr[1])),  # potential is never below current ability
            "est_attrs": {a: estimate(v, looks, key + (a,)) for a, v in p["attrs"].items()}}


def reports(c: sqlite3.Row, district: str | None = None) -> list[dict]:
    """What the club knows, best estimated players first."""
    sql, args = "SELECT player, looks FROM seen WHERE club = ?", [c["id"]]
    if district:
        sql, args = sql + " AND district = ?", args + [district]
    mine = {r["player"] for r in run("SELECT player FROM signed WHERE club = ?", (c["id"],))}
    out = [{**report(c, gen.footballer(c["seed"], r["player"]), r["looks"]), "mine": r["player"] in mine}
           for r in run(sql, args)]
    return sorted(out, key=lambda x: -sum(x["est_overall"]))


def looks_at(c: sqlite3.Row, pid: str) -> int:
    rows = run("SELECT looks FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    return rows[0]["looks"] if rows else 0
