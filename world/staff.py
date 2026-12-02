"""Club staff: roles, attributes, job adverts, applicants, interviews, contracts, firing, scouts.

Staff are generated local people with FM-style attributes (1-20), an age, a coaching licence and a personality.
The manager posts a job advert (role, top wage, licence wanted); applicants arrive at the end of each week it
runs, more and better ones for a club with reputation, a good wage and a big city. Their CVs give a rough idea;
an interview (a day of the manager's week) shows them much more precisely. An offer is accepted if the wage meets
their hidden ask and the club is big enough for them. Office space limits how many staff a club can have.
Scouts (and the chief scout) take over scouting: each brings days a week, a judging skill that sets how narrow
estimates get, and can be posted to another city in the nation (travel costs money).
"""
import json
import sqlite3

from world import facilities, finance, game, gen
from world.game import GameError, round5

ATTRS = ["coaching_attack", "coaching_defence", "coaching_technical", "coaching_tactical", "coaching_mental",
         "coaching_fitness", "coaching_gk", "youngsters", "judging_ability", "judging_potential", "physiotherapy",
         "sports_science", "motivation", "discipline", "man_management", "adaptability", "tactical_knowledge"]
ATTR_LABELS = {a: a.replace("coaching_", "coaching: ").replace("_", " ").replace("gk", "goalkeepers") for a in ATTRS}
ROLES = {  # role -> (label, key attributes, what they do)
    "assistant": ("Assistant manager", ["tactical_knowledge", "man_management", "motivation", "coaching_tactical"],
                  "Your right hand. Takes any training session he coaches better than you, proposes weekly training plans, reads your tactics (the better his tactical knowledge, the more he spots) and makes the substitutions on match day."),
    "coach": ("First-team coach", ["coaching_attack", "coaching_defence", "coaching_technical", "coaching_tactical"],
              "Takes the outfield sessions he coaches best: attacking, defending, technique, passing, tactics."),
    "gk_coach": ("Goalkeeping coach", ["coaching_gk"], "Takes goalkeeping sessions: the only way keepers get specialist work."),
    "fitness": ("Fitness coach", ["coaching_fitness", "sports_science"], "Takes endurance, strength, speed and recovery sessions."),
    "set_piece": ("Set-piece coach", ["coaching_tactical", "coaching_technical"], "Takes set-piece (and, if he's your best, tactics) sessions."),
    "physio": ("Physio", ["physiotherapy"], "Treats injuries and lowers the risk of getting hurt in training."),
    "scientist": ("Sports scientist", ["sports_science", "coaching_fitness"], "Manages workload: tired players get injured less often on hard sessions."),
    "doctor": ("Club doctor", ["physiotherapy", "sports_science"], "Spots injuries early, so players spend less time out."),
    "chief_scout": ("Chief scout", ["judging_ability", "judging_potential", "adaptability"],
                    "Scouts 5 days a week, on his own if you leave him days; the best judge on the staff makes every report and estimate sharper."),
    "scout": ("Scout", ["judging_ability", "judging_potential", "adaptability"],
              "Scouts 3 days a week, on his own if you leave him days; can be posted to another city (away days cost travel)."),
    "analyst": ("Performance analyst", ["tactical_knowledge", "judging_ability"], "Takes video analysis sessions (needs an analysis room)."),
    "head_youth": ("Head of youth development", ["youngsters", "man_management", "judging_potential"], "Runs the academy: with the academy building he sets its category, which decides how good the yearly intake is."),
    "youth_coach": ("Youth coach", ["youngsters", "coaching_technical", "coaching_mental"], "Develops the academy boys week by week."),
    "groundsman": ("Groundsman", ["discipline", "adaptability"], "Looks after the pitches: cuts pitch maintenance costs by up to 30%."),
    "kit_manager": ("Kit manager", ["discipline", "adaptability"], "Looks after kit and equipment: cuts kit costs by up to 20%."),
}
LICENCES = ["none", "C", "B", "A", "Pro"]
LICENCE_PAY = {"none": 1.0, "C": 1.1, "B": 1.25, "A": 1.5, "Pro": 2.0}
SCOUT_DAYS = {"chief_scout": 5, "scout": 3}
MANAGER_JUDGING = 10   # you, the manager, judge players like an average scout
BASE_STAFF = 2         # people a club can have with no offices (they work from the club room or home)
ADVERT_WEEKS, LENGTHS = 2, [26, 52, 104, 156]


