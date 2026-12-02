"""Training: the weekly plan, who turns up, how good the session is, fatigue, injuries, development and ageing.

The manager plans 7 days x 3 slots (morning, afternoon, evening); each slot is a session type and an intensity.
The plan repeats every week until changed. When the week is played:
- Attendance: amateurs can only come in the evening and at weekends, semi-pros also some weekday afternoons, pros
  to everything; professionalism decides whether an eligible player actually turns up; injured players only do
  recovery. Evening sessions on the club's own pitch need floodlights (it's dark after work).
- Quality: the best coach on the staff for that kind of session (or you, at 8/20), the facilities (training pitches,
  gym, pitch surface) and the intensity.
- Each attended session adds to the trained attributes' progress (a point of attribute every 1.0), scaled by age,
  professionalism and how far the player is from his potential; players over 29 slowly lose physical attributes.
- Fatigue builds with intensity and eases with rest; tired players on hard sessions get injured more, less so with
  a good physio and sports scientist; the doctor shortens time out.
- Players age a year at the start of each season.
"""
import json
import sqlite3

from world import facilities, finance, game, gen, players, staff
from world.game import round5

DAYS = finance.DAYS
SLOTS = ["morning", "afternoon", "evening"]
INTENSITY = {"low": (0.6, 3), "normal": (1.0, 6), "high": (1.4, 10)}  # development multiplier, fatigue per session
# session -> (label, {attribute: weight}, coach attribute, needs, fatigue change, sharpness, fitness, morale)
SESSIONS = {
    "none": ("No session", {}, None, None, 0, 0, 0, 0),
    "rest": ("Rest", {}, None, None, -12, 0, 0, 0),
    "recovery": ("Recovery", {}, "coaching_fitness", None, -8, 0, 0, 0),
    "endurance": ("Endurance", {"stamina": 1.0}, "coaching_fitness", "pitch", 2, 0, 3, 0),
    "strength": ("Strength (gym)", {"strength": 1.0, "aerial": 0.3}, "coaching_fitness", "gym", 2, 0, 2, 0),
    "speed": ("Speed and agility", {"pace": 0.8, "agility": 0.8}, "coaching_fitness", "pitch", 3, 0, 2, 0),
    "technique": ("Technique", {"technique": 1.0, "agility": 0.2}, "coaching_technical", "pitch", 0, 1, 0, 0),
    "passing": ("Passing", {"passing": 1.0, "vision": 0.4}, "coaching_technical", "pitch", 0, 1, 0, 0),
    "finishing": ("Finishing", {"composure": 0.6, "technique": 0.5}, "coaching_attack", "pitch", 0, 2, 0, 0),
    "goalkeeping": ("Goalkeeping", {"agility": 0.7, "aerial": 0.6, "composure": 0.5}, "coaching_gk", "pitch", 0, 2, 0, 0),
    "defending": ("Defensive shape", {"aerial": 0.4, "strength": 0.3, "composure": 0.4}, "coaching_defence", "pitch", 0, 1, 0, 0),
    "attacking": ("Attacking movement", {"vision": 0.6, "pace": 0.3, "composure": 0.2}, "coaching_attack", "pitch", 0, 1, 0, 0),
    "tactics": ("Tactics", {"vision": 0.4, "composure": 0.3}, "coaching_tactical", "pitch", -1, 1, 0, 0),
    "set_pieces": ("Set pieces", {"aerial": 0.5, "passing": 0.4}, "coaching_tactical", "pitch", -1, 1, 0, 0),
    "match_practice": ("Match practice", {a: 0.15 for a in gen.ATTRS}, "coaching_tactical", "pitch", 3, 6, 2, 0),
    "friendly": ("Friendly match", {a: 0.1 for a in gen.ATTRS}, "coaching_tactical", "pitch", 8, 12, 2, 1),
    "bonding": ("Team bonding", {}, "coaching_mental", None, -4, 0, 0, 2),
    "video": ("Video analysis", {"vision": 0.5, "composure": 0.4}, "tactical_knowledge", "analysis", -2, 0, 0, 0),
}
PITCH_SESSIONS = {k for k, v in SESSIONS.items() if v[3] == "pitch"}
GK_ONLY = {"goalkeeping"}
MANAGER_COACHING = 8
INJURIES = [("knock", 1, 1, 30), ("bruised thigh", 1, 2, 20), ("sprained ankle", 2, 4, 15), ("groin strain", 2, 5, 10),
            ("hamstring strain", 3, 6, 10), ("broken toe", 4, 6, 6), ("twisted knee", 4, 8, 6), ("ligament damage", 12, 30, 3)]
