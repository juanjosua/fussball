import json
import math
import os
import re
from datetime import datetime
from pathlib import Path

from markupsafe import Markup
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from world import season as season_mod
from world import academy, accounts, bank, cups, identity, odds, schedule, social, engine, estate, facilities, finance, game, gen, league, market, matchday, players, sponsors, staff, tactics, tick, training, transfers

DEFAULT_SEED = os.environ.get("FUSSBALL_SEED", "fussball")
DEV = os.environ.get("FUSSBALL_DEV") == "1"  # local development: a button to run the daily tick now
COOKIE = "club"  # the pre-account browser cookie: only read when signing up, to claim that browser's club
SESSION = "session"
app = FastAPI(title="Fussball")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["num"] = lambda n: f"{n:,}"


def money(cents: int | float, sign: bool = False) -> str:
    """F$ with thousands separators; cents only when there are any."""
    v = abs(cents) / 100
    body = f"{v:,.2f}" if round(cents) % 100 else f"{v:,.0f}"
    pre = "−" if cents < 0 else "+" if sign and cents > 0 else ""
    return f"{pre}{game.CURRENCY} {body}"


templates.env.filters["money"] = money
templates.env.globals.update(categories=finance.CATEGORIES, when=finance.when, days=finance.DAYS)


def num(value) -> int:
    """A whole number typed (or tampered with) in a form; bad input is the player's mistake, not a crash."""
    try:
        return int(str(value).strip() or 0)
    except ValueError:
        raise game.GameError("Enter a whole number.")


def cents(value: str) -> int:
    """F$ typed in a form -> cents."""
    try:
        v = float(str(value).replace(",", "").strip())
    except ValueError:
        raise game.GameError("Enter an amount in F$.")
    if not math.isfinite(v) or abs(v) > 1e12:
        raise game.GameError("Enter a sensible amount.")
    return round(v * 100)


def check_seed(seed: str) -> None:
    if not re.fullmatch(r"[\w-]{1,40}", seed):
        raise HTTPException(400, "Seed: letters, digits, - and _ only, max 40.")


def place(seed: str, rid: str) -> gen.Region:
    check_seed(seed)
    try:
        return gen.region(seed, rid)
    except KeyError:
        raise HTTPException(404, "No such place in this world.")


def me(request: Request):
    """The logged-in account, or None."""
    return accounts.person_for_session(request.cookies.get(SESSION))


def token(request: Request) -> str | None:
    p = me(request)
    return p["token"] if p else None


def secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def logged_in(resp, session_token: str, request: Request):
    resp.set_cookie(SESSION, session_token, max_age=accounts.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                    secure=secure(request))
    return resp


def safe_next(nxt: str | None) -> str:
    return nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else "/club"


def surname_first(name: str) -> str:
    """'Erik Pranowo' -> 'Pranowo, Erik': lists read by surname, the way the pitch labels players."""
    parts = (name or "").split()
    return name if len(parts) < 2 else f"{parts[-1]}, {' '.join(parts[:-1])}"


templates.env.filters["sur"] = surname_first


def radar_svg(attrs: dict) -> Markup:
    """A player's attributes as a spider chart: one gold shape when they're known exactly (numbers), or for scout
    estimates ((low, high) pairs) a dashed line at the middle with a shaded band from low to high."""
    names = list(attrs)
    lo = {a: v[0] if isinstance(v, (list, tuple)) else v for a, v in attrs.items()}
    hi = {a: v[1] if isinstance(v, (list, tuple)) else v for a, v in attrs.items()}
    r = 95

    def pt(i, v):
        ang = -math.pi / 2 + i * 2 * math.pi / len(names)
        return math.cos(ang) * r * v / 100, math.sin(ang) * r * v / 100

    def poly(vals):
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in (pt(i, v) for i, v in enumerate(vals)))
    exact = lo == hi
    mid = [(lo[a] + hi[a]) / 2 for a in names]
    out = ['<svg viewBox="-165 -122 330 244" class="radar-svg" role="img" aria-label="Attribute radar">']
    out += [f'<polygon points="{poly([v] * len(names))}" fill="none" stroke="#2f4a3a" stroke-width="{1 if v == 100 else 0.6}"/>'
            for v in (20, 40, 60, 80, 100)]
    for i, a in enumerate(names):
        ex, ey = pt(i, 100)
        lx, ly = pt(i, 116)
        anchor = "middle" if abs(lx) < 5 else "start" if lx > 0 else "end"
        out.append(f'<line x1="0" y1="0" x2="{ex:.1f}" y2="{ey:.1f}" stroke="#2f4a3a" stroke-width="0.6"/>'
                   f'<text x="{lx:.1f}" y="{ly + 3:.1f}" text-anchor="{anchor}" font-size="9" fill="#cfdcd3">{a.capitalize()} {round(mid[i])}</text>')
    if not exact:
        ring = lambda vals: "M" + " L".join(poly(vals).split(" ")) + " Z"
        out.append(f'<path d="{ring([hi[a] for a in names])} {ring([lo[a] for a in names])}" fill="#efb226" fill-opacity="0.18" fill-rule="evenodd"/>')
    out.append(f'<polygon points="{poly(mid)}" fill="#efb226" fill-opacity="{0.2 if exact else 0}" stroke="#efb226" '
               + ("" if exact else 'stroke-dasharray="5 3" ') + 'stroke-width="2" stroke-linejoin="round"/></svg>')
    return Markup("".join(out))


templates.env.globals["radar_svg"] = radar_svg
templates.env.globals["current_user"] = lambda request: me(request)


def unread_for(request: Request) -> int:
    c = game.club(token(request))
    return finance.unread(c["id"]) if c else 0


templates.env.globals["unread"] = unread_for
templates.env.globals["crest"] = identity.crest


def my_club(request: Request, seed: str | None = None, need: str | None = None):
    """The browser's club; with a seed, only if it plays in that world; with need, only if this browser holds
    that role ('owner' or 'manager')."""
    c = game.club(token(request))
    if not c or (seed is not None and c["seed"] != seed):
        return None
    if need and need not in game.roles(c, token(request)):
        return None
    return c


def region_page(request: Request, seed: str, rid: str, error: str | None = None, found_now: int | None = None):
    reg = place(seed, rid)
    club = game.club(token(request))
    ctx = {"seed": seed, "r": reg, "trail": gen.ancestors(seed, rid), "kids": gen.children(seed, rid),
           "club": club, "error": error, "found_now": found_now, "clubs": [], "reports": [], "scouted": {}}
    kids = ctx["kids"]
    if club and club["seed"] == seed and kids and kids[0].level == "district":  # a city: how far scouting has got in each
        seen = {r["district"]: r["n"] for r in game.run("SELECT district, COUNT(*) AS n FROM seen WHERE club = ? GROUP BY district",
                                                         (club["id"],))}
        ctx["scouted"] = {k.id: (seen.get(k.id, 0), len(gen.footballers(seed, k.id))) for k in kids}
    if reg.level == "district":
        here = club if club and club["seed"] == seed else None
        ctx.update(leagues=league.leagues_in(seed, rid), clubs=gen.club_names(seed, rid), players_total=len(gen.footballers(seed, rid)),
                   scoutable=bool(here and game.can_scout(here, rid)),
                   scouts=staff.available_here(here, rid) if here else [],
                   reports=game.reports(here, rid) if here else [])
    return templates.TemplateResponse(request, "region.html", ctx, status_code=400 if error else 200)


