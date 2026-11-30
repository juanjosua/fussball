"""Club identity and rivalry: colours, a crest, and derbies.

Every club has two colours and a crest shape. Human clubs choose theirs (owner); AI clubs get colours generated from
the seed. The crest is drawn as a small SVG: the shape in the main colour, a band in the second, and the club's
initials.

A derby is a match between two clubs from the same district (in a dense city every district is a kilometre or so
from the next, so distance alone would make every local game a derby): bigger crowds, and the result matters more
to the players' morale.
"""
import re
import sqlite3

from markupsafe import Markup, escape

from world import game, gen
from world.game import GameError

SHAPES = ["shield", "round", "square", "diamond"]
PALETTE = ["#c0392b", "#1f4e9c", "#18462c", "#efb226", "#111111", "#ffffff", "#6c2b8f", "#e67e22", "#2a7a45", "#7f1d1d",
           "#4fa3d9", "#9ca3af"]
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def colours(c: sqlite3.Row) -> tuple[str, str, str]:
    """(main, second, shape) for a club: its own choice, or generated."""
    if c["colors"]:
        main, second, shape = (c["colors"].split(",") + ["shield"])[:3]
        return main, second, shape
    r = gen.rng(c["seed"], "colours", c["id"])
    main = r.choice(PALETTE)
    second = r.choice([p for p in PALETTE if p != main])
    return main, second, r.choice(SHAPES)


def initials(name: str) -> str:
    words = [w for w in re.split(r"[\s\-]+", name) if w and w[0].isalnum()]
    skip = {"FC", "SC", "CD", "AC", "AS", "US", "SV", "PS", "FK", "VV", "EC", "CF", "TSV", "VFB", "SS"}
    core = [w for w in words if w.upper() not in skip] or words
    return "".join(w[0] for w in core[:3]).upper()


def crest(c: sqlite3.Row, size: int = 28) -> Markup:
    main, second, shape = colours(c)
    text = escape(initials(c["name"]))
    outline = {"shield": "M4 3 H36 V20 C36 31 20 38 20 38 C20 38 4 31 4 20 Z",
               "round": "M20 2 A18 18 0 1 1 19.99 2 Z",
               "square": "M3 3 H37 V37 H3 Z",
               "diamond": "M20 1 L39 20 L20 39 L1 20 Z"}[shape]
    ink = "#111" if main.lower() in ("#ffffff", "#efb226", "#9ca3af", "#4fa3d9", "#e67e22") else "#fff"
    return Markup(
        f'<svg class="crest" width="{size}" height="{size}" viewBox="0 0 40 40" aria-hidden="true">'
        f'<defs><clipPath id="cl{c["id"]}"><path d="{outline}"/></clipPath></defs>'
        f'<path d="{outline}" fill="{main}"/>'
        f'<rect x="0" y="23" width="40" height="7" fill="{second}" clip-path="url(#cl{c["id"]})"/>'
        f'<path d="{outline}" fill="none" stroke="#123522" stroke-width="1.5"/>'
        f'<text x="20" y="{19 if len(text) < 3 else 18}" font-size="{12 if len(text) < 3 else 10}" font-weight="700" '
        f'text-anchor="middle" fill="{ink}" font-family="system-ui, sans-serif">{text}</text></svg>')


def set_colours(c: sqlite3.Row, main: str, second: str, shape: str) -> None:
    if not HEX.match(main or "") or not HEX.match(second or ""):
        raise GameError("Pick two colours.")
    if shape not in SHAPES:
        raise GameError("Pick a crest shape.")
    game.run("UPDATE club SET colors = ? WHERE id = ?", (f"{main},{second},{shape}", c["id"]))


def is_derby(home: sqlite3.Row, away: sqlite3.Row) -> bool:
    return home["district"] == away["district"]
