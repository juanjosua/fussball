"""The football year: season end, promotion play-offs, relegation, rollover and pre-season qualifiers.

Calendar (week of season):
- 1-2: human clubs without a league register. If their district league has never played a season they go straight
  in; otherwise they join the qualifier.
- 3-5: qualifier rounds (one match each, Saturday; a draw goes to penalties): last season's bottom two of the
  district league, the new clubs and AI hopefuls fight for the two places.
- 6: every league's fixtures for the season are made (short leagues are filled with AI clubs).
- 7-44: the league season (matchday.py).
- 45: final tables. Prize money (bigger in higher leagues), reputation, sponsors' title bonuses. The bottom two of
  every league above district level are relegated; district leagues' bottom two must re-qualify. Champions of the
  lower leagues in an area meet in promotion play-offs (with AI hopefuls if needed) for the two places in the league
  above, which is created the first time a human club is in the running.
- 46: play-offs. Winners are promoted: sponsors' promotion bonuses, contracts' promotion wage rises.
- 52: rollover: next season's league line-ups are set.
"""
import sqlite3

from world import engine, finance, game, gen, league, players
from world.game import GameError, round5

ORDER = ["district", "city", "province", "nation", "continent", "world"]
LEVEL_OF = {"district": "district", "city": "city", "province": "province", "nation": "nation", "continent": "continent", "world": "world"}
PRIZE = {"district": 1, "city": 3, "province": 8, "nation": 25, "continent": 80, "world": 250}
DOWN, UP = 2, 2
QUALIFIER_WEEKS, PLAYOFF_WEEK, END_WEEK, FIXTURE_WEEK, ROLLOVER_WEEK = (3, 4, 5), 46, 45, 6, 52


def area_of(seed: str, district: str, tier: str) -> str:
    """The region a club's league of this tier covers."""
    if tier == "district":
        return district
    if tier == "world":
        return "w"
    reg = gen.region(seed, district)
    for a in [reg] + gen.ancestors(seed, district)[::-1]:
        if a.level == tier:
            return a.id
    return "w"


def week_no(season: int, wos: int) -> int:
    return (season - 1) * finance.SEASON_WEEKS + wos


def result(lid: int, season: int, club: int) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM season_result WHERE league = ? AND season = ? AND club = ?", (lid, season, club))
    return rows[0] if rows else None


# ---- ties: qualifier and play-off matches ----

def make_tie(seed: str, season: int, kind: str, target: int, rnd: int, week: int, home: int, away: int) -> None:
    game.run("INSERT INTO tie (seed, season, kind, target, round, week, home, away) VALUES (?,?,?,?,?,?,?,?)",
             (seed, season, kind, target, rnd, week, home, away))


def shootout(home: sqlite3.Row, away: sqlite3.Row, r) -> tuple[int, int]:
    """Penalties: five each, then sudden death; composure helps."""
    def taker_chance(c):
        ps = [players.true_player(c["seed"], s["player"]) for s in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],))]
        comp = sorted((p["attrs"]["composure"] for p in ps), reverse=True)[:5] or [40]
        return 0.65 + sum(comp) / len(comp) / 500
    ph, pa = taker_chance(home), taker_chance(away)
    h = sum(r.random() < ph for _ in range(5))
    a = sum(r.random() < pa for _ in range(5))
    while h == a:
        h += r.random() < ph
        a += r.random() < pa
    return h, a


