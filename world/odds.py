"""Form guides: how strong a side looks on paper, match odds and a league's power ranking.

Strength is the assistant's view of a club's main tactic with its current players (role ratings, fitness, tactical
familiarity). The odds turn the gap between two sides (with a home lift) into home win / draw / away win chances;
evenly matched sides draw more often.
"""
import math
import sqlite3

from world import game, league, tactics


def strength(c: sqlite3.Row) -> int:
    t = tactics.active(c)
    if c["ai"] and len(t["lineup"]) < 11:
        tactics.pick_best(c, t["id"])
        t = tactics.active(c)
    return tactics.assessment(c, t)["effective"]


def match_odds(home: sqlite3.Row, away: sqlite3.Row) -> dict:
    d = (strength(home) * 1.05 - strength(away)) / 12  # football is unpredictable: even a big gap rarely means 90%+
    draw = 0.28 * math.exp(-abs(d) / 3)
    home_win = (1 - draw) / (1 + math.exp(-d))
    away_win = 1 - draw - home_win
    return {"home": round(100 * home_win), "draw": round(100 * draw), "away": round(100 * away_win)}


def power(lid: int, season: int) -> list[dict]:
    rows = [{"club": k, "strength": strength(k)} for k in league.members(lid, season)]
    rows.sort(key=lambda x: -x["strength"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows
