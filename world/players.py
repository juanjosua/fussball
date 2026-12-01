"""Footballers once they matter to a club: personality, stored state, contracts and how they feel.

Personality (professionalism, ambition, loyalty, temperament, 1-20) is generated per player. Once a player has
been signed anywhere his state is stored and can change: attributes, fitness, fatigue, sharpness, morale,
happiness, form and injuries (development and training arrive in the training phase).

Contracts: amateur (no wage; keeps his day job), semi-pro (a part-time wage; keeps a part-time job) or pro (full
time; the wage must at least match local average income because he gives up his job). Terms: weekly wage, length,
signing-on fee, appearance / goal / clean-sheet / win bonuses, an optional release clause and a wage rise on
promotion. A player weighs the whole package against what he wants; refusals end talks for the week.
"""
import json
import sqlite3

from world import facilities, finance, game, gen
from world.game import GameError, round5

TYPES = ["amateur", "semi-pro", "pro"]
LENGTHS = [26, 52, 104, 156]
TRAITS = ["professionalism", "ambition", "loyalty", "temperament"]
MAX_RELEASE_PAYOUT_WEEKS = 26
SEASON_SHARE = 38 / 52  # bonuses only come in during the league season


def personality(seed: str, pid: str) -> dict:
    r = gen.rng(seed, pid, "personality")
    return {t: max(1, min(20, round(r.gauss(11, 4)))) for t in TRAITS}


def foot(seed: str, pid: str) -> str:
    """His stronger foot (own generator, so adding it changed nothing else about anyone)."""
    x = gen.rng(seed, pid, "foot").random()
    return "right" if x < 0.72 else "left" if x < 0.96 else "both"


def base(seed: str, pid: str) -> dict:
    """The generated footballer, or an academy boy (ids starting with Y)."""
    from world import academy  # academy builds on this module
    return academy.record(seed, pid) or gen.footballer(seed, pid)


def state(seed: str, pid: str) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM player_state WHERE seed = ? AND player = ?", (seed, pid))
    return rows[0] if rows else None


def ensure_state(seed: str, pid: str) -> sqlite3.Row:
    """Create the stored state from the generated player the first time a club signs him."""
    s = state(seed, pid)
    if s:
        return s
    p = base(seed, pid)
    game.run("INSERT INTO player_state (seed, player, attrs, age) VALUES (?,?,?,?)", (seed, pid, json.dumps(p["attrs"]), p["age"]))
    return state(seed, pid)


def true_player(seed: str, pid: str) -> dict:
    """The player as he really is now: generated basics, stored attributes if any, personality."""
    p = dict(base(seed, pid))
    p["foot"] = foot(seed, pid)
    if not pid.startswith("Y"):  # academy boys carry their own personality
        p.update(personality(seed, pid))
    s = state(seed, pid)
    if s:
        p["attrs"] = json.loads(s["attrs"])
        p["age"] = s["age"] or p["age"]
        p["position"] = s["position"] or p["position"]
        p["overall"] = gen.overall(p["position"], p["attrs"])
        p["potential"] = max(p["potential"], p["overall"])
        p.update({k: s[k] for k in ("fitness", "fatigue", "sharpness", "morale", "happiness", "form", "injury",
                                    "injury_weeks", "focus", "last_sessions", "banned", "yellows")})
    return p


def contract(seed: str, pid: str) -> sqlite3.Row | None:
    return game.signed_by(seed, pid)


def wanted_type(c: sqlite3.Row, p: dict) -> str:
    if p["overall"] >= 58 and p["ambition"] >= 9:
        return "pro"
    return "semi-pro" if game.wage_ask(c, p) > 0 else "amateur"


def expected_goals(p: dict) -> float:
    return {"FW": 0.35, "MF": 0.12, "DF": 0.04, "GK": 0.0}[p["position"]]


def package_value(p: dict, t: dict) -> float:
    """What the offer is worth to him per week (bonuses weighted by how likely they are, signing fee spread)."""
    bonuses = (0.6 * t["app_bonus"] + 0.4 * t["win_bonus"] + expected_goals(p) * t["goal_bonus"]
               + (0.3 if p["position"] in ("GK", "DF") else 0) * t["cs_bonus"]) * SEASON_SHARE * 0.7
    return t["wage"] + t["signing_fee"] / t["weeks"] + bonuses


