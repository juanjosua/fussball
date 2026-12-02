"""Transfers and loans between clubs: valuations, bids, counter-offers, release clauses, personal terms, the move
itself, and loans (a player spends some weeks at another club, which pays part of his wage).

Transfer windows: pre-season (weeks 1-6) and mid-season (weeks 22-26). Outside them bids can't be made or completed.

- A manager bids a fee for a scouted player at another club. An AI club answers at once: it accepts at or above
  its asking price (higher for its best players, lower for players it has transfer-listed, much higher if its squad
  is thin), counters with its asking price if the bid is within reach, or rejects. A human club decides itself
  (accept, reject or name an asking price) before the bid expires at the end of the week. A bid that meets the
  player's release clause is accepted automatically.
- Once the clubs agree, the buying manager offers the player personal terms (the usual contract talks; a player
  dropping to a smaller club wants more). If he signs, the fee moves: out of the buyer's cash (counted against the
  owner's transfer budget for the season) and into the selling club's (AI clubs have no books).
- AI clubs shop in their city in the windows: players clearly better than their own, or transfer-listed ones, at human
  clubs (which accept or reject) and at other AI clubs (settled at once at the seller's asking price, if the buyer
  thinks it's worth it). The player goes along.
"""
import sqlite3

from world import facilities, finance, game, gen, players
from world.game import GameError, round5

WINDOWS = (range(1, 7), range(22, 27))
TIER_VALUE = {"district": 1, "city": 2, "province": 4, "nation": 10, "continent": 25, "world": 60}
BID_WEEKS = 1


def window_open(week: int) -> bool:
    return any(finance.week_of_season(week) in w for w in WINDOWS)


def club_tier(c: sqlite3.Row) -> str:
    from world import league
    lg = league.club_league(c)
    return lg["tier"] if lg else "district"


def value(seed: str, pid: str) -> int:
    """Market value in cents: ability (steeply), youth with room to grow, contract left, and the level he plays at."""
    p = players.true_player(seed, pid)
    k = game.signed_by(seed, pid)
    week_income = game.local_income(seed, p["district"]) / 52 * 100
    base = week_income * 6 * max(0.0, (p["overall"] - 25) / 10) ** 2.2
    age = p["age"]
    base *= 1.4 if age <= 21 else 1.2 if age <= 24 else 1.0 if age <= 28 else 0.7 if age <= 31 else 0.4
    base *= 1 + max(0, p["potential"] - p["overall"]) / 40
    if k:
        holder = game.club_by_id(k["club"])
        base *= TIER_VALUE[club_tier(holder)]
        left = k["end_week"] - holder["week"]
        base *= 0.4 if left <= 13 else 0.7 if left <= 26 else 1.0
        base *= {"amateur": 0.15, "semi-pro": 0.5}.get(k["type"], 1.0)  # amateurs move for little more than compensation
    return round5(base)


def asking(seller: sqlite3.Row, pid: str) -> int:
    """What an AI club wants for a player."""
    v = value(seller["seed"], pid)
    k = game.signed_by(seller["seed"], pid)
    squad = game.run("SELECT player FROM signed WHERE club = ?", (seller["id"],))
    best = sorted((players.true_player(seller["seed"], s["player"])["overall"] for s in squad), reverse=True)
    p = players.true_player(seller["seed"], pid)
    mult = 1.3 if len(best) >= 11 and p["overall"] >= best[10] else 1.0
    if k and k["listed"]:
        mult *= 0.85
    if len(squad) <= 16:
        mult *= 1.5
    return max(500, round5(v * mult))


def spent(c: sqlite3.Row) -> int:
    season_start = (finance.season_of(c["week"]) - 1) * finance.SEASON_WEEKS + 1
    return -finance.totals(c, season_start, c["week"]).get("transfer_fees", 0)


def open_bid(buyer_id: int, pid: str) -> sqlite3.Row | None:
    rows = game.run("""SELECT * FROM transfer_bid WHERE buyer = ? AND player = ? AND status IN ('open', 'countered', 'accepted')
                       ORDER BY id DESC LIMIT 1""", (buyer_id, pid))
    return rows[0] if rows else None


