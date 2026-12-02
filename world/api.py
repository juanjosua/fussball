"""JSON for the browser app (the React shell in frontend/). Pages the app doesn't draw itself are fetched as HTML
fragments from the normal routes; these endpoints feed the screens it does draw: the shell's top bar, the portal
dashboard and the match viewer."""
import json

from fastapi import APIRouter, Form, HTTPException, Request

from world import season as season_mod
from world import cups, engine, finance, game, gen, identity, league, matchday, odds, players, schedule, social, tactics, tick

router = APIRouter(prefix="/api")


def _web():
    from world import web  # web imports this module at the end, so look it up late
    return web


def club_brief(k) -> dict:
    main, second, _ = identity.colours(k)
    return {"id": k["id"], "name": k["name"], "crest": str(identity.crest(k, 40)), "colours": [main, second], "ai": bool(k["ai"])}


def page_for(link: str) -> str:
    """The menu page an inbox line belongs to, by where it links (the app shows a badge there until you visit)."""
    link = link or ""
    for prefix, page in (("/club/team/transfers", "/club/team/transfers"), ("/transfer-list", "/club/team/transfers"),
                         ("/club/scouting", "/club/scouting"), ("/club/team/staff", "/club/team/staff"),
                         ("/club/team/training", "/club/team/training"), ("/club/team/tactics", "/club/team/tactics"),
                         ("/club/team/academy", "/club/team/academy"), ("/club/calendar", "/club/calendar")):
        if prefix in link:
            return page
    if link.startswith("/club/business"):
        return link.split("?")[0] if link.count("/") >= 3 else "/club/business"
    if "/p/" in link or link.startswith("/club/team"):
        return "/club/team"
    return "/club"


def badges(c) -> dict:
    """What's new on each menu page: unread inbox lines filed by page, plus things waiting for an answer
    (bids for your players, sponsors' offers, applicants for your adverts)."""
    from world import sponsors, staff, transfers
    out = {}
    for n in game.run("SELECT link FROM notification WHERE club = ? AND seen = 0", (c["id"],)):
        page = page_for(n["link"])
        out[page] = out.get(page, 0) + 1
    waiting = {"/club/team/transfers": len(transfers.incoming(c)), "/club/business/sponsors": len(sponsors.offers(c)),
               "/club/team/staff": sum(len(staff.applicants(c, a["id"])) for a in staff.adverts(c))}
    for page, n in waiting.items():
        if n:
            out[page] = out.get(page, 0) + n
    return out


@router.post("/seen")
def seen(request: Request, path: str = Form("")):
    """You opened a page: its inbox lines count as read."""
    web = _web()
    c = web.my_club(request)
    if not c:
        return {"ok": False}
    ids = [n["id"] for n in game.run("SELECT id, link FROM notification WHERE club = ? AND seen = 0", (c["id"],))
           if page_for(n["link"]) == path.split("?")[0]]
    for i in ids:
        game.run("UPDATE notification SET seen = 1 WHERE id = ?", (i,))
    return {"ok": True, "read": len(ids)}


@router.get("/me")
def me(request: Request):
    web = _web()
    person = web.me(request)
    if not person:
        return {"user": None, "seed": web.DEFAULT_SEED}
    c = game.club(person["token"])
    out = {"user": {"username": person["username"], "admin": bool(person["is_admin"])}, "seed": c["seed"] if c else web.DEFAULT_SEED,
           "club": None}
    if c:
        ms = tick.managers(c["seed"])
        nf = league.next_fixture(c)
        out["club"] = {**club_brief(c), "seed": c["seed"], "district": c["district"], "balance": c["balance"],
                       "week": c["week"], "when": finance.when(c["week"], 1)[:-4], "season": finance.season_of(c["week"]),
                       "wos": finance.week_of_season(c["week"]), "phase": finance.phase_of(c["week"]),
                       "roles": sorted(game.roles(c, person["token"])), "ready": bool(c["ready"]),
                       "unread": finance.unread(c["id"]), "badges": badges(c), "time_left": tick.time_left(c["seed"]),
                       "managers": len(ms), "ready_count": sum(1 for m in ms if m["ready"]),
                       "next": ({"home": nf["home_name"], "away": nf["away_name"], "week": nf["week"],
                                 "in_weeks": nf["week"] - c["week"]} if nf else None)}
    return out