def load(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["attrs"] = json.loads(row["attrs"])
    d["rating"] = rating(d["role"], d["attrs"])
    d["label"] = ROLES[d["role"]][0]
    return d


def rating(role: str, attrs: dict) -> float:
    keys = ROLES[role][1]
    return round(sum(attrs[k] for k in keys) / len(keys), 1)


def team(c: sqlite3.Row) -> list[dict]:
    return [load(r) for r in game.run("SELECT * FROM staff WHERE club = ? ORDER BY role, id", (c["id"],))]


def limit(c: sqlite3.Row) -> int:
    return BASE_STAFF + facilities.office_capacity(c)


def wage_bill(c: sqlite3.Row) -> int:
    return game.run("SELECT COALESCE(SUM(wage), 0) FROM staff WHERE club = ?", (c["id"],))[0][0]


def market_wage(c: sqlite3.Row, quality: float, licence: str = "none") -> int:
    """What a staff member of this quality (1-20) usually earns here a week, cents."""
    week = game.local_income(c["seed"], c["district"]) / 52 * 100
    return round5(week * (0.3 + (quality / 20) ** 2 * 2.5) * LICENCE_PAY[licence])


def ask(c: sqlite3.Row, s: dict) -> int:
    """Hidden weekly wage this person wants from this club. Some weak, local coaches volunteer for nothing."""
    if s["rating"] < 6 and s["ambition"] < 8:
        return 0
    return round5(market_wage(c, s["rating"], s["licence"]) * (0.85 + s["ambition"] / 40))


def too_big(c: sqlite3.Row, s: dict) -> bool:
    """Good, ambitious people won't join a small club."""
    return s["rating"] > 8 + c["reputation"] / 8 and s["ambition"] > 12


# ---- adverts and applicants ----

def adverts(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM advert WHERE club = ? AND status = 'open' ORDER BY id", (c["id"],))


def post_advert(c: sqlite3.Row, role: str, max_wage: int, licence: str) -> None:
    if role not in ROLES:
        raise GameError("Pick a role.")
    if licence not in LICENCES:
        raise GameError("Pick a licence level.")
    if max_wage < 0:
        raise GameError("The wage can't be negative.")
    if any(a["role"] == role for a in adverts(c)):
        raise GameError("There's already an advert out for that role.")
    with game.transaction():
        game.run("INSERT INTO advert (club, role, max_wage, licence, posted, closes, status) VALUES (?,?,?,?,?,?,'open')",
                 (c["id"], role, max_wage, licence, c["week"], c["week"] + ADVERT_WEEKS))
        finance.post(c["id"], "recruitment", -round5(game.local_income(c["seed"], c["district"]) / 52 * 20),
                     f"job advert: {ROLES[role][0].lower()}")


def withdraw_advert(c: sqlite3.Row, advert_id: int) -> None:
    game.run("UPDATE advert SET status = 'closed' WHERE id = ? AND club = ?", (advert_id, c["id"]))
    _clear_applicants(advert_id)


def _clear_applicants(advert_id: int) -> None:
    game.run("DELETE FROM applicant WHERE advert = ?", (advert_id,))  # staff ids get reused: no stale rows may stay
    game.run("DELETE FROM staff WHERE club IS NULL AND advert = ?", (advert_id,))


def _generate(c: sqlite3.Row, advert: sqlite3.Row, r) -> None:
    """Applicants for one week of an advert."""
    city = gen.region(c["seed"], game.city_of(c["seed"], c["district"]))
    reg = gen.region(c["seed"], c["district"])
    pay_pull = 0 if not advert["max_wage"] else max(-3.0, min(4.0, 2 * (advert["max_wage"] / market_wage(c, 10) - 1)))
    count = min(8, int(r.uniform(0, 2 + city.population / 500_000 + c["reputation"] / 20 + pay_pull)))
    count -= LICENCES.index(advert["licence"])  # fewer people hold higher licences
    for _ in range(max(0, count)):
        level = r.gauss(4 + reg.football_culture / 15 + c["reputation"] / 25 + pay_pull, 2.5)
        attrs = {a: max(1, min(20, round(level + r.gauss(0, 2.5)))) for a in ATTRS}
        for k in ROLES[advert["role"]][1]:  # people apply for jobs they're suited to
            attrs[k] = max(1, min(20, attrs[k] + r.randint(1, 4)))
        age = r.randint(22, 64)
        q = rating(advert["role"], attrs)
        lic = 0
        while lic < 4 and r.random() < min(0.85, q / 28 + age / 250 - lic * 0.08):  # higher licences are rarer
            lic += 1
        if lic < LICENCES.index(advert["licence"]):
            continue  # doesn't meet the advert's licence requirement
        game.run("""INSERT INTO staff (seed, club, role, name, age, attrs, licence, ambition, loyalty, wage, contract_end,
                    joined, city, days_left, advert) VALUES (?,NULL,?,?,?,?,?,?,?,0,0,0,?,0,?)""",
                 (c["seed"], advert["role"], gen.person_name(r, reg.locale), age, json.dumps(attrs), LICENCES[lic],
                  r.randint(1, 20), r.randint(1, 20), game.city_of(c["seed"], c["district"]), advert["id"]))


def applicants(c: sqlite3.Row, advert_id: int) -> list[dict]:
    out = []
    for row in game.run("""SELECT s.*, a.interviewed, a.refused FROM staff s JOIN applicant a ON a.staff = s.id
                           WHERE s.advert = ? AND s.club IS NULL ORDER BY s.id""", (advert_id,)):
        s = load(row)
        s["interviewed"], s["refused"] = row["interviewed"], row["refused"]
        width = 1 if s["interviewed"] else 4
        s["shown"] = {a: _range(v, width, (c["token"], s["id"], a, s["interviewed"])) for a, v in s["attrs"].items()}
        s["shown_rating"] = _range(round(s["rating"]), width, (c["token"], s["id"], "rating", s["interviewed"]))
        out.append(s)
    return out


def _range(true: int, width: int, key: tuple) -> tuple[int, int]:
    below = gen.rng(*map(str, key)).randint(0, width)
    return max(1, true - below), min(20, true - below + width)


def _applicant(c: sqlite3.Row, staff_id: int) -> sqlite3.Row:
    rows = game.run("""SELECT s.*, a.interviewed, a.refused, a.advert AS adv FROM staff s JOIN applicant a ON a.staff = s.id
                       JOIN advert v ON v.id = s.advert AND v.id = a.advert WHERE s.id = ? AND v.club = ? AND s.club IS NULL""", (staff_id, c["id"]))
    if not rows:
        raise GameError("No such applicant.")
    return rows[0]


def interview(c: sqlite3.Row, staff_id: int) -> None:
    a = _applicant(c, staff_id)
    if a["interviewed"]:
        raise GameError("You've already interviewed them.")
    game.spend_manager_day(c)
    game.run("UPDATE applicant SET interviewed = 1 WHERE staff = ?", (staff_id,))


def offer(c: sqlite3.Row, staff_id: int, wage: int, weeks: int) -> bool:
    """Offer a contract. True if they sign; a refusal ends talks for this week."""
    row = _applicant(c, staff_id)
    s = load(row)
    if row["refused"] == c["week"]:
        raise GameError("They turned you down this week.")
    if weeks not in LENGTHS:
        raise GameError("Pick a contract length.")
    if wage < 0:
        raise GameError("The wage can't be negative.")
    if len(team(c)) >= limit(c):
        raise GameError(f"No room: the club can have {limit(c)} staff with its offices. Build or upgrade offices.")
    if game.wage_bill(c) + wage > c["wage_budget"]:
        raise GameError("That would break the weekly wage budget the owner set.")
    if too_big(c, s):
        game.run("UPDATE applicant SET refused = ? WHERE staff = ?", (c["week"], staff_id))
        finance.diary(c["id"], c["week"], 1, f"{s['name']} wants a bigger club than yours.")
        return False
    if wage < ask(c, s):
        game.run("UPDATE applicant SET refused = ? WHERE staff = ?", (c["week"], staff_id))
        return False
    with game.transaction():
        game.run("""UPDATE staff SET club = ?, wage = ?, contract_end = ?, joined = ?, days_left = ?, advert = NULL
                    WHERE id = ?""", (c["id"], wage, c["week"] + weeks, c["week"], SCOUT_DAYS.get(s["role"], 0), staff_id))
        game.run("DELETE FROM applicant WHERE staff = ?", (staff_id,))
        game.run("UPDATE advert SET status = 'filled' WHERE id = ?", (row["adv"],))
        _clear_applicants(row["adv"])
    return True


def renew(c: sqlite3.Row, staff_id: int, wage: int, weeks: int) -> bool:
    s = mine(c, staff_id)
    if weeks not in LENGTHS:
        raise GameError("Pick a contract length.")
    if game.wage_bill(c) - s["wage"] + wage > c["wage_budget"]:
        raise GameError("That would break the weekly wage budget the owner set.")
    if wage < ask(c, s) * (0.9 if s["loyalty"] > 12 else 1.0):  # loyal staff take a little less to stay
        return False
    game.run("UPDATE staff SET wage = ?, contract_end = ? WHERE id = ?", (wage, c["week"] + weeks, staff_id))
    return True


def mine(c: sqlite3.Row, staff_id: int) -> dict:
    rows = game.run("SELECT * FROM staff WHERE id = ? AND club = ?", (staff_id, c["id"]))
    if not rows:
        raise GameError("No such member of staff.")
    return load(rows[0])


def fire(c: sqlite3.Row, staff_id: int) -> None:
    """Dismiss: the club pays the rest of the contract, up to 26 weeks' wages."""
    with game.transaction():
        s, c = mine(c, staff_id), game.club_by_id(c["id"])
        owed = s["wage"] * min(26, max(0, s["contract_end"] - c["week"]))
        if owed > c["balance"] + c["overdraft"]:
            raise GameError("The club can't pay the compensation.")
        game.run("UPDATE staff SET club = NULL, advert = NULL WHERE id = ?", (staff_id,))
        if owed:
            finance.post(c["id"], "staff_compensation", -owed, f"{s['name']} ({s['label'].lower()}) dismissed")


def assign_city(c: sqlite3.Row, staff_id: int, city: str) -> None:
    s = mine(c, staff_id)
    if s["role"] not in SCOUT_DAYS:
        raise GameError("Only scouts are posted to cities.")
    reg = gen.region(c["seed"], city)
    if reg.level != "city" or reg.country != finance.nation_of(c):
        raise GameError("Scouts can be posted to cities in your nation.")
    game.run("UPDATE staff SET city = ? WHERE id = ?", (city, staff_id))


# ---- scouting with staff ----

def scout_cities(c: sqlite3.Row) -> list:
    """Where a scout can be posted: the cities of the club's province plus the nation's 60 biggest."""
    nation = finance.nation_of(c)
    province = gen.region(c["seed"], game.city_of(c["seed"], c["district"])).parent_id
    ids = [r["id"] for r in gen.query("SELECT id FROM region WHERE level = 'city' AND country = ? ORDER BY population DESC LIMIT 60",
                                       (nation,))]
    ids += [r["id"] for r in gen.query("SELECT id FROM region WHERE parent = ?", (province,)) if r["id"] not in ids]
    return sorted((gen.region(c["seed"], i) for i in ids), key=lambda x: x.name)


def scouts(c: sqlite3.Row) -> list[dict]:
    """Who can scout: you (the manager) in the home city, plus every scout where they're posted."""
    home = game.city_of(c["seed"], c["district"])
    out = [{"id": 0, "name": "You (the manager)", "label": "Manager", "city": home, "days_left": c["scout_days"],
            "judging_ability": MANAGER_JUDGING, "judging_potential": MANAGER_JUDGING}]
    for s in team(c):
        if s["role"] in SCOUT_DAYS:
            out.append({"id": s["id"], "name": s["name"], "label": s["label"], "city": s["city"], "days_left": s["days_left"],
                        "judging_ability": s["attrs"]["judging_ability"], "judging_potential": s["attrs"]["judging_potential"]})
    return out


def scout_for(c: sqlite3.Row, scout_id: int, district: str | None = None) -> dict:
    for s in scouts(c):
        if s["id"] == scout_id:
            if district and game.city_of(c["seed"], district) != s["city"]:
                raise GameError(f"{s['name']} covers {gen.region(c['seed'], s['city']).name}, not this city.")
            if s["days_left"] < 1:
                raise GameError(f"{s['name']} has no days left this week.")
            return s
    raise GameError("No such scout.")


def use_day(c: sqlite3.Row, s: dict, district: str) -> None:
    """A day of scouting: manager days come from the manager's week; away trips cost travel."""
    if s["id"] == 0:
        game.spend_manager_day(c)
    else:
        game.run("UPDATE staff SET days_left = days_left - 1 WHERE id = ?", (s["id"],))
    if game.city_of(c["seed"], district) != game.city_of(c["seed"], c["district"]):
        with game.transaction():
            finance.post(c["id"], "scouting", -round5(game.local_income(c["seed"], c["district"]) / 52 * 30),
                         f"{s['name']}: travel and a night away")


def available_here(c: sqlite3.Row, district: str) -> list[dict]:
    city = game.city_of(c["seed"], district)
    return [s for s in scouts(c) if s["city"] == city]


def potential_judge(c: sqlite3.Row) -> int:
    """How well the club reads potential in its own players: its best judge of potential."""
    return max([MANAGER_JUDGING] + [s["attrs"]["judging_potential"] for s in team(c)])


# ---- the week ----

def items(c: sqlite3.Row, week: int) -> list[tuple]:
    wages = wage_bill(c)
    if not wages:
        return []
    rate = finance.payroll_rate(c["seed"], finance.nation_of(c))
    n = len(team(c))
    return [(5, "staff_wages", -wages, f"{n} staff", None),
            (5, "employer_contrib", -round(wages * rate / 100), f"{rate}% of staff wages", None)]


NEED = {"GK": 1, "DF": 4, "MF": 4, "FW": 2}  # starters per position in a usual shape
AUTO_DISTRICTS = 30  # the busiest districts of a city a scout bothers with on his own


def scouting_need(c: sqlite3.Row) -> str:
    """The position the squad is thinnest in (counting cover), or "" when nothing is short."""
    have = {p: 0 for p in NEED}
    for p in game.squad(c):
        if not p.get("injury_weeks"):
            have[p["position"]] += 1
    short = {p: n + -(-n // 2) - have[p] for p, n in NEED.items()}
    pos = max(short, key=lambda p: short[p] / NEED[p])  # relative: one missing keeper outweighs one missing defender
    return pos if short[pos] > 0 else ""


def auto_scout(c: sqlite3.Row) -> None:
    """Scouts left to themselves use the days they have left: each goes where most footballers are still unseen in
    his city, after the position the squad needs most. Away from home that costs travel, as it would if you sent him."""
    need = scouting_need(c)
    for s in team(c):
        if s["role"] not in SCOUT_DAYS or not s["auto"] or not s["city"]:
            continue
        found, where = 0, []
        districts = gen.children(c["seed"], s["city"])[:AUTO_DISTRICTS]
        while game.run("SELECT days_left FROM staff WHERE id = ?", (s["id"],))[0][0] > 0:
            seen = {r["player"] for r in game.run("SELECT player FROM seen WHERE club = ?", (c["id"],))}
            best, score = None, (0, 0)
            for d in districts:
                left = [p for p in gen.footballers(c["seed"], d.id) if p["id"] not in seen]
                sc = (sum(p["position"] == need for p in left) if need else 0, len(left))
                if sc > score:
                    best, score = d, sc
            if not best:
                finance.alert(c["id"], c["week"], 7, f"{s['name']} has seen every footballer he can find in "
                                                     f"{gen.region(c['seed'], s['city']).name}: post him somewhere new.", "/club/team/staff")
                break
            found += game.visit(c, best.id, s["id"], need if score[0] else "")
            where.append(best.name)
        if found:
            finance.alert(c["id"], c["week"], 7, f"{s['name']} scouted {', '.join(dict.fromkeys(where))} on his own"
                                                 f"{' looking for a ' + need if need else ''}: {found} new footballer{'s' if found != 1 else ''}.",
                          "/club/scouting")


def set_auto(c: sqlite3.Row, staff_id: int, on: bool) -> None:
    rows = game.run("SELECT role FROM staff WHERE id = ? AND club = ?", (staff_id, c["id"]))
    if not rows or rows[0]["role"] not in SCOUT_DAYS:
        raise GameError("Only scouts go scouting.")
    game.run("UPDATE staff SET auto = ? WHERE id = ?", (int(on), staff_id))


def end_of_week(c: sqlite3.Row) -> None:
    """Scouts left to themselves use their spare days; contracts run out (with a warning), adverts bring applicants
    and close, scouts get their days back."""
    c = game.club_by_id(c["id"])
    auto_scout(c)
    c = game.club_by_id(c["id"])
    week = c["week"]
    for s in team(c):
        if s["contract_end"] <= week + 1:
            game.run("UPDATE staff SET club = NULL WHERE id = ?", (s["id"],))
            finance.diary(c["id"], week, 7, f"{s['name']} ({s['label'].lower()}) left: contract ended.")
        elif s["contract_end"] - (week + 1) == 4:
            finance.alert(c["id"], week, 7, f"{s['name']}'s contract ends in 4 weeks.", "/club/team/staff")
        game.run("UPDATE staff SET days_left = ? WHERE id = ?", (SCOUT_DAYS.get(s["role"], 0), s["id"]))
    for a in adverts(c):
        if week < a["closes"]:  # the advert is still running
            before = game.run("SELECT COUNT(*) FROM staff WHERE advert = ? AND club IS NULL", (a["id"],))[0][0]
            _generate(c, a, gen.rng(c["token"], "advert", a["id"], week))
            for row in game.run("""SELECT id FROM staff WHERE advert = ? AND club IS NULL
                                   AND id NOT IN (SELECT staff FROM applicant)""", (a["id"],)):
                game.run("INSERT INTO applicant (advert, staff) VALUES (?, ?)", (a["id"], row["id"]))
            new = game.run("SELECT COUNT(*) FROM staff WHERE advert = ? AND club IS NULL", (a["id"],))[0][0] - before
            finance.alert(c["id"], week, 7, f"{new} new applicant{'s' if new != 1 else ''} for {ROLES[a['role']][0].lower()}.", "/club/team/staff")
        if week + 1 >= a["closes"] + 2:  # applicants wait two weeks after the closing date, then move on
            game.run("UPDATE advert SET status = 'closed' WHERE id = ?", (a["id"],))
            _clear_applicants(a["id"])


def groundsman_saving(c: sqlite3.Row) -> float:
    """Share of pitch maintenance a groundsman saves (up to 30%)."""
    best = max([s["rating"] for s in team(c) if s["role"] == "groundsman"] or [0])
    return 0.3 * best / 20


def kit_saving(c: sqlite3.Row) -> float:
    best = max([s["rating"] for s in team(c) if s["role"] == "kit_manager"] or [0])
    return 0.2 * best / 20