@app.get("/w/{seed}/league/{lid}")
def league_page(request: Request, seed: str, lid: int, season: int | None = None):
    check_seed(seed)
    try:
        lg = league.league_by_id(lid)
    except game.GameError:
        raise HTTPException(404, "No such league.")
    if lg["seed"] != seed:
        raise HTTPException(404, "No such league.")
    current = finance.season_of(tick.world_week(seed))
    season = season or current
    area_id = lg["area"]
    outcomes = {r["club"]: r["outcome"] for r in game.run("SELECT club, outcome FROM season_result WHERE league = ? AND season = ?",
                                                           (lid, season))}
    promoted = {r["club"] for r in game.run("""SELECT p.club FROM promoted p WHERE p.season = ? AND p.club IN
                                               (SELECT club FROM league_club WHERE league = ? AND season = ?)""", (season, lid, season))}
    ties = game.run("""SELECT t.*, h.name AS home_name, a.name AS away_name FROM tie t JOIN club h ON h.id = t.home
                       JOIN club a ON a.id = t.away WHERE t.target = ? AND t.season = ? ORDER BY t.round, t.id""", (lid, season))
    area_reg = gen.region(seed, area_id) if area_id != "w" else gen.region(seed, "w")
    return templates.TemplateResponse(request, "league.html", {
        "seed": seed, "r": area_reg, "trail": gen.ancestors(seed, area_id) + [area_reg],
        "club": game.club(token(request)), "lg": lg, "season": season, "current": current, "outcomes": outcomes,
        "promoted": promoted, "ties": ties, "table": league.table(lid, season), "fixtures": league.fixtures(lid, season),
        "forms": {t["club"]["id"]: matchday.form(t["club"])[::-1] for t in league.table(lid, season)} if season == current else {},
        "leaders": league.leaders(lid, season), "awards": season_mod.season_awards(lid, season),
        "power": odds.power(lid, season) if season == current else [], "error": None})


@app.get("/w/{seed}/match/{mid}")
def match_page(request: Request, seed: str, mid: int):
    check_seed(seed)
    m = engine.load(mid)
    if not m or m["seed"] != seed:
        raise HTTPException(404, "No such match.")
    home = game.club_by_id(m["home"])
    return templates.TemplateResponse(request, "match.html", {
        "seed": seed, "r": gen.region(seed, home["district"]), "trail": gen.ancestors(seed, home["district"])
        + [gen.region(seed, home["district"])], "club": game.club(token(request)), "m": m, "d": m["data"], "error": None})


@app.post("/club/test-match")
def test_match(request: Request):
    """Development only: play a friendly against the next league opponent (or any league club) right now."""
    if not DEV:
        raise HTTPException(404)
    c = my_club(request)
    if not c:
        return no_club()
    nf = league.next_fixture(c)
    lg = league.club_league(c)
    if nf:
        other = game.club_by_id(nf["away"] if nf["home"] == c["id"] else nf["home"])
    elif lg:
        other = next(k for k in league.members(lg["id"], finance.season_of(c["week"])) if k["id"] != c["id"])
    else:
        return overview(request, error="The club needs a league before it can find a friendly.")
    mid = engine.save(c["seed"], c["week"], "friendly", engine.simulate(c, other, f"test:{c['id']}:{datetime.now().timestamp()}"))
    return RedirectResponse(f"/w/{c['seed']}/match/{mid}", status_code=303)


def news_page(request: Request, seed: str, error: str | None = None):
    check_seed(seed)
    return templates.TemplateResponse(request, "news.html", {
        "seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": game.club(token(request)), "me": me(request),
        "news": social.news(seed), "chat": social.messages(seed), "error": error}, status_code=400 if error else 200)


@app.get("/w/{seed}/news")
def news(request: Request, seed: str):
    return news_page(request, seed)


@app.post("/w/{seed}/chat")
def chat_post(request: Request, seed: str, text: str = Form("")):
    check_seed(seed)
    p = me(request)
    if not p:
        return RedirectResponse(f"/login?next=/w/{seed}/news", status_code=303)
    try:
        social.post(seed, p, text)
    except game.GameError as e:
        return news_page(request, seed, error=str(e))
    return RedirectResponse(f"/w/{seed}/news", status_code=303)


@app.post("/w/{seed}/chat/delete")
def chat_delete(request: Request, seed: str, id: int = Form(0)):
    p = me(request)
    if not p or not p["is_admin"]:
        raise HTTPException(404)
    social.delete(id)
    return RedirectResponse(f"/w/{seed}/news", status_code=303)


@app.get("/w/{seed}/map")
def map_page(request: Request, seed: str):
    check_seed(seed)
    season = finance.season_of(tick.world_week(seed))
    rows = game.run("""SELECT DISTINCT c.*, l.name AS league FROM club c LEFT JOIN league_club m ON m.club = c.id AND m.season = ?
                       LEFT JOIN league l ON l.id = m.league WHERE c.seed = ? AND c.dormant = 0
                       AND ((c.ai = 0 AND c.owner IS NOT NULL) OR m.club IS NOT NULL)""", (season, seed))
    clubs, seen_ids = [], set()
    for k in rows:
        if k["id"] in seen_ids:
            continue
        seen_ids.add(k["id"])
        d = gen.region(seed, k["district"])
        if d.lat is None:
            continue
        clubs.append({"name": k["name"], "lat": d.lat, "lon": d.lon, "human": not k["ai"], "league": k["league"],
                      "district": d.name, "url": f"/w/{seed}/club/{k['id']}"})
    mine = game.club(token(request))
    focus = None
    if mine and mine["seed"] == seed:
        d = gen.region(seed, mine["district"])
        focus = [d.lat, d.lon] if d.lat is not None else None
    return templates.TemplateResponse(request, "map.html", {"seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": mine,
                                                            "clubs": clubs, "focus": focus, "error": None})


@app.get("/w/{seed}/transfer-list")
def transfer_list_page(request: Request, seed: str, pos: str = "", error: str | None = None, note: str | None = None):
    check_seed(seed)
    c = game.club(token(request))
    rows = transfers.transfer_list(seed, pos or None)
    seen = {r["player"] for r in game.run("SELECT player FROM seen WHERE club = ?", (c["id"],))} if c else set()
    return templates.TemplateResponse(request, "transfer_list.html", {
        "seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": c, "rows": rows, "seen": seen, "pos": pos,
        "district_name": lambda d: gen.region(seed, d).name, "error": error, "note": note,
        "window": transfers.window_open(c["week"]) if c else False}, status_code=400 if error else 200)


@app.post("/w/{seed}/p/{pid}/scout-player")
def scout_one(request: Request, seed: str, pid: str):
    c = my_club(request, seed, need="manager")
    if not c:
        return RedirectResponse(f"/login?next=/w/{seed}/transfer-list", status_code=303)
    try:
        game.scout_player(c, pid)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e)) if game.signed_by(seed, pid) else transfer_list_page(request, seed, error=str(e))
    return RedirectResponse(f"/w/{seed}/p/{pid}", status_code=303)


@app.get("/w/{seed}/cup/{cup_id}")
def cup_page(request: Request, seed: str, cup_id: int):
    check_seed(seed)
    rows = game.run("SELECT * FROM cup WHERE id = ? AND seed = ?", (cup_id, seed))
    if not rows:
        raise HTTPException(404, "No such cup.")
    u = rows[0]
    return templates.TemplateResponse(request, "cup.html", {
        "seed": seed, "r": gen.region(seed, u["city"]), "trail": gen.ancestors(seed, u["city"]) + [gen.region(seed, u["city"])],
        "club": game.club(token(request)), "u": u, "ties": cups.ties(cup_id),
        "winner": game.club_by_id(u["winner"]) if u["winner"] else None, "error": None})


@app.post("/club/colours")
def club_colours(request: Request, main: str = Form(""), second: str = Form(""), shape: str = Form("shield")):
    c = my_club(request, need="owner")
    if not c:
        return no_club()
    try:
        identity.set_colours(c, main, second, shape)
    except game.GameError as e:
        return overview(request, error=str(e))
    return RedirectResponse("/club", status_code=303)


@app.get("/u/{username}")
def manager_profile(request: Request, username: str):
    p = accounts.by_username(username)
    if not p:
        raise HTTPException(404, "No such manager.")
    spells = game.run("""SELECT t.*, c.name, c.seed, c.ai FROM tenure t JOIN club c ON c.id = t.club WHERE t.person = ?
                         ORDER BY t.start DESC, t.id DESC""", (p["id"],))
    career = []
    for t in spells:
        seasons = game.run("""SELECT s.*, l.name AS league_name FROM season_result s JOIN league l ON l.id = s.league
                              WHERE s.club = ? AND s.season BETWEEN ? AND ? ORDER BY s.season""",
                           (t["club"], finance.season_of(t["start"]), finance.season_of(t["end"] or 10 ** 6)))
        cups_won = game.run("SELECT * FROM cup WHERE winner = ? AND season BETWEEN ? AND ?",
                            (t["club"], finance.season_of(t["start"]), finance.season_of(t["end"] or 10 ** 6)))
        career.append({"t": t, "seasons": seasons, "cups": cups_won})
    current = game.club(p["token"])
    seed = current["seed"] if current else DEFAULT_SEED
    return templates.TemplateResponse(request, "manager.html", {
        "seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": game.club(token(request)), "p": p, "current": current,
        "career": career, "error": None})


