"""The club calendar: everything coming up, week by week.

Matches (league, cup, qualifiers, play-offs, friendlies), the football year (pre-season, league start, transfer
windows, cup rounds, season end, play-offs, rollover, youth intake), and the club's own dates: contracts ending
(players and staff), loans returning, sponsor deals ending, buildings finishing, term deposits maturing, job adverts
closing.
"""
import sqlite3

from world import cups, finance, game, players, season, transfers

KINDS = {"match": "⚽", "cup": "🏆", "window": "🔁", "season": "📅", "contract": "✍", "money": "💰", "build": "🏗", "staff": "👔"}


def _year_events(week: int, until: int) -> list[tuple]:
    out = []
    for w in range(week, until + 1):
        s, wos = finance.season_of(w), finance.week_of_season(w)
        fixed = {1: ("season", f"Season {s} starts: pre-season, transfer window opens, youth intake"),
                 3: ("season", "Pre-season qualifiers begin (district leagues)"),
                 6: ("season", "Last week of pre-season: fixtures and the city cup draw are made; window closes at the end of the week"),
                 7: ("season", "League season starts"),
                 22: ("window", "Mid-season transfer window opens"),
                 26: ("window", "Mid-season transfer window closes at the end of the week"),
                 45: ("season", "Final tables: prize money, champions, relegation"),
                 46: ("season", "Promotion play-offs"),
                 52: ("season", "Season rollover: next season's leagues are set")}
        if wos in fixed:
            out.append((w, 1, *fixed[wos], None))
        if wos in cups.CUP_WEEKS:
            out.append((w, 6, "cup", f"City cup round ({cups.CUP_WEEKS.index(wos) + 1}) for clubs still in it", None))
    return out


def events(c: sqlite3.Row, weeks: int = 16) -> list[dict]:
    week, until = c["week"], c["week"] + weeks
    seed = c["seed"]
    out = _year_events(week, until)
    for f in game.run("""SELECT f.*, h.name AS hn, a.name AS an FROM fixture f JOIN club h ON h.id = f.home JOIN club a ON a.id = f.away
                         WHERE (f.home = ? OR f.away = ?) AND f.played = 0 AND f.week BETWEEN ? AND ?""", (c["id"], c["id"], week, until)):
        home = f["home"] == c["id"]
        from world import identity
        derby = " (derby!)" if identity.is_derby(game.club_by_id(f["home"]), game.club_by_id(f["away"])) else ""
        out.append((f["week"], 6, "match", f"League: {'v ' + f['an'] + ' (home)' if home else 'at ' + f['hn'] + ' (away)'}{derby}", f"/w/{seed}/club/{f['away'] if home else f['home']}"))
    for t in game.run("""SELECT t.*, h.name AS hn, a.name AS an FROM tie t JOIN club h ON h.id = t.home JOIN club a ON a.id = t.away
                         WHERE (t.home = ? OR t.away = ?) AND t.winner IS NULL AND t.week BETWEEN ? AND ?""", (c["id"], c["id"], week, until)):
        out.append((t["week"], 6, "match", f"{'Qualifier' if t['kind'] == 'qualifier' else 'Promotion play-off'}: {t['hn']} v {t['an']}", f"/w/{seed}/league/{t['target']}"))
    for t in game.run("""SELECT t.*, h.name AS hn, a.name AS an, u.name AS cup FROM cup_tie t JOIN club h ON h.id = t.home JOIN club a ON a.id = t.away
                         JOIN cup u ON u.id = t.cup WHERE (t.home = ? OR t.away = ?) AND t.winner IS NULL AND t.week BETWEEN ? AND ?""",
                      (c["id"], c["id"], week, until)):
        out.append((t["week"], 6, "cup", f"{t['cup']} round {t['round']}: {t['hn']} v {t['an']}", f"/w/{seed}/cup/{t['cup']}"))
    for f in game.run("""SELECT f.*, h.name AS hn, a.name AS an FROM friendly f JOIN club h ON h.id = f.home JOIN club a ON a.id = f.away
                         WHERE (f.home = ? OR f.away = ?) AND f.match IS NULL AND f.week BETWEEN ? AND ?""", (c["id"], c["id"], week, until)):
        out.append((f["week"], 6, "match", f"Friendly: {f['hn']} v {f['an']}", "/club"))
    for k in game.run("SELECT * FROM signed WHERE club = ? AND end_week BETWEEN ? AND ?", (c["id"], week, until)):
        out.append((k["end_week"], 7, "contract", f"{players.base(seed, k['player'])['name']}'s contract ends", f"/w/{seed}/p/{k['player']}"))
    for l in game.run("SELECT * FROM player_loan WHERE (parent = ? OR borrower = ?) AND active = 1 AND until BETWEEN ? AND ?",
                      (c["id"], c["id"], week, until)):
        out.append((l["until"], 7, "contract", f"{players.base(seed, l['player'])['name']}'s loan ends", f"/w/{seed}/p/{l['player']}"))
    for s in game.run("SELECT * FROM staff WHERE club = ? AND contract_end BETWEEN ? AND ?", (c["id"], week, until)):
        out.append((s["contract_end"], 7, "staff", f"{s['name']}'s staff contract ends", "/club/team/staff"))
    for a in game.run("SELECT * FROM advert WHERE club = ? AND status = 'open' AND closes BETWEEN ? AND ?", (c["id"], week, until)):
        out.append((a["closes"], 7, "staff", "Job advert closes", "/club/team/staff"))
    for d in game.run("SELECT * FROM sponsor_deal WHERE club = ? AND ended IS NULL AND end_week BETWEEN ? AND ?", (c["id"], week, until)):
        out.append((d["end_week"], 1, "money", "A sponsorship deal ends", "/club/business/sponsors"))
    for f in game.run("SELECT * FROM facility WHERE club = ? AND status = 'building' AND ready_week BETWEEN ? AND ?", (c["id"], week, until)):
        out.append((f["ready_week"], 1, "build", f"Building work finishes ({f['type'].replace('_', ' ')})", "/club/business/facilities"))
    for d in game.run("SELECT * FROM deposit WHERE club = ? AND closed IS NULL AND kind = 'term'", (c["id"],)):
        if week <= d["opened"] + d["weeks"] <= until:
            out.append((d["opened"] + d["weeks"], 1, "money", f"Term deposit matures ({d['principal'] / 100:,.0f})", "/club/business/bank"))
    if transfers.window_open(week):
        out.append((week, 1, "window", "The transfer window is open now", "/club/team/transfers"))
    out.sort(key=lambda e: (e[0], e[1]))
    return [{"week": w, "day": d, "kind": k, "icon": KINDS[k], "text": t, "link": link} for w, d, k, t, link in out]


def by_week(c: sqlite3.Row, weeks: int = 16) -> list[dict]:
    evs = events(c, weeks)
    out = []
    for w in range(c["week"], c["week"] + weeks + 1):
        out.append({"week": w, "phase": finance.phase_of(w), "window": transfers.window_open(w), "events": [e for e in evs if e["week"] == w]})
    return out
