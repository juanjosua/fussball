"""Matchday: playing the week's fixtures on the daily tick, and everything a match changes.

Before the clubs' weeks are run, the tick plays every fixture of the week in that world (Saturday). For each match:
- a side with fewer than 7 fit, eligible players forfeits 0-3;
- the result goes into the fixture and the table, the match is stored;
- players: tiredness from the minutes and effort, sharpness from playing, match injuries, morale from the result,
  cards (5 yellows in a season = 1-match ban, a second yellow 1 match, a straight red 3), season stats;
- money for human clubs (Saturday): the home side's gate (attendance from members, locals, reputation, opponent,
  form, weather and the ticket price, capped by the ground), car park and matchday bar and shop sales, the referee's
  fee; the away side's travel; contract bonuses (appearance, win, goal, clean sheet) to the players.
"""
import json
import random
import sqlite3

from world import engine, facilities, finance, game, gen, league, players, tactics
from world.game import GameError, round5

MIN_PLAYERS = 7
STANDS = [0, 200, 500, 1500, 5000]
SIDELINE = {True: 150, False: 100}  # own pitch without stands / the public pitch: people standing along the touchline
INJURIES = [("knock", 1, 1, 30), ("bruised ribs", 1, 2, 15), ("sprained ankle", 2, 4, 15), ("hamstring strain", 3, 6, 12),
            ("groin strain", 2, 5, 10), ("calf strain", 2, 4, 10), ("twisted knee", 4, 8, 5), ("concussion", 1, 3, 4),
            ("broken leg", 16, 30, 1), ("cruciate ligament damage", 26, 40, 1)]


def available(c: sqlite3.Row) -> list[str]:
    out = []
    for s in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],)):
        st = players.ensure_state(c["seed"], s["player"])
        if not st["injury_weeks"] and not st["banned"]:
            out.append(s["player"])
    return out


def typical_price(c: sqlite3.Row) -> int:
    return round5(finance.week_income(c) * 0.05)


def ticket_price(c: sqlite3.Row) -> int:
    return c["ticket_price"] if c["ticket_price"] is not None else typical_price(c)


def capacity(c: sqlite3.Row) -> int:
    if c["ai"]:
        return SIDELINE[False]
    stands = STANDS[facilities.open_level(c, "stands")]
    return stands + SIDELINE[facilities.has_pitch(c)]


def form(c: sqlite3.Row, n: int = 5) -> list[str]:
    out = []
    for m in game.run("SELECT * FROM match WHERE (home = ? OR away = ?) AND kind = 'league' ORDER BY id DESC LIMIT ?",
                      (c["id"], c["id"], n)):
        mine, theirs = (m["home_goals"], m["away_goals"]) if m["home"] == c["id"] else (m["away_goals"], m["home_goals"])
        out.append("W" if mine > theirs else "D" if mine == theirs else "L")
    return out


def attendance(home: sqlite3.Row, away: sqlite3.Row, rain: bool, r) -> int:
    reg = gen.region(home["seed"], home["district"])
    base = home["members"] * 0.8 + reg.population * reg.football_culture / 50 * 0.0008
    base *= (0.5 + home["reputation"] / 100) * (0.8 + away["reputation"] / 100)
    f = form(home)
    base *= 1 + 0.05 * (f.count("W") - f.count("L"))
    if not home["ai"]:
        price = ticket_price(home)
        base *= 2.0 if price <= 0 else min(2.0, (typical_price(home) / price) ** 1.1)
    base *= 0.8 if rain else 1.0
    return max(0, min(capacity(home), round(base * r.uniform(0.85, 1.15))))


