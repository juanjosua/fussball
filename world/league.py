"""Leagues: AI clubs, league membership per season, fixtures and tables.

A district league covers a district and its nearest neighbouring districts in the same city. It is created when a
human club in that area enters a season; the other places go to AI clubs based in the area, named the local way
and made up of the area's real generated footballers (who are then signed and can't be signed by anyone else until
released). Human clubs take an AI club's place when they join. The league carries over from season to season.

Clubs enter during pre-season (weeks 1-6); the fixtures (double round robin) are spread over the league season.
Higher tiers (city, province, ...) arrive with promotion (MATCHES.md phase 5).
"""
import math
import secrets
import sqlite3

from world import finance, game, gen, players, tactics
from world.game import GameError

TIERS = {"district": ("District League", 10), "city": ("City League", 12), "province": ("Province League", 16),
         "nation": ("National League", 18), "continent": ("Continental League", 20), "world": ("World League", 20)}
AREA_DISTRICTS = 5      # a district league's area: the district and its 4 nearest neighbours in the city
SQUAD_SIZE = 18
FIRST_MATCH_WEEK, LAST_ENTRY_WEEK = 7, 6
EXTRA_PATTERNS = {"id": ["{p} Muda", "{p} Jaya", "Putra {p} Raya", "{p} Indah", "Garuda {p}", "{p} Utama"],
                  "en": ["{p} Albion", "{p} Corinthians", "{p} Celtic", "{p} City", "{p} Villa", "{p} Park"],
                  "de": ["Borussia {p}", "Fortuna {p}", "Rot-Weiss {p}", "Viktoria {p}", "SpVgg {p}", "Germania {p}"],
                  "es": ["Racing {p}", "Real {p}", "Juventud {p}", "Sporting {p}", "Atlético {p} B", "Unión Deportiva {p}"]}
EXTRA_PATTERNS["default"] = ["{p} Athletic", "{p} Stars", "Real {p}", "{p} City", "Olympic {p}", "{p} Rangers"]


def area(seed: str, district: str) -> list[str]:
    """The district and its nearest neighbours in the same city."""
    d = gen.region(seed, district)
    sibs = [x for x in gen.children(seed, d.parent_id) if x.id != district and x.lat is not None]
    sibs.sort(key=lambda x: (x.lat - d.lat) ** 2 + ((x.lon - d.lon) * math.cos(math.radians(d.lat))) ** 2)
    return [district] + [x.id for x in sibs[:AREA_DISTRICTS - 1]]


def get_league(seed: str, tier: str, area_id: str) -> sqlite3.Row:
    rows = game.run("SELECT * FROM league WHERE seed = ? AND tier = ? AND area = ?", (seed, tier, area_id))
    if rows:
        return rows[0]
    label, size = TIERS[tier]
    game.run("INSERT INTO league (seed, tier, area, name, size) VALUES (?,?,?,?,?)",
             (seed, tier, area_id, f"{gen.region(seed, area_id).name} {label}", size))
    return get_league(seed, tier, area_id)


def league_by_id(lid: int) -> sqlite3.Row:
    rows = game.run("SELECT * FROM league WHERE id = ?", (lid,))
    if not rows:
        raise GameError("No such league.")
    return rows[0]


def members(lid: int, season: int) -> list[sqlite3.Row]:
    return game.run("""SELECT c.* FROM league_club m JOIN club c ON c.id = m.club WHERE m.league = ? AND m.season = ?
                       ORDER BY c.name""", (lid, season))


def club_league(c: sqlite3.Row, season: int | None = None) -> sqlite3.Row | None:
    season = season or finance.season_of(c["week"])
    rows = game.run("""SELECT l.* FROM league_club m JOIN league l ON l.id = m.league WHERE m.club = ? AND m.season = ?""",
                    (c["id"], season))
    return rows[0] if rows else None


