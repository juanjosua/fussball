"""Club money: the ledger, the owner's dealings with the club, membership, recurring bills and the weekly run.

Amounts are cents. Every movement of club money goes through post(), so the ledger always explains the balance.
Prices scale with local income (game.local_income), which follows real GDP per capita.
"""
import sqlite3

from world import game, gen
from world.game import GameError, round5

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SEASON_WEEKS = 52
# category -> (label, kind). 'financing' moves money in or out without being profit or loss.
CATEGORIES = {
    "membership": ("Membership dues", "income"),
    "grant": ("Municipal grant", "income"),
    "player_wages": ("Player wages", "expense"),
    "employer_contrib": ("Employer contributions", "expense"),
    "ground_rent": ("Ground rent", "expense"),
    "insurance": ("Insurance", "expense"),
    "affiliation": ("Football association fee", "expense"),
    "interest_paid": ("Interest paid", "expense"),
    "owner_equity": ("Owner equity", "financing"),
    "owner_loan": ("Owner loan", "financing"),
    "owner_repayment": ("Owner loan repayment", "financing"),
    "dividend": ("Dividends paid", "financing"),
    "opening": ("Opening balance", "financing"),
    "interest_received": ("Interest received", "income"),
    "rent_received": ("Rent received", "income"),
    "property_gain": ("Property gains and losses", "income"),
    "lease_rent": ("Land lease", "expense"),
    "property_fees": ("Property taxes and fees", "expense"),
    "bank_fees": ("Bank fees", "expense"),
    "bank_loan": ("Bank loans taken", "financing"),
    "loan_principal": ("Loan repayments (principal)", "financing"),
    "loan_payment": ("Loan repayment", "financing"),  # forecast line only; posted as interest + principal
    "deposit_in": ("Into deposits", "asset"),
    "deposit_out": ("Out of deposits", "asset"),
    "property_buy": ("Property bought", "asset"),
    "property_sell": ("Property sold (book value)", "asset"),
    "construction": ("Construction", "asset"),
    "maintenance": ("Facility maintenance", "expense"),
    "utilities": ("Utilities", "expense"),
    "demolition": ("Demolition", "expense"),
    "business_revenue": ("Club business sales", "income"),
    "business_costs": ("Cost of goods sold", "expense"),
    "business_wages": ("Business staff wages", "expense"),
    "depreciation": ("Depreciation (non-cash)", "expense"),
    "writeoff": ("Buildings written off (non-cash)", "expense"),
    "sponsorship": ("Sponsorship", "income"),
    "sponsor_exit": ("Sponsor compensation", "expense"),
    "kit": ("Kits and equipment", "expense"),
    "investment_buy": ("Shares bought", "asset"),
    "investment_sell": ("Shares sold (cost)", "asset"),
    "investment_gain": ("Investment gains and losses", "income"),
    "dividends_received": ("Dividends received", "income"),
    "brokerage": ("Broker fees and stamp duty", "expense"),
    "staff_wages": ("Staff wages", "expense"),
    "staff_compensation": ("Staff compensation", "expense"),
    "recruitment": ("Recruitment", "expense"),
    "scouting": ("Scouting and travel", "expense"),
    "signing_fees": ("Signing-on fees", "expense"),
    "player_compensation": ("Player contract payouts", "expense"),
    "training": ("Training equipment", "expense"),
    "academy": ("Academy players", "expense"),
    "matchday": ("Matchday income", "income"),
    "match_costs": ("Match costs (officials, travel)", "expense"),
    "player_bonuses": ("Player match bonuses", "expense"),
    "prize_money": ("Prize money", "income"),
    "transfer_fees": ("Transfer fees paid", "expense"),
    "transfer_income": ("Transfer fees received", "income"),
}
PROFIT_KINDS = ("income", "expense")


def season_of(week: int) -> int:
    return (week - 1) // SEASON_WEEKS + 1