def apply_player_effects(c: sqlite3.Row, side: dict, won: int, r, week: int, competitive: bool = True) -> list[str]:
    """Tiredness, sharpness, injuries, morale, cards and bans, season stats. Returns diary lines. Friendlies
    (competitive=False) tire, sharpen and can injure players, but cards and appearances don't count."""
    notes = []
    season = finance.season_of(week)
    played = {p["id"]: p for p in side["players"]}
    for k in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],)):
        pid = k["player"]
        st = players.ensure_state(c["seed"], pid)
        morale = st["morale"] + (1 if won > 0 else -1 if won < 0 else 0)
        banned, yellows = st["banned"], st["yellows"]
        fatigue, sharp, inj, inj_weeks = st["fatigue"], st["sharpness"], st["injury"], st["injury_weeks"]
        p = played.get(pid)
        if p:
            fatigue = min(100, fatigue + round((100 - p["energy"]) * 0.6))
            sharp = min(100, sharp + round(15 * p["minutes"] / 90))
            if p["rating"] >= 7.5:
                morale += 1
            elif p["rating"] < 5.5:
                morale -= 1
            if p["injured"]:
                name, lo, hi, _ = r.choices(INJURIES, [w for *_, w in INJURIES])[0]
                inj, inj_weeks = name, r.randint(lo, hi)
                notes.append(f"{p['name']} was injured in the match: {name}, out for {inj_weeks} week{'s' if inj_weeks > 1 else ''}.")
            if not competitive:
                pass
            elif p["red"]:
                ban = 1 if p["yellow"] >= 2 else 3
                banned += ban
                notes.append(f"{p['name']} is suspended for {ban} match{'es' if ban > 1 else ''} after his red card.")
            elif p["yellow"]:
                yellows += 1
                if yellows >= 5:
                    yellows, banned = 0, banned + 1
                    notes.append(f"{p['name']} has 5 yellow cards: a one-match ban.")
            if competitive:
                game.run("""INSERT INTO player_season (seed, player, season, club, apps, starts, minutes, goals, assists, yellow, red,
                            rating_sum) VALUES (?,?,?,?,1,?,?,?,?,?,?,?)
                            ON CONFLICT (seed, player, season, club) DO UPDATE SET apps = apps + 1, starts = starts + excluded.starts,
                            minutes = minutes + excluded.minutes, goals = goals + excluded.goals, assists = assists + excluded.assists,
                            yellow = yellow + excluded.yellow, red = red + excluded.red, rating_sum = rating_sum + excluded.rating_sum""",
                         (c["seed"], pid, season, c["id"], int(p["started"]), p["minutes"], p["goals"], p["assists"],
                          min(1, p["yellow"]), int(p["red"]), p["rating"]))
        elif banned and competitive:
            banned -= 1  # sat out a match of his ban
        game.run("""UPDATE player_state SET fatigue = ?, sharpness = ?, morale = ?, injury = ?, injury_weeks = ?, banned = ?,
                    yellows = ? WHERE seed = ? AND player = ?""",
                 (fatigue, sharp, max(1, min(20, morale)), inj, inj_weeks, banned, yellows, c["seed"], pid))
    return notes