@router.get("/portal")
def portal(request: Request):
    web = _web()
    c = web.my_club(request)
    if not c:
        raise HTTPException(401, "No club.")
    seed, season = c["seed"], finance.season_of(c["week"])
    r = gen.region(seed, c["district"])
    trail = [a.name for a in gen.ancestors(seed, c["district"])][1:] + [r.name]
    lg = league.club_league(c)
    table = []
    if lg:
        table = [{"pos": t["pos"], "id": t["club"]["id"], "name": t["club"]["name"], "p": t["p"], "w": t["w"], "d": t["d"],
                  "l": t["l"], "gd": t["gd"], "pts": t["pts"], "me": t["club"]["id"] == c["id"]} for t in league.table(lg["id"], season)]
    mine = next((t for t in table if t["me"]), None)
    squad = game.squad(c)
    stats = []
    for p in squad:
        s = matchday.season_stats(seed, p["id"], season) or {}
        stats.append({"id": p["id"], "name": p["name"], "position": p["position"], "foot": p["foot"], "overall": p["overall"],
                      "fitness": p.get("fitness"), "morale": p.get("morale"), "injury": p.get("injury"),
                      "injury_weeks": p.get("injury_weeks") or 0, "banned": p.get("banned") or 0,
                      "ends": p["contract"]["end_week"], "contract": p["contract"]["type"], "happiness": p.get("happiness"),
                      "mood": players.mood_reason(c, p, p["contract"]) if (p.get("happiness") or 20) <= 8 else None,
                      "apps": s.get("apps", 0), "goals": s.get("goals", 0), "assists": s.get("assists", 0), "rating": s.get("rating")})
    played = [s for s in stats if s["apps"]]
    leaders = {
        "goals": max(played, key=lambda s: s["goals"], default=None),
        "assists": max(played, key=lambda s: s["assists"], default=None),
        "rating": max((s for s in played if s["rating"]), key=lambda s: s["rating"], default=None),
    }
    recent = engine.recent(c["id"])
    nf = league.next_fixture(c)
    nxt = None
    if nf:
        h, a = game.club_by_id(nf["home"]), game.club_by_id(nf["away"])
        nxt = {"home": club_brief(h), "away": club_brief(a), "week": nf["week"], "when": finance.when(nf["week"], 6)[:-4],
               "odds": odds.match_odds(h, a), "derby": identity.is_derby(h, a)}
        opp = a if h["id"] == c["id"] else h
        ot = tactics.active(opp)
        pos = next((t["pos"] for t in table if t["id"] == opp["id"]), None)
        scorers = [(matchday.season_stats(seed, s["player"], season) or {}).get("goals", 0) for s in
                   game.run("SELECT player FROM signed WHERE club = ?", (opp["id"],))]
        nxt["talk"] = c["talk"] if c["talk_week"] == nf["week"] else None
        nxt["talks"] = matchday.TALKS
        meetings = game.run("""SELECT id, week, home, home_goals, away_goals FROM match WHERE (home = ? AND away = ?)
                               OR (home = ? AND away = ?) ORDER BY id DESC""", (c["id"], opp["id"], opp["id"], c["id"]))
        res = ["W" if (m["home_goals"] - m["away_goals"]) * (1 if m["home"] == c["id"] else -1) > 0 else
               "L" if m["home_goals"] != m["away_goals"] else "D" for m in meetings]
        nxt["h2h"] = {"w": res.count("W"), "d": res.count("D"), "l": res.count("L"),
                      "last": [{"id": m["id"], "score": f"{m['home_goals']}-{m['away_goals']}", "home": m["home"] == c["id"], "r": r}
                               for m, r in list(zip(meetings, res))[:3]]}
        nxt["opponent"] = {"name": opp["name"], "id": opp["id"], "formation": ot["formation"], "mentality": ot["instructions"]["mentality"],
                           "pressing": ot["instructions"]["pressing"], "strength": odds.strength(opp), "mine": odds.strength(c),
                           "form": matchday.form(opp), "position": pos, "goals": sum(scorers)}
    s = finance.summary(c)
    return {
        "club": {**club_brief(c), "trail": trail, "district": c["district"], "members": c["members"], "reputation": c["reputation"],
                 "balance": c["balance"], "wage_budget": c["wage_budget"], "transfer_budget": c["transfer_budget"],
                 "form": matchday.form(c), "capacity": matchday.capacity(c)},
        "league": {"name": lg["name"], "id": lg["id"], "tier": lg["tier"]} if lg else None, "position": mine, "table": table,
        "recent": [dict(m) for m in recent[:5]], "next": nxt, "squad": stats, "leaders": leaders,
        "coming": schedule.events(c, 3)[:8], "news": social.news(seed)[:6], "notes": [dict(n) for n in finance.notifications(c["id"], 8)],
        "checklist": [{"text": t, "done": d, "link": l} for t, d, l in web.checklist(c)],
        "gains": training_gains(c, squad), "week": c["week"],
        "objective": c["objective"], "objectives": {k: v[0] for k, v in season_mod.OBJECTIVES.items()},
        "on_track": (season_mod.OBJECTIVES[c["objective"]][1](mine["pos"], len(table)) if c["objective"] in season_mod.OBJECTIVES and mine else None),
        "money": {"balance": c["balance"], "wages": game.wage_bill(c), "wage_budget": c["wage_budget"],
                  "season_profit": s.get("season_profit", 0), "owner_cash": s["owner"]["cash"] if s.get("owner") else 0},
        "managers": [{"name": m["name"], "username": m["username"], "ready": bool(m["ready"]), "me": m["id"] == c["id"]}
                     for m in tick.managers(seed)],
        "time_left": tick.time_left(seed), "cup": bool(cups.club_cup(c)),
    }