def bid(buyer: sqlite3.Row, pid: str, fee: int) -> sqlite3.Row:
    """A human club bids. Returns the bid row (an AI seller has already answered)."""
    seed = buyer["seed"]
    k = game.signed_by(seed, pid)
    if not window_open(buyer["week"]):
        raise GameError("The transfer window is closed (open in weeks 1-6 and 22-26 of the season).")
    if not k:
        raise GameError("He has no club: offer him a contract instead.")
    if on_loan(seed, pid):
        raise GameError("He is on loan: bid when he is back at his club.")
    if k["club"] == buyer["id"]:
        raise GameError("He's already your player.")
    if not game.looks_at(buyer, pid):
        raise GameError("Your scouts haven't found this player yet.")
    if fee <= 0:
        raise GameError("Enter a fee above zero.")
    if fee > buyer["transfer_budget"] - spent(buyer):
        raise GameError("That's more than is left of the owner's transfer budget this season.")
    if fee > buyer["balance"] + buyer["overdraft"]:
        raise GameError("The club doesn't have the money for that fee.")
    seller = game.club_by_id(k["club"])
    prev = game.run("""SELECT asking FROM transfer_bid WHERE buyer = ? AND player = ? AND status = 'countered'
                       ORDER BY id DESC LIMIT 1""", (buyer["id"], pid))
    their_price = prev[0][0] if prev else None  # a human seller's own asking price
    game.run("UPDATE transfer_bid SET status = 'withdrawn' WHERE buyer = ? AND player = ? AND status IN ('open', 'countered')",
             (buyer["id"], pid))
    game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires) VALUES (?,?,?,?,?, 'open', ?, ?)""",
             (seed, pid, buyer["id"], seller["id"], fee, buyer["week"], buyer["week"] + BID_WEEKS))
    b = game.run("SELECT * FROM transfer_bid WHERE id = last_insert_rowid()")[0]
    name = players.true_player(seed, pid)["name"]
    if k["release_clause"] and fee >= k["release_clause"]:
        decide(b, "accepted", note="release clause met")
    elif seller["ai"]:
        ask = asking(seller, pid)
        if fee >= ask:
            decide(b, "accepted")
        elif fee >= ask * 0.7:
            decide(b, "countered", ask)
        else:
            decide(b, "rejected")
    else:
        if their_price and fee >= their_price:  # meets the price they named
            decide(b, "accepted")
        else:
            finance.alert(seller["id"], seller["week"], 1, f"{buyer['name']} bid {fee / 100:,.0f} for {name}.", "/club/team/transfers")
    return game.run("SELECT * FROM transfer_bid WHERE id = ?", (b["id"],))[0]


def decide(b: sqlite3.Row, status: str, ask: int | None = None, note: str = "") -> None:
    game.run("UPDATE transfer_bid SET status = ?, asking = ? WHERE id = ?", (status, ask, b["id"]))
    buyer = game.club_by_id(b["buyer"])
    name = players.true_player(b["seed"], b["player"])["name"]
    if not buyer["ai"]:
        text = {"accepted": f"{name}: the clubs agree a fee of {b['fee'] / 100:,.0f}" + (f" ({note})" if note else "")
                + ". Now agree personal terms with him.",
                "countered": f"{name}: the selling club wants {(ask or 0) / 100:,.0f}.",
                "rejected": f"{name}: the selling club rejected the bid."}.get(status)
        if text:
            finance.alert(buyer["id"], buyer["week"], 1, text, f"/w/{b['seed']}/p/{b['player']}")
    elif status == "accepted":  # an AI buyer: the player goes along at once
        complete(b, None)


def respond(seller: sqlite3.Row, bid_id: int, action: str, ask: int | None = None) -> None:
    """A human selling club answers a bid."""
    rows = game.run("SELECT * FROM transfer_bid WHERE id = ? AND seller = ? AND status = 'open'", (bid_id, seller["id"]))
    if not rows:
        raise GameError("That bid is no longer open.")
    b = rows[0]
    if action == "accept":
        if not window_open(seller["week"]):
            raise GameError("The transfer window is closed.")
        if b["kind"] == "loan":
            complete_loan(b)
            return
        decide(b, "accepted")
    elif action == "reject":
        decide(b, "rejected")
    elif action == "counter":
        if not ask or ask <= b["fee"]:
            raise GameError("Name an asking price above the bid.")
        decide(b, "countered", ask)
        buyer = game.club_by_id(b["buyer"])
        if buyer["ai"]:
            finance.alert(seller["id"], seller["week"], 1, f"{buyer['name']} are thinking about your asking price of {ask / 100:,.0f} "
                                                           f"for {players.base(b['seed'], b['player'])['name']}: they'll answer at the end of the week.",
                          "/club/team/transfers")
    else:
        raise GameError("Accept, reject or counter.")


def personal_terms(buyer: sqlite3.Row, pid: str, t: dict) -> bool:
    """After the clubs agree: the buyer's contract offer to the player. True if he signs and the move happens."""
    b = open_bid(buyer["id"], pid)
    if not b or b["status"] != "accepted":
        raise GameError("Agree a fee with his club first.")
    if not window_open(buyer["week"]):
        raise GameError("The transfer window is closed.")
    if b["fee"] > buyer["balance"] + buyer["overdraft"]:
        raise GameError("The club can't pay the fee any more.")
    with game.transaction():
        ok = players.offer(buyer, pid, t, transfer_from=b["seller"])
        if ok:
            complete(b, buyer)
    return ok