def ai_name(seed: str, district: str, taken: set, r) -> str:
    reg = gen.region(seed, district)
    lang = reg.locale.split("_")[0]
    pool = gen.CLUB_PATTERNS.get(lang, gen.CLUB_PATTERNS["default"]) + EXTRA_PATTERNS.get(lang, EXTRA_PATTERNS["default"])
    options = [p.format(p=reg.name) for p in pool if p.format(p=reg.name).lower() not in taken]
    return r.choice(options) if options else f"{reg.name} {len(taken) + 1}"


def create_ai_club(seed: str, district: str, week: int, taken_names: set, pool: list, r, best: bool = False) -> sqlite3.Row:
    """An AI club with a local name and a squad of the area's free footballers (home district first)."""
    name = ai_name(seed, district, taken_names, r)
    taken_names.add(name.lower())
    reg = gen.region(seed, district)
    game.run("""INSERT INTO club (token, seed, district, name, week, scout_days, balance, reputation, member_fee, wage_budget, ai)
                VALUES (?,?,?,?,?,0,0,?,0,0,1)""",
             (secrets.token_urlsafe(24), seed, district, name, week, max(5, min(40, round(reg.football_culture / 3 + r.gauss(0, 4))))))
    c = game.run("SELECT * FROM club WHERE id = last_insert_rowid()")[0]
    free = [p for p in pool if not game.signed_by(seed, p["id"])]
    if len(free) < SQUAD_SIZE:  # the area is played out: look across the whole city
        city = gen.region(seed, district).parent_id
        extra = [p for d in gen.children(seed, city) for p in gen.footballers(seed, d.id)
                 if p["id"] not in {q["id"] for q in pool} and not game.signed_by(seed, p["id"])]
        free += extra
    if best:  # a club in a higher league has gathered the area's better players
        free.sort(key=lambda p: -p["overall"] + r.uniform(-6, 6))
    else:
        free.sort(key=lambda p: (p["district"] != district, -p["overall"] + r.uniform(-12, 12)))
    need = {"GK": 2, "DF": 6, "MF": 6, "FW": 4}
    squad = []
    for p in free:
        if need.get(p["position"], 0) > 0:
            need[p["position"]] -= 1
            squad.append(p)
        if len(squad) >= SQUAD_SIZE:
            break
    for p in squad:
        game.run("""INSERT INTO signed (seed, player, club, wage, since, type, end_week) VALUES (?,?,?,0,?,'amateur',?)""",
                 (seed, p["id"], c["id"], week, week + 52 * 3))
        players.ensure_state(seed, p["id"])
    t = tactics.tactics(c)[0]
    tactics.pick_best(c, t["id"])
    return c


