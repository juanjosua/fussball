"""The bank: base rates, savings and term deposits, loans, overdraft and the club's credit score.

Rates are basis points a year (100 bp = 1%). Each nation has a base rate that depends on its wealth and drifts
slowly week to week (deterministic from the seed, so nothing is stored). Club money moves through finance.post.
"""
import math
import sqlite3

from world import finance, game, gen
from world.game import GameError

LOAN_TERMS = [13, 26, 52, 104, 156, 208, 260]   # weeks
TERM_DEPOSITS = {4: 0, 13: 30, 26: 60, 52: 100}  # weeks -> extra bp over the base deposit rate
MIN_CREDIT_FOR_LOAN, MIN_CREDIT_FOR_OVERDRAFT = 450, 500
AFFORD_UNSECURED, AFFORD_SECURED, LOAN_TO_VALUE = 0.4, 0.6, 0.7
MISSED_BEFORE_DEFAULT = 4


def base_rate(seed: str, nation: str, week: int) -> int:
    """Central bank rate: poorer nations run higher rates; a slow four-year cycle plus a half-year wobble."""
    r = gen.rng(seed, nation, "base-rate")
    anchor = 150 + (99 - gen.region(seed, nation).wealth) * 8 + r.uniform(-100, 100)
    drift = 120 * math.sin(2 * math.pi * week / 208 + r.uniform(0, 6.3)) + 40 * math.sin(2 * math.pi * week / 26 + r.uniform(0, 6.3))
    return max(25, round(anchor + drift))


def rates(c: sqlite3.Row) -> dict:
    base = base_rate(c["seed"], finance.nation_of(c), c["week"])
    margin = 200 + round((850 - c["credit"]) / 550 * 1200)
    return {"base": base, "savings": max(10, base - 150),
            "term": {w: max(25, base - 100 + extra) for w, extra in TERM_DEPOSITS.items()},
            "loan": base + margin, "loan_secured": base + margin - 200, "overdraft": base + 1000}


def avg_weekly_income(c: sqlite3.Row) -> int:
    """Average income per week over the last 4 played weeks (what the bank looks at); a new club is judged on
    this week's expected income."""
    first = max(1, c["week"] - 4)
    t = finance.totals(c, first, c["week"] - 1)
    weeks = c["week"] - first
    if weeks:
        return round(sum(v for k, v in t.items() if finance.CATEGORIES[k][1] == "income") / weeks)
    return sum(i[2] for i in finance.base_items(c) if i[2] > 0)