def week_of_season(week: int) -> int:
    return (week - 1) % SEASON_WEEKS + 1


def phase_of(week: int) -> str:
    w = week_of_season(week)
    return "pre-season" if w <= 6 else "season" if w <= 44 else "off-season"


def when(week: int, day: int) -> str:
    return f"S{season_of(week)} W{week_of_season(week)} {DAYS[day - 1]}"


# ---- place-based rates ----

def week_income(c: sqlite3.Row) -> float:
    """Average weekly income per person in the club's district, cents."""
    return game.local_income(c["seed"], c["district"]) / 52 * 100


def payroll_rate(seed: str, nation: str) -> float:
    """Employer contributions on wages, % (generated per nation; richer nations levy more)."""
    wealth = gen.region(seed, nation).wealth
    return round(min(25, max(5, 5 + wealth / 99 * 15 + gen.rng(seed, nation, "payroll").uniform(-3, 3))), 1)


def nation_of(c: sqlite3.Row) -> str:
    return gen.region(c["seed"], c["district"]).country


def default_member_fee(seed: str, district: str) -> int:
    """A typical yearly membership fee: 0.4% of local yearly income."""
    return round5(game.local_income(seed, district) * 0.004 * 100)


def member_target(c: sqlite3.Row) -> int:
    """How many members the club would settle at with its current fee and reputation: up to 1% of the district
    joins a local club, more where football matters; cheaper fees attract more (capped at double)."""
    reg = gen.region(c["seed"], c["district"])
    base = reg.population * 0.01 * reg.football_culture / 50 * (0.5 + c["reputation"] / 100)
    typical = default_member_fee(c["seed"], c["district"])
    price = 2.0 if c["member_fee"] <= 0 else min(2.0, (typical / c["member_fee"]) ** 1.2)
    from world import facilities
    home = 1 + 0.15 * facilities.open_level(c, "clubhouse")  # a club house gives members somewhere to be
    return max(5, round(base * price * home))


# ---- recurring bills: (day, category, amount, memo); amount signed from the club's view ----

def weekly_items(c: sqlite3.Row, week: int | None = None, forecast: bool = False) -> list[tuple]:
    """Everything due this week: (day, category, amount, memo, effect); effect tells bank, estate or facilities
    what to update when it's paid. A forecast uses expected business takings instead of the week's real ones."""
    from world import academy, bank, estate, facilities, market, sponsors, staff
    week = week or c["week"]
    return sorted(base_items(c, week) + bank.items(c, week) + estate.items(c, week)
                  + facilities.items(c, week, forecast) + sponsors.items(c, week) + market.items(c, week)
                  + staff.items(c, week) + academy.items(c, week), key=lambda i: i[0])


def base_items(c: sqlite3.Row, week: int | None = None) -> list[tuple]:
    from world import facilities, training
    week = week or c["week"]
    wi = week_income(c)
    wages = game.player_wages(c)
    players = game.run("SELECT COUNT(*) FROM signed WHERE club = ?", (c["id"],))[0][0]
    rate = payroll_rate(c["seed"], nation_of(c))
    items = [
        (1, "membership", round(c["members"] * c["member_fee"] / 52), f"{c['members']} members"),
        (1, "grant", round5(wi * 0.5), "grassroots football grant"),
        (1, "ground_rent", 0 if facilities.has_pitch(c) else -training.pitch_rent(c),
         f"public pitch, {training.session_count(c)} sessions booked"),
        (1, "training", -round(training.session_count(c) * wi * 0.02) if players else 0, "balls, bibs, cones, water"),
        (1, "insurance", -round(players * wi * 0.01), f"{players} registered players"),
    ]
    if week_of_season(week) == 1:
        items.append((1, "affiliation", -round5(game.local_income(c["seed"], c["district"]) * 5), "season registration"))
        from world import sponsors
        if players and not sponsors.has_kit_supplier(c):  # a kit supplier deal covers the kits
            from world import staff
            items.append((1, "kit", -players * round5(wi * 1.5 * (1 - staff.kit_saving(c))),
                          f"home and away kits for {players} players"))
    from world import transfers
    loaned = transfers.parent_wages(c)
    if loaned:
        items.append((5, "player_wages", -loaned, "our share of loaned-out players' wages"))
    if wages:
        items += [(5, "player_wages", -wages, f"{players} players"),
                  (5, "employer_contrib", -round(wages * rate / 100), f"{rate}% of wages")]
    if c["owner_debt"] and c["owner_rate"]:
        items.append((7, "interest_paid", -round(c["owner_debt"] * c["owner_rate"] / 10000 / 52),
                      f"owner loan at {c['owner_rate'] / 100:.2f}%"))
    return [(*i, None) for i in items if i[2]]