def money(home: sqlite3.Row, away: sqlite3.Row, result: dict, crowd: int) -> None:
    """Saturday's money for the human clubs involved."""
    if not home["ai"]:
        price = ticket_price(home)
        if crowd and price:
            finance.post(home["id"], "matchday", crowd * price, f"{crowd} spectators at {price / 100:,.2f}", 6)
        spaces = [0, 50, 150, 400][facilities.open_level(home, "car_park")]
        cars = min(spaces, crowd // 3)
        if cars:
            finance.post(home["id"], "matchday", cars * round5(finance.week_income(home) * 0.03), f"{cars} cars parked", 6)
        for kind, share in (("bar", 0.35), ("shop", 0.08)):
            f = facilities.get(home, kind)
            if f and f["level"] and f["staff"]:
                _, spend, cogs = facilities.BUSINESS[kind]
                sales = round(crowd * share * finance.week_income(home) * spend * facilities.PRICES[f["price"]][0])
                if sales:
                    finance.post(home["id"], "business_revenue", sales, f"{facilities.level_info(kind, f['level'])['name']}: matchday", 6)
                    finance.post(home["id"], "business_costs", -round(sales * cogs), "matchday cost of goods", 6)
        finance.post(home["id"], "match_costs", -round5(finance.week_income(home) * 0.4), "referee and officials", 6)
    if not away["ai"]:
        finance.post(away["id"], "match_costs", -round5(finance.week_income(away) * 0.3), "travel to the away match", 6)
    for club, side, other in ((home, result["home"], result["away"]), (away, result["away"], result["home"])):
        if club["ai"]:
            continue
        won = side["goals"] - other["goals"]
        total = 0
        for p in side["players"]:
            k = game.signed_by(club["seed"], p["id"])
            if not k:
                continue
            total += k["app_bonus"] + (k["win_bonus"] if won > 0 else 0) + k["goal_bonus"] * p["goals"]
            if other["goals"] == 0 and p["minutes"] >= 60 and p["position"] in ("GK", "DF"):
                total += k["cs_bonus"]
        if total:
            finance.post(club["id"], "player_bonuses", -total, "match bonuses", 6)


def forfeit_result(home, away, home_out: bool, away_out: bool) -> dict:
    hg, ag = (0, 0) if home_out and away_out else (0, 3) if home_out else (3, 0)
    side = lambda c, g: {"club": c["id"], "name": c["name"], "goals": g, "stats": {k: 0 for k in
                         ("possession", "shots", "on_target", "xg", "corners", "fouls", "yellow", "red", "offsides", "saves")},
                         "players": [], "formation": "-"}
    text = f"{home['name'] if home_out else away['name']} couldn't raise a team: the match is awarded."
    return {"home": side(home, hg), "away": side(away, ag), "events": [{"minute": 0, "type": "forfeit", "side": 0, "text": text}],
            "motm": None, "weather": "-", "minutes": 0, "forfeit": True}


TALKS = {"calm": "Calm them down", "motivate": "Fire them up", "demand": "Demand a win", "none": "Say nothing"}


def talk_effect(talk: str, win: int, derby: bool) -> int:
    """How the squad's morale moves after the pre-match talk, given their chance of winning (%). Underdogs respond to
    being fired up, favourites to being told a win is expected; tense games and derbies want calm heads."""
    if talk == "calm":
        return 1 if derby or 35 <= win <= 55 else 0
    if talk == "motivate":
        return 2 if win < 40 else 1 if win < 60 else -1  # a favourite told to fight for its life gets jittery
    if talk == "demand":
        return 2 if win >= 60 else 0 if win >= 40 else -2
    return 0


def set_talk(c: sqlite3.Row, talk: str) -> None:
    if talk not in TALKS:
        raise GameError("Pick a team talk.")
    nf = league.next_fixture(c)
    if not nf:
        raise GameError("There's no match coming up.")
    game.run("UPDATE club SET talk = ?, talk_week = ? WHERE id = ?", (talk, nf["week"], c["id"]))


def give_talks(home: sqlite3.Row, away: sqlite3.Row, week: int, derby: bool) -> None:
    """Before kick-off: each human manager's chosen talk lifts (or dents) his squad's morale for the match."""
    from world import odds
    chances = odds.match_odds(home, away)
    for k, win in ((home, chances["home"]), (away, chances["away"])):
        if k["ai"] or k["talk_week"] != week or not k["talk"] or k["talk"] == "none":
            continue
        d = talk_effect(k["talk"], win, derby)
        if d:
            game.run("""UPDATE player_state SET morale = MAX(1, MIN(20, morale + ?)) WHERE seed = ? AND player IN
                        (SELECT player FROM signed WHERE club = ?)""", (d, k["seed"], k["id"]))
        mood = {2: "they looked fired up", 1: "it went down well", 0: "it made little difference",
                -1: "it seemed to unsettle them", -2: "the pressure got to them"}[d]
        finance.alert(k["id"], week, 6, f"Team talk ({TALKS[k['talk']].lower()}): {mood} ({d:+d} morale).", "/club")


def review(club: sqlite3.Row, mine: dict, theirs: dict, events: list, side: int) -> dict | None:
    """The assistant manager's (or a coach's) read of a match: why it went the way it did, and what to work on.
    Stored on the club for the next training proposal. None without an assistant or first-team coach."""
    from world import staff
    who = [s for s in staff.team(club) if s["role"] in ("assistant", "coach")]
    if not who:
        return None
    by = max(who, key=lambda s: s["attrs"]["tactical_knowledge"])
    ms, ts = mine["stats"], theirs["stats"]
    g, a = mine["goals"], theirs["goals"]
    why, work = [], []
    if ms["xg"] >= ts["xg"] + 0.6:
        why.append(f"we made the better chances (expected goals {ms['xg']:.1f} to {ts['xg']:.1f})")
    elif ts["xg"] >= ms["xg"] + 0.6:
        why.append(f"they made the better chances (expected goals {ts['xg']:.1f} to {ms['xg']:.1f})")
        work.append("attacking")
    if g <= ms["xg"] - 0.8:
        why.append(f"we were wasteful: {g} goal{'s' if g != 1 else ''} from chances worth {ms['xg']:.1f}")
        work.append("finishing")
    if ts["shots"] >= ms["shots"] + 5:
        why.append(f"they had {ts['shots']} shots to our {ms['shots']}")
        work.append("defending")
    if ms["possession"] <= 40:
        why.append(f"we barely kept the ball ({ms['possession']}% possession)")
        work.append("passing")
    if ms["shots"] >= 6 and ms["on_target"] / max(1, ms["shots"]) < 0.3:
        why.append(f"only {ms['on_target']} of our {ms['shots']} shots were on target")
        work.append("technique")
    late = sum(1 for e in events if e["type"] == "goal" and e["side"] != side and e["minute"] >= 70)
    if late:
        why.append(f"we faded late ({late} conceded after 70 minutes)")
        work.append("endurance")
    if ms["red"]:
        why.append("a red card cost us")
    if not why:
        why.append("there was little in it" if g == a else "we were the better side all round" if g > a else "small details went their way")
    if g < a and not work:
        work.append("tactics")
    result = "won" if g > a else "lost" if g < a else "drew"
    work = list(dict.fromkeys(work))[:2]
    return {"by": by["name"], "result": result, "score": f"{g}-{a}", "opponent": theirs["name"], "why": why, "work": work,
            "week": club["week"]}


def play_week(seed: str, week: int) -> int:
    """Play every unplayed fixture of this week in this world. Returns how many."""
    n = 0
    for f in game.run("""SELECT f.* FROM fixture f JOIN league l ON l.id = f.league WHERE l.seed = ? AND f.week = ? AND f.played = 0""",
                      (seed, week)):
        with game.transaction():
            home, away = game.club_by_id(f["home"]), game.club_by_id(f["away"])
            for k in (home, away):
                if k["ai"]:  # the AI manager picks his best fit XI each week
                    tactics.pick_best(k, tactics.active(k)["id"])
            r = gen.rng(seed, "matchday", f["id"])
            from world import identity
            h_out, a_out = len(available(home)) < MIN_PLAYERS, len(available(away)) < MIN_PLAYERS
            if not (h_out or a_out):  # no talk before a match that won't be played
                give_talks(home, away, week, identity.is_derby(home, away))
            result = forfeit_result(home, away, h_out, a_out) if h_out or a_out else engine.simulate(home, away, f"fixture:{f['id']}")
            from world import identity
            derby = identity.is_derby(home, away)
            crowd = 0 if result.get("forfeit") else attendance(home, away, result["weather"] == "rain", r)
            if derby and crowd:
                crowd = min(capacity(home), round(crowd * 1.5))
            result["derby"] = derby
            result["attendance"] = crowd
            mid = engine.save(seed, week, "league", result, f["id"])
            game.run("UPDATE fixture SET home_goals = ?, away_goals = ?, played = 1, match = ? WHERE id = ?",
                     (result["home"]["goals"], result["away"]["goals"], mid, f["id"]))
            for club, side, other in ((home, result["home"], result["away"]), (away, result["away"], result["home"])):
                notes = apply_player_effects(club, side, side["goals"] - other["goals"], r, week)
                if derby and side["goals"] != other["goals"]:  # a derby result is felt twice as much
                    game.run("""UPDATE player_state SET morale = MAX(1, MIN(20, morale + ?)) WHERE seed = ? AND player IN
                                (SELECT player FROM signed WHERE club = ?)""",
                             (1 if side["goals"] > other["goals"] else -1, seed, club["id"]))
                if not club["ai"] and not result.get("forfeit"):
                    rv = review(club, side, other, result["events"], 0 if side is result["home"] else 1)
                    if rv:
                        game.run("UPDATE club SET review = ? WHERE id = ?", (json.dumps(rv), club["id"]))
                        from world import training
                        tip = f" Next week: more {' and '.join(training.SESSIONS[w][0].lower() for w in rv['work'])}." if rv["work"] else ""
                        finance.alert(club["id"], week, 6, f"{rv['by']} on the {rv['score']} v {rv['opponent']}: we {rv['result']} because "
                                      + "; ".join(rv["why"]) + "." + tip, "/club/team/training")
                if not club["ai"]:
                    finance.alert(club["id"], week, 6, ("Derby day! " if derby else "") + f"Matchday: {home['name']} {result['home']['goals']}-"
                                                       f"{result['away']['goals']} {away['name']}"
                                                       + (f" ({crowd} watching)." if crowd else "."), f"/w/{seed}/match/{mid}")
                    for line in notes:
                        finance.alert(club["id"], week, 6, line, "/club/team")
            money(home, away, result, crowd)
        n += 1
    return n


def has_match(c: sqlite3.Row, week: int) -> bool:
    return bool(game.run("SELECT 1 FROM fixture WHERE week = ? AND (home = ? OR away = ?)", (week, c["id"], c["id"])))


def season_stats(seed: str, pid: str, season: int) -> dict | None:
    rows = game.run("""SELECT SUM(apps) a, SUM(starts) s, SUM(minutes) m, SUM(goals) g, SUM(assists) x, SUM(yellow) y,
                       SUM(red) rd, SUM(rating_sum) rs FROM player_season WHERE seed = ? AND player = ? AND season = ?""",
                    (seed, pid, season))
    r = rows[0]
    if not r["a"]:
        return None
    return {"apps": r["a"], "starts": r["s"], "minutes": r["m"], "goals": r["g"], "assists": r["x"], "yellow": r["y"],
            "red": r["rd"], "rating": round(r["rs"] / r["a"], 2)}

