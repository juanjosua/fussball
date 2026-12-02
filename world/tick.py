"""The world clock: a world (seed) moves on one game week at a time, for every club in it at once.

A week moves on as soon as every manager with an account in that world says they're ready (set_ready), and at the
latest 24 hours after it started (WEEK_HOURS): an hourly timer on the server runs

    python -m world.tick              # move on every world whose week has run out
    python -m world.tick --seed demo  # move one world on now

An admin can also move a world on. A failing club is logged and skipped (its week rolls back and it catches up next
time) so one bad club can't stop the world.
"""
import argparse
import logging
import os
import time
import traceback
from datetime import datetime, timedelta, timezone

from world import ai, finance, game, league, matchday, season, transfers

WEEK_HOURS = float(os.environ.get("FUSSBALL_WEEK_HOURS", "24"))  # the longest a week waits for everyone to be ready
STALE_LOCK = 3600  # seconds after which a crashed tick's lock is ignored
log = logging.getLogger("fussball.tick")


def world_week(seed: str) -> int:
    rows = game.run("SELECT week FROM world WHERE seed = ?", (seed,))
    if rows:
        return rows[0]["week"]
    game.run("INSERT OR IGNORE INTO world (seed, week) VALUES (?, 1)", (seed,))
    return 1


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def deadline(seed: str) -> datetime:
    """When this world's current week runs out (its clock starts when the world first needs one)."""
    world_week(seed)
    last = game.run("SELECT last_tick FROM world WHERE seed = ?", (seed,))[0][0]
    if not last:
        last = now_utc().isoformat(timespec="seconds")
        game.run("UPDATE world SET last_tick = ? WHERE seed = ? AND last_tick IS NULL", (last, seed))
    return datetime.fromisoformat(last) + timedelta(hours=WEEK_HOURS)


def time_left(seed: str) -> str:
    left = max(timedelta(0), deadline(seed) - now_utc())
    return f"{int(left.total_seconds() // 3600)}h {int(left.total_seconds() % 3600 // 60)}m"


def week_review(c, week: int) -> str:
    """One line on the week just played: results, money in or out, who's injured."""
    parts = []
    for m in game.run("SELECT * FROM match WHERE week = ? AND (home = ? OR away = ?) AND kind != 'friendly'", (week, c["id"], c["id"])):
        mine, theirs = (m["home_goals"], m["away_goals"]) if m["home"] == c["id"] else (m["away_goals"], m["home_goals"])
        other = game.club_by_id(m["away"] if m["home"] == c["id"] else m["home"])["name"]
        parts.append(f"{'won' if mine > theirs else 'lost' if mine < theirs else 'drew'} {mine}-{theirs} v {other}")
    net = game.run("SELECT COALESCE(SUM(amount), 0) FROM ledger WHERE club = ? AND week = ?", (c["id"], week))[0][0]
    parts.append(f"money {'+' if net >= 0 else '-'}F${abs(net) / 100:,.0f} (balance F${game.club_by_id(c['id'])['balance'] / 100:,.0f})")
    hurt = game.run("""SELECT COUNT(*) FROM player_state s JOIN signed g ON g.seed = s.seed AND g.player = s.player
                       WHERE g.club = ? AND s.injury_weeks > 0""", (c["id"],))[0][0]
    if hurt:
        parts.append(f"{hurt} injured")
    return f"Week {finance.when(week, 1)[:-4]} done: " + ", ".join(parts) + "."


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
            transfers.ai_bids(seed, week)
            transfers.end_of_week(seed, week)
        except Exception:
            log.error("AI upkeep failed in week %s:\n%s", week, traceback.format_exc())
        game.run("UPDATE club SET week = ? WHERE seed = ? AND ai = 1", (week + 1, seed))  # AI clubs keep the calendar
        game.run("UPDATE club SET ready = 0 WHERE seed = ?", (seed,))  # everyone gets a say on the next week
        for c in game.run("SELECT * FROM club WHERE seed = ? AND ai = 0 AND owner IS NOT NULL", (seed,)):
            finance.alert(c["id"], week + 1, 1, week_review(c, week) + f" A new week has started: {finance.when(week + 1, 1)[:-4]}.", "/club")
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


def worlds_in_play() -> list[str]:
    return [r["seed"] for r in game.run("SELECT DISTINCT seed FROM club WHERE owner IS NOT NULL AND ai = 0")]


def tick_due() -> list[dict]:
    """Move on every world whose week has run out (the hourly timer)."""
    return [tick(s) for s in worlds_in_play() if now_utc() >= deadline(s)]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Move the world on one week.")
    ap.add_argument("--seed")
    args = ap.parse_args()
    for result in ([tick(args.seed)] if args.seed else tick_due()):
        log.info("%s", result)


if __name__ == "__main__":
    main()