# ---- the ledger ----

def post(club_id: int, category: str, amount: int, memo: str = "", day: int = 1) -> None:
    """Move club money. Call inside game.transaction()."""
    assert category in CATEGORIES, category
    c = game.club_by_id(club_id)
    balance = c["balance"] + amount
    game.run("UPDATE club SET balance = ? WHERE id = ?", (balance, club_id))
    game.run("INSERT INTO ledger (club, week, day, category, amount, balance, memo) VALUES (?,?,?,?,?,?,?)",
             (club_id, c["week"], day, category, amount, balance, memo))


def noncash(club_id: int, category: str, amount: int, memo: str = "") -> None:
    """A cost that isn't a cash movement (depreciation, write-offs): counts in profit, not in the cash balance."""
    week = game.club_by_id(club_id)["week"]
    game.run("INSERT INTO noncash (club, week, category, amount, memo) VALUES (?,?,?,?,?)", (club_id, week, category, amount, memo))


def diary(club_id: int, week: int, day: int, text: str) -> None:
    if game.run("SELECT ai FROM club WHERE id = ?", (club_id,))[0][0]:
        return  # nobody reads an AI club's diary
    game.run("INSERT INTO diary (club, week, day, text) VALUES (?,?,?,?)", (club_id, week, day, text))


def alert(club_id: int, week: int, day: int, text: str, link: str = "/club") -> None:
    """A diary line that also lands in the managers' notifications (shown with an unread count at the top)."""
    diary(club_id, week, day, text)
    if game.run("SELECT ai FROM club WHERE id = ?", (club_id,))[0][0]:
        return
    import time
    game.run("INSERT INTO notification (club, week, text, link, created) VALUES (?,?,?,?,?)",
             (club_id, week, text, link, time.time()))


def balance_history(c: sqlite3.Row, weeks: int = 52) -> list[tuple[int, int]]:
    """The club's balance at the end of each of the last weeks (from the ledger)."""
    rows = game.run("""SELECT week, balance FROM ledger WHERE id IN (SELECT MAX(id) FROM ledger WHERE club = ? AND week > ?
                       GROUP BY week) ORDER BY week""", (c["id"], c["week"] - weeks))
    return [(r["week"], r["balance"]) for r in rows]


def notifications(club_id: int, limit: int = 50) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM notification WHERE club = ? ORDER BY id DESC LIMIT ?", (club_id, limit))


def unread(club_id: int) -> int:
    return game.run("SELECT COUNT(*) FROM notification WHERE club = ? AND seen = 0", (club_id,))[0][0]


def mark_read(club_id: int) -> None:
    game.run("UPDATE notification SET seen = 1 WHERE club = ? AND seen = 0", (club_id,))


def ledger(c: sqlite3.Row, limit: int = 60) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM ledger WHERE club = ? ORDER BY id DESC LIMIT ?", (c["id"], limit))


