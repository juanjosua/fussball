"""The stock market: every nation has an exchange of generated listed companies.

Prices are a deterministic random walk from the seed: market moves (shared by the exchange), sector moves, each
company's own noise scaled by its volatility and beta, and rare shocks. Everyone in a world sees the same price
for the same week (each club at its own week, since clubs play at their own pace). Companies pay dividends every
13 weeks. The owner can trade with personal cash or with club cash; a broker charges a fee and buys pay stamp duty.
"""
import math
import sqlite3
import threading

from anyascii import anyascii

from world import finance, game, gen
from world.game import GameError

SECTORS = ["bank", "insurance", "telecom", "energy", "mining", "retail", "food", "beverages", "construction",
           "property", "technology", "healthcare", "transport", "media", "utilities", "automotive", "chemicals"]
BROKER_RATE, BROKER_MIN, STAMP_DUTY = 0.0025, 500, 0.001
DIVIDEND_EVERY = 13
HISTORY = 260  # weeks of trading before season 1, so charts have a past

_paths: dict = {}
_paths_lock = threading.Lock()


def listings(seed: str, nation: str) -> list[dict]:
    reg = gen.region(seed, nation)
    r = gen.rng(seed, nation, "listings")
    n = int(min(50, max(12, 10 + reg.wealth / 4 + math.log10(max(reg.population, 10)) * 2)))
    out, used = [], set()
    for i in range(n):
        with gen._fake_lock:
            f = gen._faker(reg.locale)
            f.seed_instance(r.getrandbits(32))
            name = f.company()
        name = name if reg.locale.split("_")[0] in gen.NATIVE_SCRIPT else anyascii(name)
        letters = "".join(ch for ch in anyascii(name).upper() if ch.isalpha()) or "XYZ"
        ticker = letters[:4]
        k = 1
        while ticker in used:  # make tickers unique
            ticker = (letters[:3] + str(k))[:5]
            k += 1
        used.add(ticker)
        price = r.lognormvariate(math.log(max(0.5, game.local_income(seed, nation) / 2000)), 1.0)  # F$, mostly 1-50
        out.append({"ticker": ticker, "name": name, "sector": r.choice(SECTORS),
                    "shares": int(r.lognormvariate(math.log(5e7), 1.2)), "ipo": round(price * 100),
                    "beta": r.uniform(0.6, 1.5), "vol": r.uniform(0.015, 0.06), "pe": r.uniform(6, 28),
                    "yield": max(0.0, r.gauss(0.03, 0.02)), "drift": r.gauss(0.0002, 0.0012)})
    return out


def listing(seed: str, nation: str, ticker: str) -> dict:
    for x in listings(seed, nation):
        if x["ticker"] == ticker:
            return x
    raise GameError("No such company on the exchange.")


def paths(seed: str, nation: str, week: int) -> dict:
    """Price history (cents) per ticker for weeks 0..week, extended and cached as needed."""
    key = (seed, nation)
    with _paths_lock:
        have = _paths.get(key)
        if have and len(next(iter(have.values()))) > week:
            return have
        rows = listings(seed, nation)
        out = have or {x["ticker"]: [x["ipo"]] for x in rows}
        start = len(out[rows[0]["ticker"]])
        for w in range(start, week + 1):
            m = gen.rng(seed, nation, w, "market")
            market = 0.0009 + m.gauss(0, 0.02) + (m.choice([-0.12, 0.08]) if m.random() < 0.01 else 0)
            sector = {s: m.gauss(0, 0.012) for s in SECTORS}
            for x in rows:
                cr = gen.rng(seed, nation, x["ticker"], w)
                ret = x["drift"] + x["beta"] * market + sector[x["sector"]] + cr.gauss(0, x["vol"])
                if cr.random() < 0.005:  # company news: a big win or a scandal
                    ret += cr.choice([-1, 1]) * cr.uniform(0.15, 0.4)
                out[x["ticker"]].append(max(1, round(out[x["ticker"]][-1] * math.exp(ret))))
        _paths[key] = out
        return out


def price(seed: str, nation: str, ticker: str, week: int) -> int:
    """Price at a club week (the path itself starts HISTORY weeks earlier)."""
    return paths(seed, nation, week + HISTORY)[ticker][week + HISTORY]


def board(c: sqlite3.Row) -> list[dict]:
    """The exchange today: prices, moves, valuation and the last year for a chart."""
    nation, week = finance.nation_of(c), c["week"] + HISTORY
    ph = paths(c["seed"], nation, week)
    out = []
    for x in listings(c["seed"], nation):
        p = ph[x["ticker"]]
        now, prev, year = p[week], p[max(0, week - 1)], p[max(0, week - 52)]
        out.append({**x, "price": now, "week_change": now / prev - 1, "year_change": now / year - 1,
                    "cap": now * x["shares"], "history": p[max(0, week - 52):week + 1],
                    "dividend": round(now * x["yield"] / 4)})
    return out


def index(c: sqlite3.Row) -> list[float]:
    """Market-cap weighted exchange index over the last year, 1000 when the exchange opened."""
    nation, week = finance.nation_of(c), c["week"] + HISTORY
    rows = listings(c["seed"], nation)
    ph = paths(c["seed"], nation, week)
    base = sum(x["ipo"] * x["shares"] for x in rows)
    return [1000 * sum(ph[x["ticker"]][w] * x["shares"] for x in rows) / base for w in range(max(0, week - 52), week + 1)]


def holdings(kind: str, owner: int) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM holding WHERE kind = ? AND owner = ? AND shares > 0 ORDER BY ticker", (kind, owner))