@app.get("/w/{seed}/rankings")
def rankings(request: Request, seed: str):
    check_seed(seed)
    clubs = game.run("""SELECT c.*, p.username FROM club c LEFT JOIN person p ON p.id = c.owner AND c.ai = 0
                        WHERE c.seed = ? AND c.dormant = 0 AND (c.ai = 0 AND c.owner IS NOT NULL OR c.id IN
                        (SELECT club FROM league_club WHERE season >= ?)) ORDER BY c.reputation DESC, c.name LIMIT 100""",
                     (seed, finance.season_of(tick.world_week(seed))))
    managers = []
    for p in game.run("SELECT * FROM person WHERE username IS NOT NULL"):
        clubs_led = [t["club"] for t in game.run("SELECT club FROM tenure WHERE person = ?", (p["id"],))]
        if not clubs_led:
            continue
        marks = ",".join("?" * len(clubs_led))
        titles = game.run(f"SELECT COUNT(*) FROM season_result WHERE outcome = 'champion' AND club IN ({marks})", clubs_led)[0][0]
        ups = game.run(f"SELECT COUNT(*) FROM promoted WHERE club IN ({marks})", clubs_led)[0][0]
        cups_n = game.run(f"SELECT COUNT(*) FROM cup WHERE winner IN ({marks})", clubs_led)[0][0]
        current = game.club(p["token"])
        managers.append({"username": p["username"], "titles": titles, "promotions": ups, "cups": cups_n,
                         "club": current, "score": 10 * titles + 8 * ups + 5 * cups_n + (current["reputation"] if current else 0)})
    managers.sort(key=lambda m: -m["score"])
    return templates.TemplateResponse(request, "rankings.html", {
        "seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": game.club(token(request)), "clubs": clubs,
        "managers": managers, "error": None})


@app.post("/club/friendly")
def friendly(request: Request, other: int = Form(0), venue: str = Form("home")):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    try:
        cups.arrange_friendly(c, other, venue == "home")
    except game.GameError as e:
        return overview(request, error=str(e))
    return RedirectResponse("/club", status_code=303)


def club_records(seed: str, cid: int) -> dict:
    """A club's records from its competitive matches and player seasons."""
    ms = game.run("""SELECT id, week, home, away, home_goals, away_goals,
                     CASE WHEN home = ? THEN home_goals - away_goals ELSE away_goals - home_goals END AS margin
                     FROM match WHERE (home = ? OR away = ?) AND kind != 'friendly'""", (cid, cid, cid))
    names = lambda m: (game.club_by_id(m["home"])["name"], game.club_by_id(m["away"])["name"])
    pick = lambda key, rev: (lambda m: {"id": m["id"], "week": m["week"], "teams": names(m), "score": f"{m['home_goals']}-{m['away_goals']}"} if m else None)(
        max(ms, key=key) if ms and rev else min(ms, key=key) if ms else None)
    win, loss = pick(lambda m: m["margin"], True), pick(lambda m: m["margin"], False)
    tops = lambda col: [{"id": r["player"], "name": players.true_player(seed, r["player"])["name"], "n": r["n"]} for r in game.run(
        f"SELECT player, SUM({col}) AS n FROM player_season WHERE seed = ? AND club = ? GROUP BY player HAVING n > 0 ORDER BY n DESC LIMIT 3",
        (seed, cid))]
    best = game.run("SELECT MIN(position) AS p FROM season_result WHERE club = ?", (cid,))[0]["p"]
    return {"played": len(ms), "won": sum(m["margin"] > 0 for m in ms), "drawn": sum(m["margin"] == 0 for m in ms),
            "lost": sum(m["margin"] < 0 for m in ms), "biggest_win": win if win and ms and max(m["margin"] for m in ms) > 0 else None,
            "worst_defeat": loss if loss and ms and min(m["margin"] for m in ms) < 0 else None,
            "scorers": tops("goals"), "apps": tops("apps"), "best_finish": best}


def club_compare(me, k) -> dict:
    """Your club next to another, on what can be known about both: league standing, results, form, the assistant's
    read of each side's strength, the squad, standing and the head to head."""
    def side(c):
        lg = league.club_league(c)
        season = finance.season_of(tick.world_week(c["seed"]))
        row = next((t for t in league.table(lg["id"], season) if t["club"]["id"] == c["id"]), None) if lg else None
        sq = [players.true_player(c["seed"], s["player"]) for s in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],))]
        t = tactics.active(c)
        return {"pos": row["pos"] if row else None, "league": lg["name"] if lg else "none", "pts": row["pts"] if row else 0,
                "p": row["p"] if row else 0, "gf": row["gf"] if row else 0, "ga": row["ga"] if row else 0,
                "form": matchday.form(c), "strength": odds.strength(c), "squad": len(sq),
                "age": round(sum(p["age"] for p in sq) / len(sq), 1) if sq else 0, "reputation": c["reputation"],
                "members": c["members"], "formation": t["formation"], "mentality": t["instructions"]["mentality"]}
    a, b = side(me), side(k)
    ms = game.run("""SELECT home, home_goals, away_goals FROM match WHERE (home = ? AND away = ?) OR (home = ? AND away = ?)""",
                  (me["id"], k["id"], k["id"], me["id"]))
    res = [("W" if (m["home_goals"] - m["away_goals"]) * (1 if m["home"] == me["id"] else -1) > 0 else
            "L" if m["home_goals"] != m["away_goals"] else "D") for m in ms]
    rows = [("League", a["league"], b["league"], None), ("Position", a["pos"] or "–", b["pos"] or "–", "low"),
            ("Points", a["pts"], b["pts"], "high"), ("Played", a["p"], b["p"], None), ("Goals for", a["gf"], b["gf"], "high"),
            ("Goals against", a["ga"], b["ga"], "low"), ("Team strength (assistant's read)", a["strength"], b["strength"], "high"),
            ("Squad size", a["squad"], b["squad"], None), ("Average age", a["age"], b["age"], None),
            ("Reputation", a["reputation"], b["reputation"], "high"), ("Members", a["members"], b["members"], "high"),
            ("Formation", a["formation"], b["formation"], None), ("Mentality", a["mentality"], b["mentality"], None)]
    out = []
    for label, x, y, better in rows:
        win = None
        if better and isinstance(x, (int, float)) and isinstance(y, (int, float)) and x != y:
            win = "a" if (x > y) == (better == "high") else "b"
        out.append({"label": label, "a": x, "b": y, "win": win})
    return {"rows": out, "form": (a["form"][::-1], b["form"][::-1]),
            "h2h": {"w": res.count("W"), "d": res.count("D"), "l": res.count("L")}}


@app.get("/w/{seed}/club/{cid}")
def club_profile(request: Request, seed: str, cid: int):
    check_seed(seed)
    rows = game.run("SELECT * FROM club WHERE id = ? AND seed = ?", (cid, seed))
    if not rows:
        raise HTTPException(404, "No such club.")
    k = rows[0]
    squad = [players.true_player(seed, s["player"]) for s in game.run("SELECT player FROM signed WHERE club = ?", (cid,))]
    squad.sort(key=lambda p: ("GK DF MF FW".index(p["position"]), p["name"]))
    return templates.TemplateResponse(request, "club_profile.html", {
        "seed": seed, "r": gen.region(seed, k["district"]), "trail": gen.ancestors(seed, k["district"]) + [gen.region(seed, k["district"])],
        "club": game.club(token(request)), "k": k, "squad": squad, "lg": league.club_league(k), "history": league.history(cid),
        "versus": club_compare(game.club(token(request)), k) if game.club(token(request)) and game.club(token(request))["id"] != k["id"]
        and game.club(token(request))["seed"] == seed else None,
        "records": club_records(seed, cid), "cups_won": cups.won_by(cid), "seen": {r["player"] for r in game.run("SELECT player FROM seen WHERE club = ?",
                                                                            ((game.club(token(request)) or {"id": -1})["id"],))},
        "error": None})