def play_ties(seed: str, week: int) -> int:
    from world import matchday
    n = 0
    for t in game.run("SELECT * FROM tie WHERE seed = ? AND week = ? AND winner IS NULL", (seed, week)):
        with game.transaction():
            home, away = game.club_by_id(t["home"]), game.club_by_id(t["away"])
            for k in (home, away):
                if k["ai"]:
                    from world import tactics
                    tactics.pick_best(k, tactics.active(k)["id"])
            r = gen.rng(seed, "tie", t["id"])
            h_out, a_out = len(matchday.available(home)) < matchday.MIN_PLAYERS, len(matchday.available(away)) < matchday.MIN_PLAYERS
            res = matchday.forfeit_result(home, away, h_out, a_out) if h_out or a_out else engine.simulate(home, away, f"tie:{t['id']}")
            hg, ag = res["home"]["goals"], res["away"]["goals"]
            pens = None
            if hg == ag:
                pens = shootout(home, away, r)
                res["events"].append({"minute": res.get("minutes", 90), "type": "penalties", "side": 0,
                                      "text": f"Penalty shoot-out: {home['name']} {pens[0]}-{pens[1]} {away['name']}."})
            res["attendance"] = 0
            mid = engine.save(seed, week, t["kind"], res)
            winner = home if (hg, pens[0] if pens else 0) > (ag, pens[1] if pens else 0) else away
            game.run("UPDATE tie SET home_goals = ?, away_goals = ?, pens = ?, winner = ?, match = ? WHERE id = ?",
                     (hg, ag, f"{pens[0]}-{pens[1]}" if pens else None, winner["id"], mid, t["id"]))
            for club, side, other in ((home, res["home"], res["away"]), (away, res["away"], res["home"])):
                matchday.apply_player_effects(club, side, side["goals"] - other["goals"], r, week)
                if not club["ai"]:
                    label = "Qualifier" if t["kind"] == "qualifier" else "Promotion play-off"
                    finance.alert(club["id"], week, 6, f"{label}: {home['name']} {hg}-{ag} {away['name']}"
                                                       + (f" ({pens[0]}-{pens[1]} on penalties)" if pens else "")
                                                       + (". Through!" if winner["id"] == club["id"] else ". Out."), "/club")
        n += 1
    return n


def winners(seed: str, season: int, kind: str, target: int) -> list[int]:
    """Clubs that won their tie in the last round played."""
    rows = game.run("SELECT * FROM tie WHERE seed = ? AND season = ? AND kind = ? AND target = ? ORDER BY round DESC",
                    (seed, season, kind, target))
    if not rows:
        return []
    last = rows[0]["round"]
    return [t["winner"] for t in rows if t["round"] == last and t["winner"]]


def bracket(seed: str, season: int, kind: str, target: int, clubs: list[int], places: int, weeks: tuple, r) -> None:
    """Single-match knockout until `places` clubs are left (pad with AI hopefuls first)."""
    clubs = clubs[:]
    r.shuffle(clubs)
    pairs = [(clubs[i], clubs[i + 1]) for i in range(0, len(clubs) - 1, 2)]
    for home, away in pairs:
        make_tie(seed, season, kind, target, 1, weeks[0], home, away)


def advance_brackets(seed: str, week: int) -> None:
    """After a round: if more winners than places are left, the next round is drawn for the following week."""
    for t in game.run("SELECT DISTINCT season, kind, target, round FROM tie WHERE seed = ? AND week = ?", (seed, week)):
        lg = league.league_by_id(t["target"])
        alive = winners(seed, t["season"], t["kind"], t["target"])
        if len(alive) > (UP if t["kind"] == "playoff" else DOWN):
            r = gen.rng(seed, "draw", t["target"], t["season"], t["round"])
            r.shuffle(alive)
            for i in range(0, len(alive) - 1, 2):
                make_tie(seed, t["season"], t["kind"], t["target"], t["round"] + 1, week + 1, alive[i], alive[i + 1])


def hopefuls(lg: sqlite3.Row, season: int, week: int, n: int) -> list[int]:
    """AI clubs that join a qualifier or play-off to make up the numbers."""
    out = []
    seed = lg["seed"]
    r = gen.rng(seed, lg["id"], season, "hopefuls")
    districts = league.ai_districts(seed, lg)
    pool = [p for d in districts for p in gen.footballers(seed, d)]
    taken = {k["name"].lower() for k in game.run("SELECT name FROM club WHERE seed = ?", (seed,))}
    for i in range(n):
        out.append(league.create_ai_club(seed, districts[i % len(districts)], week, taken, pool, r,
                                         best=lg["tier"] != "district")["id"])
    return out


# ---- season end (week 45) ----

AWARDS = {"player": "Player of the season", "scorer": "Top scorer", "young": "Young player of the season"}