SURFACE_RISK = {0: 1.2, 1: 1.4, 2: 1.0, 3: 0.9, 4: 1.1}  # main pitch level (0 = rented public pitch)
POSITION_WEEKS = 1.0  # progress needed to learn a new position
DEFAULT_PLAN = {(1, 2): ("technique", "normal"), (3, 2): ("tactics", "normal"), (5, 0): ("match_practice", "normal"),
                (6, 0): ("rest", "low")}  # Tue and Thu evenings, Saturday morning, Sunday off


def plan(c: sqlite3.Row) -> dict:
    rows = game.run("SELECT * FROM training_plan WHERE club = ?", (c["id"],))
    if not rows:
        return {(d, s): DEFAULT_PLAN.get((d, s), ("none", "normal")) for d in range(7) for s in range(3)}
    got = {(r["day"], r["slot"]): (r["session"], r["intensity"]) for r in rows}
    return {(d, s): got.get((d, s), ("none", "normal")) for d in range(7) for s in range(3)}


def set_plan(c: sqlite3.Row, new: dict) -> None:
    for (d, s), (session, intensity) in new.items():
        if session not in SESSIONS or intensity not in INTENSITY or not (0 <= d < 7 and 0 <= s < 3):
            raise game.GameError("That plan has a session the club doesn't know.")
        need = SESSIONS[session][3]
        if need in ("gym", "analysis") and not facilities.open_level(c, need):
            raise game.GameError(f"{SESSIONS[session][0]} needs a {facilities.CATALOGUE[need][0].lower()}.")
    with game.transaction():
        game.run("DELETE FROM training_plan WHERE club = ?", (c["id"],))
        for (d, s), (session, intensity) in new.items():
            game.run("INSERT INTO training_plan (club, day, slot, session, intensity) VALUES (?,?,?,?,?)",
                     (c["id"], d, s, session, intensity))


def can_attend(contract_type: str, day: int, slot: int) -> float:
    """Chance the contract lets him be there at all (before professionalism)."""
    weekend = day >= 5
    if contract_type == "pro" or weekend:
        return 1.0
    if slot == 2:
        return 1.0
    if contract_type == "semi-pro" and slot == 1:
        return 0.5
    return 0.0


def dark_evenings(c: sqlite3.Row, week: int) -> bool:
    """Is it dark at training time after work? Always near the tropics; in winter further from the equator."""
    lat = gen.region(c["seed"], c["district"]).lat or 0
    if abs(lat) < 35:
        return True
    w = finance.week_of_season(week)
    winter_north = w <= 10 or w >= 40  # the season starts in early autumn (northern calendar)
    return winter_north if lat > 0 else 14 <= w <= 36


def coach_for(c: sqlite3.Row, attr: str | None, team: list) -> tuple[str, int]:
    if not attr:
        return "", 10
    coaches = [s for s in team if s["role"] in ("assistant", "coach", "gk_coach", "fitness", "set_piece", "analyst")]
    best = max(coaches, key=lambda s: s["attrs"][attr], default=None)
    if best and best["attrs"][attr] > MANAGER_COACHING:
        return best["name"], best["attrs"][attr]
    return "you", MANAGER_COACHING


def facility_factor(c: sqlite3.Row, session: str) -> float:
    f = 1 + 0.1 * facilities.open_level(c, "training") + 0.05 * max(0, facilities.open_level(c, "pitch") - 1)
    if session == "strength":
        f += 0.15 * facilities.open_level(c, "gym")
    if session == "video":
        f += 0.15 * facilities.open_level(c, "analysis")
    return f


def age_factor(age: int) -> float:
    return 1.3 if age <= 20 else 1.0 if age <= 23 else 0.6 if age <= 27 else 0.25 if age <= 30 else 0.0


def session_count(c: sqlite3.Row) -> int:
    return sum(1 for (session, _) in plan(c).values() if session in PITCH_SESSIONS)


def pitch_rent(c: sqlite3.Row) -> int:
    """Public pitch bookings: about a fifth of a week's local income per session."""
    return round5(finance.week_income(c) * 0.2) * session_count(c)


