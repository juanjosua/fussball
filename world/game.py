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
SCHEMA = """
CREATE TABLE IF NOT EXISTS club (id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, seed TEXT NOT NULL,
    district TEXT NOT NULL, name TEXT NOT NULL, week INTEGER NOT NULL DEFAULT 1,
    scout_days INTEGER NOT NULL DEFAULT 3, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS seen (club INTEGER NOT NULL, player TEXT NOT NULL, district TEXT NOT NULL,
    looks INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (club, player));
CREATE INDEX IF NOT EXISTS seen_district ON seen(club, district);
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
    run("INSERT INTO club (token, seed, district, name, scout_days) VALUES (?,?,?,?,?)",
        (token, seed, district, name, SCOUT_DAYS))
    return token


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
    run("UPDATE club SET week = week + 1, scout_days = ? WHERE id = ?", (SCOUT_DAYS, c["id"]))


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
    out = [report(c, gen.footballer(c["seed"], r["player"]), r["looks"]) for r in run(sql, args)]
    return sorted(out, key=lambda x: -sum(x["est_overall"]))


def looks_at(c: sqlite3.Row, pid: str) -> int:
    rows = run("SELECT looks FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    return rows[0]["looks"] if rows else 0