def training_gains(c, squad: list[dict]) -> list[dict]:
    """Who changed in last week's training: the two latest weekly snapshots of each of your players."""
    out = []
    for p in squad:
        rows = game.run("SELECT overall, attrs FROM player_history WHERE seed = ? AND player = ? ORDER BY week DESC LIMIT 2",
                        (c["seed"], p["id"]))
        if len(rows) < 2:
            continue
        now, before = json.loads(rows[0]["attrs"]), json.loads(rows[1]["attrs"])
        changes = {a: now[a] - before.get(a, now[a]) for a in now if now[a] != before.get(a, now[a])}
        if changes:
            out.append({"id": p["id"], "name": p["name"], "position": p["position"], "overall": rows[0]["overall"],
                        "delta": rows[0]["overall"] - rows[1]["overall"], "changes": changes})
    return sorted(out, key=lambda x: -sum(x["changes"].values()))


GROUP_OF = {"GK": ("GK",), "DF": ("CB", "FB", "WB"), "MF": ("DM", "CM", "WM", "AM"), "FW": ("ST", "W")}


def lineup_spots(side: dict) -> list[dict]:
    """Place a side's starting players on its formation (by position group; the stored match keeps no slots)."""
    slots = list(tactics.FORMATIONS.get(side.get("formation") or "4-4-2", tactics.FORMATIONS["4-4-2"]))
    starters = [p for p in side["players"] if p["started"]]
    out, free = [], slots[:]
    for want in ("GK", "FW", "DF", "MF"):  # keepers first, then the rarest groups
        for p in [x for x in starters if x["position"] == want]:
            pick = next((s for s in free if s[1] in GROUP_OF[want]), None) or (free[0] if free else None)
            if pick is None:
                break
            free.remove(pick)
            out.append({"id": p["id"], "name": p["name"], "foot": p.get("foot"), "key": pick[0], "group": pick[1], "x": pick[2], "y": pick[3]})
    out.sort(key=lambda s: [k[0] for k in slots].index(s["key"]))
    for i, s in enumerate(out, 1):
        s["num"] = i
    return out