def run_week(c: sqlite3.Row) -> None:
    """Play the week's training."""
    c = game.club_by_id(c["id"])
    week, team = c["week"], staff.team(c)
    if not c["ai"] and c["focus_auto"] and suggest_focus(c):
        use_suggested_focus(c)  # you've left individual focuses to the staff
    p_plan = plan(c)
    own_pitch = facilities.open_level(c, "pitch")
    lights = facilities.open_level(c, "floodlights") or not own_pitch  # the public pitch is floodlit
    physio = max([s["attrs"]["physiotherapy"] for s in team if s["role"] in ("physio", "doctor")] or [0])
    scientist = max([s["attrs"]["sports_science"] for s in team if s["role"] in ("scientist", "fitness")] or [0])
    doctor = max([s["attrs"]["physiotherapy"] for s in team if s["role"] == "doctor"] or [0])
    squad = [(k, players.ensure_state(c["seed"], k["player"])) for k in game.run("SELECT * FROM signed WHERE club = ?", (c["id"],))]
    if week > 1 and finance.week_of_season(week) == 1:
        for k, s in squad:
            game.run("UPDATE player_state SET age = age + 1 WHERE seed = ? AND player = ?", (c["seed"], k["player"]))
    familiarity = 0.0
    from world import matchday
    match_week = matchday.has_match(c, week)
    for k, _ in squad:
        pid = k["player"]
        s = players.state(c["seed"], pid)
        p = players.true_player(c["seed"], pid)
        attrs, progress = json.loads(s["attrs"]), json.loads(s["progress"] or "{}")
        fatigue, sharp, fit, morale = s["fatigue"], s["sharpness"], s["fitness"], s["morale"]
        injury, inj_weeks = s["injury"], s["injury_weeks"]
        position, pos_progress = s["position"], s["pos_progress"]
        attended = trained = 0
        days_on = set()
        prof = 0.6 + p["professionalism"] / 25
        headroom = max(0.0, min(1.0, (p["potential"] - p["overall"]) / 8))
        for d in range(7):
            for sl in range(3):
                session, intensity = p_plan[(d, sl)]
                if session == "none" or (match_week and d == 5):  # Saturday is matchday
                    continue
                label, weights, coach_attr, need, fat, shp, fitn, mor = SESSIONS[session]
                r = gen.rng(c["token"], pid, week, d, sl)
                if sl == 2 and need == "pitch" and dark_evenings(c, week) and not lights:
                    continue  # too dark: the session doesn't happen
                if session in GK_ONLY and p["position"] != "GK":
                    continue
                if r.random() > can_attend(k["type"], d, sl):
                    continue
                if r.random() > 0.55 + p["professionalism"] / 40 + (0.1 if k["type"] == "pro" else 0):
                    continue
                if inj_weeks and session not in ("recovery", "rest", "video", "bonding"):
                    continue
                attended += 1
                days_on.add(d)
                mult, fat_cost = INTENSITY[intensity]
                fatigue = max(0, min(100, fatigue + (fat_cost if fat >= 0 else 0) + fat))
                sharp = max(0, min(100, sharp + shp))
                fit = max(0, min(100, fit + fitn * mult))
                morale = max(1, min(20, morale + (1 if mor and r.random() < 0.5 * mor else 0)))
                if weights:
                    trained += 1
                    _, coach = coach_for(c, coach_attr, team)
                    quality = coach / 20 * facility_factor(c, session)
                    gain = 0.12 * quality * mult * age_factor(p["age"]) * prof * headroom
                    focus = s["focus"]
                    for a, w in weights.items():
                        progress[a] = progress.get(a, 0.0) + gain * w * (1.6 if focus == a else 1.0)
                    if focus and focus.startswith("position:"):
                        pos_progress += 0.012 * quality * mult * prof
                    # the main tactic gets more familiar: tactics sessions most, practice matches a little
                    familiarity += {"tactics": 0.04, "match_practice": 0.015, "friendly": 0.015}.get(session, 0) \
                        * quality * mult / max(1, len(squad))
                # injuries: hard sessions on tired legs, softened by the physio and sports scientist
                if need == "pitch" and not inj_weeks:
                    risk = 0.0015 * mult ** 2 * (1 + fatigue / 50) * SURFACE_RISK[own_pitch] \
                        * (1 - physio / 20 * 0.4) * (1 - scientist / 20 * 0.2)
                    if r.random() < risk:
                        name, lo, hi, _ = r.choices(INJURIES, [w for *_, w in INJURIES])[0]
                        inj_weeks = max(1, round(r.randint(lo, hi) * (1 - doctor / 20 * 0.2)))
                        injury = name
                        finance.diary(c["id"], week, d + 1, f"{p['name']} picked up a {name} in {label.lower()} "
                                                            f"({inj_weeks} week{'s' if inj_weeks > 1 else ''} out).")
        # ageing bodies: physical attributes slip after 29, faster each year
        if p["age"] >= 30:
            for a in ("pace", "stamina", "strength", "agility"):
                progress[a] = progress.get(a, 0.0) - 0.02 * (p["age"] - 29)
        if not trained:
            fit = max(30, fit - 2)
        sharp = max(0, sharp - 3)  # sharpness fades without matches
        fatigue = max(0, fatigue - 6 * (7 - len(days_on)))  # days off let the legs recover
        gains = []
        for a in list(progress):
            while progress[a] >= 1 and attrs[a] < 99:
                attrs[a] += 1
                progress[a] -= 1
                gains.append(a)
            while progress[a] <= -1 and attrs[a] > 1:
                attrs[a] -= 1
                progress[a] += 1
        if focus_position := (s["focus"] or "").partition("position:")[2]:
            if pos_progress >= POSITION_WEEKS:
                position, pos_progress = focus_position, 0.0
                finance.diary(c["id"], week, 7, f"{p['name']} can now play as {focus_position}.")
        if gains:
            finance.diary(c["id"], week, 7, f"{p['name']} improved: {', '.join(gains)}.")
        game.run("""UPDATE player_state SET attrs = ?, progress = ?, fatigue = ?, sharpness = ?, fitness = ?, morale = ?,
                    injury = ?, injury_weeks = ?, position = ?, pos_progress = ?, last_sessions = ? WHERE seed = ? AND player = ?""",
                 (json.dumps(attrs), json.dumps({a: round(v, 4) for a, v in progress.items()}), int(fatigue), int(sharp),
                  int(fit), morale, injury, inj_weeks, position, pos_progress, attended, c["seed"], pid))
        if not c["ai"]:  # a weekly snapshot for the player page's progress chart
            game.run("INSERT OR REPLACE INTO player_history (seed, player, week, overall, attrs) VALUES (?,?,?,?,?)",
                     (c["seed"], pid, week, gen.overall(position or p["position"], attrs), json.dumps(attrs)))
    if squad:
        from world import tactics
        tactics.add_familiarity(c, familiarity)
    finance.diary(c["id"], week, 7, f"Training: {sum(1 for v in p_plan.values() if v[0] != 'none')} sessions planned, "
                                    f"{sum(players.state(c['seed'], k['player'])['last_sessions'] for k, _ in squad)} "
                                    f"player-sessions attended.")


