"""Accounts: sign up with a username and password, log in from any device, one club per account, admins.

A person is the account. Logging in creates a session (a random token in an HttpOnly cookie, stored server-side,
so logging out ends it). Passwords are hashed with scrypt and a per-user salt. Repeated wrong passwords lock the
username for 15 minutes.

Before accounts, a person was a browser cookie. Signing up in a browser that still has such a cookie claims that
person (and its club) for the new account. An admin can also hand a club to an account.

    python -m world.accounts admin <username>          # make an account an admin
    python -m world.accounts assign <club id> <username>  # give a club to an account
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import sys
import time

from world import game
from world.game import GameError

USERNAME = re.compile(r"^[a-z0-9_]{3,20}$")
MAX_FAILED, LOCK_SECONDS = 8, 15 * 60
SESSION_DAYS = 90


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt, digest = stored.split("$")
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
    return hmac.compare_digest(got.hex(), digest)


def clean_username(username: str) -> str:
    u = (username or "").strip().lower()
    if not USERNAME.match(u):
        raise GameError("Username: 3 to 20 letters, digits or underscores.")
    return u


def check_new_password(password: str) -> None:
    if len(password or "") < 8:
        raise GameError("Password: at least 8 characters.")
    if len(password) > 200:
        raise GameError("That password is too long.")


def by_username(username: str) -> sqlite3.Row | None:
    rows = game.run("SELECT * FROM person WHERE username = ?", (username.strip().lower(),))
    return rows[0] if rows else None


def new_session(person_id: int) -> str:
    tok = secrets.token_urlsafe(32)
    game.run("INSERT INTO session (token, person, created) VALUES (?,?,?)", (tok, person_id, time.time()))
    return tok


def person_for_session(tok: str | None) -> sqlite3.Row | None:
    if not tok:
        return None
    rows = game.run("""SELECT p.* FROM session s JOIN person p ON p.id = s.person
                       WHERE s.token = ? AND s.created > ?""", (tok, time.time() - SESSION_DAYS * 86400))
    return rows[0] if rows else None


def end_session(tok: str | None) -> None:
    if tok:
        game.run("DELETE FROM session WHERE token = ?", (tok,))


def signup(username: str, password: str, legacy_token: str | None = None) -> str:
    """Create an account (claiming the browser's pre-account person and club if there is one). Returns a session."""
    u = clean_username(username)
    check_new_password(password)
    if by_username(u):
        raise GameError("That username is taken.")
    pw = hash_password(password)
    legacy = game.person(legacy_token)
    with game.transaction():
        if legacy and not legacy["username"]:
            game.run("UPDATE person SET username = ?, pw = ? WHERE id = ?", (u, pw, legacy["id"]))
            pid = legacy["id"]
        else:
            game.run("INSERT INTO person (token, username, pw, name) VALUES (?,?,?,?)", (secrets.token_urlsafe(24), u, pw, u))
            pid = game.run("SELECT id FROM person WHERE username = ?", (u,))[0][0]
        return new_session(pid)


def login(username: str, password: str) -> str:
    """Check the password and return a new session; too many failures lock the username for a while."""
    p = by_username(username or "")
    if p and p["locked_until"] and p["locked_until"] > time.time():
        raise GameError("Too many wrong passwords: try again in a few minutes.")
    if not p or not check_password(password or "", p["pw"]):
        if p:
            failed = p["failed"] + 1
            game.run("UPDATE person SET failed = ?, locked_until = ? WHERE id = ?",
                     (0 if failed >= MAX_FAILED else failed, time.time() + LOCK_SECONDS if failed >= MAX_FAILED else None, p["id"]))
        raise GameError("Wrong username or password.")
    game.run("UPDATE person SET failed = 0, locked_until = NULL WHERE id = ?", (p["id"],))
    return new_session(p["id"])


def change_password(person: sqlite3.Row, old: str, new: str) -> None:
    if not check_password(old, person["pw"]):
        raise GameError("Your current password is wrong.")
    check_new_password(new)
    game.run("UPDATE person SET pw = ? WHERE id = ?", (hash_password(new), person["id"]))
    game.run("DELETE FROM session WHERE person = ?", (person["id"],))  # log out other devices


def set_password(username: str, new: str) -> None:
    """Admin: set a new password for an account (logs it out everywhere)."""
    p = by_username(username)
    if not p:
        raise GameError("No such account.")
    check_new_password(new)
    game.run("UPDATE person SET pw = ?, failed = 0, locked_until = NULL WHERE id = ?", (hash_password(new), p["id"]))
    game.run("DELETE FROM session WHERE person = ?", (p["id"],))


# ---- leaving a club ----

def to_ai(club_id: int) -> None:
    """A human club passes to the game: it plays on as an AI club (its league place and players stay)."""
    from world import tactics
    k = game.club_by_id(club_id)
    game.run("UPDATE tenure SET end = ? WHERE club = ? AND end IS NULL", (k["week"], club_id))
    game.run("UPDATE club SET owner = NULL, manager = NULL, ai = 1, ready = 0 WHERE id = ?", (club_id,))
    game.run("UPDATE sponsor_deal SET ended = ? WHERE club = ? AND ended IS NULL", (k["week"], club_id))
    game.run("DELETE FROM sponsor_offer WHERE club = ? AND status = 'open'", (club_id,))
    tactics.pick_best(game.club_by_id(club_id), tactics.active(game.club_by_id(club_id))["id"])


GOODWILL_WEEKS = 52  # a season in charge before the club's goodwill is fully yours to sell


def sale_value(c: sqlite3.Row) -> int:
    """What an investor pays: the club's net worth, plus goodwill (members' fees and reputation), plus settling
    what the club owes its owner. Never below zero. Goodwill is something an owner builds: it counts in full only
    after a season in charge, so founding a club and selling it straight away makes no money."""
    from world import bank, finance
    sheet = bank.balance_sheet(c)
    goodwill = c["members"] * c["member_fee"] + round(c["reputation"] * finance.week_income(c) * 4)
    start = game.run("SELECT MIN(start) FROM tenure WHERE club = ? AND person = ? AND end IS NULL", (c["id"], c["owner"]))[0][0]
    built = min(1.0, max(0, c["week"] - (start if start is not None else c["week"])) / GOODWILL_WEEKS)
    return max(0, sheet["net"] + round(goodwill * built)) + c["owner_debt"]


# a club with any of these never got going: no money moved, nobody signed, no league or match
STARTED = ["ledger", "signed", "staff", "league_club", "qualifier_entry", "property", "deposit", "loan", "season_result"]


def untouched(club_id: int) -> bool:
    if any(game.run(f"SELECT 1 FROM {t} WHERE club = ? LIMIT 1", (club_id,)) for t in STARTED):
        return False
    return not game.run("""SELECT 1 FROM match WHERE home = ? OR away = ? UNION SELECT 1 FROM fixture WHERE home = ? OR away = ?
                           UNION SELECT 1 FROM friendly WHERE home = ? OR away = ? LIMIT 1""", (club_id,) * 6)


def delete_club(club_id: int) -> None:
    """Remove a club that never did anything, with every row that mentions it."""
    for (t,) in game.run("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for col in [r[1] for r in game.run(f"PRAGMA table_info({t})")]:
            if col in ("club", "home", "away", "buyer", "seller", "winner", "parent"):
                game.run(f"DELETE FROM {t} WHERE {col} = ?", (club_id,))
    game.run("DELETE FROM club WHERE id = ?", (club_id,))


def sell(person: sqlite3.Row) -> int:
    """Sell the club to an investor: the money goes to the owner, the club plays on run by the game. A club that
    never got going (see untouched) isn't worth anything to anyone: it is wound up instead and nobody is paid."""
    from world import market
    c = game.club(person["token"])
    if not c or c["owner"] != person["id"]:
        raise GameError("You don't own a club.")
    if untouched(c["id"]):
        with game.transaction():
            delete_club(c["id"])
        return 0
    price = sale_value(c)
    with game.transaction():
        game.run("UPDATE person SET cash = cash + ? WHERE id = ?", (price, person["id"]))
        market.person_log(person["id"], c["week"], "club", price, f"sold {c['name']}")
        to_ai(c["id"])
    return price


def fresh_start(person: sqlite3.Row) -> None:
    """Walk away from everything: the club passes to the game, personal cash and shares are gone, and the next club
    starts like anyone's first."""
    c = game.club(person["token"])
    with game.transaction():
        if c:
            to_ai(c["id"])
        game.run("UPDATE person SET cash = 0, had_club = 0 WHERE id = ?", (person["id"],))
        game.run("DELETE FROM holding WHERE kind = 'person' AND owner = ?", (person["id"],))


# ---- admin ----

def admin_overview() -> dict:
    accounts = game.run("""SELECT p.id, p.username, p.is_admin, p.cash, p.created, c.id AS club_id, c.name AS club, c.seed,
                           c.week, c.balance, c.ready, (SELECT MAX(created) FROM session s WHERE s.person = p.id) AS last_login
                           FROM person p LEFT JOIN club c ON c.owner = p.id AND c.ai = 0
                           ORDER BY p.username IS NULL, p.username""")
    worlds = game.run("SELECT * FROM world ORDER BY seed")
    unclaimed = game.run("""SELECT c.* FROM club c JOIN person p ON p.id = c.owner WHERE c.ai = 0 AND p.username IS NULL""")
    return {"accounts": accounts, "worlds": worlds, "unclaimed": unclaimed}


def assign(club_id: int, username: str) -> None:
    """Admin: give a human club to an account (its previous owner, if any, loses it)."""
    p = by_username(username)
    if not p:
        raise GameError("No such account.")
    if game.club(p["token"]):
        raise GameError("That account already has a club.")
    rows = game.run("SELECT * FROM club WHERE id = ?", (club_id,))
    if not rows:
        raise GameError("No such club.")
    game.run("UPDATE tenure SET end = ? WHERE club = ? AND end IS NULL", (rows[0]["week"], club_id))
    game.run("UPDATE club SET owner = ?, manager = ?, ai = 0, dormant = 0 WHERE id = ?", (p["id"], p["id"], club_id))
    game.run("INSERT INTO tenure (person, club, start, how) VALUES (?,?,?, 'appointed')", (p["id"], club_id, rows[0]["week"]))
    game.run("UPDATE person SET had_club = 1 WHERE id = ?", (p["id"],))


def make_admin(username: str, on: bool = True) -> None:
    p = by_username(username)
    if not p:
        raise GameError("No such account.")
    game.run("UPDATE person SET is_admin = ? WHERE id = ?", (int(on), p["id"]))


def main() -> None:
    cmd = sys.argv[1:]
    if len(cmd) == 2 and cmd[0] == "admin":
        make_admin(cmd[1])
        print(f"{cmd[1]} is an admin")
    elif len(cmd) == 3 and cmd[0] == "assign":
        assign(int(cmd[1]), cmd[2])
        print(f"club {cmd[1]} now belongs to {cmd[2]}")
    elif len(cmd) == 2 and cmd[0] == "ai":
        to_ai(int(cmd[1]))
        print(f"club {cmd[1]} is now run by the game")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
