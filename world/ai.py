"""AI clubs looking after their squads: training, contract renewals, releases and signings.

Every week, for each active AI club (one in a simulated league):
- Training: the club follows a plan that suits its level (district clubs train two evenings and a Saturday like the
  amateurs they are; higher clubs train more, as semi-pros and then pros). Players develop, tire, get injured and
  age exactly as at a human club (world/training.py), coached by the club's own manager.
- Injuries heal (AI clubs don't run the human weekly routine).
- Contracts: a few weeks before a contract ends the club decides. It keeps young players and anyone good enough
  for the squad (renewing for two seasons) and lets ageing or weak players go; they become free agents.
- Signings: in the transfer windows (pre-season, weeks 1-6, and mid-season, weeks 22-26) the club fills gaps in its
  squad (by position) and replaces its weakest player when a clearly better free agent is around; at any time it
  signs emergency cover if it can't raise a team. It looks in its own area first, then the whole city. Free
  agents include players human clubs have released, so humans and AI compete for the same people.
"""
import sqlite3

from world import finance, game, gen, league, players, training

NEEDS = {"GK": 2, "DF": 6, "MF": 6, "FW": 4}
SQUAD_MIN, SQUAD_MAX = 18, 22
WINDOWS = (range(1, 7), range(22, 27))
RENEW_AHEAD = 4
CONTRACT_TYPE = {"district": "amateur", "city": "semi-pro"}  # province and above: pro
PLANS = {  # (day, slot) -> session: slot 0 morning, 1 afternoon, 2 evening
    "amateur": {(1, 2): "technique", (3, 2): "tactics", (5, 0): "match_practice", (6, 0): "rest"},
    "semi-pro": {(0, 2): "endurance", (1, 2): "technique", (2, 2): "passing", (3, 2): "tactics", (5, 0): "match_practice",
                 (6, 0): "rest"},
    "pro": {(0, 0): "endurance", (0, 1): "technique", (1, 0): "passing", (1, 1): "tactics", (2, 0): "speed",
            (2, 1): "finishing", (3, 0): "defending", (3, 1): "attacking", (4, 0): "set_pieces", (4, 1): "recovery",
            (5, 0): "match_practice", (6, 0): "rest"},
}


def tier(c: sqlite3.Row) -> str:
    lg = league.club_league(c)
    return lg["tier"] if lg else "district"


def contract_type(c: sqlite3.Row) -> str:
    return CONTRACT_TYPE.get(tier(c), "pro")


def ensure_plan(c: sqlite3.Row) -> None:
    """Give the club the training plan for its level (redone when it moves up or down)."""
    kind = contract_type(c)
    want = {(d, s): (PLANS[kind].get((d, s), "none"), "normal") for d in range(7) for s in range(3)}
    if training.plan(c) != want:
        training.set_plan(c, want)


def squad(c: sqlite3.Row) -> list[dict]:
    """The club's own players (not ones it has on loan: those go back, so they don't count for renewals or sales)."""
    out = []
    borrowed = {r["player"] for r in game.run("SELECT player FROM player_loan WHERE borrower = ? AND active = 1", (c["id"],))}
    for k in game.run("SELECT * FROM signed WHERE club = ?", (c["id"],)):
        if k["player"] in borrowed:
            continue
        p = players.true_player(c["seed"], k["player"])
        p["contract"] = dict(k)
        out.append(p)
    return out


def pool(c: sqlite3.Row, wide: bool = False) -> list[dict]:
    """Free agents the club can find: its own area, or (wide) the rest of its city too."""
    seed = c["seed"]
    districts = league.area(seed, c["district"])
    if wide:
        city = gen.region(seed, c["district"]).parent_id
        districts = [d.id for d in gen.children(seed, city) if d.id not in districts]
    taken = {r["player"] for r in game.run("SELECT player FROM signed WHERE seed = ?", (seed,))}
    out = [players.true_player(seed, p["id"]) for d in districts for p in gen.footballers(seed, d) if p["id"] not in taken]
    return [p for p in out if not p.get("injury_weeks")]


def sign(c: sqlite3.Row, p: dict, week: int) -> None:
    game.run("""INSERT OR IGNORE INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,0,?,?,?)""",
             (c["seed"], p["id"], c["id"], week, contract_type(c), week + 2 * finance.SEASON_WEEKS))
    players.ensure_state(c["seed"], p["id"])


def release(c: sqlite3.Row, pid: str) -> None:
    from world import tactics
    game.run("DELETE FROM signed WHERE seed = ? AND player = ? AND club = ?", (c["seed"], pid, c["id"]))
    tactics.drop_player(c, pid)