@app.get("/")
def home(seed: str | None = None):
    return RedirectResponse(f"/w/{seed.strip() or DEFAULT_SEED}" if seed else f"/w/{DEFAULT_SEED}")


@app.get("/w/{seed}")
@app.get("/w/{seed}/{rid}")
def show(request: Request, seed: str, rid: str = "w", found: int | None = None):
    return region_page(request, seed, rid, found_now=found)


@app.post("/w/{seed}/{rid}/found")
def found(request: Request, seed: str, rid: str, name: str = Form("")):
    place(seed, rid)
    if not me(request):
        return RedirectResponse(f"/signup?next=/w/{seed}/{rid}", status_code=303)
    if seed != DEFAULT_SEED and not me(request)["is_admin"]:
        return region_page(request, seed, rid, error=f"Clubs are founded in the main world, “{DEFAULT_SEED}”.")
    try:
        game.found_club(seed, rid, name, token(request))
    except game.GameError as e:
        return region_page(request, seed, rid, error=str(e))
    return RedirectResponse("/club", status_code=303)


# ---- accounts ----

def auth_page(request: Request, page: str, error: str | None = None, nxt: str | None = None):
    return templates.TemplateResponse(request, page, {"seed": DEFAULT_SEED, "r": gen.region(DEFAULT_SEED, "w"), "trail": [],
                                                      "club": None, "error": error, "next": safe_next(nxt)},
                                      status_code=400 if error else 200)


@app.get("/guide")
def guide(request: Request):
    c = game.club(token(request))
    seed = c["seed"] if c else DEFAULT_SEED
    return templates.TemplateResponse(request, "guide.html", {"seed": seed, "r": gen.region(seed, "w"), "trail": [], "club": c,
                                                              "error": None})


def checklist(c) -> list[tuple[str, bool, str]]:
    """Getting started: what a new club still has to do, with where to do it."""
    t = tactics.active(c)
    n = game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (c["id"],))[0][0]
    return [
        ("Put money into the club", c["balance"] > 0 or bool(finance.ledger(c, 1)), "/club/business"),
        ("Set the wage and transfer budgets", c["transfer_budget"] > 0, "/club/business"),
        ("Scout your district", bool(game.run("SELECT 1 FROM seen WHERE club = ? LIMIT 1", (c["id"],))), f"/w/{c['seed']}/{c['district']}"),
        ("Sign at least 11 players", n >= 11, "/club/team"),
        ("Pick your starting XI", len(t["lineup"]) >= 11, "/club/team/tactics"),
        ("Press ready when your week's work is done", False, "/club"),
    ]


@app.get("/signup")
def signup_page(request: Request, next: str | None = None):
    return auth_page(request, "signup.html", nxt=next)


@app.post("/signup")
def signup(request: Request, username: str = Form(""), password: str = Form(""), password2: str = Form(""),
           next: str = Form("/club")):
    if password != password2:
        return auth_page(request, "signup.html", "The two passwords don't match.", next)
    try:
        sess = accounts.signup(username, password, request.cookies.get(COOKIE))
    except game.GameError as e:
        return auth_page(request, "signup.html", str(e), next)
    resp = logged_in(RedirectResponse(safe_next(next), status_code=303), sess, request)
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/login")
def login_page(request: Request, next: str | None = None):
    return auth_page(request, "login.html", nxt=next)


@app.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""), next: str = Form("/club")):
    try:
        sess = accounts.login(username, password)
    except game.GameError as e:
        return auth_page(request, "login.html", str(e), next)
    return logged_in(RedirectResponse(safe_next(next), status_code=303), sess, request)


@app.post("/logout")
def logout(request: Request):
    accounts.end_session(request.cookies.get(SESSION))
    resp = RedirectResponse(f"/w/{DEFAULT_SEED}", status_code=303)
    resp.delete_cookie(SESSION)
    return resp


def account_view(request: Request, error: str | None = None, note: str | None = None):
    p = me(request)
    if not p:
        return RedirectResponse("/login?next=/account", status_code=303)
    c = game.club(p["token"])
    ctx = {"seed": c["seed"] if c else DEFAULT_SEED, "r": gen.region(c["seed"] if c else DEFAULT_SEED, c["district"] if c else "w"),
           "trail": [], "club": c, "error": error, "note": note, "p": p, "value": accounts.sale_value(c) if c else 0}
    return templates.TemplateResponse(request, "account.html", ctx, status_code=400 if error else 200)


@app.get("/account")
def account_page(request: Request):
    return account_view(request)


@app.post("/account/{action}")
async def account_action(request: Request, action: str):
    p = me(request)
    if not p:
        return RedirectResponse("/login?next=/account", status_code=303)
    f = await request.form()
    try:
        if action == "sell":
            price = accounts.sell(p)
            return account_view(request, note=f"Club sold for {money(price)}. You can found a new club with it." if price else
                                "The club never got going, so there was nothing to sell: it has been wound up. Found a new one whenever you like.")
        if action == "fresh":
            accounts.fresh_start(p)
            return account_view(request, note="A fresh start: found a new club whenever you like.")
        if action == "password":
            if f.get("new", "") != f.get("new2", ""):
                raise game.GameError("The two new passwords don't match.")
            accounts.change_password(p, f.get("old", ""), f.get("new", ""))
            return logged_in(RedirectResponse("/account", status_code=303), accounts.new_session(p["id"]), request)
        raise HTTPException(404)
    except game.GameError as e:
        return account_view(request, error=str(e))


# ---- admin ----

def admin_view(request: Request, error: str | None = None, note: str | None = None):
    p = me(request)
    if not p or not p["is_admin"]:
        raise HTTPException(404)
    ctx = {"seed": DEFAULT_SEED, "r": gen.region(DEFAULT_SEED, "w"), "trail": [], "club": game.club(p["token"]),
           "error": error, "note": note, **accounts.admin_overview(),
           "managers": {w["seed"]: tick.managers(w["seed"]) for w in game.run("SELECT seed FROM world")},
           "left": {w["seed"]: tick.time_left(w["seed"]) for w in game.run("SELECT seed FROM world")}}
    return templates.TemplateResponse(request, "admin.html", ctx, status_code=400 if error else 200)


@app.get("/admin")
def admin_page(request: Request):
    return admin_view(request)


@app.post("/admin/{action}")
async def admin_action(request: Request, action: str):
    p = me(request)
    if not p or not p["is_admin"]:
        raise HTTPException(404)
    f = await request.form()
    try:
        if action == "tick":
            r = tick.tick(f.get("seed", ""))
            return admin_view(request, note=f"World {r.get('seed')} moved on: {r}")
        if action == "assign":
            accounts.assign(num(f.get("club") or 0), f.get("username", ""))
        elif action == "ai":
            accounts.to_ai(num(f.get("club") or 0))
        elif action == "admin":
            accounts.make_admin(f.get("username", ""), f.get("on") == "1")
        elif action == "password":
            accounts.set_password(f.get("username", ""), f.get("password", ""))
        else:
            raise HTTPException(404)
    except (game.GameError, ValueError) as e:
        return admin_view(request, error=str(e))
    return admin_view(request, note="Done.")


@app.post("/club/objective")
def objective(request: Request, objective: str = Form("")):
    c = my_club(request, need="owner")
    if not c:
        return no_club()
    try:
        season_mod.set_objective(c, objective)
    except game.GameError as e:
        return overview(request, error=str(e))
    return RedirectResponse("/club", status_code=303)


@app.post("/club/team-talk")
def team_talk(request: Request, talk: str = Form("")):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    try:
        matchday.set_talk(c, talk)
    except game.GameError as e:
        return overview(request, error=str(e))
    return RedirectResponse("/club", status_code=303)


@app.post("/club/ready")
def ready(request: Request, on: int = Form(1)):
    c = my_club(request)
    if not c:
        return no_club()
    tick.set_ready(c["id"], bool(on))
    return RedirectResponse("/club", status_code=303)


@app.post("/w/{seed}/{rid}/scout")
def scout(request: Request, seed: str, rid: str, scout_id: int = Form(0), position: str = Form(""), max_age: int = Form(0)):
    place(seed, rid)
    c = my_club(request, seed, need="manager")
    if not c:
        return region_page(request, seed, rid, error="Only a club's manager can send scouts. Found a club first.")
    try:
        if position not in ("", "GK", "DF", "MF", "FW") or max_age not in (0, 19, 21, 23, 25, 28):
            raise game.GameError("Pick a position and age from the lists.")
        n = game.visit(c, rid, scout_id, position, max_age)
    except game.GameError as e:
        return region_page(request, seed, rid, error=str(e))
    return RedirectResponse(f"/w/{seed}/{rid}?found={n}", status_code=303)