def deposits(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM deposit WHERE club = ? AND closed IS NULL ORDER BY id", (c["id"],))


def loans(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM loan WHERE club = ? AND closed IS NULL ORDER BY id", (c["id"],))


def payment_for(principal: int, rate_bp: int, weeks: int) -> int:
    r = rate_bp / 10000 / 52
    return math.ceil(principal / weeks if r == 0 else principal * r / (1 - (1 + r) ** -weeks))


# ---- deposits ----

def open_deposit(c: sqlite3.Row, amount: int, weeks: int) -> None:
    """weeks = 0 for instant-access savings, otherwise a term deposit at a fixed rate."""
    if amount <= 0:
        raise GameError("Enter an amount above zero.")
    if weeks and weeks not in TERM_DEPOSITS:
        raise GameError("Term deposits run 4, 13, 26 or 52 weeks.")
    with game.transaction():
        c = game.club_by_id(c["id"])
        if amount > c["balance"]:
            raise GameError("The club doesn't have that much cash.")
        rate = rates(c)["term"][weeks] if weeks else 0  # savings follow the base rate each week
        game.run("INSERT INTO deposit (club, kind, principal, rate, opened, weeks) VALUES (?,?,?,?,?,?)",
                 (c["id"], "term" if weeks else "savings", amount, rate, c["week"], weeks))
        finance.post(c["id"], "deposit_in", -amount, f"{weeks}-week term deposit" if weeks else "savings account")


def withdraw(c: sqlite3.Row, dep_id: int, amount: int | None = None) -> None:
    """Take money out of savings (any amount) or break a term deposit early (all of it, interest forfeited)."""
    with game.transaction():
        rows = game.run("SELECT * FROM deposit WHERE id = ? AND club = ? AND closed IS NULL", (dep_id, c["id"]))
        if not rows:
            raise GameError("No such deposit.")
        d = rows[0]
        amount = d["principal"] if d["kind"] == "term" or amount is None else amount
        if not 0 < amount <= d["principal"]:
            raise GameError("You can take out up to what's in the account.")
        left = d["principal"] - amount
        game.run("UPDATE deposit SET principal = ?, closed = ? WHERE id = ?",
                 (left, c["week"] if left == 0 else None, dep_id))
        finance.post(c["id"], "deposit_out", amount, "term deposit broken early, interest forfeited"
                     if d["kind"] == "term" else "from savings")


# ---- loans ----

def quote(c: sqlite3.Row, principal: int, weeks: int, security: int | None) -> dict:
    """What the bank would offer, and whether it says yes."""
    from world import estate
    rate = rates(c)["loan_secured" if security else "loan"]
    payment = payment_for(principal, rate, weeks) if principal > 0 and weeks in LOAN_TERMS else 0
    income = avg_weekly_income(c)
    existing = sum(l["payment"] for l in loans(c))
    reason = None
    if weeks not in LOAN_TERMS:
        reason = "Pick one of the bank's loan terms."
    elif principal < 10000:
        reason = "The bank doesn't lend less than F$ 100."
    elif c["credit"] < MIN_CREDIT_FOR_LOAN:
        reason = f"Your credit score is below {MIN_CREDIT_FOR_LOAN}."
    elif security:
        prop = estate.owned(c, security)
        if not prop or prop["tenure"] != "own":
            reason = "You can only pledge land the club owns."
        elif game.run("SELECT 1 FROM loan WHERE security = ? AND closed IS NULL", (security,)):
            reason = "That land is already pledged."
        elif principal > LOAN_TO_VALUE * estate.value_of(c, prop):
            reason = f"Secured loans go up to {LOAN_TO_VALUE:.0%} of the land's value."
        elif existing + payment > AFFORD_SECURED * income:
            reason = f"Repayments would be over {AFFORD_SECURED:.0%} of the club's weekly income."
    elif existing + payment > AFFORD_UNSECURED * income:
        reason = f"Repayments would be over {AFFORD_UNSECURED:.0%} of the club's weekly income."
    return {"rate": rate, "payment": payment, "total": payment * weeks if payment else 0, "income": income,
            "approved": reason is None, "reason": reason}


def take_loan(c: sqlite3.Row, principal: int, weeks: int, security: int | None = None) -> None:
    q = quote(c, principal, weeks, security)
    if not q["approved"]:
        raise GameError(q["reason"])
    with game.transaction():
        game.run("""INSERT INTO loan (club, principal, balance, rate, weeks, payment, opened, security)
                    VALUES (?,?,?,?,?,?,?,?)""", (c["id"], principal, principal, q["rate"], weeks, q["payment"], c["week"], security))
        finance.post(c["id"], "bank_loan", principal, f"{weeks}-week loan at {q['rate'] / 100:.2f}%")


def repay_early(c: sqlite3.Row, loan_id: int) -> None:
    """Pay off the whole remaining balance (plus a 1% early repayment fee)."""
    with game.transaction():
        rows = game.run("SELECT * FROM loan WHERE id = ? AND club = ? AND closed IS NULL", (loan_id, c["id"]))
        if not rows:
            raise GameError("No such loan.")
        l, c = rows[0], game.club_by_id(c["id"])
        fee = round(l["balance"] * 0.01)
        if l["balance"] + fee > c["balance"]:
            raise GameError("The club doesn't have enough cash to pay it off.")
        finance.post(c["id"], "loan_principal", -l["balance"], "loan paid off early")
        finance.post(c["id"], "bank_fees", -fee, "early repayment fee")
        game.run("UPDATE loan SET balance = 0, closed = ? WHERE id = ?", (c["week"], loan_id))


def set_overdraft(c: sqlite3.Row, limit: int) -> None:
    """Agree an overdraft limit (1% arrangement fee on increases); 0 cancels it if the club isn't overdrawn."""
    if limit < 0:
        raise GameError("The limit can't be negative.")
    with game.transaction():
        c = game.club_by_id(c["id"])
        if limit and c["credit"] < MIN_CREDIT_FOR_OVERDRAFT:
            raise GameError(f"The bank wants a credit score of {MIN_CREDIT_FOR_OVERDRAFT} for an overdraft.")
        if limit > 4 * avg_weekly_income(c):
            raise GameError("The bank lends up to four weeks of income as an overdraft.")
        if c["balance"] < -limit:
            raise GameError("You're already overdrawn by more than that.")
        if limit > c["overdraft"]:
            finance.post(c["id"], "bank_fees", -round((limit - c["overdraft"]) * 0.01), "overdraft arrangement fee")
        game.run("UPDATE club SET overdraft = ? WHERE id = ?", (limit, c["id"]))


# ---- the week ----

def items(c: sqlite3.Row, week: int) -> list[tuple]:
    out = []
    for l in loans(c):
        interest = round(l["balance"] * l["rate"] / 10000 / 52)
        out.append((1, "loan_payment", -min(l["payment"], l["balance"] + interest),
                    f"loan #{l['id']}, {l['balance'] / 100:,.0f} owed at {l['rate'] / 100:.2f}%", ("loan", l["id"])))
    r = rates(c)
    for d in deposits(c):
        if d["kind"] == "term" and d["opened"] + d["weeks"] == week:
            out.append((1, "deposit_out", d["principal"], f"term deposit #{d['id']} matured", ("term", d["id"])))
            out.append((1, "interest_received", round(d["principal"] * d["rate"] / 10000 * d["weeks"] / 52),
                        f"term deposit #{d['id']} at {d['rate'] / 100:.2f}%", None))
        elif d["kind"] == "savings":
            out.append((7, "interest_received", round(d["principal"] * r["savings"] / 10000 / 52),
                        f"savings at {r['savings'] / 100:.2f}%", None))
    return out


def apply(c: sqlite3.Row, item: tuple, day: int) -> None:
    kind, ref = item[4]
    if kind == "term":
        game.run("UPDATE deposit SET closed = ? WHERE id = ?", (c["week"], ref))
        finance.post(c["id"], "deposit_out", item[2], item[3], day)
    elif kind == "loan":
        l = game.run("SELECT * FROM loan WHERE id = ?", (ref,))[0]
        interest = round(l["balance"] * l["rate"] / 10000 / 52)
        principal = -item[2] - interest
        finance.post(c["id"], "interest_paid", -interest, f"loan #{ref}", day)
        finance.post(c["id"], "loan_principal", -principal, f"loan #{ref}", day)
        left = l["balance"] - principal
        game.run("UPDATE loan SET balance = ?, paid = paid + 1, missed = 0, closed = ? WHERE id = ?",
                 (left, c["week"] if left <= 0 else None, ref))
        if left <= 0:
            finance.diary(c["id"], c["week"], day, f"Loan #{ref} is fully repaid.")


def bounce(c: sqlite3.Row, item: tuple, day: int) -> None:
    """A payment the club couldn't make. Missed loan payments add interest and a fee to the debt and hurt the
    credit score; after several in a row the bank calls the loan in (and takes pledged land)."""
    from world import estate
    adjust_credit(c, -40 if item[1] == "loan_payment" else -20)
    if not item[4] or item[4][0] != "loan":
        return
    l = game.run("SELECT * FROM loan WHERE id = ?", (item[4][1],))[0]
    interest = round(l["balance"] * l["rate"] / 10000 / 52)
    fee = round(l["payment"] * 0.01)
    game.run("UPDATE loan SET balance = balance + ?, missed = missed + 1 WHERE id = ?", (interest + fee, l["id"]))
    finance.diary(c["id"], c["week"], day, f"Missed payment on loan #{l['id']}: interest and a late fee were added.")
    if l["missed"] + 1 >= MISSED_BEFORE_DEFAULT:
        game.run("UPDATE club SET credit = 300 WHERE id = ?", (c["id"],))
        if l["security"]:
            estate.seize(c, l["security"], l["id"], day)
        else:
            finance.diary(c["id"], c["week"], day, f"Loan #{l['id']} is in default. Your credit score has collapsed.")


def adjust_credit(c: sqlite3.Row, delta: int) -> None:
    game.run("UPDATE club SET credit = MAX(300, MIN(850, credit + ?)) WHERE id = ?", (delta, c["id"]))


def end_of_week(c: sqlite3.Row, bounced: int) -> None:
    """Sunday: overdraft interest on a negative balance, and the credit score drifts up after a clean week."""
    c = game.club_by_id(c["id"])
    if c["balance"] < 0:
        rate = rates(c)["overdraft"]
        finance.post(c["id"], "interest_paid", -round(-c["balance"] * rate / 10000 / 52),
                     f"overdraft at {rate / 100:.2f}%", 7)
    if not bounced:
        adjust_credit(c, 2 if loans(c) else 1)


def balance_sheet(c: sqlite3.Row) -> dict:
    from world import estate
    savings = sum(d["principal"] for d in deposits(c) if d["kind"] == "savings")
    term = sum(d["principal"] for d in deposits(c) if d["kind"] == "term")
    from world import facilities
    land = sum(estate.value_of(c, p) for p in estate.holdings(c) if p["tenure"] == "own")
    buildings = facilities.buildings_value(c)
    from world import market
    shares = market.value(c, "club")
    debt = sum(l["balance"] for l in loans(c))
    assets = max(0, c["balance"]) + savings + term + land + buildings + shares
    liabilities = debt + c["owner_debt"] + max(0, -c["balance"])
    return {"cash": c["balance"], "savings": savings, "term": term, "land": land, "buildings": buildings, "shares": shares, "assets": assets,
            "loans": debt, "owner_debt": c["owner_debt"], "overdrawn": max(0, -c["balance"]),
            "liabilities": liabilities, "net": assets - liabilities}
