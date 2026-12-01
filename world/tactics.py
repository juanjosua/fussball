"""Tactics: saved tactics with a formation, a role and duty per position, team instructions, set pieces, captains,
a starting XI and a bench. The match engine (later) plays them; for now the assistant manager judges them.

Tactical familiarity belongs to each tactic: it grows with tactics training (and a little with match practice),
drops when the tactic is changed (a new formation keeps only 30% of it) and fades slowly for tactics not in use.
"""
import json
import sqlite3

from world import game, gen, players, staff
from world.game import GameError

# formation -> slots: (key, group, x, y) with x across the pitch (0 left .. 100 right), y up it (0 own goal .. 100)
FORMATIONS = {
    "4-4-2": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
              ("LM", "WM", 12, 55), ("CM1", "CM", 37, 50), ("CM2", "CM", 63, 50), ("RM", "WM", 88, 55),
              ("ST1", "ST", 37, 82), ("ST2", "ST", 63, 82)],
    "4-3-3": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
              ("DM", "DM", 50, 38), ("CM1", "CM", 30, 52), ("CM2", "CM", 70, 52),
              ("LW", "W", 15, 78), ("ST", "ST", 50, 85), ("RW", "W", 85, 78)],
    "4-2-3-1": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
                ("DM1", "DM", 37, 38), ("DM2", "DM", 63, 38), ("LW", "W", 15, 66), ("AM", "AM", 50, 66),
                ("RW", "W", 85, 66), ("ST", "ST", 50, 86)],
    "4-1-4-1": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
                ("DM", "DM", 50, 36), ("LM", "WM", 12, 56), ("CM1", "CM", 37, 54), ("CM2", "CM", 63, 54),
                ("RM", "WM", 88, 56), ("ST", "ST", 50, 84)],
    "4-4-1-1": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
                ("LM", "WM", 12, 52), ("CM1", "CM", 37, 48), ("CM2", "CM", 63, 48), ("RM", "WM", 88, 52),
                ("AM", "AM", 50, 68), ("ST", "ST", 50, 86)],
    "4-3-1-2": [("GK", "GK", 50, 5), ("LB", "FB", 12, 25), ("CB1", "CB", 37, 20), ("CB2", "CB", 63, 20), ("RB", "FB", 88, 25),
                ("DM", "DM", 50, 36), ("CM1", "CM", 30, 50), ("CM2", "CM", 70, 50), ("AM", "AM", 50, 66),
                ("ST1", "ST", 37, 85), ("ST2", "ST", 63, 85)],
    "3-5-2": [("GK", "GK", 50, 5), ("CB1", "CB", 28, 20), ("CB2", "CB", 50, 18), ("CB3", "CB", 72, 20),
              ("LWB", "WB", 8, 45), ("CM1", "CM", 32, 50), ("DM", "DM", 50, 38), ("CM2", "CM", 68, 50), ("RWB", "WB", 92, 45),
              ("ST1", "ST", 37, 84), ("ST2", "ST", 63, 84)],
    "3-4-3": [("GK", "GK", 50, 5), ("CB1", "CB", 28, 20), ("CB2", "CB", 50, 18), ("CB3", "CB", 72, 20),
              ("LWB", "WB", 8, 48), ("CM1", "CM", 37, 48), ("CM2", "CM", 63, 48), ("RWB", "WB", 92, 48),
              ("LW", "W", 18, 78), ("ST", "ST", 50, 86), ("RW", "W", 82, 78)],
    "5-3-2": [("GK", "GK", 50, 5), ("LWB", "WB", 8, 32), ("CB1", "CB", 30, 20), ("CB2", "CB", 50, 18), ("CB3", "CB", 70, 20),
              ("RWB", "WB", 92, 32), ("CM1", "CM", 30, 52), ("CM2", "CM", 50, 46), ("CM3", "CM", 70, 52),
              ("ST1", "ST", 37, 84), ("ST2", "ST", 63, 84)],
    "5-4-1": [("GK", "GK", 50, 5), ("LWB", "WB", 8, 30), ("CB1", "CB", 30, 20), ("CB2", "CB", 50, 18), ("CB3", "CB", 70, 20),
              ("RWB", "WB", 92, 30), ("LM", "WM", 12, 55), ("CM1", "CM", 37, 50), ("CM2", "CM", 63, 50),
              ("RM", "WM", 88, 55), ("ST", "ST", 50, 84)],
}
# group -> roles: (label, duties, attribute weights)
ROLES = {
    "GK": {"goalkeeper": ("Goalkeeper", ["defend"], {"agility": 3, "aerial": 2, "composure": 2}),
           "sweeper_keeper": ("Sweeper keeper", ["defend", "support"], {"agility": 2, "passing": 2, "pace": 1, "composure": 2})},
    "CB": {"centre_back": ("Central defender", ["defend", "stopper", "cover"], {"strength": 2, "aerial": 2, "composure": 1}),
           "ball_playing": ("Ball-playing defender", ["defend", "stopper", "cover"], {"strength": 1, "aerial": 1, "passing": 2, "composure": 2}),
           "libero": ("Libero", ["defend", "support"], {"passing": 2, "vision": 2, "composure": 2, "pace": 1})},
    "FB": {"full_back": ("Full-back", ["defend", "support", "attack"], {"pace": 2, "stamina": 2, "strength": 1}),
           "inverted_fb": ("Inverted full-back", ["defend", "support"], {"passing": 2, "composure": 1, "stamina": 1, "pace": 1}),
           "wing_back": ("Wing-back", ["support", "attack"], {"pace": 2, "stamina": 3, "passing": 1})},
    "WB": {"wing_back": ("Wing-back", ["defend", "support", "attack"], {"pace": 2, "stamina": 3, "passing": 1}),
           "complete_wb": ("Complete wing-back", ["support", "attack"], {"pace": 2, "stamina": 2, "technique": 2, "passing": 1})},
    "DM": {"defensive_mid": ("Defensive midfielder", ["defend", "support"], {"strength": 2, "stamina": 1, "composure": 2}),
           "anchor": ("Anchor", ["defend"], {"strength": 2, "composure": 2, "aerial": 1}),
           "deep_playmaker": ("Deep-lying playmaker", ["defend", "support"], {"passing": 3, "vision": 3, "composure": 1})},
    "CM": {"central_mid": ("Central midfielder", ["defend", "support", "attack"], {"passing": 2, "stamina": 2, "technique": 1}),
           "box_to_box": ("Box-to-box midfielder", ["support"], {"stamina": 3, "strength": 1, "passing": 1, "pace": 1}),
           "ball_winner": ("Ball-winning midfielder", ["defend", "support"], {"strength": 2, "stamina": 2, "agility": 1}),
           "playmaker": ("Advanced playmaker", ["support", "attack"], {"passing": 3, "vision": 3, "technique": 2})},
    "WM": {"wide_mid": ("Wide midfielder", ["defend", "support", "attack"], {"stamina": 2, "pace": 1, "passing": 2}),
           "winger": ("Winger", ["support", "attack"], {"pace": 3, "technique": 2, "agility": 1})},
    "AM": {"attacking_mid": ("Attacking midfielder", ["support", "attack"], {"technique": 2, "vision": 2, "passing": 1}),
           "shadow_striker": ("Shadow striker", ["attack"], {"composure": 2, "pace": 1, "technique": 1}),
           "number_ten": ("Number ten", ["attack"], {"vision": 3, "technique": 2, "passing": 2})},
    "W": {"winger": ("Winger", ["support", "attack"], {"pace": 3, "technique": 2, "agility": 1}),
          "inside_forward": ("Inside forward", ["support", "attack"], {"pace": 2, "composure": 2, "technique": 2}),
          "inverted_winger": ("Inverted winger", ["support", "attack"], {"technique": 2, "passing": 2, "vision": 1})},
    "ST": {"advanced_forward": ("Advanced forward", ["attack"], {"pace": 2, "composure": 2, "technique": 1}),
           "poacher": ("Poacher", ["attack"], {"composure": 3, "agility": 1}),
           "target_man": ("Target man", ["support", "attack"], {"strength": 3, "aerial": 3}),
           "false_nine": ("False nine", ["support"], {"vision": 2, "technique": 2, "passing": 2}),
           "pressing_forward": ("Pressing forward", ["defend", "support", "attack"], {"stamina": 3, "pace": 1, "strength": 1})},
}
# which groups a player's position plays naturally (1.0), well (0.85) or awkwardly (0.6, anything else)
NATURAL = {"GK": {"GK"}, "DF": {"CB", "FB", "WB"}, "MF": {"DM", "CM", "WM", "AM"}, "FW": {"ST", "W"}}
DECENT = {"GK": set(), "DF": {"DM"}, "MF": {"WB", "W"}, "FW": {"AM", "WM"}}
INSTRUCTIONS = {
    "mentality": ["very defensive", "defensive", "balanced", "positive", "attacking", "very attacking"],
    "pressing": ["low", "medium", "high"], "line": ["deep", "standard", "high"],
    "width": ["narrow", "balanced", "wide"], "tempo": ["slow", "balanced", "fast"],
    "passing": ["short", "mixed", "direct"], "time_wasting": ["never", "sometimes", "often"],
    "offside_trap": ["no", "yes"], "counter": ["no", "yes"], "play_out": ["no", "yes"],
}
DEFAULT_INSTRUCTIONS = {"mentality": "balanced", "pressing": "medium", "line": "standard", "width": "balanced",
                        "tempo": "balanced", "passing": "mixed", "time_wasting": "never", "offside_trap": "no",
                        "counter": "no", "play_out": "no"}