def value_hint(c, pid: str) -> tuple[int, int]:
    """The scouts' read of a player's market value: wider when they know him less."""
    v = transfers.value(c["seed"], pid)
    looks = max(1, game.looks_at(c, pid))
    width = 0.8 / looks
    below = gen.rng(c["token"], pid, "value", looks).uniform(0, width)
    return game.round5(v * (1 - below)), game.round5(v * (1 - below + width))


def progress_of(seed: str, pid: str) -> dict | None:
    """His overall week by week at your club (from training's snapshots) and what changed since the first one."""
    rows = game.run("SELECT week, overall, attrs FROM player_history WHERE seed = ? AND player = ? ORDER BY week", (seed, pid))
    if len(rows) < 2:
        return None
    first, last = json.loads(rows[0]["attrs"]), json.loads(rows[-1]["attrs"])
    vals = [r["overall"] for r in rows]
    return {"points": market.spark(vals, 600, 80), "lo": min(vals), "hi": max(vals), "weeks": len(rows),
            "from": rows[0]["week"], "start": vals[0], "now": vals[-1],
            "changes": sorted(((a, last[a] - first[a]) for a in last if last[a] != first.get(a, last[a])), key=lambda x: -x[1])}


def player_page(request: Request, seed: str, pid: str, error: str | None = None, note: str | None = None):
    check_seed(seed)
    c = my_club(request, seed)
    owner = game.signed_by(seed, pid)
    mine = bool(c and owner and owner["club"] == c["id"])
    # unscouted players stay hidden, so ids can't be used to peek; your own players (academy, transfers) always show
    looks = game.MAX_LOOKS if mine else game.looks_at(c, pid) if c else 0
    if not looks and c and owner:  # a player at another club: what anyone can see, and a way to scout him
        base = players.true_player(seed, pid)
        holder = game.club_by_id(owner["club"])
        city = game.city_of(seed, base["district"])
        return templates.TemplateResponse(request, "player_public.html", {
            "seed": seed, "r": gen.region(seed, base["district"]), "trail": gen.ancestors(seed, base["district"]) + [gen.region(seed, base["district"])],
            "club": c, "p": base, "holder": holder, "listed": bool(owner["listed"]), "contract": owner["type"],
            "scouts": [s for s in staff.available_here(c, base["district"]) if s["days_left"] > 0], "city_name": gen.region(seed, city).name,
            "error": error, "note": note}, status_code=400 if error else 200)
    if not looks:
        raise HTTPException(404, "Your scouts haven't found this player.")
    raw = players.true_player(seed, pid)
    s = game.seen_row(c, pid)
    p = game.report(c, raw, game.MAX_LOOKS, 20, staff.potential_judge(c)) if mine else \
        game.report(c, raw, looks, s["judging_ability"], s["judging_potential"])
    refused = bool(game.run("SELECT 1 FROM refused WHERE club = ? AND player = ? AND week = ?", (c["id"], pid, c["week"])))
    return templates.TemplateResponse(request, "player.html", {
        "seed": seed, "p": p, "r": gen.region(seed, p["district"]), "trail": gen.ancestors(seed, p["district"])
        + [gen.region(seed, p["district"])], "club": c, "error": error, "note": note, "max_looks": game.MAX_LOOKS,
        "owner": owner, "mine": mine, "hint": game.ask_hint(c, raw, looks), "refused": refused,
        "manager": "manager" in game.roles(c, token(request)), "wage_room": c["wage_budget"] - game.wage_bill(c),
        "scouts": staff.available_here(c, p["district"]), "types": players.TYPES, "lengths": players.LENGTHS,
        "contract_hint": players.scout_hint(c, pid, looks), "release_cost": players.release_cost(c, pid) if mine else 0,
        "pstate": players.state(seed, pid) if mine else None, "traits": {t: raw[t] for t in players.TRAITS} if mine else None,
        "living": game.round5(game.local_income(c["seed"], c["district"]) / 52 * 100),
        "stats": matchday.season_stats(seed, pid, finance.season_of(c["week"])),
        "career": game.run("""SELECT ps.*, k.name AS club_name FROM player_season ps JOIN club k ON k.id = ps.club
                              WHERE ps.seed = ? AND ps.player = ? ORDER BY ps.season DESC""", (seed, pid)),
        "moves": game.run("""SELECT b.*, x.name AS buyer_name, y.name AS seller_name FROM transfer_bid b JOIN club x ON x.id = b.buyer
                             JOIN club y ON y.id = b.seller WHERE b.seed = ? AND b.player = ? AND b.status = 'completed' ORDER BY b.id DESC""",
                          (seed, pid)),
        "talks": players.TALKS, "market_value": transfers.value(seed, pid) if mine else 0,
        "history": progress_of(seed, pid) if mine else None,
        "loan": transfers.on_loan(seed, pid), "loan_weeks": transfers.LOAN_WEEKS,
        "lend_to": cups.friendly_options(c) if mine else [], "window": transfers.window_open(c["week"]),
        "bid": transfers.open_bid(c["id"], pid), "budget_left": c["transfer_budget"] - transfers.spent(c),
        "value_hint": value_hint(c, pid) if owner and not mine else (0, 0)},
        status_code=400 if error else 200)


@app.get("/w/{seed}/p/{pid}")
def player(request: Request, seed: str, pid: str, signed: int = 0):
    return player_page(request, seed, pid, note={1: "He signed! Welcome to the squad.", 2: "He signed a new contract."}.get(signed))


@app.post("/w/{seed}/p/{pid}/watch")
def watch(request: Request, seed: str, pid: str, scout_id: int = Form(0)):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    try:
        game.watch(c, pid, scout_id)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    return RedirectResponse(f"/w/{seed}/p/{pid}", status_code=303)


@app.post("/w/{seed}/p/{pid}/offer")
async def offer(request: Request, seed: str, pid: str):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    f = await request.form()
    try:
        clause = (f.get("release_clause") or "").strip()
        terms = {"type": f.get("type", ""), "wage": cents(f.get("wage") or "0"), "weeks": num(f.get("weeks") or 0),
                 "signing_fee": cents(f.get("signing_fee") or "0"), "app_bonus": cents(f.get("app_bonus") or "0"),
                 "goal_bonus": cents(f.get("goal_bonus") or "0"), "cs_bonus": cents(f.get("cs_bonus") or "0"),
                 "win_bonus": cents(f.get("win_bonus") or "0"), "release_clause": cents(clause) if clause else None,
                 "promo_rise": int(float(f.get("promo_rise") or 0))}
        renewal = bool(game.signed_by(seed, pid))
        ok = players.offer(c, pid, terms)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    except ValueError:
        return player_page(request, seed, pid, error="Enter numbers in the contract form.")
    if not ok:
        return player_page(request, seed, pid, error="He turned your offer down. He won't talk again until next week.")
    return RedirectResponse(f"/w/{seed}/p/{pid}?signed={2 if renewal else 1}", status_code=303)


@app.post("/w/{seed}/p/{pid}/loan")
def loan_ask(request: Request, seed: str, pid: str, weeks: int = Form(13), fee: str = Form("0"), share: int = Form(100)):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404)
    try:
        b = transfers.ask_loan(c, pid, weeks, cents(fee or "0"), share)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    said = {"completed": "Agreed: he joins you on loan.", "rejected": "They won't lend him on those terms.",
            "open": "Request sent: his club will answer this week."}[b["status"]]
    return player_page(request, seed, pid, note=said)


@app.post("/w/{seed}/p/{pid}/lend")
def loan_out(request: Request, seed: str, pid: str, borrower: int = Form(0), weeks: int = Form(13)):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404)
    try:
        ok = transfers.lend_out(c, pid, borrower, weeks)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    return player_page(request, seed, pid, note="He is off on loan." if ok else "They don't think he'd get a game there.")


