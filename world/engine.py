"""The match engine: a minute-by-minute simulation of a football match.

Each side plays its main tactic. A player's contribution is his role rating computed from his attributes as they are
on the day: fitness, sharpness, morale, tiredness (which grows during the match, faster with high pressing and low
stamina) and how well he fits the position. Familiarity with the tactic makes the whole team better; the home side
gets a lift. Team instructions shift the balance: mentality, pressing, tempo, passing, width, line, offside trap,
counter-attacking, playing out from the back and time-wasting all change how often and how well each side attacks.

Every minute one side has the ball (shared by midfield strength). Attacks can become chances (attack against
defence), long shots or offsides; shots are on target, saved, blocked or scored (xG decides); saves and blocks can
give corners; fouls bring free kicks, penalties and cards; tired players get injured more; the manager (or the
assistant, for a human club) makes substitutions in three windows. Out come events with commentary, stats and
player ratings. Everything is drawn from a seeded generator, so a stored match replays the same.
"""
import json
import math

from world import facilities, game, gen, players, tactics

ATTACK_GROUPS = {"ST": 5, "W": 3, "AM": 3, "WM": 1.5, "CM": 1, "DM": 0.4, "FB": 0.4, "WB": 0.5, "CB": 0.3, "GK": 0}
CREATE_GROUPS = {"AM": 3, "W": 2.5, "WM": 2, "CM": 2, "ST": 1, "WB": 1.2, "FB": 0.8, "DM": 0.8, "CB": 0.2, "GK": 0}
FOUL_GROUPS = {"CB": 3, "DM": 3, "FB": 2, "WB": 2, "CM": 2, "WM": 1, "AM": 1, "W": 1, "ST": 1, "GK": 0.1}
MID, ATT, DEF = ("DM", "CM", "WM", "AM"), ("AM", "W", "WM", "ST"), ("CB", "FB", "WB", "DM")
MENTALITY = {"very defensive": (0.7, 0.8), "defensive": (0.85, 0.9), "balanced": (1.0, 1.0), "positive": (1.1, 1.05),
             "attacking": (1.2, 1.12), "very attacking": (1.3, 1.22)}  # own chance factor, opponent chance factor
SUB_WINDOWS, MAX_SUBS = (60, 70, 80), 5
SWING_GOOD, SWING_BAD = 1.12, 0.92  # set pieces taken with the foot that curls the ball in, or away
SURFACE_INJURY = {0: 1.2, 1: 1.4, 2: 1.0, 3: 0.9, 4: 1.1}


def swing(p: dict, side: str | None) -> float:
    """A set piece from one side (left/right, the taker's view of the goal) curls best with the other foot: a right-footer
    swings corners from the left in towards goal (an inswinger) and bends free kicks from the left inside the post.
    Central free kicks and two-footed takers don't mind."""
    foot = p.get("foot", "right")
    if side is None or foot == "both":
        return SWING_GOOD if side else 1.0
    return SWING_GOOD if foot != side else SWING_BAD


def delivery(p: dict) -> float:
    """How well a taker puts the ball where it hurts (about 1 for an average passer)."""
    return 0.8 + p["attrs"]["passing"] / 250


def condition(p: dict, energy: float) -> float:
    """How much of his ability a player has on the day (0-1)."""
    return ((0.6 + 0.4 * p.get("fitness", 90) / 100) * (0.85 + 0.15 * p.get("sharpness", 50) / 100)
            * (0.95 + 0.1 * p.get("morale", 12) / 20) * (0.55 + 0.45 * energy / 100))