def complete(b: sqlite3.Row, buyer: sqlite3.Row | None) -> None:
    """Move the player and the money. A human buyer's contract is already signed (players.offer); an AI buyer gives
    him a standard contract for its level."""
    from world import ai, tactics
    seed, pid = b["seed"], b["player"]
    seller = game.club_by_id(b["seller"])
    buyer_club = game.club_by_id(b["buyer"])
    name = players.true_player(seed, pid)["name"]
    with game.transaction():
        if buyer_club["ai"]:
            game.run("DELETE FROM signed WHERE seed = ? AND player = ?", (seed, pid))
            ai.sign(buyer_club, players.true_player(seed, pid), buyer_club["week"])
        else:
            finance.post(buyer_club["id"], "transfer_fees", -b["fee"], f"{name} from {seller['name']}")
        if not seller["ai"]:
            finance.post(seller["id"], "transfer_income", b["fee"], f"{name} to {buyer_club['name']}")
            finance.alert(seller["id"], seller["week"], 1, f"{name} has joined {buyer_club['name']} for {b['fee'] / 100:,.0f}.", "/club/team/transfers")
        tactics.drop_player(seller, pid)
        game.run("UPDATE transfer_bid SET status = 'completed' WHERE id = ?", (b["id"],))
        game.run("UPDATE transfer_bid SET status = 'withdrawn' WHERE player = ? AND seed = ? AND status IN ('open', 'countered', 'accepted') AND id != ?",
                 (pid, seed, b["id"]))
    if not buyer_club["ai"]:
        finance.alert(buyer_club["id"], buyer_club["week"], 1, f"{name} has signed from {seller['name']}.", f"/w/{seed}/p/{pid}")


def set_listed(c: sqlite3.Row, pid: str, on: bool) -> None:
    k = game.signed_by(c["seed"], pid)
    if not k or k["club"] != c["id"]:
        raise GameError("He isn't your player.")
    game.run("UPDATE signed SET listed = ? WHERE seed = ? AND player = ?", (int(on), c["seed"], pid))


