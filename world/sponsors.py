"""Companies and sponsorship.

Every city has generated companies (local-sounding names via Faker, a sector and a size). Clubs sell sponsorship
slots: shirt front and back, sleeve, shorts, training kit, kit supplier, stadium naming, pitch-side boards and
official partners. Companies make offers each week (more for a club with reputation and members), the owner can
pitch to a company, counter an offer (the company accepts, comes back with its limit, or walks away), accept or
reject. Deals pay weekly; each sector can only appear once (exclusivity); ending a deal early costs compensation.
"""
import sqlite3

from anyascii import anyascii

from world import facilities, finance, game, gen
from world.game import GameError, round5

COMPANIES_PER_CITY = 30
SECTORS = {  # sector -> weight in a city's economy
    "bank": 3, "insurance": 3, "telecom": 2, "beverages": 4, "food": 6, "retail": 7, "construction": 6,
    "car dealer": 4, "energy": 2, "logistics": 4, "technology": 3, "healthcare": 3, "real estate": 4,
    "media": 2, "hotel": 3, "restaurant": 5, "sportswear": 2, "education": 2,
}
SIZES = {"micro": (40, 0.3), "small": (35, 0.7), "medium": (18, 1.5), "large": (7, 3.5)}  # weight, budget multiplier
# slot -> (label, value weight, how many the club has)
SLOTS = {
    "shirt_front": ("Shirt front", 1.0), "shirt_back": ("Shirt back", 0.4), "sleeve": ("Sleeve", 0.25),
    "shorts": ("Shorts", 0.15), "training_kit": ("Training kit", 0.3), "kit_supplier": ("Kit supplier", 0.5),
    "stadium": ("Stadium naming rights", 1.5), "board": ("Pitch-side board", 0.05), "partner": ("Official partner", 0.2),
}
LENGTHS = [26, 52, 104, 156]
OFFER_WEEKS, EARLY_EXIT, WALK_AWAY_OVER = 2, 0.25, 1.15


def slot_count(c: sqlite3.Row, slot: str) -> int:
    if slot == "stadium":
        return 1 if facilities.open_level(c, "stands") else 0
    if slot == "board":
        return 4 + 8 * facilities.open_level(c, "stands") if facilities.has_pitch(c) else 0
    if slot == "partner":
        return 5
    return 1


def companies(seed: str, city: str) -> list[dict]:
    r = gen.rng(seed, city, "companies")
    reg = gen.region(seed, city)
    locale = reg.locale
    out = []
    for i in range(COMPANIES_PER_CITY):
        sector = "sportswear" if i < 2 else r.choices(list(SECTORS), list(SECTORS.values()))[0]
        size = r.choices(list(SIZES), [w for w, _ in SIZES.values()])[0]
        with gen._fake_lock:
            f = gen._faker(locale)
            f.seed_instance(r.getrandbits(32))
            name = f.company()
        name = name if locale.split("_")[0] in gen.NATIVE_SCRIPT else anyascii(name)
        out.append({"id": f"{city}${i}", "name": name, "sector": sector, "size": size,
                    "appetite": r.uniform(0.7, 1.3)})  # how keen on sport sponsorship
    return out


def company(seed: str, cid: str) -> dict:
    try:
        pool = companies(seed, cid.partition("$")[0])
    except KeyError:  # not a city: a made-up or tampered id
        raise GameError("No such company.")
    for co in pool:
        if co["id"] == cid:
            return co
    raise GameError("No such company.")


def exposure(c: sqlite3.Row) -> float:
    """How many eyes a sponsor reaches: members plus the club's standing (crowds and leagues add to this later)."""
    return c["members"] + c["reputation"] * 30


def fair_fee(c: sqlite3.Row, co: dict, slot: str) -> int:
    """Weekly value of a slot to a company, cents."""
    base = game.local_income(c["seed"], c["district"]) / 52 * 100
    return round5(base * SLOTS[slot][1] * (exposure(c) / 100) ** 0.8 * SIZES[co["size"]][1] * co["appetite"])