def needed(c: sqlite3.Row, p: dict, t: dict) -> tuple[float | None, str | None]:
    """The weekly package he needs for these terms, or (None, reason) if the shape of the deal is wrong."""
    ask = game.wage_ask(c, p)
    want = wanted_type(c, p)
    mult = 1.0
    if t["type"] == "amateur" and want != "amateur":
        if want == "pro" and p["ambition"] >= 7:
            return None, "He wants to be paid properly, not play as an amateur."
        mult *= 1.3
    elif t["type"] == "semi-pro" and want == "pro":
        mult *= 1.25
    if p["age"] < 24 and p["ambition"] > 12:  # young and ambitious: doesn't want to be tied down
        mult *= {26: 0.97, 52: 1.0, 104: 1.05, 156: 1.1}[t["weeks"]]
    elif p["age"] >= 30:  # older: wants security
        mult *= {26: 1.15, 52: 1.05, 104: 1.0, 156: 0.95}[t["weeks"]]
    if t["release_clause"] and p["ambition"] > 12:
        mult *= 0.93
    mult *= 1 - min(0.1, t["promo_rise"] / 100 * 0.2 * p["ambition"] / 20)
    return ask * mult, None


def check_terms(c: sqlite3.Row, t: dict) -> None:
    if t["type"] not in TYPES:
        raise GameError("Pick a contract type.")
    if t["weeks"] not in LENGTHS:
        raise GameError("Pick a contract length.")
    if any(t[k] < 0 for k in ("wage", "signing_fee", "app_bonus", "goal_bonus", "cs_bonus", "win_bonus", "promo_rise")):
        raise GameError("Amounts can't be negative.")
    if t["type"] == "amateur" and t["wage"]:
        raise GameError("Amateurs aren't paid a wage (a signing fee and bonuses are allowed).")
    if t["type"] == "semi-pro" and not t["wage"]:
        raise GameError("A semi-pro contract pays a wage.")
    living = round5(game.local_income(c["seed"], c["district"]) / 52 * 100)
    if t["type"] == "pro" and t["wage"] < living:
        raise GameError(f"A pro gives up his job: the wage must be at least local average income ({living / 100:,.0f} a week).")
    if t["promo_rise"] > 100:
        raise GameError("Promotion rise: up to 100%.")