@app.post("/w/{seed}/p/{pid}/talk")
def player_talk(request: Request, seed: str, pid: str, kind: str = Form("")):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404)
    try:
        said = players.talk(c, pid, kind)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    return player_page(request, seed, pid, note=said)


@app.post("/w/{seed}/p/{pid}/bid")
def transfer_bid(request: Request, seed: str, pid: str, fee: str = Form("")):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    try:
        b = transfers.bid(c, pid, cents(fee))
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    said = {"accepted": "Bid accepted! Now agree personal terms.", "countered": f"They want {money(b['asking'] or 0)}.",
            "rejected": "Bid rejected.", "open": "Bid sent: they'll answer this week."}[b["status"]]
    return player_page(request, seed, pid, note=said)


@app.post("/w/{seed}/p/{pid}/terms")
async def transfer_terms(request: Request, seed: str, pid: str):
    c = my_club(request, seed, need="manager")
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    f = await request.form()
    try:
        clause = (f.get("release_clause") or "").strip()
        terms = {"type": f.get("type", ""), "wage": cents(f.get("wage") or "0"), "weeks": num(f.get("weeks") or 0),
                 "signing_fee": cents(f.get("signing_fee") or "0"), "app_bonus": cents(f.get("app_bonus") or "0"),
                 "goal_bonus": cents(f.get("goal_bonus") or "0"), "cs_bonus": cents(f.get("cs_bonus") or "0"),
                 "win_bonus": cents(f.get("win_bonus") or "0"), "release_clause": cents(clause) if clause else None,
                 "promo_rise": int(float(f.get("promo_rise") or 0))}
        ok = transfers.personal_terms(c, pid, terms)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    except ValueError:
        return player_page(request, seed, pid, error="Enter numbers in the contract form.")
    if not ok:
        return player_page(request, seed, pid, error="He turned down your terms. He won't talk again until next week.")
    return RedirectResponse(f"/w/{seed}/p/{pid}?signed=1", status_code=303)


def transfers_view(request: Request, error: str | None = None, note: str | None = None):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error, note)
    name = lambda pid: players.true_player(c["seed"], pid)["name"]
    listed = [players.true_player(c["seed"], s["player"]) for s in game.run("SELECT player FROM signed WHERE club = ? AND listed = 1", (c["id"],))]
    ctx.update(incoming=transfers.incoming(c), outgoing=transfers.outgoing(c),
               history=game.run("""SELECT b.*, k.name AS buyer_name FROM transfer_bid b JOIN club k ON k.id = b.buyer
                                   WHERE b.seller = ? ORDER BY b.id DESC LIMIT 40""", (c["id"],)), pname=name, listed=listed,
               window=transfers.window_open(c["week"]), spent=transfers.spent(c), value=transfers.value)
    return templates.TemplateResponse(request, "transfers.html", ctx, status_code=400 if error else 200)


@app.get("/club/team/transfers")
def transfers_page(request: Request):
    return transfers_view(request)


@app.post("/club/transfers/{action}")
async def transfers_action(request: Request, action: str):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    f = await request.form()
    try:
        if action == "list":
            transfers.set_listed(c, f.get("player", ""), f.get("on") == "1")
            return RedirectResponse(f"/w/{c['seed']}/p/{f.get('player', '')}", status_code=303)
        if action in ("accept", "reject", "counter"):
            ask = cents(f.get("asking") or "0") if action == "counter" else None
            transfers.respond(c, num(f.get("bid") or 0), action, ask)
        else:
            raise HTTPException(404)
    except game.GameError as e:
        return transfers_view(request, error=str(e))
    return RedirectResponse("/club/team/transfers", status_code=303)


@app.post("/w/{seed}/p/{pid}/release")
def release(request: Request, seed: str, pid: str):
    c = my_club(request, seed, need="manager")
    if c:
        try:
            players.release(c, pid)
        except game.GameError as e:
            return player_page(request, seed, pid, error=str(e))
    return RedirectResponse("/club/team", status_code=303)


# ---- the club: overview, business (owner), team (manager) ----

def club_ctx(request: Request, c, error=None, note=None) -> dict:
    seed, home = c["seed"], c["district"]
    return {"seed": seed, "r": gen.region(seed, home), "trail": gen.ancestors(seed, home), "club": c, "error": error,
            "note": note, "roles": game.roles(c, token(request)), "season": finance.season_of(c["week"]),
            "wos": finance.week_of_season(c["week"]), "phase": finance.phase_of(c["week"])}


def no_club():
    return RedirectResponse(f"/w/{DEFAULT_SEED}", status_code=303)


APP_INDEX = Path(__file__).parent / "static" / "app" / "index.html"


@app.middleware("http")
async def app_shell(request: Request, call_next):
    """A browser asking for a page gets the app (frontend/, built into static/app); the app then fetches the page's
    content as a fragment (X-Fragment) or its JSON from /api. Anything else (tests, curl, fragments) passes through."""
    path = request.url.path
    if (request.method == "GET" and "text/html" in request.headers.get("accept", "") and not request.headers.get("x-fragment")
            and not path.startswith(("/static", "/api")) and APP_INDEX.exists()):
        return HTMLResponse(APP_INDEX.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})
    return await call_next(request)


@app.middleware("http")
async def need_login(request: Request, call_next):
    """Club pages need an account."""
    if request.url.path.startswith("/club") and not me(request):
        return RedirectResponse(f"/login?next={request.url.path}", status_code=303)
    return await call_next(request)


def overview(request: Request, error: str | None = None):
    c = my_club(request)
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error)
    ctx.update(managers=tick.managers(c["seed"]), checklist=checklist(c), coming=schedule.events(c, 3)[:6], cup=cups.club_cup(c), friendlies=cups.friendlies(c),
               friendly_options=cups.friendly_options(c) if finance.week_of_season(c["week"]) <= cups.FRIENDLY_LAST_WEEK else [], time_left=tick.time_left(c["seed"]), week_hours=round(tick.WEEK_HOURS), diary=finance.diary_for(c, c["week"] - 1), items=finance.weekly_items(c),
               squad_size=len(game.squad(c)), owner=finance._owner_cash(c), dev=DEV, lg=league.club_league(c),
               next_match=league.next_fixture(c), matches=engine.recent(c["id"]), form=matchday.form(c),
               palette=identity.PALETTE, shapes=identity.SHAPES, my_colours=identity.colours(c))
    nm = ctx["next_match"]
    if nm:
        h, a = game.club_by_id(nm["home"]), game.club_by_id(nm["away"])
        ctx.update(next_odds=odds.match_odds(h, a), next_derby=identity.is_derby(h, a))
    return templates.TemplateResponse(request, "club.html", ctx, status_code=400 if error else 200)


@app.get("/club/calendar")
def calendar_page(request: Request):
    c = my_club(request)
    if not c:
        return no_club()
    ctx = club_ctx(request, c)
    ctx.update(weeks=schedule.by_week(c, 20), deadline=tick.time_left(c["seed"]))
    return templates.TemplateResponse(request, "calendar.html", ctx)


def inbox_kind(n) -> str:
    """Sort an inbox line into a tab by where it links (and a few words), so the inbox can be filtered."""
    link, text = n["link"] or "", n["text"].lower()
    if "/match/" in link or "matchday" in text or "team talk" in text:
        return "matches"
    if "scout" in link or "scout" in text or "applicant" in text:
        return "scouting"
    if "/club/team/staff" in link:
        return "staff"
    if "/p/" in link or "/club/team" in link or "contract" in text:
        return "players"
    if "/club/business" in link or "f$" in text or "sponsor" in text or "loan" in text:
        return "money"
    return "club"


@app.get("/club/notifications")
def notifications_page(request: Request):
    c = my_club(request)
    if not c:
        return no_club()
    ctx = club_ctx(request, c)
    ctx.update(items=[{**dict(n), "kind": inbox_kind(n)} for n in finance.notifications(c["id"], 200)])
    resp = templates.TemplateResponse(request, "notifications.html", ctx)
    finance.mark_read(c["id"])
    return resp


@app.get("/club")
def club_page(request: Request):
    return overview(request)


@app.post("/club/next-week")
def next_week(request: Request):
    """Development only: run the world's daily tick now (every club in the world moves on)."""
    c = my_club(request)
    if not DEV:
        raise HTTPException(404)
    if not c:
        return no_club()
    tick.tick(c["seed"])
    return RedirectResponse("/club", status_code=303)