def set_focus(c: sqlite3.Row, pid: str, focus: str) -> None:
    k = game.signed_by(c["seed"], pid)
    if not k or k["club"] != c["id"]:
        raise game.GameError("He isn't your player.")
    ok = focus == "" or focus in gen.ATTRS or focus.partition("position:")[2] in gen.WEIGHTS
    if not ok:
        raise game.GameError("Pick an attribute or a position.")
    game.run("UPDATE player_state SET focus = ?, pos_progress = 0 WHERE seed = ? AND player = ?",
             (focus or None, c["seed"], pid))


COACHES = ("assistant", "coach")


def suggest_focus(c: sqlite3.Row) -> dict | None:
    """Your assistant's or first-team coach's pick of an individual focus for each player: an attribute that matters
    for his position and has room to grow; a better coach (coaching average) also picks ones this week's plan actually
    trains, so the focus pays off. None without such staff."""
    team = [s for s in staff.team(c) if s["role"] in COACHES]
    if not team:
        return None
    coach = max(team, key=lambda s: sum(s["attrs"][a] for a in ("coaching_attack", "coaching_defence", "coaching_technical",
                                                              "coaching_tactical", "coaching_fitness")))
    skill = sum(coach["attrs"][a] for a in ("coaching_attack", "coaching_defence", "coaching_technical", "coaching_tactical",
                                             "coaching_fitness")) / 5
    trained = {a for (session, _) in plan(c).values() for a, w in SESSIONS[session][1].items() if w >= 0.4}
    out = {}
    for p in game.squad(c):
        weights = gen.WEIGHTS[p["position"]]
        def score(a):
            room = 100 - p["attrs"][a]
            return weights[a] * room * (1.5 if skill >= 10 and a in trained else 1.0)
        best = max(weights, key=score)
        why = f"{best} matters for a {p['position']}" + (" and this week's plan trains it" if skill >= 10 and best in trained else "")
        out[p["id"]] = {"focus": best, "why": why}
    return {"by": coach["name"], "role": coach["label"], "skill": round(skill), "players": out}