MARKING = ["zonal", "man", "mixed"]
BENCH = 7
NEW_FORMATION_KEEPS, INSTRUCTION_COST, FADE = 0.3, 0.03, 0.005


def default_roles(formation: str) -> dict:
    return {key: [next(iter(ROLES[group])), ROLES[group][next(iter(ROLES[group]))][1][0]]
            for key, group, _, _ in FORMATIONS[formation]}


def load(row: sqlite3.Row) -> dict:
    t = dict(row)
    for k in ("instructions", "roles", "lineup", "bench", "setpieces"):
        t[k] = json.loads(row[k])
    return t


def tactics(c: sqlite3.Row) -> list[dict]:
    rows = game.run("SELECT * FROM tactic WHERE club = ? ORDER BY id", (c["id"],))
    if not rows:
        create(c, "Main tactic", "4-4-2", familiarity=c["familiarity"])
        rows = game.run("SELECT * FROM tactic WHERE club = ? ORDER BY id", (c["id"],))
        game.run("UPDATE tactic SET active = 1 WHERE id = ?", (rows[0]["id"],))
        rows = game.run("SELECT * FROM tactic WHERE club = ? ORDER BY id", (c["id"],))
    return [load(r) for r in rows]


def get(c: sqlite3.Row, tid: int) -> dict:
    for t in tactics(c):
        if t["id"] == tid:
            return t
    raise GameError("No such tactic.")