BUSINESS_PAGES = {"finance": "business.html", "bank": "bank.html", "property": "property.html",
                  "facilities": "facilities.html", "sponsors": "sponsors.html", "market": "market.html"}
ACTION_PAGE = {"money": "finance", "owner-rate": "finance", "budgets": "finance", "member-fee": "finance", "ticket-price": "finance",
               "deposit": "bank", "withdraw": "bank", "loan": "bank", "repay-loan": "bank", "overdraft": "bank",
               "quote": "bank", "buy": "property", "lease": "property", "give-up": "property", "let": "property",
               "build": "facilities", "demolish": "facilities", "run-business": "facilities",
               "pitch": "sponsors", "counter": "sponsors", "accept": "sponsors", "reject": "sponsors", "terminate": "sponsors", "trade": "market"}


def business(request: Request, section: str = "finance", error: str | None = None, note: str | None = None,
             extra: dict | None = None):
    c = my_club(request, need="owner")
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error, note)
    history = finance.balance_history(c)
    ctx.update(finance.summary(c), section=section, sheet=bank.balance_sheet(c), rates=bank.rates(c),
               balance_points=market.spark([b for _, b in history], 600, 90) if len(history) > 1 else "",
               balance_range=(min(b for _, b in history), max(b for _, b in history)) if history else (0, 0),
               ticket=matchday.ticket_price(c), typical_ticket=matchday.typical_price(c), capacity=matchday.capacity(c),
               loan_terms=bank.LOAN_TERMS, term_weeks=list(bank.TERM_DEPOSITS), **(extra or {}))
    if section == "bank":
        ctx.update(deposits=bank.deposits(c), loans=bank.loans(c), income=bank.avg_weekly_income(c),
                   pledgeable=[p for p in estate.holdings(c) if p["tenure"] == "own"])
    if section == "property":
        ctx.update(market=estate.market(c), holdings=[{**dict(p), "value": estate.value_of(c, p),
                   "lease": estate.lease_cost(c["seed"], p["plot"], c["week"]),
                   "rent": estate.market_rent(c["seed"], p["plot"], c["week"]), **estate.plot(c["seed"], p["plot"]),
                   "pid": p["id"]} for p in estate.holdings(c)])
    if section == "facilities":
        plots = []
        for p in estate.holdings(c):
            info = estate.plot(c["seed"], p["plot"])
            plots.append({"id": p["id"], "num": p["plot"].partition("#")[2], "zone": info["zone"], "area": info["area"],
                          "free": info["area"] - facilities.used_area(p["id"]), "tenure": p["tenure"]})
        ctx.update(fac=facilities.overview(c), plots=plots, staff_wage=facilities.staff_wage(c),
                   prices=list(facilities.PRICES), rep_target=facilities.rep_target(c))
    if section == "market":
        ctx.update(board=market.board(c), index=market.index(c), club_pf=market.portfolio(c, "club"),
                   my_pf=market.portfolio(c, "person"), spark=market.spark, broker=(market.BROKER_RATE, market.STAMP_DUTY),
                   statement=game.run("SELECT * FROM person_ledger WHERE person = ? ORDER BY id DESC LIMIT 30", (c["owner"],)),
                   nation_name=gen.region(c["seed"], finance.nation_of(c)).name)
    if section == "sponsors":
        ctx.update(sponsors.overview(c), slot_labels={k: v[0] for k, v in sponsors.SLOTS.items()})
    return templates.TemplateResponse(request, BUSINESS_PAGES[section], ctx, status_code=400 if error else 200)


@app.get("/club/business")
def business_page(request: Request):
    return business(request)


@app.get("/club/business/{section}")
def business_section(request: Request, section: str):
    if section not in BUSINESS_PAGES:
        raise HTTPException(404)
    return business(request, section)


@app.post("/club/business/{action}")
async def business_action(request: Request, action: str):
    c = my_club(request, need="owner")
    if not c:
        return no_club()
    form = await request.form()
    try:
        if action == "money":
            kind = form.get("kind")
            amount = cents(form.get("amount", ""))
            if kind in ("equity", "loan"):
                finance.put_in(c, amount, as_loan=kind == "loan")
            elif kind in ("repay", "dividend"):
                finance.take_out(c, amount, as_dividend=kind == "dividend")
            else:
                raise game.GameError("Pick what kind of money movement this is.")
        elif action == "owner-rate":
            finance.set_owner_rate(c, cents(form.get("rate", "0")))  # % with two decimals, stored x100 like cents
        elif action == "budgets":
            finance.set_budgets(c, cents(form.get("wage_budget", "")), cents(form.get("transfer_budget", "")))
        elif action == "member-fee":
            finance.set_member_fee(c, cents(form.get("fee", "")))
        elif action == "ticket-price":
            price = cents(form.get("price", ""))
            if not 0 <= price <= 100_000_00:
                raise game.GameError("Ticket price: F$ 0 to 100,000.")
            game.run("UPDATE club SET ticket_price = ? WHERE id = ?", (price, c["id"]))
        elif action == "deposit":
            bank.open_deposit(c, cents(form.get("amount", "")), num(form.get("weeks", "0")))
        elif action == "withdraw":
            amount = form.get("amount", "").strip()
            bank.withdraw(c, num(form.get("id", "0")), cents(amount) if amount else None)
        elif action in ("loan", "quote"):
            security = num(form.get("security") or 0) or None
            principal, weeks = cents(form.get("amount", "")), num(form.get("weeks", "0"))
            if action == "quote":
                q = bank.quote(c, principal, weeks, security)
                return business(request, "bank", extra={"quote": q, "asked": {"amount": principal, "weeks": weeks,
                                                                               "security": security}})
            bank.take_loan(c, principal, weeks, security)
        elif action == "repay-loan":
            bank.repay_early(c, num(form.get("id", "0")))
        elif action == "overdraft":
            bank.set_overdraft(c, cents(form.get("limit", "")))
        elif action == "buy":
            estate.buy(c, form.get("plot", ""))
        elif action == "lease":
            estate.lease(c, form.get("plot", ""))
        elif action == "give-up":
            estate.give_up(c, num(form.get("id", "0")))
        elif action == "let":
            estate.set_letting(c, num(form.get("id", "0")), form.get("on") == "1")
        elif action == "build":
            facilities.build(c, form.get("kind", ""), num(form.get("prop") or 0) or None)
        elif action == "demolish":
            facilities.demolish(c, num(form.get("id", "0")))
        elif action == "trade":
            market.trade(c, form.get("kind", ""), form.get("ticker", ""), num(form.get("shares", "0")),
                         buying=form.get("side") == "buy")
        elif action == "pitch":
            sponsors.pitch(c, form.get("company", ""), form.get("slot", ""))
        elif action == "counter":
            said = sponsors.counter(c, num(form.get("id", "0")), cents(form.get("fee", "")))
            return business(request, "sponsors", note=said)
        elif action == "accept":
            sponsors.accept(c, num(form.get("id", "0")))
        elif action == "reject":
            sponsors.reject(c, num(form.get("id", "0")))
        elif action == "terminate":
            sponsors.terminate(c, num(form.get("id", "0")))
        elif action == "run-business":
            facilities.set_business(c, num(form.get("id", "0")), form.get("price", ""), num(form.get("staff", "0")))
        else:
            raise HTTPException(404)
    except (game.GameError, ValueError) as e:
        return business(request, ACTION_PAGE.get(action, "finance"),
                        error=str(e) if isinstance(e, game.GameError) else "Enter a number.")
    page = ACTION_PAGE[action]
    return RedirectResponse("/club/business" + ("" if page == "finance" else f"/{page}"), status_code=303)


def staff_view(request: Request, error: str | None = None, note: str | None = None):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error, note)
    ctx.update(team=staff.team(c), limit=staff.limit(c), roles_list=staff.ROLES, licences=staff.LICENCES,
               lengths=staff.LENGTHS, attr_labels=staff.ATTR_LABELS, scouts=staff.scouts(c),
               adverts=[{**dict(a), "applicants": staff.applicants(c, a["id"]), "label": staff.ROLES[a["role"]][0]}
                        for a in staff.adverts(c)],
               market_wage=staff.market_wage(c, 10), wage_bill=game.wage_bill(c), staff_wages=staff.wage_bill(c),
               cities=staff.scout_cities(c),
               home_city=game.city_of(c["seed"], c["district"]), city_name=lambda cid: gen.region(c["seed"], cid).name)
    return templates.TemplateResponse(request, "staff.html", ctx, status_code=400 if error else 200)