def deals(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM sponsor_deal WHERE club = ? AND ended IS NULL ORDER BY id", (c["id"],))


def offers(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM sponsor_offer WHERE club = ? AND status = 'open' ORDER BY id", (c["id"],))


def free_slots(c: sqlite3.Row, slot: str) -> int:
    used = game.run("SELECT COUNT(*) FROM sponsor_deal WHERE club = ? AND slot = ? AND ended IS NULL", (c["id"], slot))[0][0]
    return slot_count(c, slot) - used


def sectors_taken(c: sqlite3.Row) -> set[str]:
    return {company(c["seed"], d["company"])["sector"] for d in deals(c)}


def can_sponsor(c: sqlite3.Row, co: dict, slot: str) -> str | None:
    """Why this company can't take this slot, or None."""
    if slot not in SLOTS:
        return "No such slot."
    if slot == "kit_supplier" and co["sector"] != "sportswear":
        return "Only sportswear companies supply kits."
    if free_slots(c, slot) < 1:
        return "That slot is taken." if slot_count(c, slot) else {
            "stadium": "Naming rights need stands.", "board": "Pitch-side boards need the club's own pitch."}.get(slot, "Not available.")
    if co["sector"] in sectors_taken(c):
        return f"Exclusivity: the club already has a {co['sector']} sponsor."
    return None


def make_offer(c: sqlite3.Row, co: dict, slot: str, r, eager: float = 1.0) -> None:
    if can_sponsor(c, co, slot):  # slot full or sector already taken: no point offering
        return
    fee = round5(fair_fee(c, co, slot) * r.uniform(0.7, 1.0) * eager)
    if fee <= 0:
        return
    weeks = r.choice(LENGTHS)
    season_value = fee * 52
    game.run("""INSERT INTO sponsor_offer (club, company, slot, fee, weeks, bonus_promotion, bonus_title, appearances,
                max_fee, made, expires, status) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'open')""",
             (c["id"], co["id"], slot, fee, weeks, round5(season_value * r.uniform(0.05, 0.15)),
              round5(season_value * r.uniform(0.1, 0.25)), r.randint(0, 3) if SLOTS[slot][1] >= 0.25 else 0,
              round5(fee * r.uniform(1.05, 1.4)), c["week"], c["week"] + OFFER_WEEKS))
    finance.alert(c["id"], c["week"], 7, f"{co['name']} offered {fee / 100:,.0f} a week for the {SLOTS[slot][0].lower()}.", "/club/business/sponsors")


def pitch(c: sqlite3.Row, cid: str, slot: str) -> None:
    """Approach a company about a slot; it answers at the end of the week."""
    co = company(c["seed"], cid)
    if cid.partition("$")[0] != game.city_of(c["seed"], c["district"]):
        raise GameError("You can only approach companies in your city for now.")
    why = can_sponsor(c, co, slot)
    if why:
        raise GameError(why)
    if game.run("SELECT 1 FROM sponsor_pitch WHERE club = ? AND company = ? AND week = ?", (c["id"], cid, c["week"])):
        raise GameError("You've already approached them this week.")
    game.run("INSERT INTO sponsor_pitch (club, company, slot, week) VALUES (?,?,?,?)", (c["id"], cid, slot, c["week"]))


def _offer(c: sqlite3.Row, offer_id: int) -> sqlite3.Row:
    rows = game.run("SELECT * FROM sponsor_offer WHERE id = ? AND club = ? AND status = 'open'", (offer_id, c["id"]))
    if not rows:
        raise GameError("That offer is no longer on the table.")
    return rows[0]


def counter(c: sqlite3.Row, offer_id: int, fee: int) -> str:
    """Ask for more. Returns what the company said."""
    o = _offer(c, offer_id)
    co = company(c["seed"], o["company"])
    if o["countered"] == c["week"]:
        raise GameError("You've already countered this week; they're thinking it over.")
    if fee <= o["fee"]:
        raise GameError("A counter-offer asks for more than they offered.")
    if fee <= o["max_fee"]:
        game.run("UPDATE sponsor_offer SET fee = ?, countered = ? WHERE id = ?", (fee, c["week"], offer_id))
        return f"{co['name']} agreed to {fee / 100:,.0f} a week. Accept to sign."
    if fee <= o["max_fee"] * WALK_AWAY_OVER:
        game.run("UPDATE sponsor_offer SET fee = max_fee, countered = ? WHERE id = ?", (c["week"], offer_id))
        return f"{co['name']} came back with {o['max_fee'] / 100:,.0f} a week, their limit."
    game.run("UPDATE sponsor_offer SET status = 'withdrawn' WHERE id = ?", (offer_id,))
    return f"{co['name']} walked away from the talks."


def reject(c: sqlite3.Row, offer_id: int) -> None:
    _offer(c, offer_id)
    game.run("UPDATE sponsor_offer SET status = 'rejected' WHERE id = ?", (offer_id,))


def accept(c: sqlite3.Row, offer_id: int) -> None:
    with game.transaction():
        o = _offer(c, offer_id)
        co = company(c["seed"], o["company"])
        why = can_sponsor(c, co, o["slot"])
        if why:
            raise GameError(why)
        game.run("UPDATE sponsor_offer SET status = 'accepted' WHERE id = ?", (offer_id,))
        game.run("""INSERT INTO sponsor_deal (club, company, slot, fee, weeks, start, end_week, bonus_promotion,
                    bonus_title, appearances) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (c["id"], o["company"], o["slot"], o["fee"], o["weeks"], c["week"], c["week"] + o["weeks"],
                  o["bonus_promotion"], o["bonus_title"], o["appearances"]))
        # a deal for a slot closes the other offers for it if it's now full
        if free_slots(c, o["slot"]) < 1:
            game.run("UPDATE sponsor_offer SET status = 'withdrawn' WHERE club = ? AND slot = ? AND status = 'open'",
                     (c["id"], o["slot"]))
        # exclusivity: rivals of the new sponsor's sector withdraw their offers
        for x in offers(c):
            if company(c["seed"], x["company"])["sector"] == co["sector"]:
                game.run("UPDATE sponsor_offer SET status = 'withdrawn' WHERE id = ?", (x["id"],))


def terminate(c: sqlite3.Row, deal_id: int) -> None:
    """End a deal early: the club pays the company 25% of what was left of it."""
    with game.transaction():
        rows = game.run("SELECT * FROM sponsor_deal WHERE id = ? AND club = ? AND ended IS NULL", (deal_id, c["id"]))
        if not rows:
            raise GameError("No such deal.")
        d, c = rows[0], game.club_by_id(c["id"])
        owed = round(d["fee"] * max(0, d["end_week"] - c["week"]) * EARLY_EXIT)
        if owed > c["balance"] + c["overdraft"]:
            raise GameError("The club can't pay the compensation.")
        game.run("UPDATE sponsor_deal SET ended = ? WHERE id = ?", (c["week"], deal_id))
        finance.post(c["id"], "sponsor_exit", -owed, f"ending the deal with {company(c['seed'], d['company'])['name']}")


def has_kit_supplier(c: sqlite3.Row) -> bool:
    return any(d["slot"] == "kit_supplier" for d in deals(c))


# ---- the week ----

def items(c: sqlite3.Row, week: int) -> list[tuple]:
    return [(1, "sponsorship", d["fee"], f"{company(c['seed'], d['company'])['name']} ({SLOTS[d['slot']][0].lower()})", None)
            for d in deals(c) if d["start"] <= week < d["end_week"]]


def end_of_week(c: sqlite3.Row) -> None:
    """Deals run out, now and then a sponsor goes bust, offers expire, pitches get answers, new offers arrive."""
    c = game.club_by_id(c["id"])
    week = c["week"]
    for d in deals(c):
        name = company(c["seed"], d["company"])["name"]
        if week + 1 >= d["end_week"]:
            game.run("UPDATE sponsor_deal SET ended = ? WHERE id = ?", (week + 1, d["id"]))
            finance.alert(c["id"], week, 7, f"The deal with {name} ({SLOTS[d['slot']][0].lower()}) has ended.", "/club/business/sponsors")
        elif gen.rng(c["seed"], d["company"], week, "bust").random() < 0.002:
            game.run("UPDATE sponsor_deal SET ended = ? WHERE id = ?", (week + 1, d["id"]))
            finance.diary(c["id"], week, 7, f"{name} went out of business; their sponsorship stops.")
    game.run("UPDATE sponsor_offer SET status = 'expired' WHERE club = ? AND status = 'open' AND expires <= ?",
             (c["id"], week + 1))
    city = game.city_of(c["seed"], c["district"])
    for p in game.run("SELECT * FROM sponsor_pitch WHERE club = ? AND week = ?", (c["id"], week)):
        co, r = company(c["seed"], p["company"]), gen.rng(c["token"], p["company"], week, "pitch")
        keen = 0.25 + 0.5 * co["appetite"] * (0.5 + c["reputation"] / 100)
        if can_sponsor(c, co, p["slot"]) is None and r.random() < keen:
            make_offer(c, co, p["slot"], r, eager=1.05)
        else:
            finance.diary(c["id"], week, 7, f"{co['name']} isn't interested in the {SLOTS[p['slot']][0].lower()}.")
    pool = companies(c["seed"], city)
    open_slots = {o["slot"] for o in offers(c)}
    for slot in SLOTS:
        if free_slots(c, slot) < 1 or slot in open_slots:
            continue
        r = gen.rng(c["token"], slot, week, "offer")
        if r.random() >= 0.15 * (0.5 + c["reputation"] / 100):
            continue
        candidates = [co for co in pool if can_sponsor(c, co, slot) is None]
        if candidates:
            weights = [SIZES[co["size"]][1] * co["appetite"] for co in candidates]
            make_offer(c, r.choices(candidates, weights)[0], slot, r)


def overview(c: sqlite3.Row) -> dict:
    by_slot = {}
    for d in deals(c):
        by_slot.setdefault(d["slot"], []).append({**dict(d), "co": company(c["seed"], d["company"])})
    return {
        "slots": [{"key": k, "label": v[0], "count": slot_count(c, k), "deals": by_slot.get(k, [])} for k, v in SLOTS.items()],
        "offers": [{**dict(o), "co": (co := company(c["seed"], o["company"])), "label": SLOTS[o["slot"]][0],
                    "blocked": can_sponsor(c, co, o["slot"])} for o in offers(c)],
        "companies": companies(c["seed"], game.city_of(c["seed"], c["district"])), "taken": sectors_taken(c),
        "exposure": round(exposure(c)), "kit_supplier": has_kit_supplier(c),
        "pitched": {p["company"] for p in game.run("SELECT company FROM sponsor_pitch WHERE club = ? AND week = ?",
                                                    (c["id"], c["week"]))},
    }