def active(c: sqlite3.Row) -> dict:
    ts = tactics(c)
    return next((t for t in ts if t["active"]), ts[0])


def create(c: sqlite3.Row, name: str, formation: str, familiarity: float = 0.0, copy_of: dict | None = None) -> int:
    name = " ".join(name.split())[:40] or "Tactic"
    if formation not in FORMATIONS:
        raise GameError("Pick a formation.")
    src = copy_of or {"instructions": DEFAULT_INSTRUCTIONS, "roles": default_roles(formation), "lineup": {}, "bench": [],
                      "setpieces": {"marking": "zonal"}}
    if game.run("SELECT COUNT(*) FROM tactic WHERE club = ?", (c["id"],))[0][0] >= 6:
        raise GameError("Six tactics is plenty: delete one first.")
    game.run("""INSERT INTO tactic (club, name, formation, active, familiarity, instructions, roles, lineup, bench, setpieces)
                VALUES (?,?,?,0,?,?,?,?,?,?)""",
             (c["id"], name, formation, familiarity, json.dumps(src["instructions"]), json.dumps(src["roles"]),
              json.dumps(src["lineup"]), json.dumps(src["bench"]), json.dumps(src["setpieces"])))
    return game.run("SELECT last_insert_rowid()")[0][0]


def duplicate(c: sqlite3.Row, tid: int) -> int:
    t = get(c, tid)
    return create(c, f"{t['name']} (copy)", t["formation"], t["familiarity"], copy_of=t)


