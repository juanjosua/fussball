"""The world clock: a world (seed) moves on one game week at a time, for every club in it at once.

The week moves on when every manager with an account in that world has said they're ready (set_ready); an admin
can also move a world on. It can be run by hand too:

    python -m world.tick --seed fussball

A failing club is logged and skipped (its week rolls back and it catches up next time) so one bad club can't stop
the world.
"""
import argparse
import logging
import os
import time
import traceback
from datetime import datetime, timedelta, timezone

from world import ai, finance, game, league, matchday, season

TICK_HOUR_UTC = int(os.environ.get("FUSSBALL_TICK_HOUR", "12"))
STALE_LOCK = 3600  # seconds after which a crashed tick's lock is ignored
log = logging.getLogger("fussball.tick")


def world_week(seed: str) -> int:
    rows = game.run("SELECT week FROM world WHERE seed = ?", (seed,))
    if rows:
        return rows[0]["week"]
    game.run("INSERT OR IGNORE INTO world (seed, week) VALUES (?, 1)", (seed,))
    return 1


def next_tick(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    t = now.replace(hour=TICK_HOUR_UTC, minute=0, second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def tick(seed: str) -> dict:
    """Play one week in one world. Returns counts for the log."""
    world_week(seed)
    now = time.time()
    got = game.run("""UPDATE world SET ticking = ? WHERE seed = ? AND (ticking IS NULL OR ticking < ?) RETURNING week""",
                   (now, seed, now - STALE_LOCK))
    if not got:
        return {"seed": seed, "skipped": "another tick is running"}
    week, done, failed = got[0]["week"], 0, 0
    try:
        try:
            matchday.play_week(seed, week)  # Saturday's matches, before the clubs' weeks are run
            season.before_week(seed, week)  # qualifiers and play-offs
        except Exception:
            log.error("matchday failed in week %s:\n%s", week, traceback.format_exc())
        for c in game.run("SELECT * FROM club WHERE seed = ? AND owner IS NOT NULL ORDER BY id", (seed,)):
            try:
                if c["week"] < week:  # joined before the clock, or missed a tick: bring it up to date
                    game.run("UPDATE club SET week = ? WHERE id = ?", (week, c["id"]))
                    c = game.club_by_id(c["id"])
                if c["week"] == week:
                    finance.next_week(c)
                    done += 1
            except Exception:
                failed += 1
                log.error("club %s failed in week %s:\n%s", c["id"], week, traceback.format_exc())
        try:
            season.after_week(seed, week)  # the football year: draws, fixtures, season end, play-offs, rollover
        except Exception:
            log.error("season step failed in week %s:\n%s", week, traceback.format_exc())
        try:
            ai.upkeep(seed, week)  # AI clubs train, renew and sign
        except Exception:
            log.error("AI upkeep failed in week %s:\n%s", week, traceback.format_exc())
        game.run("UPDATE club SET week = ? WHERE seed = ? AND ai = 1", (week + 1, seed))  # AI clubs keep the calendar
        game.run("UPDATE club SET ready = 0 WHERE seed = ?", (seed,))  # everyone gets a say on the next week
        game.run("UPDATE world SET week = week + 1, last_tick = ? WHERE seed = ?",
                 (datetime.now(timezone.utc).isoformat(timespec="seconds"), seed))
    finally:
        game.run("UPDATE world SET ticking = NULL WHERE seed = ?", (seed,))
    return {"seed": seed, "week": week, "clubs": done, "failed": failed}


def managers(seed: str) -> list:
    """The human clubs that have a say in when the week moves on: those run by an account."""
    return game.run("""SELECT c.*, p.username FROM club c JOIN person p ON p.id = c.owner
                       WHERE c.seed = ? AND c.ai = 0 AND p.username IS NOT NULL ORDER BY c.name""", (seed,))


def set_ready(club_id: int, on: bool) -> dict | None:
    """A manager says he's done (or not) with this week. When every manager in the world is ready, the week is
    played straight away. Returns the tick's result if it ran."""
    game.run("UPDATE club SET ready = ? WHERE id = ?", (int(on), club_id))
    seed = game.club_by_id(club_id)["seed"]
    ms = managers(seed)
    if on and ms and all(m["ready"] for m in ms):
        return tick(seed)
    return None


def tick_all() -> list[dict]:
    seeds = [r["seed"] for r in game.run("SELECT DISTINCT seed FROM club WHERE owner IS NOT NULL")]
    return [tick(s) for s in seeds]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Move the world on one week.")
    ap.add_argument("--seed")
    args = ap.parse_args()
    for result in ([tick(args.seed)] if args.seed else tick_all()):
        log.info("%s", result)


if __name__ == "__main__":
    main()