def portfolio(c: sqlite3.Row, kind: str) -> list[dict]:
    owner = c["id"] if kind == "club" else c["owner"]
    out = []
    for h in holdings(kind, owner):
        p = price(c["seed"], h["nation"], h["ticker"], c["week"])
        out.append({**dict(h), "price": p, "value": p * h["shares"], "gain": p * h["shares"] - h["cost"],
                    "name": listing(c["seed"], h["nation"], h["ticker"])["name"]})
    return out


def value(c: sqlite3.Row, kind: str) -> int:
    return sum(h["value"] for h in portfolio(c, kind))


def fees(amount: int, buying: bool) -> int:
    return max(BROKER_MIN, round(amount * BROKER_RATE)) + (round(amount * STAMP_DUTY) if buying else 0)


def person_log(person: int, week: int, kind: str, amount: int, memo: str) -> None:
    game.run("INSERT INTO person_ledger (person, week, kind, amount, memo) VALUES (?,?,?,?,?)", (person, week, kind, amount, memo))


def trade(c: sqlite3.Row, kind: str, ticker: str, shares: int, buying: bool) -> None:
    """Buy or sell shares for the club or for the owner personally."""
    if kind not in ("club", "person"):
        raise GameError("Trade for the club or for yourself.")
    if shares <= 0:
        raise GameError("Enter a number of shares.")
    with game.transaction():
        c = game.club_by_id(c["id"])
        nation = finance.nation_of(c)
        x = listing(c["seed"], nation, ticker)
        p = price(c["seed"], nation, ticker, c["week"])
        amount, fee = p * shares, fees(p * shares, buying)
        owner = c["id"] if kind == "club" else c["owner"]
        rows = game.run("SELECT * FROM holding WHERE kind = ? AND owner = ? AND nation = ? AND ticker = ?",
                        (kind, owner, nation, ticker))
        h = rows[0] if rows else None
        if buying:
            cash = c["balance"] if kind == "club" else game.run("SELECT cash FROM person WHERE id = ?", (owner,))[0][0]
            if amount + fee > cash:
                raise GameError("Not enough cash for that (price plus broker fee and stamp duty).")
            if h:
                game.run("UPDATE holding SET shares = shares + ?, cost = cost + ? WHERE id = ?", (shares, amount, h["id"]))
            else:
                game.run("INSERT INTO holding (kind, owner, nation, ticker, shares, cost) VALUES (?,?,?,?,?,?)",
                         (kind, owner, nation, ticker, shares, amount))
        else:
            if not h or h["shares"] < shares:
                raise GameError("You don't hold that many shares.")
            book = round(h["cost"] * shares / h["shares"])
            game.run("UPDATE holding SET shares = shares - ?, cost = cost - ? WHERE id = ?", (shares, book, h["id"]))
        memo = f"{'bought' if buying else 'sold'} {shares:,} {ticker} at {p / 100:,.2f}"
        game.run("INSERT INTO trade (kind, owner, week, nation, ticker, shares, price, fee) VALUES (?,?,?,?,?,?,?,?)",
                 (kind, owner, c["week"], nation, ticker, shares if buying else -shares, p, fee))
        if kind == "club":
            if buying:
                finance.post(c["id"], "investment_buy", -amount, memo)
            else:
                finance.post(c["id"], "investment_sell", book, memo + " (book cost)")
                finance.post(c["id"], "investment_gain", amount - book, f"{ticker}: sale price minus cost")
            finance.post(c["id"], "brokerage", -fee, f"{ticker} broker fee" + (" and stamp duty" if buying else ""))
        else:
            delta = -(amount + fee) if buying else amount - fee
            game.run("UPDATE person SET cash = cash + ? WHERE id = ?", (delta, owner))
            person_log(owner, c["week"], "shares", delta, memo + f", fees {fee / 100:,.2f}")


def items(c: sqlite3.Row, week: int) -> list[tuple]:
    """Quarterly dividends on the club's shares, paid on Fridays."""
    if week % DIVIDEND_EVERY:
        return []
    out = []
    for h in holdings("club", c["id"]):
        x = listing(c["seed"], h["nation"], h["ticker"])
        amount = round(price(c["seed"], h["nation"], h["ticker"], week) * x["yield"] / 4 * h["shares"])
        if amount:
            out.append((5, "dividends_received", amount, f"{h['shares']:,} {h['ticker']}", None))
    return out


def end_of_week(c: sqlite3.Row) -> None:
    """The owner's personal shares pay dividends into personal cash."""
    c = game.club_by_id(c["id"])
    if c["week"] % DIVIDEND_EVERY:
        return
    for h in holdings("person", c["owner"]):
        x = listing(c["seed"], h["nation"], h["ticker"])
        amount = round(price(c["seed"], h["nation"], h["ticker"], c["week"]) * x["yield"] / 4 * h["shares"])
        if amount:
            game.run("UPDATE person SET cash = cash + ? WHERE id = ?", (amount, c["owner"]))
            person_log(c["owner"], c["week"], "dividend", amount, f"{h['shares']:,} {h['ticker']}")


def trades(kind: str, owner: int, limit: int = 30) -> list[sqlite3.Row]:
    return game.run("SELECT * FROM trade WHERE kind = ? AND owner = ? ORDER BY id DESC LIMIT ?", (kind, owner, limit))


def spark(values: list, width: int = 120, height: int = 28) -> str:
    """SVG polyline points for a small price chart."""
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    step = width / (len(values) - 1)
    return " ".join(f"{i * step:.1f},{height - (v - lo) / span * (height - 2) - 1:.1f}" for i, v in enumerate(values))