def delete(c: sqlite3.Row, tid: int) -> None:
    t = get(c, tid)
    if t["active"]:
        raise GameError("Make another tactic the main one first.")
    game.run("DELETE FROM tactic WHERE id = ?", (tid,))


def make_active(c: sqlite3.Row, tid: int) -> None:
    get(c, tid)
    game.run("UPDATE tactic SET active = (id = ?) WHERE club = ?", (tid, c["id"]))


def squad_ids(c: sqlite3.Row) -> set:
    return {r["player"] for r in game.run("SELECT player FROM signed WHERE club = ?", (c["id"],))}


def save(c: sqlite3.Row, tid: int, form: dict) -> None:
    """Save everything from the tactics form; familiarity drops for each change."""
    t = get(c, tid)
    mine = squad_ids(c)
    formation = form.get("formation", t["formation"])
    if formation not in FORMATIONS:
        raise GameError("Pick a formation.")
    fam = t["familiarity"]
    roles = t["roles"] if formation == t["formation"] else default_roles(formation)
    if formation != t["formation"]:
        fam *= NEW_FORMATION_KEEPS
    lineup, used = {}, set()
    for key, group, _, _ in FORMATIONS[formation]:
        role, duty = form.get(f"role_{key}", roles[key][0]), form.get(f"duty_{key}", roles[key][1])
        if role not in ROLES[group]:
            role = next(iter(ROLES[group]))
        if duty not in ROLES[group][role][1]:
            duty = ROLES[group][role][1][0]
        if formation == t["formation"] and [role, duty] != t["roles"].get(key):
            fam -= INSTRUCTION_COST / 2
        roles[key] = [role, duty]
        pid = form.get(f"player_{key}", "")
        if pid:
            if pid not in mine:
                raise GameError("Only your own players can be picked.")
            if pid in used:
                raise GameError("A player can only fill one position.")
            used.add(pid)
            lineup[key] = pid
    bench = []
    for i in range(BENCH):
        pid = form.get(f"bench_{i}", "")
        if pid:
            if pid not in mine or pid in used:
                raise GameError("The bench can't repeat players or include the starting XI.")
            used.add(pid)
            bench.append(pid)
    instructions = {}
    for k, options in INSTRUCTIONS.items():
        v = form.get(k, t["instructions"].get(k, DEFAULT_INSTRUCTIONS[k]))
        if v not in options:
            raise GameError(f"Pick a value for {k.replace('_', ' ')}.")
        if v != t["instructions"].get(k):
            fam -= INSTRUCTION_COST
        instructions[k] = v
    setpieces = {}
    for k in ("captain", "vice_captain", "penalties", "free_kicks", "corners_left", "corners_right"):
        pid = form.get(k, "")
        if pid and pid not in mine:
            raise GameError("Set-piece takers and captains must be your players.")
        setpieces[k] = pid or None
    setpieces["marking"] = form.get("marking", "zonal") if form.get("marking", "zonal") in MARKING else "zonal"
    name = " ".join(form.get("name", t["name"]).split())[:40] or t["name"]
    game.run("""UPDATE tactic SET name = ?, formation = ?, familiarity = ?, instructions = ?, roles = ?, lineup = ?, bench = ?,
                setpieces = ? WHERE id = ?""",
             (name, formation, max(0.0, fam), json.dumps(instructions), json.dumps(roles), json.dumps(lineup),
              json.dumps(bench), json.dumps(setpieces), tid))


def fit(p: dict, group: str) -> float:
    if group in NATURAL[p["position"]]:
        return 1.0
    return 0.85 if group in DECENT[p["position"]] else 0.6