def awards(lg: sqlite3.Row, season: int, week: int) -> None:
    """The league's awards: best average rating (half the games or more), most goals, best player aged 21 or under."""
    rows = game.run("""SELECT ps.* FROM player_season ps WHERE ps.season = ? AND ps.club IN
                       (SELECT club FROM league_club WHERE league = ? AND season = ?)""", (season, lg["id"], season))
    games = max([r["apps"] for r in rows] or [0])
    regulars = [r for r in rows if r["apps"] >= max(1, games // 2)]
    picks = {}
    if regulars:
        best = max(regulars, key=lambda r: r["rating_sum"] / r["apps"])
        picks["player"] = (best, round(best["rating_sum"] / best["apps"], 2))
        young = [r for r in regulars if players.true_player(lg["seed"], r["player"])["age"] <= 21]
        if young:
            y = max(young, key=lambda r: r["rating_sum"] / r["apps"])
            picks["young"] = (y, round(y["rating_sum"] / y["apps"], 2))
    scorers = [r for r in rows if r["goals"]]
    if scorers:
        top = max(scorers, key=lambda r: (r["goals"], -r["apps"]))
        picks["scorer"] = (top, top["goals"])
    for award, (r, val) in picks.items():
        game.run("INSERT OR REPLACE INTO season_award (league, season, award, player, club, value) VALUES (?,?,?,?,?,?)",
                 (lg["id"], season, award, r["player"], r["club"], val))
        if not game.club_by_id(r["club"])["ai"]:
            finance.alert(r["club"], week, 7, f"{players.base(lg['seed'], r['player'])['name']} wins the {lg['name']} "
                                              f"{AWARDS[award].lower()} award ({val}).", f"/w/{lg['seed']}/league/{lg['id']}?season={season}")


def season_awards(lid: int, season: int) -> list[dict]:
    out = []
    for a in game.run("SELECT a.*, c.name AS club_name, c.seed FROM season_award a JOIN club c ON c.id = a.club WHERE a.league = ? AND a.season = ?",
                      (lid, season)):
        out.append({**dict(a), "label": AWARDS[a["award"]], "name": players.base(a["seed"], a["player"])["name"]})
    return sorted(out, key=lambda a: list(AWARDS).index(a["award"]))

# the owner's target for the season: (label, met given position and league size, reputation if met, if missed)
OBJECTIVES = {"title": ("Win the league", lambda pos, size: pos == 1, 3, -1),
              "promotion": ("Finish in the top three", lambda pos, size: pos <= 3, 2, -1),
              "top_half": ("Finish in the top half", lambda pos, size: pos <= size // 2, 1, -1),
              "survive": ("Stay out of the bottom two", lambda pos, size: pos <= size - DOWN, 1, -2)}


def set_objective(c: sqlite3.Row, key: str) -> None:
    if key and key not in OBJECTIVES:
        raise GameError("Pick an objective.")
    game.run("UPDATE club SET objective = ? WHERE id = ?", (key or None, c["id"]))


def judge_objective(c: sqlite3.Row, pos: int, size: int, week: int) -> None:
    """At the season's end: did the club meet its owner's target? Hitting it lifts the club's standing a little."""
    if not c["objective"] or c["objective"] not in OBJECTIVES:
        return
    label, met, up, down = OBJECTIVES[c["objective"]]
    ok = met(pos, size)
    game.run("UPDATE club SET reputation = MAX(1, MIN(99, reputation + ?)) WHERE id = ?", (up if ok else down, c["id"]))
    finance.alert(c["id"], week, 7, f"Season objective ({label.lower()}): {'achieved' if ok else 'missed'}, reputation {up if ok else down:+d}.", "/club")


def season_end(seed: str, season: int, week: int) -> None:
    for lg in game.run("SELECT * FROM league WHERE seed = ?", (seed,)):
        table = league.table(lg["id"], season)
        if not table or not any(t["p"] for t in table):
            continue
        size = len(table)
        tier_i = ORDER.index(lg["tier"])
        for t in table:
            k = t["club"]
            outcome = "champion" if t["pos"] == 1 else ""
            if t["pos"] > size - DOWN:
                outcome = "qualifier" if lg["tier"] == "district" else "relegated"
            game.run("INSERT OR REPLACE INTO season_result (league, season, club, position, points, outcome) VALUES (?,?,?,?,?,?)",
                     (lg["id"], season, k["id"], t["pos"], t["pts"], outcome))
            rep = 4 if t["pos"] == 1 else 2 if t["pos"] <= 3 else -3 if outcome in ("relegated", "qualifier") else 0
            game.run("UPDATE club SET reputation = MAX(1, MIN(99, reputation + ?)) WHERE id = ?", (rep, k["id"]))
            if not k["ai"]:
                c = game.club_by_id(k["id"])
                judge_objective(c, t["pos"], size, week)
                prize = round5(finance.week_income(c) * PRIZE[lg["tier"]] * 10 * (size - t["pos"] + 1) / size)
                with game.transaction():
                    finance.post(c["id"], "prize_money", prize, f"{lg['name']}: finished {t['pos']} of {size}", 7)
                    if t["pos"] == 1:
                        for d in game.run("SELECT * FROM sponsor_deal WHERE club = ? AND ended IS NULL AND bonus_title > 0", (c["id"],)):
                            finance.post(c["id"], "sponsorship", d["bonus_title"], "sponsor's title bonus", 7)
                finance.alert(c["id"], week, 7, f"Season {season} is over: {lg['name']}, {t['pos']} of {size} with {t['pts']} points."
                                                + (" Champions!" if t["pos"] == 1 else "")
                                                + (" Relegated." if outcome == "relegated" else "")
                                                + (" The club must re-qualify for next season." if outcome == "qualifier" else ""), f"/w/{seed}/league/{lg['id']}?season={season}")
        awards(lg, season, week)
        # promotion play-off for the league above, if it's within reach of a human champion or already exists
        if tier_i + 1 < len(ORDER):
            up_tier = ORDER[tier_i + 1]
            champ = table[0]["club"]
            up_area = area_of(seed, champ["district"], up_tier)
            exists = game.run("SELECT * FROM league WHERE seed = ? AND tier = ? AND area = ?", (seed, up_tier, up_area))
            humans_above = exists and any(not k["ai"] for k in league.members(exists[0]["id"], season))
            if humans_above or not champ["ai"]:  # only where a human club is involved
                up = league.get_league(seed, up_tier, up_area)
                game.run("INSERT OR IGNORE INTO promotion_entry (league, season, club) VALUES (?,?,?)", (up["id"], season, champ["id"]))
    # draw the play-offs: champions of the leagues below, padded with AI hopefuls to four
    for up in game.run("SELECT DISTINCT p.league FROM promotion_entry p JOIN league l ON l.id = p.league WHERE l.seed = ? AND p.season = ?",
                       (seed, season)):
        lg = league.league_by_id(up["league"])
        entrants = [e["club"] for e in game.run("SELECT club FROM promotion_entry WHERE league = ? AND season = ?", (lg["id"], season))]
        if game.run("SELECT 1 FROM tie WHERE target = ? AND season = ? AND kind = 'playoff'", (lg["id"], season)):
            continue
        size = 2 * UP
        while size < len(entrants):
            size *= 2
        entrants += hopefuls(lg, season, week, size - len(entrants))
        bracket(seed, season, "playoff", lg["id"], entrants, UP, (week_no(season, PLAYOFF_WEEK),), gen.rng(seed, lg["id"], season, "po"))


def promote(seed: str, season: int, week: int) -> None:
    """Once a play-off is decided: its winners are promoted (bonuses and wage rises for human clubs). Runs each week
    after the play-offs start; a play-off is only settled once."""
    for t in game.run("SELECT DISTINCT target FROM tie WHERE seed = ? AND season = ? AND kind = 'playoff'", (seed, season)):
        lg = league.league_by_id(t["target"])
        if game.run("SELECT 1 FROM tie WHERE target = ? AND season = ? AND kind = 'playoff' AND winner IS NULL", (lg["id"], season)):
            continue  # still being played
        if game.run("SELECT 1 FROM promoted WHERE league = ? AND season = ?", (lg["id"], season)):
            continue  # already settled
        for cid in winners(seed, season, "playoff", lg["id"]):
            game.run("INSERT OR IGNORE INTO promoted (league, season, club) VALUES (?,?,?)", (lg["id"], season, cid))
            k = game.club_by_id(cid)
            game.run("UPDATE club SET reputation = MIN(99, reputation + 5) WHERE id = ?", (cid,))
            if not k["ai"]:
                with game.transaction():
                    for d in game.run("SELECT * FROM sponsor_deal WHERE club = ? AND ended IS NULL AND bonus_promotion > 0", (cid,)):
                        finance.post(cid, "sponsorship", d["bonus_promotion"], "sponsor's promotion bonus", 7)
                    game.run("UPDATE signed SET wage = wage * (100 + promo_rise) / 100 WHERE club = ? AND promo_rise > 0", (cid,))
                finance.alert(cid, week, 7, f"PROMOTED to the {lg['name']}!", f"/w/{seed}/league/{lg['id']}")


# ---- rollover (week 52) ----

def rollover(seed: str, season: int, week: int) -> None:
    """Set next season's line-ups: stayers, promoted in, relegated in; promoted out and relegated out leave."""
    nxt = season + 1
    for lg in game.run("SELECT * FROM league WHERE seed = ?", (seed,)):
        current = league.members(lg["id"], season)
        promoted_out = {r["club"] for r in game.run("""SELECT p.club FROM promoted p JOIN league l ON l.id = p.league
                                                       WHERE p.season = ? AND l.seed = ?""", (season, seed))}
        for k in current:
            res = result(lg["id"], season, k["id"])
            if k["id"] in promoted_out or (res and res["outcome"] in ("relegated", "qualifier")):
                continue
            game.run("INSERT OR IGNORE INTO league_club (league, season, club) VALUES (?,?,?)", (lg["id"], nxt, k["id"]))
        for p in game.run("SELECT club FROM promoted WHERE league = ? AND season = ?", (lg["id"], season)):
            game.run("INSERT OR IGNORE INTO league_club (league, season, club) VALUES (?,?,?)", (lg["id"], nxt, p["club"]))
    # relegated clubs drop to their area's league below; AI clubs with nowhere to go are wound up
    for r in game.run("""SELECT s.*, l.tier FROM season_result s JOIN league l ON l.id = s.league
                         WHERE s.season = ? AND l.seed = ? AND s.outcome = 'relegated'""", (season, seed)):
        k = game.club_by_id(r["club"])
        down = ORDER[ORDER.index(r["tier"]) - 1]
        area_id = area_of(seed, k["district"], down)
        has = game.run("SELECT * FROM league WHERE seed = ? AND tier = ? AND area = ?", (seed, down, area_id))
        if has or not k["ai"]:
            below = league.get_league(seed, down, area_id)
            game.run("INSERT OR IGNORE INTO league_club (league, season, club) VALUES (?,?,?)", (below["id"], nxt, k["id"]))
        else:
            wind_up(k)
    # district clubs that must re-qualify: humans enter the qualifier automatically, AI clubs too
    for r in game.run("""SELECT s.*, l.id AS lid FROM season_result s JOIN league l ON l.id = s.league
                         WHERE s.season = ? AND l.seed = ? AND s.outcome = 'qualifier'""", (season, seed)):
        game.run("INSERT OR IGNORE INTO qualifier_entry (league, season, club) VALUES (?,?,?)", (r["lid"], nxt, r["club"]))


def wind_up(k: sqlite3.Row) -> None:
    """An AI club drops out of the simulated pyramid: its players become free agents."""
    from world import tactics
    for s in game.run("SELECT player FROM signed WHERE club = ?", (k["id"],)):
        tactics.drop_player(k, s["player"])
    game.run("DELETE FROM signed WHERE club = ?", (k["id"],))
    game.run("UPDATE club SET dormant = 1 WHERE id = ?", (k["id"],))


# ---- pre-season (weeks 1-6) ----

def register(c: sqlite3.Row) -> str | None:
    """A human club without a league this season: straight in if its district league is new, else the qualifier."""
    season, wos = finance.season_of(c["week"]), finance.week_of_season(c["week"])
    if league.club_league(c, season):
        return None
    lg = league.get_league(c["seed"], "district", c["district"])
    played_before = game.run("SELECT 1 FROM league_club WHERE league = ? AND season < ?", (lg["id"], season))
    if not played_before:
        if wos <= FIXTURE_WEEK:
            league.enter(c)
            return "entered"
        return None
    if wos <= 2:
        game.run("INSERT OR IGNORE INTO qualifier_entry (league, season, club) VALUES (?,?,?)", (lg["id"], season, c["id"]))
        return "qualifier"
    return None


def draw_qualifiers(seed: str, season: int, week: int) -> None:
    """End of week 2: each district league's qualifier is drawn (entrants plus AI hopefuls, a power of two)."""
    for q in game.run("""SELECT DISTINCT e.league FROM qualifier_entry e JOIN league l ON l.id = e.league
                         WHERE l.seed = ? AND e.season = ?""", (seed, season)):
        lg = league.league_by_id(q["league"])
        entrants = [e["club"] for e in game.run("SELECT club FROM qualifier_entry WHERE league = ? AND season = ?", (lg["id"], season))]
        humans = [k for k in entrants + [m["id"] for m in league.members(lg["id"], season)] if not game.club_by_id(k)["ai"]]
        if not humans:
            continue  # no human club plays in this league any more: it isn't simulated
        size = 4
        while size < len(entrants):
            size *= 2
        entrants += hopefuls(lg, season, week, size - len(entrants))
        bracket(seed, season, "qualifier", lg["id"], entrants, DOWN, (week_no(season, QUALIFIER_WEEKS[0]),),
                gen.rng(seed, lg["id"], season, "q"))
        for cid in entrants:
            k = game.club_by_id(cid)
            if not k["ai"]:
                finance.alert(cid, week, 7, f"Drawn in the {lg['name']} qualifier: two places, one match per round.", f"/w/{seed}/league/{lg['id']}")


def make_fixtures(seed: str, season: int, week: int) -> None:
    """End of week 6: qualifier winners join, short leagues are filled with AI clubs, fixtures are made."""
    for q in game.run("SELECT DISTINCT target FROM tie WHERE seed = ? AND season = ? AND kind = 'qualifier'", (seed, season)):
        for cid in winners(seed, season, "qualifier", q["target"]):
            game.run("INSERT OR IGNORE INTO league_club (league, season, club) VALUES (?,?,?)", (q["target"], season, cid))
    for lg in game.run("SELECT * FROM league WHERE seed = ?", (seed,)):
        ms = league.members(lg["id"], season)
        if not any(not k["ai"] for k in ms):
            # no human club plays here this season: the league isn't simulated; its AI clubs wind up
            for k in ms:
                game.run("DELETE FROM league_club WHERE league = ? AND season = ? AND club = ?", (lg["id"], season, k["id"]))
                if not game.run("SELECT 1 FROM league_club WHERE club = ? AND season = ?", (k["id"], season)):
                    wind_up(k)
            continue
        if game.run("SELECT 1 FROM fixture WHERE league = ? AND season = ? AND played = 1", (lg["id"], season)):
            continue
        league.fill(lg, season, week)
        league.schedule(lg, season)
        for k in league.members(lg["id"], season):
            if not k["ai"]:
                finance.alert(k["id"], week, 7, f"The {lg['name']} fixtures for season {season} are out.", f"/w/{seed}/league/{lg['id']}")


# ---- the tick hooks ----

def before_week(seed: str, week: int) -> None:
    """Saturday's knockout ties (qualifiers, play-offs), cup ties and friendlies are played alongside league matches."""
    from world import cups
    play_ties(seed, week)
    cups.play_week(seed, week)
    advance_brackets(seed, week)


def after_week(seed: str, week: int) -> None:
    """End-of-week steps of the football year, once every club's week has run."""
    season, wos = finance.season_of(week), finance.week_of_season(week)
    if wos == 2:
        draw_qualifiers(seed, season, week)
    if wos == FIXTURE_WEEK:
        make_fixtures(seed, season, week)
        from world import cups
        cups.draw(seed, season, week)
    if wos == END_WEEK:
        season_end(seed, season, week)
    if PLAYOFF_WEEK <= wos < ROLLOVER_WEEK:
        promote(seed, season, week)
    if wos == ROLLOVER_WEEK:
        rollover(seed, season, week)
    # human clubs without a league register for the coming week (after the rollover has set line-ups)
    for k in game.run("SELECT * FROM club WHERE seed = ? AND ai = 0 AND owner IS NOT NULL", (seed,)):
        league.after_tick(k)