def offer(c: sqlite3.Row, pid: str, t: dict, transfer_from: int | None = None) -> bool:
    """Offer a contract (a new signing, a renewal for one of the club's players, or personal terms in a transfer
    agreed with his club, transfer_from). True if he signs."""
    check_terms(c, t)
    p = true_player(c["seed"], pid)
    current = contract(c["seed"], pid)
    renewal = bool(current and current["club"] == c["id"])
    if renewal:
        from world import transfers
        if transfers.on_loan(c["seed"], pid):
            raise GameError("He is here on loan: his own club handles his contract.")
    if not renewal:
        if not game.looks_at(c, pid):
            raise GameError("Your scouts haven't found this player yet.")
        if current and current["club"] != transfer_from:
            raise GameError("This player already has a club.")
        if game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (c["id"],))[0][0] >= game.SQUAD_MAX:
            raise GameError(f"Your squad is full ({game.SQUAD_MAX}). Release someone first.")
    if game.run("SELECT 1 FROM refused WHERE club = ? AND player = ? AND week = ?", (c["id"], pid, c["week"])):
        raise GameError("He turned you down this week. Try again next week.")
    if game.wage_bill(c) - (current["wage"] if renewal else 0) + t["wage"] > c["wage_budget"]:
        raise GameError("That would break the weekly wage budget the owner set.")
    if t["signing_fee"] > c["balance"] + c["overdraft"]:
        raise GameError("The club can't pay that signing-on fee.")
    need, why = needed(c, p, t)
    if need and transfer_from:  # stepping down to a smaller club costs more
        seller = game.club_by_id(transfer_from)
        if seller["reputation"] > c["reputation"]:
            need *= 1 + (seller["reputation"] - c["reputation"]) / 50 * p["ambition"] / 20
    if need and pid.startswith("Y"):
        need *= 0.5  # an academy graduate's first contract: it's his club
    if renewal and p["loyalty"] > 12 and need:
        need *= 0.9  # loyal players take a little less to stay
    if why or package_value(p, t) < need:
        game.run("INSERT OR REPLACE INTO refused (club, player, week) VALUES (?,?,?)", (c["id"], pid, c["week"]))
        if why:
            finance.diary(c["id"], c["week"], 1, f"{p['name']}: {why}")
        return False
    with game.transaction():
        ensure_state(c["seed"], pid)
        cols = (t["type"], t["wage"], c["week"] + t["weeks"], t["signing_fee"], t["app_bonus"], t["goal_bonus"],
                t["cs_bonus"], t["win_bonus"], t["release_clause"], t["promo_rise"])
        if renewal:
            game.run("""UPDATE signed SET type = ?, wage = ?, end_week = ?, signing_fee = ?, app_bonus = ?, goal_bonus = ?,
                        cs_bonus = ?, win_bonus = ?, release_clause = ?, promo_rise = ? WHERE seed = ? AND player = ?""",
                     cols + (c["seed"], pid))
            game.run("UPDATE player_state SET happiness = MIN(20, happiness + 3) WHERE seed = ? AND player = ?", (c["seed"], pid))
        else:
            if current and transfer_from and current["club"] == transfer_from:
                game.run("DELETE FROM signed WHERE seed = ? AND player = ?", (c["seed"], pid))  # leaves his old club
            try:
                game.run("""INSERT INTO signed (seed, player, club, since, type, wage, end_week, signing_fee, app_bonus,
                            goal_bonus, cs_bonus, win_bonus, release_clause, promo_rise) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (c["seed"], pid, c["id"], c["week"]) + cols)
            except sqlite3.IntegrityError:  # another manager signed him a moment ago
                raise GameError("This player already has a club.")
            game.run("UPDATE player_state SET happiness = 13, morale = 13 WHERE seed = ? AND player = ?", (c["seed"], pid))
        if t["signing_fee"]:
            finance.post(c["id"], "signing_fees", -t["signing_fee"], f"{p['name']} signing-on fee")
    return True


def _leave_tactics(c: sqlite3.Row, pid: str) -> None:
    from world import tactics  # tactics builds on this module
    tactics.drop_player(c, pid)


def release_cost(c: sqlite3.Row, pid: str) -> int:
    k = contract(c["seed"], pid)
    return k["wage"] * min(MAX_RELEASE_PAYOUT_WEEKS, max(0, k["end_week"] - c["week"])) if k else 0


def release(c: sqlite3.Row, pid: str) -> None:
    """Terminate a contract: the club pays up the rest of it (up to 26 weeks' wages); he becomes a free agent."""
    with game.transaction():
        k, c = contract(c["seed"], pid), game.club_by_id(c["id"])
        if not k or k["club"] != c["id"]:
            raise GameError("He isn't your player.")
        from world import transfers
        if transfers.on_loan(c["seed"], pid):
            raise GameError("He is here on loan: he goes back to his club when it ends.")
        owed = release_cost(c, pid)
        if owed > c["balance"] + c["overdraft"]:
            raise GameError("The club can't pay up his contract.")
        game.run("DELETE FROM signed WHERE seed = ? AND player = ?", (c["seed"], pid))
        _leave_tactics(c, pid)
        if owed:
            finance.post(c["id"], "player_compensation", -owed, f"{base(c['seed'], pid)['name']} released")


def scout_hint(c: sqlite3.Row, pid: str, looks: int) -> str | None:
    """After a second look the scouts can tell what kind of contract he's after."""
    if looks < 2:
        return None
    return {"pro": "He wants a pro contract.", "semi-pro": "He'd like to be paid, part-time.",
            "amateur": "He'd play as an amateur."}[wanted_type(c, true_player(c["seed"], pid))]


def mood_reason(c: sqlite3.Row, p: dict, contract) -> str | None:
    """Why a player is unhappy, in the same terms the weekly mood uses (or None if nothing obvious)."""
    worth = game.wage_ask(c, p)
    want = wanted_type(c, p)
    if contract["type"] == "amateur" and want != "amateur":
        return "wants a pro contract" if want == "pro" else f"wants paying now: semi-pro, about F${worth / 100:,.0f} a week"
    if worth and contract["wage"] < worth * 0.8:
        return f"thinks he's worth F${worth / 100:,.0f} a week"
    if p.get("morale", 12) <= 6:
        return "low morale: results, or a talk?"
    return None


# ---- the week ----

def end_of_week(c: sqlite3.Row, wages_bounced: bool) -> None:
    """How each player feels: pay against what he thinks he's worth, contract type against what he wants, unpaid
    wages; morale follows happiness and the changing rooms. Sharpness fades without football, fatigue eases,
    injuries heal (faster with a medical room). Contracts run out; unhappy amateurs walk away. (Fitness, sharpness
    and fatigue are handled by training.)"""
    c = game.club_by_id(c["id"])
    week = c["week"]
    changing = facilities.open_level(c, "changing")
    medical = facilities.open_level(c, "medical")
    for k in game.run("SELECT * FROM signed WHERE club = ?", (c["id"],)):
        pid = k["player"]
        s = ensure_state(c["seed"], pid)
        p = true_player(c["seed"], pid)
        name = p["name"]
        if k["end_week"] <= week + 1:
            game.run("DELETE FROM signed WHERE seed = ? AND player = ?", (c["seed"], pid))
            _leave_tactics(c, pid)
            finance.alert(c["id"], week, 7, f"{name}'s contract ended; he's a free agent.", "/club/team")
            continue
        if k["end_week"] - (week + 1) == 8:
            finance.alert(c["id"], week, 7, f"{name}'s contract ends in 8 weeks.", f"/w/{c['seed']}/p/{pid}")
        worth = game.wage_ask(c, p)
        h = s["happiness"]
        if wages_bounced and k["wage"]:
            h -= 4
        elif k["type"] == "amateur" and wanted_type(c, p) == "pro":
            h -= 1
        elif worth and k["wage"] < worth * 0.8:
            h -= 1
        elif h < 15:
            h += 1
        h = max(1, min(20, h))
        morale = s["morale"] + (1 if s["morale"] < min(20, h + changing * 2) else -1 if s["morale"] > h + changing * 2 else 0)
        injury, weeks = s["injury"], s["injury_weeks"]
        if weeks:
            weeks = max(0, weeks - 1 - (1 if medical >= 2 and gen.rng(c["token"], pid, week, "heal").random() < 0.3 * medical else 0))
            if not weeks:
                finance.diary(c["id"], week, 7, f"{name} has recovered from his {injury}.")
                injury = None
        game.run("""UPDATE player_state SET happiness = ?, morale = ?, injury = ?, injury_weeks = ?
                    WHERE seed = ? AND player = ?""",
                 (h, max(1, min(20, morale)), injury, weeks, c["seed"], pid))
        if h <= 5 and s["happiness"] > 5:
            finance.alert(c["id"], week, 7, f"{name} is unhappy with his contract and wants to talk.", f"/w/{c['seed']}/p/{pid}")
        if h <= 3 and k["type"] == "amateur":
            game.run("DELETE FROM signed WHERE seed = ? AND player = ?", (c["seed"], pid))
            _leave_tactics(c, pid)
            finance.alert(c["id"], week, 7, f"{name} has had enough and stopped playing for the club.", "/club/team")


TALKS = {"praise": "Praise his form", "criticise": "Criticise his form", "encourage": "Encourage him"}


def talk(c: sqlite3.Row, pid: str, kind: str) -> str:
    """Have a word with one of your players (once a week). How it lands depends on how he's been playing and on
    his personality. Returns what happened."""
    from world import finance, matchday
    k = contract(c["seed"], pid)
    if not k or k["club"] != c["id"]:
        raise GameError("He isn't your player.")
    if kind not in TALKS:
        raise GameError("Pick what to say.")
    s = ensure_state(c["seed"], pid)
    if s["last_talk"] == c["week"]:
        raise GameError("You've already spoken to him this week.")
    p = true_player(c["seed"], pid)
    st = matchday.season_stats(c["seed"], pid, finance.season_of(c["week"]))
    form = st["rating"] if st and st["apps"] >= 2 else 6.5
    morale, happy = s["morale"], s["happiness"]
    if kind == "praise":
        if form >= 6.8:
            morale, happy, said = morale + 2, happy + 1, "He's delighted you noticed."
        elif form >= 6.2:
            morale, said = morale + 1, "He appreciates it."
        else:
            morale, said = morale - 1, "He knows he hasn't been good: the praise rings hollow."
    elif kind == "criticise":
        if form >= 6.8:
            morale, happy, said = morale - 2, happy - 1, "He's stung: he thinks he's been playing well."
        elif p["professionalism"] >= 12:
            morale, said = morale + 1, "He takes it on board and promises to do better."
        elif p["temperament"] >= 14:
            morale, happy, said = morale - 2, happy - 2, "He reacts angrily."
        else:
            morale, said = morale - 1, "He takes it badly."
    else:
        if morale < 10:
            morale, said = morale + 2, "It lifts him."
        else:
            said = "He's fine as he is, but thanks you."
    game.run("UPDATE player_state SET morale = ?, happiness = ?, last_talk = ? WHERE seed = ? AND player = ?",
             (max(1, min(20, morale)), max(1, min(20, happy)), c["week"], c["seed"], pid))
    return said