def incoming(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("""SELECT b.*, k.name AS buyer_name FROM transfer_bid b JOIN club k ON k.id = b.buyer
                       WHERE b.seller = ? AND b.status = 'open' ORDER BY b.id DESC""", (c["id"],))


def outgoing(c: sqlite3.Row) -> list[sqlite3.Row]:
    return game.run("""SELECT b.*, k.name AS seller_name FROM transfer_bid b JOIN club k ON k.id = b.seller
                       WHERE b.buyer = ? ORDER BY b.id DESC LIMIT 30""", (c["id"],))


# ---- the week ----

def ai_bids(seed: str, week: int) -> None:
    """In the windows, AI clubs go shopping in their city: for players clearly better than their own (or listed ones)
    at human clubs, and at other AI clubs. A human club decides on its bid; an AI seller answers at once (accepting
    at its asking price, or the buyer meets a counter if it isn't far above the player's value) and the move happens."""
    from world import ai
    if not window_open(week):
        return
    clubs = game.run("SELECT * FROM club WHERE seed = ? AND dormant = 0 AND (ai = 1 OR owner IS NOT NULL)", (seed,))
    active_ai = {k["id"] for k in ai.active_clubs(seed, week)}
    for k in ai.active_clubs(seed, week):
        r = gen.rng(seed, "ai-bid", k["id"], week)
        if r.random() > 0.2:
            continue
        mine = ai.squad(game.club_by_id(k["id"]))
        if not mine:
            continue
        weakest = {pos: min((p["overall"] for p in mine if p["position"] == pos), default=0) for pos in ai.NEEDS}
        city = gen.region(seed, k["district"]).parent_id
        options = []
        for h in clubs:
            if h["id"] == k["id"] or gen.region(seed, h["district"]).parent_id != city:
                continue
            if h["ai"] and h["id"] not in active_ai:
                continue
            sellers_squad = game.run("SELECT * FROM signed WHERE club = ?", (h["id"],))
            if h["ai"] and len(sellers_squad) <= 16:
                continue  # an AI club won't sell from a thin squad
            just_bought = {r["player"] for r in game.run(
                "SELECT player FROM transfer_bid WHERE buyer = ? AND status = 'completed' AND week > ?", (h["id"], week - 13))}
            for sg in sellers_squad:
                if on_loan(seed, sg["player"]):
                    continue  # a borrowed player isn't theirs to sell
                if h["ai"] and sg["player"] in just_bought:
                    continue  # an AI club doesn't sell a player it has only just bought
                p = players.true_player(seed, sg["player"])
                if p.get("injury_weeks") or open_bid(k["id"], p["id"]):
                    continue
                if sg["listed"] or p["overall"] >= weakest.get(p["position"], 0) + 8:
                    options.append((p, sg, h))
        if not options:
            continue
        p, sg, h = max(options, key=lambda x: x[0]["overall"] + (10 if x[1]["listed"] else 0))
        v = value(seed, p["id"])
        fee = max(500, round5(v * r.uniform(0.8, 1.1) * (0.9 if sg["listed"] else 1.0)))
        if not h["ai"]:
            game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires) VALUES (?,?,?,?,?, 'open', ?, ?)""",
                     (seed, p["id"], k["id"], h["id"], fee, week, week + BID_WEEKS))
            finance.alert(h["id"], week, 7, f"{k['name']} bid {fee / 100:,.0f} for {p['name']}.", "/club/team/transfers")
            continue
        ask = asking(h, p["id"])  # AI to AI: settled on the spot
        if fee < ask:
            if ask > v * 1.4 or fee < ask * 0.7:  # a key player's 30% premium is fine; a thin squad's 50% isn't
                continue  # too dear, or too far apart: no deal
            fee = ask
        game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires) VALUES (?,?,?,?,?, 'accepted', ?, ?)""",
                 (seed, p["id"], k["id"], h["id"], fee, week, week))
        complete(game.run("SELECT * FROM transfer_bid WHERE id = last_insert_rowid()")[0], None)


RAISE_ONCE = 1  # an AI buyer comes back with a better offer once; after that it's take it or leave it