class Side:
    def __init__(self, club, home: bool, r):
        self.club, self.home, self.r = club, home, r
        self.t = tactics.active(club)
        self.ins = self.t["instructions"]
        squad = {pid: players.true_player(club["seed"], pid)
                 for pid in [s["player"] for s in game.run("SELECT player FROM signed WHERE club = ?", (club["id"],))]}
        fit_now = {pid: p for pid, p in squad.items() if not p.get("injury_weeks") and not p.get("banned")}
        self.on, used = {}, set()  # slot -> player dict
        groups = {k: g for k, g, _, _ in tactics.FORMATIONS[self.t["formation"]]}
        self.groups = groups
        self.xs = {k: x for k, _, x, _ in tactics.FORMATIONS[self.t["formation"]]}  # across the pitch: which foot suits
        for key, pid in self.t["lineup"].items():
            if pid in fit_now and key in groups:
                self.on[key] = fit_now[pid]
                used.add(pid)
        for key, group in groups.items():  # the assistant fills gaps with the best available fit
            if key not in self.on:
                pool = [p for pid, p in fit_now.items() if pid not in used]
                if pool:
                    best = max(pool, key=lambda p: tactics.role_rating(p, group, self.t["roles"][key][0], self.xs[key]))
                    self.on[key] = best
                    used.add(best["id"])
        self.bench = [fit_now[pid] for pid in self.t["bench"] if pid in fit_now and pid not in used]
        self.bench += sorted((p for pid, p in fit_now.items() if pid not in used and p not in self.bench),
                             key=lambda p: -p["overall"])[:max(0, 7 - len(self.bench))]
        self.energy = {p["id"]: 100 - p.get("fatigue", 0) * 0.5 for p in self.on.values()}
        self.energy.update({p["id"]: 100 - p.get("fatigue", 0) * 0.5 for p in self.bench})
        self.subs, self.windows, self.sent_off, self.injured = 0, 0, set(), set()
        self.minutes = {p["id"]: [0, None] for p in self.on.values()}  # id -> [from minute, to minute]
        self.familiarity = self.t["familiarity"]
        self.goals = 0
        self.stats = {"possession": 0, "shots": 0, "on_target": 0, "xg": 0.0, "corners": 0, "fouls": 0, "yellow": 0,
                      "red": 0, "offsides": 0, "saves": 0}
        self.yellows = {}

    def players_on(self):
        return [(k, p) for k, p in self.on.items() if p["id"] not in self.sent_off]

    def eff(self, key, p) -> float:
        group = self.groups[key]
        return tactics.role_rating(p, group, self.t["roles"][key][0], self.xs[key]) * condition(p, self.energy[p["id"]])

    def unit(self, groups) -> float:
        vals = [self.eff(k, p) for k, p in self.players_on() if self.groups[k] in groups]
        missing = max(0, sum(1 for k in self.groups if self.groups[k] in groups) - len(vals))
        return (sum(vals) / max(1, len(vals))) * (1 - 0.12 * missing) if vals else 5.0

    def lift(self) -> float:
        return (0.85 + 0.15 * self.familiarity) * (1.05 if self.home else 1.0) * (1 - 0.1 * len(self.sent_off))

    def strengths(self) -> dict:
        lift = self.lift()
        mid = self.unit(MID) * lift
        if self.ins["play_out"] == "yes":
            mid += 0.2 * self.unit(("CB", "GK"))
        if self.ins["pressing"] == "high":
            mid *= 1.06
        att = self.unit(ATT) * lift
        dfn = self.unit(DEF) * lift
        gk = next((self.eff(k, p) for k, p in self.players_on() if self.groups[k] == "GK"), 5.0)
        defenders = [p for k, p in self.players_on() if self.groups[k] in ("CB", "FB", "WB")]
        pace = sum(p["attrs"]["pace"] for p in defenders) / max(1, len(defenders))
        if self.ins["line"] == "high":
            dfn *= 1.04 if pace >= 50 else 0.9
        elif self.ins["line"] == "deep":
            dfn *= 1.05
        return {"mid": mid, "att": att, "def": dfn, "gk": gk}

    def pick(self, weights: dict, attr_fn, exclude=None):
        pool = [(k, p) for k, p in self.players_on() if p is not exclude]
        if not pool:
            return None, None
        w = [max(0.01, weights[self.groups[k]] * attr_fn(p)) for k, p in pool]
        return self.r.choices(pool, w)[0]


def score_lines():
    return {
        "goal": ["GOAL! {p} scores for {t}!", "{p} finds the net. {t} score!", "GOAL! {p} makes no mistake.",
                 "{p} fires it in! Goal for {t}."],
        "assist": ["Set up by {a}.", "{a} with the pass.", "Great ball from {a}."],
        "save": ["{gk} saves from {p}.", "Good stop by {gk} to deny {p}.", "{p} forces a save from {gk}."],
        "miss": ["{p} shoots wide.", "{p} drags it past the post.", "Over the bar from {p}.", "{p} can't keep it down."],
        "block": ["{p}'s shot is blocked.", "Blocked! {p} can't get it through."],
        "post": ["{p} hits the post!", "Off the woodwork from {p}!"],
        "corner": ["Corner to {t}."],
        "foul": ["Foul by {p}.", "{p} brings his man down."],
        "yellow": ["Yellow card for {p}.", "{p} is booked."],
        "red": ["RED CARD! {p} is sent off.", "{p} sees red!"],
        "second_yellow": ["Second yellow for {p}: he's off!"],
        "penalty": ["PENALTY to {t}! {p} is brought down.", "Penalty! {p} goes down in the box."],
        "pen_miss": ["{p} misses the penalty!", "{gk} saves {p}'s penalty!"],
        "offside": ["{p} is caught offside."],
        "injury": ["{p} is down injured.", "{p} pulls up, that looks painful."],
        "sub": ["Substitution for {t}: {p} on, {o} off."],
        "chance": ["Big chance for {p}!", "{p} through on goal..."],
    }