@router.get("/match/{mid}")
def match(mid: int):
    m = engine.load(mid)
    if not m:
        raise HTTPException(404, "No such match.")
    d = m["data"]
    for side in (d["home"], d["away"]):  # stored matches predate foot; it never changes, so look it up
        side["players"] = [{**p, "foot": players.foot(m["seed"], p["id"])} for p in side["players"]]
    home, away = game.club_by_id(m["home"]), game.club_by_id(m["away"])
    scores, table = [], []
    fx = game.run("SELECT league, season FROM fixture WHERE id = ?", (m["fixture"],)) if m.get("fixture") else []
    if fx:  # the rest of the round, and where everyone stands now
        scores = [{"id": f["match"], "home": f["hn"], "away": f["an"], "hg": f["home_goals"], "ag": f["away_goals"]} for f in game.run(
            """SELECT f.*, h.name AS hn, a.name AS an FROM fixture f JOIN club h ON h.id = f.home JOIN club a ON a.id = f.away
               WHERE f.league = ? AND f.week = ? AND f.id != ? ORDER BY f.id""", (fx[0]["league"], m["week"], m["fixture"]))]
        table = [{"pos": t["pos"], "id": t["club"]["id"], "name": t["club"]["name"], "p": t["p"], "gd": t["gd"], "pts": t["pts"]}
                 for t in league.table(fx[0]["league"], fx[0]["season"])]
    return {"id": mid, "scores": scores, "table": table, "seed": m["seed"], "week": m["week"], "kind": m["kind"], "when": finance.when(m["week"], 6)[:-4],
            "home": {**club_brief(home), **{k: d["home"][k] for k in ("goals", "stats", "players", "formation")},
                     "spots": lineup_spots(d["home"])},
            "away": {**club_brief(away), **{k: d["away"][k] for k in ("goals", "stats", "players", "formation")},
                     "spots": lineup_spots(d["away"])},
            "events": d["events"], "motm": d.get("motm"), "weather": d.get("weather"), "minutes": d.get("minutes") or 90,
            "attendance": d.get("attendance"), "derby": d.get("derby", False), "forfeit": d.get("forfeit", False)}


@router.get("/tactics")
def tactics_data(request: Request, t: int | None = None):
    """The tactics screen: every saved tactic, the one being edited, the squad as the manager knows it (exactly) and
    the rules the browser needs to rate players in roles as they're dragged about."""
    web = _web()
    c = web.my_club(request, need="manager")
    if not c:
        raise HTTPException(403, "Only the manager picks the team.")
    all_t = tactics.tactics(c)
    cur = next((x for x in all_t if x["id"] == t), None) or tactics.active(c)
    a = tactics.assessment(c, cur)
    squad = [{"id": p["id"], "name": p["name"], "position": p["position"], "age": p["age"], "overall": p["overall"],
              "attrs": p["attrs"], "foot": p["foot"], "fitness": p.get("fitness"), "morale": p.get("morale"), "injury": p.get("injury"),
              "injury_weeks": p.get("injury_weeks") or 0, "banned": p.get("banned") or 0} for p in game.squad(c)]
    return {"tactics": [{"id": x["id"], "name": x["name"], "active": bool(x["active"]), "formation": x["formation"],
                         "familiarity": x["familiarity"]} for x in all_t],
            "t": {k: cur[k] for k in ("id", "name", "formation", "familiarity", "roles", "lineup", "bench", "instructions", "setpieces")}
            | {"active": bool(cur["active"])},
            "notes": a["notes"], "assistant": a["assistant"], "strength": a["strength"], "effective": a["effective"],
            "squad": squad, "formations": tactics.FORMATIONS,
            "roles": {g: {r: {"label": v[0], "duties": v[1], "weights": v[2]} for r, v in rs.items()} for g, rs in tactics.ROLES.items()},
            "natural": {k: sorted(v) for k, v in tactics.NATURAL.items()}, "decent": {k: sorted(v) for k, v in tactics.DECENT.items()},
            "instructions": tactics.INSTRUCTIONS, "marking": tactics.MARKING, "bench": tactics.BENCH,
            "keeps": tactics.NEW_FORMATION_KEEPS}