def ai_answer_counters(seed: str, week: int) -> None:
    """AI buyers answer the asking prices human clubs put to them: pay it if it's fair for the player, come back once
    with an offer halfway, or walk away. The selling club hears either way."""
    for b in game.run("""SELECT b.* FROM transfer_bid b JOIN club k ON k.id = b.buyer
                         WHERE b.seed = ? AND b.status = 'countered' AND k.ai = 1""", (seed,)):
        seller, buyer = game.club_by_id(b["seller"]), game.club_by_id(b["buyer"])
        name, v, ask = players.base(seed, b["player"])["name"], max(500, value(seed, b["player"])), b["asking"] or 0
        link = "/club/team/transfers"
        if ask <= v * 1.25:
            game.run("UPDATE transfer_bid SET fee = ?, status = 'accepted' WHERE id = ?", (ask, b["id"]))
            finance.alert(seller["id"], week, 7, f"{buyer['name']} agreed to pay your {ask / 100:,.0f} for {name}.", link)
            complete(game.run("SELECT * FROM transfer_bid WHERE id = ?", (b["id"],))[0], None)
        elif ask <= v * 1.6 and b["rounds"] < RAISE_ONCE:
            fee = round5((b["fee"] + ask) / 2)
            game.run("UPDATE transfer_bid SET fee = ?, asking = NULL, status = 'open', rounds = rounds + 1, expires = ? WHERE id = ?",
                     (fee, week + 1 + BID_WEEKS, b["id"]))
            finance.alert(seller["id"], week, 7, f"{buyer['name']} came back with {fee / 100:,.0f} for {name} (you asked {ask / 100:,.0f}). "
                                                 "Accept, reject or ask again.", link)
        else:
            game.run("UPDATE transfer_bid SET status = 'withdrawn' WHERE id = ?", (b["id"],))
            finance.alert(seller["id"], week, 7, f"{buyer['name']} walked away from {name}: {ask / 100:,.0f} was too much for them.", link)


def end_of_week(seed: str, week: int) -> None:
    """AI buyers answer asking prices; bids run out (both sides hear); agreed fees lapse when the window closes;
    loans that are over go home."""
    end_loans(seed, week)
    ai_answer_counters(seed, week)
    for b in game.run("""SELECT * FROM transfer_bid WHERE seed = ? AND status IN ('open', 'countered') AND expires <= ?""", (seed, week)):
        name = players.base(seed, b["player"])["name"]
        seller, buyer = game.club_by_id(b["seller"]), game.club_by_id(b["buyer"])
        what = "loan request" if b["kind"] == "loan" else "bid"
        if not seller["ai"] and b["status"] == "open":
            finance.alert(seller["id"], week, 7, f"{buyer['name']}'s {what} for {name} lapsed: it wasn't answered in time.", "/club/team/transfers")
        if not buyer["ai"]:
            finance.alert(buyer["id"], week, 7, f"Your {what} for {name} lapsed" + (" (the asking price wasn't met)." if b["status"] == "countered"
                                                                                  else ": no answer in time."), "/club/team/transfers")
    game.run("UPDATE transfer_bid SET status = 'expired' WHERE seed = ? AND status IN ('open', 'countered') AND expires <= ?",
             (seed, week))
    if not window_open(week + 1):
        game.run("UPDATE transfer_bid SET status = 'expired' WHERE seed = ? AND status = 'accepted'", (seed,))


def transfer_list(seed: str, position: str | None = None) -> list[dict]:
    """Every listed player in the world (public: name, position, foot, age, club and a guide price)."""
    out = []
    for s in game.run("""SELECT s.*, c.name AS club_name FROM signed s JOIN club c ON c.id = s.club
                         WHERE s.seed = ? AND s.listed = 1 AND c.dormant = 0""", (seed,)):
        p = players.true_player(seed, s["player"])
        if position and p["position"] != position:
            continue
        out.append({"id": p["id"], "name": p["name"], "position": p["position"], "foot": p["foot"], "age": p["age"], "club": s["club"],
                    "club_name": s["club_name"], "district": p["district"], "value": value(seed, p["id"])})
    return sorted(out, key=lambda x: -x["value"])