def totals(c: sqlite3.Row, first_week: int, last_week: int) -> dict:
    """Ledger sums per category for a range of weeks."""
    rows = game.run("""SELECT category, SUM(amount) FROM (SELECT category, amount, week, club FROM ledger
                       UNION ALL SELECT category, amount, week, club FROM noncash)
                       WHERE club = ? AND week BETWEEN ? AND ? GROUP BY category""", (c["id"], first_week, last_week))
    return {r[0]: r[1] for r in rows}


def profit(t: dict) -> int:
    return sum(v for k, v in t.items() if CATEGORIES[k][1] in PROFIT_KINDS)


def distributable(c: sqlite3.Row) -> int:
    """Profit kept in the club so far, minus dividends already paid: the most the owner can take as dividends."""
    t = totals(c, 1, 10 ** 9)
    return max(0, profit(t) + t.get("dividend", 0))


def forecast(c: sqlite3.Row, weeks: int = 4) -> list[dict]:
    """Expected balance over the next weeks if nothing changes."""
    out, balance = [], c["balance"]
    for w in range(c["week"], c["week"] + weeks):
        net = sum(i[2] for i in weekly_items(c, w, forecast=True))
        balance += net
        out.append({"when": f"S{season_of(w)} W{week_of_season(w)}", "net": net, "balance": balance})
    return out


# ---- the owner's dealings ----

def _owner_cash(c: sqlite3.Row) -> sqlite3.Row:
    return game.run("SELECT * FROM person WHERE id = ?", (c["owner"],))[0]


def _amount(cents: int) -> int:
    if cents <= 0:
        raise GameError("Enter an amount above zero.")
    return cents


def put_in(c: sqlite3.Row, cents: int, as_loan: bool) -> None:
    """Owner moves personal cash into the club, as equity (gone for good) or as a loan the club owes back."""
    cents = _amount(cents)
    with game.transaction():
        if _owner_cash(c)["cash"] < cents:
            raise GameError("You don't have that much personal cash.")
        game.run("UPDATE person SET cash = cash - ? WHERE id = ?", (cents, c["owner"]))
        from world import market
        market.person_log(c["owner"], c["week"], "club", -cents, f"{'lent to' if as_loan else 'equity in'} {c['name']}")
        if as_loan:
            game.run("UPDATE club SET owner_debt = owner_debt + ? WHERE id = ?", (cents, c["id"]))
        post(c["id"], "owner_loan" if as_loan else "owner_equity", cents, "from the owner")


def take_out(c: sqlite3.Row, cents: int, as_dividend: bool) -> None:
    """Club pays the owner: repaying the owner's loan, or a dividend out of kept profit."""
    cents = _amount(cents)
    with game.transaction():
        c = game.club_by_id(c["id"])
        if cents > c["balance"]:
            raise GameError("The club doesn't have that much money.")
        if as_dividend and cents > distributable(c):
            raise GameError("Dividends can only come out of profit the club has kept.")
        if not as_dividend and cents > c["owner_debt"]:
            raise GameError("That's more than the club owes you.")
        game.run("UPDATE person SET cash = cash + ? WHERE id = ?", (cents, c["owner"]))
        from world import market
        market.person_log(c["owner"], c["week"], "club", cents,
                          f"{'dividend from' if as_dividend else 'loan repaid by'} {c['name']}")
        if not as_dividend:
            game.run("UPDATE club SET owner_debt = owner_debt - ? WHERE id = ?", (cents, c["id"]))
        post(c["id"], "dividend" if as_dividend else "owner_repayment", -cents, "to the owner")


def set_owner_rate(c: sqlite3.Row, basis_points: int) -> None:
    if not 0 <= basis_points <= 2000:
        raise GameError("Owner loan interest: 0% to 20% a year.")
    game.run("UPDATE club SET owner_rate = ? WHERE id = ?", (basis_points, c["id"]))