@router.get("/scouting")
def scouting(request: Request):
    """The scouting screen: everyone the scouts have seen (estimate ranges only) plus the manager's own squad (exact),
    with what the squad planner needs to try them in the main tactic."""
    web = _web()
    c = web.my_club(request, need="manager")
    if not c:
        raise HTTPException(403, "Only the manager scouts.")
    reports = [p for p in game.reports(c) if not p["mine"]]
    squad = game.squad(c)
    data = tactics.planner(c, squad, reports)
    extra = {p["id"]: {"foot": p["foot"], "district": p["district"], "looks": p["looks"], "pot": list(p["est_potential"])}
             for p in reports + squad}
    clubs = {r["player"]: r for r in game.run("""SELECT s.player, s.club, s.listed, s.type, k.name FROM signed s JOIN club k ON k.id = s.club
                                                 WHERE s.seed = ?""", (c["seed"],))}
    for p in data["players"]:
        p.update(extra[p["id"]])
        k = clubs.get(p["id"])  # who holds his registration, if anyone: a free agent can simply be offered a contract
        p["club"] = {"id": k["club"], "name": k["name"], "listed": bool(k["listed"]), "type": k["type"]} if k and not p["mine"] else None
    names = {d: gen.region(c["seed"], d).name for d in {p["district"] for p in data["players"]}}
    for p in data["players"]:
        p["district_name"] = names[p["district"]]
    saved = game.run("SELECT data, week FROM planner_save WHERE club = ?", (c["id"],))
    data.update(seed=c["seed"], home=c["district"], xi_now=tactics.assessment(c, tactics.active(c))["strength"],
                scout_days=c["scout_days"], saved={**json.loads(saved[0]["data"]), "week": saved[0]["week"]} if saved else None)
    return data


@router.get("/search")
def search(request: Request, q: str = ""):
    """The top bar's search: clubs and managers in your world, and the players you know (your own and scouted)."""
    web = _web()
    q = " ".join(q.split())[:40]
    if len(q) < 2:
        return {"clubs": [], "players": [], "managers": []}
    person = web.me(request)
    c = game.club(person["token"]) if person else None
    seed = c["seed"] if c else web.DEFAULT_SEED
    like = f"%{q}%"
    clubs = [{"id": k["id"], "name": k["name"], "ai": bool(k["ai"])} for k in game.run(
        "SELECT id, name, ai FROM club WHERE seed = ? AND dormant = 0 AND name LIKE ? ORDER BY ai, name LIMIT 8", (seed, like))]
    managers = [{"username": m["username"], "club": m["name"]} for m in game.run(
        """SELECT p.username, c.name FROM person p JOIN club c ON c.owner = p.id WHERE c.seed = ? AND p.username LIKE ?
           ORDER BY p.username LIMIT 5""", (seed, like))]
    found = []
    if c:
        known = game.run("SELECT player FROM seen WHERE club = ? UNION SELECT player FROM signed WHERE club = ?", (c["id"], c["id"]))
        mine = {r["player"] for r in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],))}
        for r in known:
            p = players.true_player(seed, r["player"])
            if q.lower() in p["name"].lower():
                found.append({"id": p["id"], "name": p["name"], "position": p["position"], "age": p["age"], "mine": p["id"] in mine})
                if len(found) >= 10:
                    break
    return {"seed": seed, "clubs": clubs, "players": found, "managers": managers}


@router.post("/planner")
def save_planner(request: Request, data: str = Form("")):
    """Keep the squad planner's XI (formation, a role per position, who plays where) for next time."""
    web = _web()
    c = web.my_club(request, need="manager")
    if not c:
        raise HTTPException(403, "Only the manager plans the team.")
    try:
        d = json.loads(data)
        formation, roles, lineup = d["formation"], d["roles"], d["lineup"]
        slots = {k: g for k, g, _, _ in tactics.FORMATIONS[formation]}
        assert isinstance(roles, dict) and isinstance(lineup, dict) and len(data) < 20000
        assert all(k in slots and r in tactics.ROLES[slots[k]] for k, r in roles.items())
        known = {r["player"] for r in game.run("SELECT player FROM seen WHERE club = ? UNION SELECT player FROM signed WHERE club = ?",
                                                (c["id"], c["id"]))}
        assert all(k in slots and pid in known for k, pid in lineup.items()) and len(set(lineup.values())) == len(lineup)
    except (ValueError, KeyError, TypeError, AssertionError):
        raise HTTPException(400, "That plan doesn't fit the club.")
    game.run("INSERT OR REPLACE INTO planner_save (club, data, week) VALUES (?,?,?)",
             (c["id"], json.dumps({"formation": formation, "roles": roles, "lineup": lineup}), c["week"]))
    return {"ok": True}


