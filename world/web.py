import os
import re
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from world import game, gen

DEFAULT_SEED = os.environ.get("FUSSBALL_SEED", "fussball")
COOKIE = "club"
app = FastAPI(title="Fussball")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["num"] = lambda n: f"{n:,}"


def check_seed(seed: str) -> None:
    if not re.fullmatch(r"[\w-]{1,40}", seed):
        raise HTTPException(400, "Seed: letters, digits, - and _ only, max 40.")


def place(seed: str, rid: str) -> gen.Region:
    check_seed(seed)
    try:
        return gen.region(seed, rid)
    except KeyError:
        raise HTTPException(404, "No such place in this world.")


def my_club(request: Request, seed: str | None = None):
    """The browser's club; with a seed, only if it plays in that world."""
    c = game.club(request.cookies.get(COOKIE))
    return c if c and (seed is None or c["seed"] == seed) else None


def region_page(request: Request, seed: str, rid: str, error: str | None = None, found_now: int | None = None):
    reg = place(seed, rid)
    club = game.club(request.cookies.get(COOKIE))
    ctx = {"seed": seed, "r": reg, "trail": gen.ancestors(seed, rid), "kids": gen.children(seed, rid),
           "club": club, "error": error, "found_now": found_now, "clubs": [], "reports": []}
    if reg.level == "district":
        here = club if club and club["seed"] == seed else None
        ctx.update(clubs=gen.club_names(seed, rid), players_total=len(gen.footballers(seed, rid)),
                   scoutable=bool(here and game.can_scout(here, rid)),
                   reports=game.reports(here, rid) if here else [])
    return templates.TemplateResponse(request, "region.html", ctx, status_code=400 if error else 200)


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
    if game.club(request.cookies.get(COOKIE)):
        return region_page(request, seed, rid, error="This browser already has a club.")
    try:
        token = game.found_club(seed, rid, name)
    except game.GameError as e:
        return region_page(request, seed, rid, error=str(e))
    resp = RedirectResponse("/club", status_code=303)
    resp.set_cookie(COOKIE, token, max_age=10 * 365 * 86400, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")
    return resp


@app.post("/w/{seed}/{rid}/scout")
def scout(request: Request, seed: str, rid: str):
    place(seed, rid)
    c = my_club(request, seed)
    if not c:
        return region_page(request, seed, rid, error="Found a club first.")
    try:
        n = game.visit(c, rid)
    except game.GameError as e:
        return region_page(request, seed, rid, error=str(e))
    return RedirectResponse(f"/w/{seed}/{rid}?found={n}", status_code=303)


def player_page(request: Request, seed: str, pid: str, error: str | None = None, note: str | None = None):
    check_seed(seed)
    c = my_club(request, seed)
    looks = game.looks_at(c, pid) if c else 0
    if not looks:  # unscouted players stay hidden, so ids can't be used to peek
        raise HTTPException(404, "Your scouts haven't found this player.")
    raw = gen.footballer(seed, pid)
    owner = game.signed_by(seed, pid)
    mine = bool(owner and owner["club"] == c["id"])
    p = game.report(c, raw, game.MAX_LOOKS if mine else looks)
    refused = bool(game.run("SELECT 1 FROM refused WHERE club = ? AND player = ? AND week = ?", (c["id"], pid, c["week"])))
    return templates.TemplateResponse(request, "player.html", {
        "seed": seed, "p": p, "r": gen.region(seed, p["district"]), "trail": gen.ancestors(seed, p["district"])
        + [gen.region(seed, p["district"])], "club": c, "error": error, "note": note, "max_looks": game.MAX_LOOKS,
        "owner": owner, "mine": mine, "hint": game.ask_hint(c, raw, looks), "refused": refused,
        "cur": game.CURRENCY}, status_code=400 if error else 200)


@app.get("/w/{seed}/p/{pid}")
def player(request: Request, seed: str, pid: str, signed: int = 0):
    return player_page(request, seed, pid, note="He signed! Welcome to the squad." if signed else None)


@app.post("/w/{seed}/p/{pid}/watch")
def watch(request: Request, seed: str, pid: str):
    c = my_club(request, seed)
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    try:
        game.watch(c, pid)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    return RedirectResponse(f"/w/{seed}/p/{pid}", status_code=303)


@app.post("/w/{seed}/p/{pid}/offer")
def offer(request: Request, seed: str, pid: str, wage: int = Form(...)):
    c = my_club(request, seed)
    if not c:
        raise HTTPException(404, "Your scouts haven't found this player.")
    try:
        ok = game.offer(c, pid, wage)
    except game.GameError as e:
        return player_page(request, seed, pid, error=str(e))
    if not ok:
        return player_page(request, seed, pid, error="He turned your offer down. He won't talk again until next week.")
    return RedirectResponse(f"/w/{seed}/p/{pid}?signed=1", status_code=303)


@app.post("/w/{seed}/p/{pid}/release")
def release(request: Request, seed: str, pid: str):
    c = my_club(request, seed)
    if c:
        game.release(c, pid)
    return RedirectResponse("/club", status_code=303)


def club_view(request: Request, error: str | None = None):
    c = my_club(request)
    if not c:
        return RedirectResponse(f"/w/{DEFAULT_SEED}", status_code=303)
    seed, home = c["seed"], c["district"]
    reports = [p for p in game.reports(c) if not p["mine"]]
    team = game.squad(c)
    names = {d: gen.region(seed, d).name for d in {p["district"] for p in reports + team}}
    return templates.TemplateResponse(request, "club.html", {
        "seed": seed, "r": gen.region(seed, home), "trail": gen.ancestors(seed, home), "club": c,
        "reports": reports, "squad": team, "names": names, "scout_days": game.SCOUT_DAYS, "error": error,
        "income": game.weekly_income(c), "wages": game.wage_bill(c), "cur": game.CURRENCY,
        "squad_max": game.SQUAD_MAX}, status_code=400 if error else 200)


@app.get("/club")
def club_page(request: Request):
    return club_view(request)


@app.post("/club/next-week")
def next_week(request: Request):
    c = my_club(request)
    if c:
        try:
            game.next_week(c)
        except game.GameError as e:
            return club_view(request, error=str(e))
    return RedirectResponse("/club", status_code=303)