def fixtures_for(lid: int, season: int, clubs: list[int], first_week: int, r) -> None:
    """Double round robin (circle method), spread evenly over the league season, home and away swapped."""
    teams = clubs[:]
    r.shuffle(teams)
    if len(teams) % 2:
        teams.append(None)
    n = len(teams)
    rounds = []
    for k in range(n - 1):
        pairs = [(teams[i], teams[n - 1 - i]) for i in range(n // 2)]
        rounds.append([(a, b) if k % 2 == 0 else (b, a) for a, b in pairs])
        teams = [teams[0]] + [teams[-1]] + teams[1:-1]
    rounds += [[(b, a) for a, b in rnd] for rnd in rounds]
    span = 44 - first_week  # league weeks run to week 44 of the season
    gap = max(1, span // len(rounds))
    base = (season - 1) * finance.SEASON_WEEKS
    for i, rnd in enumerate(rounds):
        week = base + first_week + i * gap
        for home, away in rnd:
            if home and away:
                game.run("INSERT INTO fixture (league, season, week, home, away) VALUES (?,?,?,?,?)",
                         (lid, season, week, home, away))


def enter(c: sqlite3.Row) -> sqlite3.Row | None:
    """Put a human club in its district league for this season (during pre-season). Returns the league."""
    season, wos = finance.season_of(c["week"]), finance.week_of_season(c["week"])
    have = club_league(c, season)
    if have or wos > LAST_ENTRY_WEEK:
        return have
    with game.transaction():
        lg = get_league(c["seed"], "district", c["district"])
        current = members(lg["id"], season)
        if not current:  # first season for this league: carry over last season's clubs, then fill with AI
            current = members(lg["id"], season - 1)
            for m in current:
                game.run("INSERT OR IGNORE INTO league_club (league, season, club) VALUES (?,?,?)", (lg["id"], season, m["id"]))
        ids = [m["id"] for m in current]
        if c["id"] not in ids:
            if len(ids) >= lg["size"]:  # a human takes an AI club's place
                ai = [m for m in current if m["ai"]]
                if not ai:
                    raise GameError("The league is full of human clubs.")
                drop = max(ai, key=lambda m: m["id"])
                game.run("DELETE FROM league_club WHERE league = ? AND season = ? AND club = ?", (lg["id"], season, drop["id"]))
                game.run("DELETE FROM signed WHERE club = ?", (drop["id"],))  # its players become free agents
                game.run("DELETE FROM tactic WHERE club = ?", (drop["id"],))
                ids.remove(drop["id"])
            game.run("INSERT INTO league_club (league, season, club) VALUES (?,?,?)", (lg["id"], season, c["id"]))
            ids.append(c["id"])
        fill(lg, season, c["week"])
        schedule(lg, season)
    return lg


def ai_districts(seed: str, lg: sqlite3.Row) -> list[str]:
    """Where a league's AI clubs come from: the district league's area, or the districts of the area's big cities."""
    if lg["tier"] == "district":
        return area(seed, lg["area"])
    q = {"city": ("SELECT id FROM region WHERE id = ?", 1),
         "province": ("SELECT id FROM region WHERE level = 'city' AND parent = ? ORDER BY population DESC LIMIT 12", 4),
         "nation": ("SELECT id FROM region WHERE level = 'city' AND country = ? ORDER BY population DESC LIMIT 30", 2),
         "continent": ("""SELECT c.id FROM region c JOIN region n ON n.id = c.country WHERE c.level = 'city' AND n.parent = ?
                          ORDER BY c.population DESC LIMIT 40""", 2),
         "world": ("SELECT id FROM region WHERE level = 'city' AND ? != '' ORDER BY population DESC LIMIT 60", 1)}
    sql, per_city = q[lg["tier"]]
    cities = [r["id"] for r in gen.query(sql, (lg["area"],))]
    out = [r["id"] for x in cities for r in gen.query("SELECT id FROM region WHERE parent = ? ORDER BY population DESC LIMIT ?",
                                                       (x, per_city if lg["tier"] != "city" else 99))]
    return out or [lg["area"]]


def fill(lg: sqlite3.Row, season: int, week: int) -> None:
    """Fill a league's season up to its size with AI clubs from its area; higher leagues get stronger squads."""
    ids = [m["id"] for m in members(lg["id"], season)]
    if len(ids) >= lg["size"]:
        return
    seed = lg["seed"]
    r = gen.rng(seed, lg["id"], season, "fill")
    districts = ai_districts(seed, lg)
    pool = [p for d in districts for p in gen.footballers(seed, d)]
    taken = {m["name"].lower() for m in members(lg["id"], season)}
    while len(ids) < lg["size"]:
        ai = create_ai_club(seed, districts[len(ids) % len(districts)], week, taken, pool, r, best=lg["tier"] != "district")
        game.run("INSERT INTO league_club (league, season, club) VALUES (?,?,?)", (lg["id"], season, ai["id"]))
        ids.append(ai["id"])


def schedule(lg: sqlite3.Row, season: int) -> None:
    """(Re)make a season's fixtures from its members."""
    game.run("DELETE FROM fixture WHERE league = ? AND season = ? AND played = 0", (lg["id"], season))
    fixtures_for(lg["id"], season, [m["id"] for m in members(lg["id"], season)], FIRST_MATCH_WEEK,
                 gen.rng(lg["seed"], lg["id"], season, "fixtures"))


def fixtures(lid: int, season: int) -> list[sqlite3.Row]:
    return game.run("""SELECT f.*, h.name AS home_name, a.name AS away_name, h.ai AS home_ai, a.ai AS away_ai FROM fixture f
                       JOIN club h ON h.id = f.home JOIN club a ON a.id = f.away
                       WHERE f.league = ? AND f.season = ? ORDER BY f.week, f.id""", (lid, season))


def table(lid: int, season: int) -> list[dict]:
    """Points, then goal difference, goals scored, then name."""
    rows = {m["id"]: {"club": m, "p": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0} for m in members(lid, season)}
    for f in game.run("SELECT * FROM fixture WHERE league = ? AND season = ? AND played = 1", (lid, season)):
        for side, gf, ga in ((f["home"], f["home_goals"], f["away_goals"]), (f["away"], f["away_goals"], f["home_goals"])):
            if side not in rows:
                continue
            t = rows[side]
            t["p"] += 1
            t["gf"] += gf
            t["ga"] += ga
            if gf > ga:
                t["w"] += 1
                t["pts"] += 3
            elif gf == ga:
                t["d"] += 1
                t["pts"] += 1
            else:
                t["l"] += 1
    out = sorted(rows.values(), key=lambda t: (-t["pts"], -(t["gf"] - t["ga"]), -t["gf"], t["club"]["name"]))
    for i, t in enumerate(out, 1):
        t["pos"], t["gd"] = i, t["gf"] - t["ga"]
    return out


def next_fixture(c: sqlite3.Row) -> sqlite3.Row | None:
    rows = game.run("""SELECT f.*, h.name AS home_name, a.name AS away_name FROM fixture f JOIN club h ON h.id = f.home
                       JOIN club a ON a.id = f.away WHERE (f.home = ? OR f.away = ?) AND f.played = 0 AND f.week >= ?
                       ORDER BY f.week LIMIT 1""", (c["id"], c["id"], c["week"]))
    return rows[0] if rows else None


def leagues_in(seed: str, region_id: str) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM league WHERE seed = ? AND area = ?", (seed, region_id))


def after_tick(c: sqlite3.Row) -> None:
    """On the daily tick: a human club without a league registers during pre-season (straight in, or the qualifier)."""
    from world import season as season_mod
    c = game.club_by_id(c["id"])
    if c["ai"]:
        return
    what = season_mod.register(c)
    lg = club_league(c)
    if what == "entered" and lg:
        finance.diary(c["id"], c["week"], 7, f"The club is registered in the {lg['name']} for season "
                                             f"{finance.season_of(c['week'])}. The fixtures are out.")
    elif what == "qualifier":
        finance.diary(c["id"], c["week"], 7, "The district league is full: the club is entered in the pre-season qualifier.")


def leaders(lid: int, season: int, n: int = 8) -> dict:
    """Season leaders among this league's clubs: goals, assists, average rating (3+ appearances)."""
    from world import players
    rows = game.run("""SELECT ps.*, c.name AS club_name, c.seed FROM player_season ps JOIN club c ON c.id = ps.club
                       WHERE ps.season = ? AND ps.club IN (SELECT club FROM league_club WHERE league = ? AND season = ?)""",
                    (season, lid, season))
    def named(r):
        return {**dict(r), "name": players.base(r["seed"], r["player"])["name"], "avg": round(r["rating_sum"] / max(1, r["apps"]), 2)}
    rows = [named(r) for r in rows]
    return {"goals": sorted((r for r in rows if r["goals"]), key=lambda r: (-r["goals"], r["apps"]))[:n],
            "assists": sorted((r for r in rows if r["assists"]), key=lambda r: (-r["assists"], r["apps"]))[:n],
            "rating": sorted((r for r in rows if r["apps"] >= 3), key=lambda r: -r["avg"])[:n]}


def history(club_id: int) -> list[dict]:
    """A club's seasons: league, finish, points, what happened (champions, promoted, relegated...)."""
    out = []
    for r in game.run("""SELECT s.*, l.name AS league_name, l.id AS lid FROM season_result s JOIN league l ON l.id = s.league
                         WHERE s.club = ? ORDER BY s.season DESC""", (club_id,)):
        promoted = game.run("SELECT l.name FROM promoted p JOIN league l ON l.id = p.league WHERE p.club = ? AND p.season = ?",
                            (club_id, r["season"]))
        out.append({**dict(r), "promoted_to": promoted[0][0] if promoted else None})
    return out