def use_suggested_focus(c: sqlite3.Row) -> int:
    """Put the staff's suggested focuses in place; returns how many changed."""
    sug = suggest_focus(c)
    if not sug:
        raise game.GameError("Hire an assistant manager or a first-team coach and they'll set individual focuses.")
    n = 0
    for pid, x in sug["players"].items():
        s = players.state(c["seed"], pid)
        if s and (s["focus"] or "") != x["focus"] and not (s["focus"] or "").startswith("position:"):  # learning a position stays yours
            set_focus(c, pid, x["focus"])
            n += 1
    return n


def report(c: sqlite3.Row) -> dict:
    """What training has done: last week (the two latest weekly snapshots) and this season so far (since the first
    snapshot of the season), per player and for the squad."""
    season_start = c["week"] - finance.week_of_season(c["week"]) + 1
    rows, team_week, team_season = [], 0, 0
    for p in game.squad(c):
        h = game.run("SELECT week, overall, attrs FROM player_history WHERE seed = ? AND player = ? ORDER BY week", (c["seed"], p["id"]))
        if not h:
            continue
        diff = lambda a, b: {k: json.loads(b)[k] - json.loads(a).get(k, json.loads(b)[k]) for k in json.loads(b)
                             if json.loads(b)[k] != json.loads(a).get(k, json.loads(b)[k])}
        week = diff(h[-2]["attrs"], h[-1]["attrs"]) if len(h) > 1 else {}
        first = next((r for r in h if r["week"] >= season_start), h[0])
        season = diff(first["attrs"], h[-1]["attrs"])
        team_week += sum(week.values())
        team_season += sum(season.values())
        rows.append({"id": p["id"], "name": p["name"], "position": p["position"], "age": p["age"], "sessions": p.get("last_sessions") or 0,
                     "focus": p.get("focus"), "week": week, "season": season, "overall": h[-1]["overall"],
                     "overall_season": h[-1]["overall"] - first["overall"]})
    rows.sort(key=lambda r: -sum(r["season"].values()))
    return {"rows": rows, "team_week": team_week, "team_season": team_season}


# which sessions work on which attribute, for the assistant's plans
WORKS_ON = {"stamina": "endurance", "strength": "strength", "pace": "speed", "agility": "speed", "technique": "technique",
            "passing": "passing", "vision": "attacking", "composure": "finishing", "aerial": "defending"}


