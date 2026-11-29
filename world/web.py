import os
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from world import gen, osm

DEFAULT_SEED = os.environ.get("FUSSBALL_SEED", "fussball")
app = FastAPI(title="Fussball")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["num"] = lambda n: f"{n:,}"


@app.get("/")
def home(seed: str | None = None):
    return RedirectResponse(f"/w/{seed.strip() or DEFAULT_SEED}" if seed else f"/w/{DEFAULT_SEED}")


@app.get("/w/{seed}")
@app.get("/w/{seed}/{rid}")
def show(request: Request, seed: str, rid: str = "w"):
    if not re.fullmatch(r"[\w-]{1,40}", seed):
        raise HTTPException(400, "Seed: letters, digits, - and _ only, max 40.")
    try:
        reg = gen.region(seed, rid)
    except KeyError:
        raise HTTPException(404, "No such place in this world.")
    is_district = reg.level == "district"
    status = osm.ensure_districts(reg) if reg.level == "city" else "done"
    return templates.TemplateResponse(request, "region.html", {
        "seed": seed, "r": reg, "trail": gen.ancestors(seed, rid), "kids": gen.children(seed, rid),
        "osm_status": status,
        "people": gen.locals_sample(seed, rid) if is_district else [],
        "clubs": gen.club_names(seed, rid) if is_district else [],
    })
