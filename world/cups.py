"""City cups and pre-season friendlies.

City Cup: every season, each city where human clubs play has a knockout cup for all the clubs in that city's
simulated leagues. The draw is made after the fixtures (end of week 6); rounds are played on the Saturdays between
league matchdays (CUP_WEEKS); one match, penalties after a draw; the best-known clubs get byes when the numbers
don't fit. Human clubs earn prize money for every round they win, more for the trophy; the winner's reputation rises.

Friendlies: in pre-season (weeks 1-6) a manager can arrange a friendly for the coming Saturday against any club in
the city. It sharpens and tires the players (and can injure them) but cards and appearances don't count; the home
club takes a small gate.
"""
import sqlite3

from world import engine, finance, game, gen, league, matchday, tactics
from world.game import GameError, round5

CUP_WEEKS = (10, 16, 22, 28, 34, 40)
DRAW_WEEK, FRIENDLY_LAST_WEEK = 6, 6


def week_no(season: int, wos: int) -> int:
    return (season - 1) * finance.SEASON_WEEKS + wos


def cup_for(seed: str, city: str, season: int) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM cup WHERE seed = ? AND city = ? AND season = ?", (seed, city, season))
    return rows[0] if rows else None


def club_cup(c: sqlite3.Row) -> sqlite3.Row | None:
    season = finance.season_of(c["week"])
    rows = game.run("""SELECT DISTINCT u.* FROM cup u JOIN cup_tie t ON t.cup = u.id WHERE u.season = ? AND (t.home = ? OR t.away = ?)""",
                    (season, c["id"], c["id"]))
    return rows[0] if rows else None


def draw(seed: str, season: int, week: int) -> None:
    """Make each city's cup from the clubs in its simulated leagues this season."""
    by_city: dict[str, list] = {}
    for m in game.run("""SELECT DISTINCT c.* FROM club c JOIN league_club m ON m.club = c.id JOIN league l ON l.id = m.league
                         WHERE l.seed = ? AND m.season = ? AND c.dormant = 0""", (seed, season)):
        by_city.setdefault(gen.region(seed, m["district"]).parent_id, []).append(m)
    for city, clubs in by_city.items():
        if cup_for(seed, city, season) or not any(not k["ai"] for k in clubs) or len(clubs) < 2:
            continue
        game.run("INSERT INTO cup (seed, city, season, name) VALUES (?,?,?,?)",
                 (seed, city, season, f"{gen.region(seed, city).name} Cup"))
        cup = cup_for(seed, city, season)
        r = gen.rng(seed, "cup", cup["id"])
        size = 2
        while size < len(clubs):
            size *= 2
        byes = size - len(clubs)
        ranked = sorted(clubs, key=lambda k: -k["reputation"] + r.uniform(-3, 3))
        play = ranked[byes:]
        r.shuffle(play)
        for i in range(0, len(play) - 1, 2):
            game.run("INSERT INTO cup_tie (cup, round, week, home, away) VALUES (?,?,?,?,?)",
                     (cup["id"], 1, week_no(season, CUP_WEEKS[0]), play[i]["id"], play[i + 1]["id"]))
        for k in ranked[:byes]:  # a bye: through to round 2 without playing
            game.run("INSERT INTO cup_tie (cup, round, week, home, away, winner) VALUES (?,?,?,?,?,?)",
                     (cup["id"], 1, week_no(season, CUP_WEEKS[0]), k["id"], k["id"], k["id"]))
        for k in clubs:
            if not k["ai"]:
                finance.diary(k["id"], week, 7, f"The {cup['name']} draw is made: round 1 on {finance.when(week_no(season, CUP_WEEKS[0]), 6)[:-4]}.")