WIDE = {"FB", "WB", "WM", "W"}
INVERTED = {"inverted_fb", "inside_forward", "inverted_winger"}  # roles that cut inside onto the stronger foot
WRONG_FOOT = 0.92


def foot_fit(p: dict, group: str, role: str, x: float = 50) -> float:
    """Wide players cross and run the line with the foot nearest it (a left-footer on the left); inverted roles want
    the other foot, to cut inside. Two-footed players and central positions don't care."""
    foot = p.get("foot", "right")
    if group not in WIDE or 30 <= x <= 70 or foot == "both":
        return 1.0
    natural = foot == ("left" if x < 50 else "right")
    return 1.0 if natural != (role in INVERTED) else WRONG_FOOT


def role_rating(p: dict, group: str, role: str, x: float = 50) -> int:
    """x is where the position is across the pitch (0 left touchline, 100 right): it decides the foot that suits it."""
    weights = ROLES[group][role][2]
    raw = sum(p["attrs"][a] * w for a, w in weights.items()) / sum(weights.values())
    return round(raw * fit(p, group) * foot_fit(p, group, role, x))


def pick_best(c: sqlite3.Row, tid: int) -> None:
    """Let the assistant (or you) pick the strongest fit XI and bench for this tactic's roles."""
    t = get(c, tid)
    pool = [players.true_player(c["seed"], pid) for pid in squad_ids(c)]
    pool = [p for p in pool if not p.get("injury_weeks")]
    lineup, used = {}, set()
    # strongest (position, player) pairs first, so a forward isn't spent at centre-back while a defender sits out
    pairs = sorted(((role_rating(p, group, t["roles"][key][0], x), key, p["id"]) for key, group, x, _ in FORMATIONS[t["formation"]]
                    for p in pool), reverse=True)
    for _, key, pid in pairs:
        if key not in lineup and pid not in used:
            lineup[key] = pid
            used.add(pid)
    bench = [p["id"] for p in sorted((p for p in pool if p["id"] not in used), key=lambda p: -p["overall"])][:BENCH]
    game.run("UPDATE tactic SET lineup = ?, bench = ? WHERE id = ?", (json.dumps(lineup), json.dumps(bench), tid))


def assessment(c: sqlite3.Row, t: dict) -> dict:
    """The assistant manager's view: XI strength, gaps, and how well the instructions suit the players. A better
    assistant (tactical knowledge) notices more; without one you get only the obvious."""
    team = staff.team(c)
    assistant = max((s for s in team if s["role"] == "assistant"), key=lambda s: s["attrs"]["tactical_knowledge"], default=None)
    insight = assistant["attrs"]["tactical_knowledge"] if assistant else 6
    xi = []
    for key, group, x, y in FORMATIONS[t["formation"]]:
        pid = t["lineup"].get(key)
        p = players.true_player(c["seed"], pid) if pid else None
        role, duty = t["roles"][key]
        xi.append({"key": key, "group": group, "x": x, "y": y, "role": role, "duty": duty, "p": p,
                   "rating": role_rating(p, group, role, x) if p else 0, "fit": fit(p, group) if p else 0,
                   "foot": foot_fit(p, group, role, x) if p else 1})
    notes = []
    empty = [s["key"] for s in xi if not s["p"]]
    if empty:
        notes.append(f"No one picked at {', '.join(empty)}.")
    for s in xi:
        if s["p"] and s["p"].get("injury_weeks"):
            notes.append(f"{s['p']['name']} is injured.")
        if s["p"] and s["fit"] < 0.7:
            notes.append(f"{s['p']['name']} is a {s['p']['position']} playing at {s['key']}: he'll struggle there.")
    picked = [s["p"] for s in xi if s["p"]]
    ins = t["instructions"]
    if picked and insight >= 6:
        avg = lambda a, ps=picked: sum(p["attrs"][a] for p in ps) / len(ps)
        if ins["pressing"] == "high" and avg("stamina") < 45:
            notes.append("Pressing high with this little stamina: they'll be dead on their feet after an hour.")
        defenders = [s["p"] for s in xi if s["p"] and s["group"] in ("CB", "FB", "WB")]
        if ins["line"] == "high" and defenders and avg("pace", defenders) < 45:
            notes.append("A high line with slow defenders invites balls in behind.")
        if insight >= 10:
            back = [s["p"] for s in xi if s["p"] and s["group"] in ("GK", "CB")]
            if ins["play_out"] == "yes" and back and avg("passing", back) < 40:
                notes.append("Playing out from the back needs defenders who can pass; ours can't really.")
            if ins["passing"] == "direct" and not any(s["role"] == "target_man" for s in xi) and avg("aerial") < 50:
                notes.append("Direct balls with nobody to win them in the air: think about a target man.")
            if ins["width"] == "wide":
                wide = [s["p"] for s in xi if s["p"] and s["group"] in ("WM", "W", "WB", "FB")]
                if wide and avg("pace", wide) < 45:
                    notes.append("Playing wide, but the wide players lack pace.")
        if insight >= 14:
            if ins["mentality"] in ("attacking", "very attacking") and ins["line"] == "deep":
                notes.append("An attacking mentality with a deep line stretches the team between the lines.")
            if ins["counter"] == "yes" and avg("pace") < 45:
                notes.append("Counter-attacking needs quick players going forward.")
    if not t["setpieces"].get("penalties") and picked:
        notes.append("No penalty taker chosen.")
    if not t["setpieces"].get("captain") and picked:
        notes.append("No captain chosen.")
    strength = round(sum(s["rating"] for s in xi) / len(xi)) if xi else 0
    return {"xi": xi, "notes": notes, "strength": strength, "assistant": assistant["name"] if assistant else None,
            "effective": round(strength * (0.85 + 0.15 * t["familiarity"]))}