def set_budgets(c: sqlite3.Row, wage_budget: int, transfer_budget: int) -> None:
    if wage_budget < 0 or transfer_budget < 0:
        raise GameError("Budgets can't be negative.")
    game.run("UPDATE club SET wage_budget = ?, transfer_budget = ? WHERE id = ?", (wage_budget, transfer_budget, c["id"]))


def set_member_fee(c: sqlite3.Row, cents: int) -> None:
    if not 0 <= cents <= 100_000_00:
        raise GameError("Yearly fee: F$ 0 to 100,000.")
    game.run("UPDATE club SET member_fee = ? WHERE id = ?", (cents, c["id"]))


# ---- the week ----

def next_week(c: sqlite3.Row) -> None:
    """Play the week day by day. Each bill is paid on its day if the club has the cash (or overdraft room);
    otherwise it bounces, which costs credit score (missed loan payments cost more). Then Sunday: overdraft
    interest, tenants, members come and go, and the calendar moves on."""
    from world import bank, estate, facilities
    with game.transaction():
        week, bounced, bounced_cats = c["week"], 0, set()
        for item in weekly_items(c):
            day, category, amount, memo, effect = item
            now = game.club_by_id(c["id"])
            label = CATEGORIES[category][0]
            if amount < 0 and now["balance"] + amount < -now["overdraft"]:
                bounced += 1
                bounced_cats.add(category)
                diary(c["id"], week, day, f"BOUNCED: {label} of F$ {-amount / 100:,.2f} ({memo}): not enough money.")
                bank.bounce(now, item, day)
                facilities.bounce(now, item, day)
                continue
            if effect and effect[0] in ("loan", "term"):
                bank.apply(now, item, day)
            elif effect:
                facilities.apply(now, item, day)
            else:
                post(c["id"], category, amount, memo, day)
            diary(c["id"], week, day, f"{label}: {'+' if amount > 0 else '−'}F$ {abs(amount) / 100:,.2f} ({memo})")
        from world import training
        training.run_week(c)
        bank.end_of_week(c, bounced)
        estate.end_of_week(c)
        facilities.end_of_week(c)
        from world import market, players, sponsors, staff
        sponsors.end_of_week(c)
        market.end_of_week(c)
        staff.end_of_week(c)
        players.end_of_week(c, "player_wages" in bounced_cats)
        from world import academy
        academy.end_of_week(c)
        c = game.club_by_id(c["id"])
        target = member_target(c)
        drift = round((target - c["members"]) * 0.1 + gen.rng(c["token"], week, "members").gauss(0, 1))
        members = max(0, c["members"] + drift)
        if drift:
            diary(c["id"], week, 7, f"Membership {'grew' if drift > 0 else 'fell'} to {members} "
                                    f"({'+' if drift > 0 else ''}{drift}).")
        game.run("UPDATE club SET week = week + 1, scout_days = ?, members = ? WHERE id = ?",
                 (game.SCOUT_DAYS, members, c["id"]))


def diary_for(c: sqlite3.Row, week: int) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM diary WHERE club = ? AND week = ? ORDER BY day, id", (c["id"], week))


def summary(c: sqlite3.Row) -> dict:
    """Numbers for the business page."""
    last = c["week"] - 1
    season_start = (season_of(c["week"]) - 1) * SEASON_WEEKS + 1
    lw, sn, al = totals(c, last, last) if last else {}, totals(c, season_start, c["week"]), totals(c, 1, 10 ** 9)
    return {
        "owner": _owner_cash(c), "items": weekly_items(c), "last_week": lw, "season_totals": sn, "all": al,
        "last_profit": profit(lw), "season_profit": profit(sn), "all_profit": profit(al),
        "forecast": forecast(c), "distributable": distributable(c), "member_target": member_target(c),
        "typical_fee": default_member_fee(c["seed"], c["district"]), "payroll_rate": payroll_rate(c["seed"], nation_of(c)),
        "wage_bill": game.wage_bill(c), "week_income": week_income(c), "ledger": ledger(c),
    }