def propose(c: sqlite3.Row) -> dict | None:
    """The assistant manager's suggested week: sessions when the squad can actually come, aimed at its weakest
    attributes, with rest after the weekend's match and light work before it. How much he takes into account
    depends on his tactical knowledge and man-management (as with his tactics advice). None without an assistant."""
    from world import tactics
    team = staff.team(c)
    a = max((s for s in team if s["role"] == "assistant"), key=lambda s: s["attrs"]["tactical_knowledge"], default=None)
    if not a:
        return None
    insight = (a["attrs"]["tactical_knowledge"] + a["attrs"]["man_management"]) / 2
    squad = game.squad(c)
    types = [p["contract"]["type"] for p in squad] or ["amateur"]
    fatigue = sum(p.get("fatigue", 0) for p in squad) / max(1, len(squad))
    fam = tactics.active(c)["familiarity"]
    own_pitch = facilities.open_level(c, "pitch")
    usable_evening = not (own_pitch and dark_evenings(c, c["week"]) and not facilities.open_level(c, "floodlights"))
    has = {k: bool(facilities.open_level(c, k)) for k in ("gym", "analysis")}
    reasons = []

    def turnout(d, s):
        if s == 2 and not usable_evening:
            return 0
        return sum(can_attend(t, d, s) for t in types) / len(types)
    # weakest attributes across the squad (what training can still move)
    avg = {x: sum(p["attrs"][x] for p in squad) / len(squad) for x in gen.ATTRS} if squad else {x: 50 for x in gen.ATTRS}
    weak = sorted(WORKS_ON, key=lambda x: avg[x])
    focus = []
    for x in weak:
        sess = WORKS_ON[x]
        if sess == "strength" and not has["gym"]:
            continue
        if sess not in focus:
            focus.append(sess)
        if len(focus) == (3 if insight >= 10 else 2):
            break
    reasons.append(f"Our weakest areas are {', '.join(x for x in weak[:3])}: sessions aimed there.")
    # how much to do: amateurs can't come often, and pitch bookings cost money
    pros = types.count("pro") / len(types)
    wanted = 4 + round(4 * pros)
    if not own_pitch and insight >= 10:
        wanted = min(wanted, 5)
        reasons.append("We rent the public pitch by the session, so I've kept the bookings down.")
    queue = []
    rv = json.loads(c["review"]) if c["review"] else None
    if rv and rv.get("work") and c["week"] - rv.get("week", 0) <= 2:  # after the last match: what it showed up
        queue += [(w, "normal") for w in rv["work"] if w in SESSIONS]
        reasons.insert(0, f"After we {rv['result']} {rv['score']} v {rv['opponent']}: {'; '.join(rv['why'])}. "
                          f"So: {' and '.join(SESSIONS[w][0].lower() for w in rv['work'])} first.")
    if fam < 0.7 or insight < 10:
        queue.append(("tactics", "normal"))
        if fam < 0.7:
            reasons.append(f"Tactical familiarity is only {round(fam * 100)}%: a tactics session helps it grow.")
    queue += [(f, "normal") for f in focus]
    queue.append(("match_practice", "normal"))
    queue += [(f, "normal") for f in focus]
    if any(p["position"] == "GK" for p in squad) and any(s["role"] == "gk_coach" for s in team):
        queue.insert(1, ("goalkeeping", "normal"))
        reasons.append("A goalkeeping session so the keepers get specialist work.")
    intensity = "normal"
    if insight >= 10 and fatigue > 35:
        intensity = "low"
        reasons.append(f"The squad is tired ({round(fatigue)}% fatigue): I'd keep it light this week.")
    elif insight >= 14 and fatigue < 15 and pros >= 0.5:
        intensity = "high"
        reasons.append("They're fresh and mostly full-time: we can push harder.")
    # slots: best turnout first, weekdays before the weekend; Friday light, Saturday is match day, Sunday rest
    slots = sorted(((d, s) for d in range(5) for s in range(3) if turnout(d, s) >= 0.5),
                   key=lambda k: (-turnout(*k), k[0] == 4, k))
    new = {(d, s): ("none", "normal") for d in range(7) for s in range(3)}
    new[(6, 0)] = ("recovery" if insight >= 6 else "rest", "low")
    used_days = set()
    for d, s in slots:
        if not queue or len([v for v in new.values() if v[0] in PITCH_SESSIONS]) >= wanted:
            break
        if d in used_days and insight >= 6:
            continue  # one session a day: players need the time between
        sess, _ = queue.pop(0)
        new[(d, s)] = (sess, "low" if d == 4 else intensity)
        used_days.add(d)
    if insight >= 6:
        reasons.append("Sunday is for recovery after the match; Friday's session is light so legs are fresh on Saturday.")
    if insight >= 10 and has["analysis"]:
        new[(0, 2 if usable_evening else 1)] = ("video", "low")
        reasons.append("Monday evening in the analysis room: video of the last match.")
    if pros < 0.5:
        reasons.append("Most of the squad has day jobs, so sessions are in the evenings and at the weekend.")
    return {"by": a["name"], "insight": round(insight), "plan": new, "reasons": reasons}


def overview(c: sqlite3.Row) -> dict:
    from world import tactics
    team = staff.team(c)
    coaches = {k: coach_for(c, v[2], team) for k, v in SESSIONS.items() if v[2]}
    types = [k["type"] for k in game.run("SELECT type FROM signed WHERE club = ?", (c["id"],))]
    return {"plan": plan(c), "coaches": coaches, "dark": dark_evenings(c, c["week"]),
            "lights": bool(facilities.open_level(c, "floodlights") or not facilities.open_level(c, "pitch")),
            "has": {k: bool(facilities.open_level(c, k)) for k in ("gym", "analysis")},
            "counts": {t: types.count(t) for t in players.TYPES}, "rent": pitch_rent(c),
            "familiarity": round(tactics.active(c)["familiarity"] * 100)}