def add_familiarity(c: sqlite3.Row, amount: float) -> None:
    """Training on the main tactic; the others fade a little."""
    a = active(c)
    game.run("UPDATE tactic SET familiarity = MIN(1.0, familiarity + ?) WHERE id = ?", (amount, a["id"]))
    game.run("UPDATE tactic SET familiarity = MAX(0.0, familiarity - ?) WHERE club = ? AND id != ?", (FADE, c["id"], a["id"]))


def drop_player(c: sqlite3.Row, pid: str) -> None:
    """A player leaves the club: take him out of every tactic."""
    for t in tactics(c):
        lineup = {k: v for k, v in t["lineup"].items() if v != pid}
        bench = [b for b in t["bench"] if b != pid]
        sp = {k: (None if v == pid else v) for k, v in t["setpieces"].items()}
        game.run("UPDATE tactic SET lineup = ?, bench = ?, setpieces = ? WHERE id = ?",
                 (json.dumps(lineup), json.dumps(bench), json.dumps(sp), t["id"]))


def planner(c: sqlite3.Row, squad: list[dict], reports: list[dict]) -> dict:
    """Everything the squad planner needs in the browser. Scouted players carry only the scouts' estimate ranges,
    never their true attributes."""
    t = active(c)
    pool = [{"id": p["id"], "name": p["name"], "pos": p["position"], "age": p["age"], "mine": True, "foot": p["foot"],
             "lo": p["attrs"], "hi": p["attrs"], "ovr": [p["overall"], p["overall"]], "inj": bool(p.get("injury_weeks"))}
            for p in squad]
    pool += [{"id": p["id"], "name": p["name"], "pos": p["position"], "age": p["age"], "mine": False, "foot": p["foot"],
              "lo": {a: r[0] for a, r in p["est_attrs"].items()}, "hi": {a: r[1] for a, r in p["est_attrs"].items()},
              "ovr": list(p["est_overall"]), "inj": False} for p in reports if not p["mine"]]
    return {"formations": FORMATIONS, "roles": {g: {r: [v[0], v[2]] for r, v in rs.items()} for g, rs in ROLES.items()},
            "natural": {k: sorted(v) for k, v in NATURAL.items()}, "decent": {k: sorted(v) for k, v in DECENT.items()},
            "formation": t["formation"], "tactic_roles": t["roles"], "lineup": t["lineup"], "familiarity": t["familiarity"],
            "keeps": NEW_FORMATION_KEEPS, "players": pool}