def simulate(home_club, away_club, key: str) -> dict:
    """Play a match. key makes it repeatable (e.g. 'fixture:12')."""
    r = gen.rng(home_club["seed"], "match", key)
    lines = score_lines()
    sides = [Side(home_club, True, r), Side(away_club, False, r)]
    events = []
    reg = gen.region(home_club["seed"], home_club["district"])
    rain = r.random() < {"tropical": 0.35, "subtropical": 0.2, "temperate": 0.3, "continental": 0.2, "cold": 0.25}.get(reg.climate or "temperate", 0.25)
    surface = facilities.open_level(home_club, "pitch") if not home_club["ai"] else 0
    ratings = {}
    involvement = {}

    def ev(minute, kind, side, text, **ids):
        events.append({"minute": minute, "type": kind, "side": side, "text": text, **ids})

    def credit(pid, amount):
        involvement[pid] = involvement.get(pid, 0) + amount

    def say(kind, **kw):
        return r.choice(lines[kind]).format(**kw)

    def short(p):
        return p["name"]

    for p in [p for s in sides for p in s.on.values()]:
        credit(p["id"], 0)
    halves = [(1, 45 + r.randint(1, 3)), (46, 90 + r.randint(2, 6))]
    for start, end in halves:
        for minute in range(start, end + 1):
            st = [s.strengths() for s in sides]
            m0, m1 = st[0]["mid"] ** 1.5, st[1]["mid"] ** 1.5
            share0 = max(0.25, min(0.75, m0 / (m0 + m1)))  # even a poor side keeps the ball sometimes
            for i, s in enumerate(sides):
                lead = s.goals - sides[1 - i].goals
                if s.ins["time_wasting"] != "never" and lead > 0 and minute > 70:
                    share0 += (-0.03 if i == 0 else 0.03) * (2 if s.ins["time_wasting"] == "often" else 1)
            a = 0 if r.random() < share0 else 1
            att, dfn = sides[a], sides[1 - a]
            att.stats["possession"] += 1
            tempo = {"slow": 0.85, "balanced": 1.0, "fast": 1.15}
            p_attack = 0.5 * tempo[att.ins["tempo"]] * (tempo[dfn.ins["tempo"]] ** 0.5)
            # tiredness
            for s in sides:
                press = 1.3 if s.ins["pressing"] == "high" else 0.8 if s.ins["pressing"] == "low" else 1.0
                for k, p in s.players_on():
                    s.energy[p["id"]] = max(0, s.energy[p["id"]] - (0.75 - p["attrs"]["stamina"] / 200) * press)
            if r.random() < p_attack:
                sa, sd = st[a], st[1 - a]
                own, _ = MENTALITY[att.ins["mentality"]]
                _, opp = MENTALITY[dfn.ins["mentality"]]
                factor = own * opp
                if att.ins["counter"] == "yes" and dfn.ins["mentality"] in ("attacking", "very attacking", "positive"):
                    factor *= 1.15
                if att.ins["passing"] == "direct":
                    factor *= 0.85
                if att.ins["width"] == "wide":
                    wide = [p for k, p in att.players_on() if att.groups[k] in ("W", "WM", "WB", "FB")]
                    factor *= 1.05 if wide and sum(p["attrs"]["pace"] for p in wide) / len(wide) >= 50 else 0.97
                offside = 0.06 + (0.04 if dfn.ins["offside_trap"] == "yes" else 0)
                roll = r.random()
                creator_key, creator = att.pick(CREATE_GROUPS, lambda p: p["attrs"]["passing"] + p["attrs"]["vision"])
                if creator is None:
                    continue
                credit(creator["id"], 0.05)
                s_diff = (sa["att"] - sd["def"]) / 12
                p_chance = 0.33 * factor * 2 / (1 + math.exp(-s_diff))
                if roll < offside:
                    _, p = att.pick(ATTACK_GROUPS, lambda p: p["attrs"]["pace"])
                    att.stats["offsides"] += 1
                    if p and r.random() < 0.4:
                        ev(minute, "offside", a, say("offside", p=short(p)), player=p["id"])
                elif roll < offside + p_chance or roll > 0.97:  # a chance, or a long shot
                    long_shot = roll > 0.97 or r.random() < 0.18
                    sk, shooter = att.pick(ATTACK_GROUPS, lambda p: p["attrs"]["composure"] + p["attrs"]["technique"],
                                           exclude=None)
                    if shooter is None:
                        continue
                    finishing = att.eff(sk, shooter)
                    xg = (0.035 if long_shot else 0.15) * math.exp((finishing - sd["gk"]) / 35)
                    if att.ins["passing"] == "direct" and not long_shot:
                        xg *= 1.15
                    if rain:
                        xg *= 0.95
                    xg = max(0.01, min(0.6, xg))
                    att.stats["shots"] += 1
                    att.stats["xg"] += xg
                    credit(shooter["id"], 0.1)
                    p_on = max(0.25, min(0.6, 0.3 + (shooter["attrs"]["technique"] + shooter["attrs"]["composure"]) / 400))
                    gk_key, gk = next(((k, p) for k, p in dfn.players_on() if dfn.groups[k] == "GK"), (None, None))
                    if not long_shot and xg > 0.25 and r.random() < 0.5:
                        ev(minute, "chance", a, say("chance", p=short(shooter)), player=shooter["id"])
                    if r.random() < 0.22:  # blocked
                        ev(minute, "block", a, say("block", p=short(shooter)), player=shooter["id"])
                        if r.random() < 0.45:
                            att.stats["corners"] += 1
                    elif r.random() < p_on:
                        att.stats["on_target"] += 1
                        if r.random() < min(0.92, xg / p_on):
                            att.goals += 1
                            assister = None
                            if not long_shot and r.random() < 0.75:
                                assister = creator if creator is not shooter else att.pick(
                                    CREATE_GROUPS, lambda p: p["attrs"]["passing"], exclude=shooter)[1]
                            text = say("goal", p=short(shooter), t=att.club["name"])
                            if assister:
                                text += " " + say("assist", a=short(assister))
                                credit(assister["id"], 0.6)
                            credit(shooter["id"], 1.0)
                            ev(minute, "goal", a, text, player=shooter["id"], assist=assister["id"] if assister else None,
                               score=[sides[0].goals, sides[1].goals])
                        else:
                            dfn.stats["saves"] += 1
                            if gk:
                                credit(gk["id"], 0.3)
                                ev(minute, "save", a, say("save", p=short(shooter), gk=short(gk)), player=shooter["id"], keeper=gk["id"])
                            if r.random() < 0.35:
                                att.stats["corners"] += 1
                    else:
                        if r.random() < 0.06:
                            ev(minute, "post", a, say("post", p=short(shooter)), player=shooter["id"])
                        elif r.random() < 0.35:
                            ev(minute, "miss", a, say("miss", p=short(shooter)), player=shooter["id"])
                elif r.random() < 0.12:
                    att.stats["corners"] += 1
                    flag = "left" if r.random() < 0.5 else "right"
                    tid = att.t["setpieces"].get("corners_" + flag)
                    taker = next((p for k, p in att.players_on() if p["id"] == tid), None) or                         att.pick(CREATE_GROUPS, lambda p: p["attrs"]["passing"])[1]
                    ev(minute, "corner", a, say("corner", t=att.club["name"]), **({"player": taker["id"]} if taker else {}))
                    whip = delivery(taker) * swing(taker, flag) if taker else 0.9
                    if r.random() < 0.035 * (sa["att"] / max(1, sd["def"])) * whip:
                        hk, header = att.pick({**{g: 0.5 for g in ATTACK_GROUPS}, "CB": 3, "ST": 3}, lambda p: p["attrs"]["aerial"])
                        if header:
                            att.goals += 1
                            att.stats["shots"] += 1
                            att.stats["on_target"] += 1
                            att.stats["xg"] += 0.25
                            taker_id = taker["id"] if taker else None
                            credit(header["id"], 1.0)
                            ev(minute, "goal", a, f"GOAL! {short(header)} heads in from the corner for {att.club['name']}!",
                               player=header["id"], assist=taker_id, score=[sides[0].goals, sides[1].goals])
            # fouls, free kicks, penalties and cards
            if r.random() < 0.2:
                f_side = sides[1 - a]
                fk, fouler = f_side.pick(FOUL_GROUPS, lambda p: 10 + p.get("temperament", 10) + (5 if f_side.ins["pressing"] == "high" else 0))
                if fouler:
                    f_side.stats["fouls"] += 1
                    credit(fouler["id"], -0.05)
                    if r.random() < 0.025 and f_side.groups[fk] in DEF:
                        taker_id = att.t["setpieces"].get("penalties")
                        taker = next((p for k, p in att.players_on() if p["id"] == taker_id), None) or \
                            att.pick(ATTACK_GROUPS, lambda p: p["attrs"]["composure"])[1]
                        if taker:
                            ev(minute, "penalty", a, say("penalty", t=att.club["name"], p=short(taker)))
                            att.stats["shots"] += 1
                            att.stats["xg"] += 0.76
                            if r.random() < 0.62 + taker["attrs"]["composure"] / 400:
                                att.goals += 1
                                att.stats["on_target"] += 1
                                credit(taker["id"], 0.8)
                                ev(minute, "goal", a, f"GOAL! {short(taker)} scores the penalty.", player=taker["id"],
                                   assist=None, score=[sides[0].goals, sides[1].goals])
                            else:
                                gk = next((p for k, p in f_side.players_on() if f_side.groups[k] == "GK"), None)
                                credit(taker["id"], -0.4)
                                ev(minute, "pen_miss", a, say("pen_miss", p=short(taker), gk=short(gk) if gk else "the keeper"),
                                   player=taker["id"])
                    elif r.random() < 0.06:  # a dangerous free kick
                        tk = att.t["setpieces"].get("free_kicks")
                        taker = next((p for k, p in att.players_on() if p["id"] == tk), None) or \
                            att.pick(CREATE_GROUPS, lambda p: p["attrs"]["technique"])[1]
                        if taker:
                            att.stats["shots"] += 1
                            spot = r.choice(["left", None, "right"])  # which side of the goal the foul was
                            xg = 0.06 * math.exp((taker["attrs"]["technique"] - 50) / 40) * swing(taker, spot)
                            att.stats["xg"] += xg
                            if r.random() < xg:
                                att.goals += 1
                                att.stats["on_target"] += 1
                                credit(taker["id"], 1.0)
                                ev(minute, "goal", a, f"GOAL! What a free kick from {short(taker)}!", player=taker["id"],
                                   assist=None, score=[sides[0].goals, sides[1].goals])
                    card = r.random()
                    if card < 0.0015 + fouler.get("temperament", 10) / 12000:
                        f_side.sent_off.add(fouler["id"])
                        f_side.stats["red"] += 1
                        f_side.minutes[fouler["id"]][1] = minute
                        credit(fouler["id"], -1.5)
                        ev(minute, "red", 1 - a, say("red", p=short(fouler)), player=fouler["id"])
                    elif card < (0.15 + fouler.get("temperament", 10) / 200) * (0.3 if fouler["id"] in f_side.yellows else 1):  # booked players hold back
                        f_side.yellows[fouler["id"]] = f_side.yellows.get(fouler["id"], 0) + 1
                        f_side.stats["yellow"] += 1
                        credit(fouler["id"], -0.3)
                        if f_side.yellows[fouler["id"]] == 2:
                            f_side.sent_off.add(fouler["id"])
                            f_side.stats["red"] += 1
                            f_side.minutes[fouler["id"]][1] = minute
                            credit(fouler["id"], -1.0)
                            ev(minute, "red", 1 - a, say("second_yellow", p=short(fouler)), player=fouler["id"])
                        else:
                            ev(minute, "yellow", 1 - a, say("yellow", p=short(fouler)), player=fouler["id"])
                    elif r.random() < 0.15:
                        ev(minute, "foul", 1 - a, say("foul", p=short(fouler)), player=fouler["id"])
            # injuries
            for i, s in enumerate(sides):
                for k, p in s.players_on():
                    risk = 0.00035 * (1 + (100 - s.energy[p["id"]]) / 40) * SURFACE_INJURY[surface] * (1.1 if rain else 1)
                    if p["id"] not in s.injured and r.random() < risk:
                        s.injured.add(p["id"])
                        s.energy[p["id"]] = min(s.energy[p["id"]], 30)
                        ev(minute, "injury", i, say("injury", p=short(p)), player=p["id"])
            # substitutions: injuries at once, tired players in the windows
            for i, s in enumerate(sides):
                window = minute in SUB_WINDOWS and s.windows < 3
                used_window = False
                for k, p in list(s.players_on()):
                    if s.subs >= MAX_SUBS or not s.bench:
                        break
                    hurt = p["id"] in s.injured
                    tired = window and s.energy[p["id"]] < 55
                    if hurt or tired:
                        group = s.groups[k]
                        role = s.t["roles"][k][0]
                        best = max(s.bench, key=lambda b: tactics.role_rating(b, group, role, s.xs[k]))
                        s.bench.remove(best)
                        s.on[k] = best
                        s.minutes[p["id"]][1] = minute
                        s.minutes[best["id"]] = [minute, None]
                        credit(best["id"], 0)
                        s.subs += 1
                        if tired and not used_window:
                            s.windows += 1
                            used_window = True
                        ev(minute, "sub", i, say("sub", t=s.club["name"], p=short(best), o=short(p)), player=best["id"], off=p["id"])
    full_time = halves[1][1]
    total = sides[0].stats["possession"] + sides[1].stats["possession"]
    out_sides = []
    for i, s in enumerate(sides):
        res = s.goals - sides[1 - i].goals
        played = []
        for pid, (frm, to) in s.minutes.items():
            mins = (to or full_time) - frm
            p = next((x for x in list(s.on.values()) + s.bench if x["id"] == pid), None) or players.true_player(s.club["seed"], pid)
            rating = 6.0 + involvement.get(pid, 0) + (0.3 if res > 0 else -0.2 if res < 0 else 0) + r.gauss(0, 0.35)
            if any(s.groups.get(k) in ("GK", "CB", "FB", "WB") for k, x in s.on.items() if x["id"] == pid) or \
                    p["position"] in ("GK", "DF"):
                rating -= 0.25 * sides[1 - i].goals
                if sides[1 - i].goals == 0 and mins >= 60:
                    rating += 0.4
            rating = round(max(3.0, min(10.0, 6.0 + (rating - 6.0) * min(1, 0.4 + mins / 90))), 1)  # short spells move less
            goals = sum(1 for e in events if e["type"] == "goal" and e.get("player") == pid)
            assists = sum(1 for e in events if e["type"] == "goal" and e.get("assist") == pid)
            played.append({"id": pid, "name": p["name"], "position": p["position"], "minutes": mins, "rating": rating,
                           "goals": goals, "assists": assists, "yellow": s.yellows.get(pid, 0), "red": pid in s.sent_off,
                           "injured": pid in s.injured, "energy": round(s.energy.get(pid, 100)), "started": frm == 0})
            ratings[pid] = rating
        s.stats["possession"] = round(100 * s.stats["possession"] / max(1, total))
        s.stats["xg"] = round(s.stats["xg"], 2)
        out_sides.append({"club": s.club["id"], "name": s.club["name"], "goals": s.goals, "stats": s.stats,
                          "players": sorted(played, key=lambda x: (not x["started"], -x["rating"])),
                          "formation": s.t["formation"]})
    motm = max(ratings, key=ratings.get) if ratings else None
    return {"home": out_sides[0], "away": out_sides[1], "events": sorted(events, key=lambda e: e["minute"]),
            "motm": motm, "weather": "rain" if rain else "dry", "minutes": full_time}


def save(seed: str, week: int, kind: str, result: dict, fixture: int | None = None) -> int:
    """Store a played match; returns its id."""
    game.run("""INSERT INTO match (seed, week, kind, fixture, home, away, home_goals, away_goals, data)
                VALUES (?,?,?,?,?,?,?,?,?)""",
             (seed, week, kind, fixture, result["home"]["club"], result["away"]["club"], result["home"]["goals"],
              result["away"]["goals"], json.dumps(result)))
    return game.run("SELECT last_insert_rowid()")[0][0]


def load(mid: int) -> dict | None:
    rows = game.run("SELECT * FROM match WHERE id = ?", (mid,))
    if not rows:
        return None
    m = dict(rows[0])
    m["data"] = json.loads(rows[0]["data"])
    return m


def recent(club_id: int, limit: int = 10) -> list:
    return game.run("""SELECT m.id, m.week, m.kind, m.home_goals, m.away_goals, h.name AS home_name, a.name AS away_name
                       FROM match m JOIN club h ON h.id = m.home JOIN club a ON a.id = m.away
                       WHERE m.home = ? OR m.away = ? ORDER BY m.id DESC LIMIT ?""", (club_id, club_id, limit))