def _play(seed: str, week: int, home: sqlite3.Row, away: sqlite3.Row, key: str, competitive: bool, r):
    for k in (home, away):
        if k["ai"]:
            tactics.pick_best(k, tactics.active(k)["id"])
    h_out = len(matchday.available(home)) < matchday.MIN_PLAYERS
    a_out = len(matchday.available(away)) < matchday.MIN_PLAYERS
    res = matchday.forfeit_result(home, away, h_out, a_out) if h_out or a_out else engine.simulate(home, away, key)
    for club, side, other in ((home, res["home"], res["away"]), (away, res["away"], res["home"])):
        for line in matchday.apply_player_effects(club, side, side["goals"] - other["goals"], r, week, competitive):
            finance.diary(club["id"], week, 6, line)
    return res


def play_week(seed: str, week: int) -> None:
    """Saturday's cup ties and friendlies."""
    from world import season as season_mod
    for t in game.run("""SELECT t.*, u.name AS cup_name, u.seed FROM cup_tie t JOIN cup u ON u.id = t.cup
                         WHERE u.seed = ? AND t.week = ? AND t.winner IS NULL""", (seed, week)):
        with game.transaction():
            home, away = game.club_by_id(t["home"]), game.club_by_id(t["away"])
            r = gen.rng(seed, "cup-tie", t["id"])
            res = _play(seed, week, home, away, f"cup:{t['id']}", True, r)
            hg, ag = res["home"]["goals"], res["away"]["goals"]
            pens = season_mod.shootout(home, away, r) if hg == ag else None
            if pens:
                res["events"].append({"minute": res.get("minutes", 90), "type": "penalties", "side": 0,
                                      "text": f"Penalty shoot-out: {home['name']} {pens[0]}-{pens[1]} {away['name']}."})
            winner = home if (hg, pens[0] if pens else 0) > (ag, pens[1] if pens else 0) else away
            res["attendance"] = 0
            mid = engine.save(seed, week, "cup", res)
            game.run("UPDATE cup_tie SET home_goals = ?, away_goals = ?, pens = ?, winner = ?, match = ? WHERE id = ?",
                     (hg, ag, f"{pens[0]}-{pens[1]}" if pens else None, winner["id"], mid, t["id"]))
            for club in (home, away):
                if club["ai"]:
                    continue
                won = winner["id"] == club["id"]
                finance.diary(club["id"], week, 6, f"{t['cup_name']} round {t['round']}: {home['name']} {hg}-{ag} {away['name']}"
                                                   + (f" ({pens[0]}-{pens[1]} on penalties)" if pens else "") + (". Through!" if won else ". Out."))
                if won:
                    finance.post(club["id"], "prize_money", round5(finance.week_income(club) * 2 * t["round"]),
                                 f"{t['cup_name']}: won round {t['round']}", 6)
    _advance(seed, week)
    for f in game.run("SELECT * FROM friendly WHERE seed = ? AND week = ? AND match IS NULL", (seed, week)):
        with game.transaction():
            home, away = game.club_by_id(f["home"]), game.club_by_id(f["away"])
            r = gen.rng(seed, "friendly", f["id"])
            res = _play(seed, week, home, away, f"friendly:{f['id']}", False, r)
            crowd = 0 if res.get("forfeit") else matchday.attendance(home, away, res["weather"] == "rain", r) // 3
            res["attendance"] = crowd
            mid = engine.save(seed, week, "friendly", res)
            game.run("UPDATE friendly SET match = ? WHERE id = ?", (mid, f["id"]))
            if not home["ai"] and crowd:
                finance.post(home["id"], "matchday", crowd * matchday.ticket_price(home) // 2, f"friendly: {crowd} watching", 6)
            for club in (home, away):
                if not club["ai"]:
                    finance.diary(club["id"], week, 6, f"Friendly: {home['name']} {res['home']['goals']}-{res['away']['goals']} {away['name']}.")


def _advance(seed: str, week: int) -> None:
    """After a cup round: the next round is drawn for the next cup Saturday, or the cup is won."""
    for u in game.run("""SELECT DISTINCT u.* FROM cup u JOIN cup_tie t ON t.cup = u.id WHERE u.seed = ? AND t.week = ?""", (seed, week)):
        last = game.run("SELECT MAX(round) FROM cup_tie WHERE cup = ?", (u["id"],))[0][0]
        ties = game.run("SELECT * FROM cup_tie WHERE cup = ? AND round = ?", (u["id"], last))
        if any(t["winner"] is None for t in ties):
            continue
        alive = [t["winner"] for t in ties]
        if len(alive) == 1:
            if not u["winner"]:
                game.run("UPDATE cup SET winner = ? WHERE id = ?", (alive[0], u["id"]))
                game.run("UPDATE club SET reputation = MIN(99, reputation + 3) WHERE id = ?", (alive[0],))
                k = game.club_by_id(alive[0])
                if not k["ai"]:
                    finance.post(k["id"], "prize_money", round5(finance.week_income(k) * 20), f"{u['name']} winners", 6)
                    finance.diary(k["id"], week, 6, f"🏆 The club has won the {u['name']}!")
            continue
        wos = finance.week_of_season(week)
        later = [w for w in CUP_WEEKS if w > wos]
        if not later:
            continue
        r = gen.rng(seed, "cup-draw", u["id"], last)
        r.shuffle(alive)
        for i in range(0, len(alive) - 1, 2):
            game.run("INSERT INTO cup_tie (cup, round, week, home, away) VALUES (?,?,?,?,?)",
                     (u["id"], last + 1, week_no(u["season"], later[0]), alive[i], alive[i + 1]))


def arrange_friendly(c: sqlite3.Row, other_id: int, home: bool) -> None:
    week = c["week"]
    if finance.week_of_season(week) > FRIENDLY_LAST_WEEK:
        raise GameError("Friendlies are played in pre-season (weeks 1-6).")
    rows = game.run("SELECT * FROM club WHERE id = ? AND seed = ? AND dormant = 0", (other_id, c["seed"]))
    if not rows or other_id == c["id"]:
        raise GameError("Pick another club.")
    o = rows[0]
    if gen.region(c["seed"], o["district"]).parent_id != gen.region(c["seed"], c["district"]).parent_id:
        raise GameError("Friendlies are against clubs in your city.")
    for k in (c, o):
        if game.run("SELECT 1 FROM friendly WHERE week = ? AND (home = ? OR away = ?)", (week, k["id"], k["id"])):
            raise GameError(f"{k['name']} already has a friendly this week.")
    if not o["ai"]:
        raise GameError("Friendlies against other managers' clubs are not available yet: pick a club run by the game.")
    h, a = (c, o) if home else (o, c)
    game.run("INSERT INTO friendly (seed, week, home, away) VALUES (?,?,?,?)", (c["seed"], week, h["id"], a["id"]))


def friendly_options(c: sqlite3.Row) -> list[sqlite3.Row]:
    city = gen.region(c["seed"], c["district"]).parent_id
    season = finance.season_of(c["week"])
    return [k for k in game.run("""SELECT DISTINCT k.* FROM club k JOIN league_club m ON m.club = k.id
                                   WHERE k.seed = ? AND k.ai = 1 AND k.dormant = 0 AND m.season IN (?, ?) ORDER BY k.name""",
                                (c["seed"], season, season - 1))
            if gen.region(c["seed"], k["district"]).parent_id == city]


def friendlies(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("""SELECT f.*, h.name AS home_name, a.name AS away_name FROM friendly f JOIN club h ON h.id = f.home
                       JOIN club a ON a.id = f.away WHERE f.home = ? OR f.away = ? ORDER BY f.week DESC LIMIT 10""", (c["id"], c["id"]))


def ties(cup_id: int) -> list[sqlite3.Row]:
    return game.run("""SELECT t.*, h.name AS home_name, a.name AS away_name FROM cup_tie t JOIN club h ON h.id = t.home
                       JOIN club a ON a.id = t.away WHERE t.cup = ? ORDER BY t.round, t.id""", (cup_id,))


def won_by(club_id: int) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM cup WHERE winner = ? ORDER BY season", (club_id,))