def contracts(c: sqlite3.Row, week: int) -> None:
    """Renew the players worth keeping, let the rest go when their contract runs out."""
    sq = squad(c)
    if not sq:
        return
    ranked = sorted(sq, key=lambda p: -p["overall"])
    keep_line = ranked[min(len(ranked) - 1, SQUAD_MIN - 3)]["overall"]  # roughly the 15th best
    for p in sq:
        left = p["contract"]["end_week"] - week
        if left > RENEW_AHEAD:
            continue
        worth_it = p["age"] <= 23 or (p["overall"] >= keep_line and p["age"] <= 32)
        if worth_it:
            game.run("UPDATE signed SET end_week = ?, type = ? WHERE seed = ? AND player = ?",
                     (week + 2 * finance.SEASON_WEEKS, contract_type(c), c["seed"], p["id"]))
        elif left <= 0:
            release(c, p["id"])


def signings(c: sqlite3.Row, week: int) -> int:
    """Fill gaps by position and upgrade the weakest player in the windows; emergency cover any time."""
    from world import matchday
    wos = finance.week_of_season(week)
    window = any(wos in w for w in WINDOWS)
    emergency = len(matchday.available(c)) < 13
    if not window and not emergency:
        return 0
    sq = squad(c)
    have = {pos: sum(1 for p in sq if p["position"] == pos) for pos in NEEDS}
    free = sorted(pool(c), key=lambda p: -p["overall"])
    short = [pos for pos, need in NEEDS.items() if have[pos] < need and not any(p["position"] == pos for p in free)]
    if short or (emergency and len(free) < 5):  # the area is played out: look across the city
        free = sorted(free + pool(c, wide=True), key=lambda p: -p["overall"])
    signed = 0
    for pos, need in NEEDS.items():
        while have[pos] < need and len(sq) + signed < SQUAD_MAX:
            best = next((p for p in free if p["position"] == pos), None)
            if not best:
                break
            sign(c, best, week)
            free.remove(best)
            have[pos] += 1
            signed += 1
    if emergency and not window:
        while len(matchday.available(c)) < 13 and free and len(sq) + signed < SQUAD_MAX:
            sign(c, free.pop(0), week)
            signed += 1
    if window and sq and free:  # one upgrade a week: a clearly better free agent replaces the weakest of his position
        for pos in NEEDS:
            mine = [p for p in sq if p["position"] == pos]
            better = next((p for p in free if p["position"] == pos), None)
            if mine and better:
                weakest = min(mine, key=lambda p: p["overall"])
                if better["overall"] >= weakest["overall"] + 5 and weakest["age"] > 20:
                    release(c, weakest["id"])
                    sign(c, better, week)
                    signed += 1
                    break
    if signed:
        from world import tactics
        tactics.pick_best(c, tactics.active(c)["id"])
    return signed


def active_clubs(seed: str, week: int) -> list[sqlite3.Row]:
    season = finance.season_of(week)
    return game.run("""SELECT DISTINCT c.* FROM club c JOIN league_club m ON m.club = c.id
                       WHERE c.seed = ? AND c.ai = 1 AND c.dormant = 0 AND m.season IN (?, ?)""", (seed, season, season + 1))


def upkeep(seed: str, week: int) -> None:
    """The AI clubs' week (run by the tick after the human clubs')."""
    for c in active_clubs(seed, week):
        c = game.club_by_id(c["id"])
        if c["week"] != week:
            game.run("UPDATE club SET week = ? WHERE id = ?", (week, c["id"]))
            c = game.club_by_id(c["id"])
        with game.transaction():
            ensure_plan(c)
            training.run_week(c)
            game.run("""UPDATE player_state SET injury_weeks = MAX(0, injury_weeks - 1),
                        injury = CASE WHEN injury_weeks <= 1 THEN NULL ELSE injury END
                        WHERE seed = ? AND player IN (SELECT player FROM signed WHERE club = ?)""", (seed, c["id"]))
            contracts(c, week)
            signings(c, week)
            listings(c, week)


def listings(c: sqlite3.Row, week: int) -> None:
    """In the windows a club with a big squad puts its two weakest grown-ups on the transfer list; otherwise nobody."""
    game.run("UPDATE signed SET listed = 0 WHERE club = ?", (c["id"],))
    if not any(finance.week_of_season(week) in w for w in WINDOWS):
        return
    sq = squad(c)
    if len(sq) < 19:
        return
    for p in sorted((p for p in sq if p["age"] > 20), key=lambda p: p["overall"])[:2]:
        game.run("UPDATE signed SET listed = 1 WHERE seed = ? AND player = ?", (c["seed"], p["id"]))