@router.post("/planner/apply")
def apply_planner(request: Request, data: str = Form("")):
    """Make the planner's XI the club's main tactic: its formation, roles and players. Instructions, set pieces and
    the rest of the bench stay as they were; duties stay where the role is unchanged. Every player must be yours."""
    web = _web()
    c = web.my_club(request, need="manager")
    if not c:
        raise HTTPException(403, "Only the manager picks the team.")
    t = tactics.active(c)
    try:
        d = json.loads(data)
        formation, roles, lineup = d["formation"], d["roles"], d["lineup"]
        slots = tactics.FORMATIONS[formation]
        if not isinstance(roles, dict) or not isinstance(lineup, dict) or not all(isinstance(v, str) for v in lineup.values()):
            raise TypeError("roles and lineup must be maps")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "That plan doesn't fit the club.")
    form = {"name": t["name"], "formation": formation, "marking": t["setpieces"].get("marking") or "zonal",
            **t["instructions"], **{k: v or "" for k, v in t["setpieces"].items() if k != "marking"}}
    for key, group, _, _ in slots:
        role = roles.get(key) if roles.get(key) in tactics.ROLES[group] else next(iter(tactics.ROLES[group]))
        old = t["roles"].get(key) if formation == t["formation"] else None
        duty = old[1] if old and old[0] == role else tactics.ROLES[group][role][1][0]
        form.update({f"role_{key}": role, f"duty_{key}": duty, f"player_{key}": lineup.get(key, "")})
    picked = set(lineup.values())
    for i, pid in enumerate([b for b in t["bench"] if b not in picked][:tactics.BENCH]):
        form[f"bench_{i}"] = pid
    try:
        tactics.save(c, t["id"], form)  # checks every player is the club's own
    except game.GameError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "tactic": t["name"]}


@router.get("/squad")
def squad_data(request: Request):
    """The squad screen: your players exactly as they are, with contracts, condition and this season's numbers, plus
    the role rules the browser rates them with (same shape as the scouting screen's players)."""
    web = _web()
    c = web.my_club(request, need="manager")
    if not c:
        raise HTTPException(403, "Only the manager runs the squad.")
    from world import staff
    squad = game.squad(c)
    data = tactics.planner(c, squad, [])
    season = finance.season_of(c["week"])
    by = {p["id"]: p for p in squad}
    names = {d: gen.region(c["seed"], d).name for d in {p["district"] for p in squad}}
    for p in data["players"]:
        q = by[p["id"]]
        s = matchday.season_stats(c["seed"], q["id"], season) or {}
        p.update(foot=q["foot"], district=q["district"], district_name=names[q["district"]], looks=0, pot=list(q["est_potential"]),
                 contract=q["contract"]["type"], wage=q["wage"], ends=q["contract"]["end_week"], ends_when=finance.when(q["contract"]["end_week"], 1)[:-4],
                 morale=q.get("morale"), happiness=q.get("happiness"), fitness=q.get("fitness"), injury=q.get("injury"),
                 injury_weeks=q.get("injury_weeks") or 0, banned=q.get("banned") or 0,
                 apps=s.get("apps", 0), goals=s.get("goals", 0), rating=s.get("rating"))
    data.update(seed=c["seed"], week=c["week"], squad_max=game.SQUAD_MAX, wage_bill=game.wage_bill(c), wage_budget=c["wage_budget"],
                scout_days=c["scout_days"], scout_days_max=game.SCOUT_DAYS, staff_count=len(staff.team(c)), staff_limit=staff.limit(c))
    return data