@app.get("/club/team/staff")
def staff_page(request: Request):
    return staff_view(request)


@app.post("/club/team/{action}")
async def team_action(request: Request, action: str):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    form = await request.form()
    note = None
    try:
        sid = num(form.get("id", "0") or 0)
        if action == "advert":
            staff.post_advert(c, form.get("role", ""), cents(form.get("max_wage", "0") or "0"), form.get("licence", "none"))
        elif action == "withdraw":
            staff.withdraw_advert(c, sid)
        elif action == "interview":
            staff.interview(c, sid)
        elif action == "hire":
            ok = staff.offer(c, sid, cents(form.get("wage", "")), num(form.get("weeks", "0")))
            if not ok:
                return staff_view(request, error="They turned the offer down. They won't talk again this week.")
            note = "Signed! Welcome to the staff."
        elif action == "renew":
            if not staff.renew(c, sid, cents(form.get("wage", "")), num(form.get("weeks", "0"))):
                return staff_view(request, error="They won't stay for that.")
            note = "Contract renewed."
        elif action == "fire":
            staff.fire(c, sid)
        elif action == "post-city":
            staff.assign_city(c, sid, form.get("city", ""))
        elif action == "scout-auto":
            staff.set_auto(c, sid, form.get("on") == "1")
            note = "He'll scout on his own with any days you leave him." if form.get("on") == "1" else "He'll wait for you to send him."
        else:
            raise HTTPException(404)
    except (game.GameError, ValueError) as e:
        return staff_view(request, error=str(e) if isinstance(e, game.GameError) else "Enter a number.")
    if note:
        return staff_view(request, note=note)
    return RedirectResponse("/club/team/staff", status_code=303)


def training_view(request: Request, error: str | None = None, note: str | None = None):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error, note)
    ctx.update(training.overview(c), proposal=training.propose(c), focus_tips=training.suggest_focus(c), report=training.report(c), sessions=training.SESSIONS, intensities=list(training.INTENSITY), slots=training.SLOTS,
               squad=game.squad(c), attrs=gen.ATTRS, positions=list(gen.WEIGHTS))
    return templates.TemplateResponse(request, "training.html", ctx, status_code=400 if error else 200)


@app.get("/club/team/training")
def training_page(request: Request):
    return training_view(request)


@app.post("/club/training/{action}")
async def training_action(request: Request, action: str):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    form = await request.form()
    try:
        if action == "plan":
            new = {(d, s): (form.get(f"s{d}{s}", "none"), form.get(f"i{d}{s}", "normal")) for d in range(7) for s in range(3)}
            training.set_plan(c, new)
        elif action == "focus":
            training.set_focus(c, form.get("player", ""), form.get("focus", ""))
        elif action == "staff-focus":
            n = training.use_suggested_focus(c)
            return training_view(request, note=f"Your staff set {n} individual focus{'es' if n != 1 else ''}." if n else "The focuses already match your staff's picks.")
        elif action == "focus-auto":
            game.run("UPDATE club SET focus_auto = ? WHERE id = ?", (1 if form.get("on") == "1" else 0, c["id"]))
        elif action == "proposal":
            prop = training.propose(c)
            if not prop:
                raise game.GameError("Hire an assistant manager and he'll propose plans.")
            training.set_plan(c, prop["plan"])
            return training_view(request, note=f"{prop['by']}'s plan is in place: it repeats every week until you change it.")
        else:
            raise HTTPException(404)
    except game.GameError as e:
        return training_view(request, error=str(e))
    return RedirectResponse("/club/team/training", status_code=303)


def tactics_view(request: Request, tid: int | None = None, error: str | None = None, note: str | None = None):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    all_t = tactics.tactics(c)
    t = next((x for x in all_t if x["id"] == tid), None) or tactics.active(c)
    ctx = club_ctx(request, c, error, note)
    squad = game.squad(c)
    ctx.update(all_t=all_t, t=t, a=tactics.assessment(c, t), squad=squad, formations=list(tactics.FORMATIONS),
               role_defs=tactics.ROLES, instructions=tactics.INSTRUCTIONS, marking=tactics.MARKING, bench_size=tactics.BENCH,
               fit=tactics.fit, role_rating=tactics.role_rating)
    return templates.TemplateResponse(request, "tactics.html", ctx, status_code=400 if error else 200)


@app.get("/club/team/tactics")
def tactics_page(request: Request, t: int | None = None):
    return tactics_view(request, t)


@app.post("/club/tactics/{action}")
async def tactics_action(request: Request, action: str):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    form = dict(await request.form())
    tid = int(form["tid"]) if str(form.get("tid") or "").isdigit() else 0
    try:
        if action == "save":
            tactics.save(c, tid, form)
        elif action == "new":
            tid = tactics.create(c, form.get("name", "New tactic"), form.get("formation", "4-4-2"))
        elif action == "duplicate":
            tid = tactics.duplicate(c, tid)
        elif action == "delete":
            tactics.delete(c, tid)
            tid = tactics.active(c)["id"]
        elif action == "activate":
            tactics.make_active(c, tid)
        elif action == "pick":
            tactics.pick_best(c, tid)
        else:
            raise HTTPException(404)
    except game.GameError as e:
        return tactics_view(request, tid or None, error=str(e))
    return RedirectResponse(f"/club/team/tactics?t={tid}", status_code=303)


def academy_view(request: Request, error: str | None = None, note: str | None = None):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    ctx = club_ctx(request, c, error, note)
    ctx.update(academy.overview(c), types=players.TYPES, lengths=players.LENGTHS, city_name=lambda d: gen.region(c["seed"], d).name,
               living=game.round5(game.local_income(c["seed"], c["district"]) / 52 * 100))
    return templates.TemplateResponse(request, "academy.html", ctx, status_code=400 if error else 200)


@app.get("/club/team/academy")
def academy_page(request: Request):
    return academy_view(request)


@app.post("/club/academy/{action}")
async def academy_action(request: Request, action: str):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    f = await request.form()
    pid = f.get("player", "")
    try:
        if action == "promote":
            terms = {"type": f.get("type", ""), "wage": cents(f.get("wage") or "0"), "weeks": num(f.get("weeks") or 0),
                     "signing_fee": 0, "app_bonus": 0, "goal_bonus": 0, "cs_bonus": 0, "win_bonus": 0,
                     "release_clause": None, "promo_rise": 0}
            if not academy.promote(c, pid, terms):
                return academy_view(request, error="He turned the contract down. Try again next week.")
            return RedirectResponse(f"/w/{c['seed']}/p/{pid}?signed=1", status_code=303)
        elif action == "release":
            academy.release(c, pid)
        else:
            raise HTTPException(404)
    except game.GameError as e:
        return academy_view(request, error=str(e))
    return RedirectResponse("/club/team/academy", status_code=303)


@app.get("/club/scouting")
def scouting_page(request: Request):
    """Drawn by the browser app (frontend/src/pages/Scouting.jsx); without it, the squad page is the nearest thing."""
    return RedirectResponse("/club/team", status_code=303)


@app.get("/club/team")
def team_page(request: Request):
    c = my_club(request, need="manager")
    if not c:
        return no_club()
    reports = [p for p in game.reports(c) if not p["mine"]]
    squad = game.squad(c)
    ctx = club_ctx(request, c)
    season = finance.season_of(c["week"])
    for p in squad:
        p["stats"] = matchday.season_stats(c["seed"], p["id"], season)
    ctx.update(reports=reports, squad=squad, scout_days=game.SCOUT_DAYS, squad_max=game.SQUAD_MAX,
               scouts=staff.scouts(c), staff_count=len(staff.team(c)), staff_limit=staff.limit(c),
               city_name=lambda cid: gen.region(c["seed"], cid).name,
               wage_bill=game.wage_bill(c), names={d: gen.region(c["seed"], d).name
                                                    for d in {p["district"] for p in reports + squad}})
    return templates.TemplateResponse(request, "team.html", ctx)



from world import api  # noqa: E402  (api looks web up lazily)
app.include_router(api.router)