# ---- loans ----

LOAN_WEEKS = [13, 26, 52]


def on_loan(seed: str, pid: str) -> sqlite3.Row | None:
    rows = game.run("""SELECT l.*, p.name AS parent_name, b.name AS borrower_name FROM player_loan l JOIN club p ON p.id = l.parent
                       JOIN club b ON b.id = l.borrower WHERE l.seed = ? AND l.player = ? AND l.active = 1""", (seed, pid))
    return rows[0] if rows else None


def season_end_week(week: int) -> int:
    return finance.season_of(week) * finance.SEASON_WEEKS


def ask_loan(borrower: sqlite3.Row, pid: str, weeks: int, fee: int, share: int) -> sqlite3.Row:
    """Ask a club to lend you a player: for some weeks (never past the season's end), a loan fee, and the share of
    his wage you'll pay. An AI club answers at once (it lends fringe players from a deep squad if you pay at least
    half his wage); a human club decides itself."""
    seed = borrower["seed"]
    k = game.signed_by(seed, pid)
    if not window_open(borrower["week"]):
        raise GameError("Loans are agreed in the transfer windows (weeks 1-6 and 22-26).")
    if not k or k["club"] == borrower["id"]:
        raise GameError("Pick a player at another club.")
    if on_loan(seed, pid):
        raise GameError("He is already out on loan.")
    if not game.looks_at(borrower, pid):
        raise GameError("Your scouts haven't found this player yet.")
    if weeks not in LOAN_WEEKS or not 0 <= share <= 100 or fee < 0:
        raise GameError("Pick a length, a fee and a wage share (0-100%).")
    if game.wage_bill(borrower) + k["wage"] * share // 100 > borrower["wage_budget"]:
        raise GameError("His wages would break the weekly wage budget the owner set.")
    if fee > borrower["balance"] + borrower["overdraft"]:
        raise GameError("The club can't pay that loan fee.")
    parent = game.club_by_id(k["club"])
    game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires, kind, loan_weeks, share)
                VALUES (?,?,?,?,?, 'open', ?, ?, 'loan', ?, ?)""",
             (seed, pid, borrower["id"], parent["id"], fee, borrower["week"], borrower["week"] + BID_WEEKS, weeks, share))
    b = game.run("SELECT * FROM transfer_bid WHERE id = last_insert_rowid()")[0]
    if parent["ai"]:
        squad = sorted((players.true_player(seed, x["player"])["overall"]
                        for x in game.run("SELECT player FROM signed WHERE club = ?", (parent["id"],))), reverse=True)
        p = players.true_player(seed, pid)
        fringe = len(squad) >= 17 and p["overall"] < squad[10]
        if fringe and share >= 50 and fee >= value(seed, pid) * 0.03:
            complete_loan(b)
        else:
            game.run("UPDATE transfer_bid SET status = 'rejected' WHERE id = ?", (b["id"],))
    else:
        finance.alert(parent["id"], parent["week"], 1, f"{borrower['name']} would like {players.base(seed, pid)['name']} on loan "
                                                       f"for {weeks} weeks.", "/club/team/transfers")
    return game.run("SELECT * FROM transfer_bid WHERE id = ?", (b["id"],))[0]


def lend_out(parent: sqlite3.Row, pid: str, borrower_id: int, weeks: int) -> bool:
    """Offer one of your players on loan to an AI club in your city (it pays his full wage, no fee). It takes him if
    he would be better than its weakest player in his position."""
    from world import ai
    seed = parent["seed"]
    k = game.signed_by(seed, pid)
    if not k or k["club"] != parent["id"] or on_loan(seed, pid):
        raise GameError("He isn't your player to lend.")
    if not window_open(parent["week"]):
        raise GameError("Loans are agreed in the transfer windows (weeks 1-6 and 22-26).")
    if weeks not in LOAN_WEEKS:
        raise GameError("Pick a length.")
    rows = game.run("SELECT * FROM club WHERE id = ? AND seed = ? AND ai = 1 AND dormant = 0", (borrower_id, seed))
    if not rows:
        raise GameError("Pick a club run by the game.")
    borrower = rows[0]
    p = players.true_player(seed, pid)
    theirs = [q["overall"] for q in ai.squad(borrower) if q["position"] == p["position"]]
    status = "rejected" if theirs and p["overall"] <= min(theirs) else "open"
    game.run("""INSERT INTO transfer_bid (seed, player, buyer, seller, fee, status, week, expires, kind, loan_weeks, share)
                VALUES (?,?,?,?,0,?,?,?,'loan',?,100)""", (seed, pid, borrower["id"], parent["id"], status, parent["week"], parent["week"], weeks))
    if status == "rejected":
        return False
    complete_loan(game.run("SELECT * FROM transfer_bid WHERE id = last_insert_rowid()")[0])
    return True


def complete_loan(b: sqlite3.Row) -> None:
    from world import tactics
    seed, pid = b["seed"], b["player"]
    parent, borrower = game.club_by_id(b["seller"]), game.club_by_id(b["buyer"])
    k = game.signed_by(seed, pid)
    until = min(parent["week"] + b["loan_weeks"], season_end_week(parent["week"]))
    name = players.base(seed, pid)["name"]
    with game.transaction():
        game.run("""INSERT INTO player_loan (seed, player, parent, borrower, start, until, wage, share, fee) VALUES (?,?,?,?,?,?,?,?,?)""",
                 (seed, pid, parent["id"], borrower["id"], parent["week"], until, k["wage"], b["share"], b["fee"]))
        game.run("UPDATE signed SET club = ?, wage = ?, listed = 0 WHERE seed = ? AND player = ?",
                 (borrower["id"], k["wage"] * b["share"] // 100, seed, pid))
        tactics.drop_player(parent, pid)
        game.run("UPDATE transfer_bid SET status = 'completed' WHERE id = ?", (b["id"],))
        if b["fee"] and not borrower["ai"]:
            finance.post(borrower["id"], "transfer_fees", -b["fee"], f"loan fee for {name}")
        if b["fee"] and not parent["ai"]:
            finance.post(parent["id"], "transfer_income", b["fee"], f"loan fee for {name}")
    for club, text in ((borrower, f"{name} joins on loan from {parent['name']} until {finance.when(until, 7)[:-4]}."),
                       (parent, f"{name} goes on loan to {borrower['name']} until {finance.when(until, 7)[:-4]}.")):
        if not club["ai"]:
            finance.alert(club["id"], club["week"], 1, text, f"/w/{seed}/p/{pid}")
    if borrower["ai"]:
        tactics.pick_best(borrower, tactics.active(borrower)["id"])


def end_loans(seed: str, week: int) -> None:
    """Loans that run out go home: back to the parent club on his old wage."""
    from world import tactics
    for l in game.run("SELECT * FROM player_loan WHERE seed = ? AND active = 1 AND until <= ?", (seed, week + 1)):
        name = players.base(seed, l["player"])["name"]
        with game.transaction():
            if game.signed_by(seed, l["player"]):
                game.run("UPDATE signed SET club = ?, wage = ? WHERE seed = ? AND player = ?", (l["parent"], l["wage"], seed, l["player"]))
            game.run("UPDATE player_loan SET active = 0 WHERE id = ?", (l["id"],))
            tactics.drop_player(game.club_by_id(l["borrower"]), l["player"])
        for cid, text in ((l["parent"], f"{name} is back from his loan."), (l["borrower"], f"{name}'s loan is over: he returns to his club.")):
            if not game.club_by_id(cid)["ai"]:
                finance.alert(cid, week, 7, text, f"/w/{seed}/p/{l['player']}")


def parent_wages(c: sqlite3.Row) -> int:
    """What a club still pays towards the wages of players it has out on loan."""
    return sum(l["wage"] - l["wage"] * l["share"] // 100
               for l in game.run("SELECT * FROM player_loan WHERE parent = ? AND active = 1", (c["id"],)))
