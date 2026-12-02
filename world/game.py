"""Saved game state: people, their clubs, scouting and signings.

Lives in its own writable SQLite file (data/game.db, or env FUSSBALL_GAME_DB); the world itself stays
read-only and generated. A person is tied to a browser by a random token in a cookie (no accounts yet).
Every club has an owner and a manager (both the founder for now). Money is stored in cents.
"""
import os
import secrets
import sqlite3
import threading
from pathlib import Path

from world import gen

GAME_DB = Path(os.environ.get("FUSSBALL_GAME_DB", gen.ROOT / "data" / "game.db"))
SCOUT_DAYS = 5          # the manager's working days a week (scouting, interviews); column club.scout_days
FOUND_PER_VISIT = 10    # footballers a scout finds in one day in a district
MAX_LOOKS = 4           # after this many looks the estimate stops narrowing
SQUAD_MAX = 25
CURRENCY = "F$"
SCHEMA = """
CREATE TABLE IF NOT EXISTS club (id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, seed TEXT NOT NULL,
    district TEXT NOT NULL, name TEXT NOT NULL, week INTEGER NOT NULL DEFAULT 1,
    scout_days INTEGER NOT NULL DEFAULT 3, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS seen (club INTEGER NOT NULL, player TEXT NOT NULL, district TEXT NOT NULL,
    looks INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (club, player));
CREATE INDEX IF NOT EXISTS seen_district ON seen(club, district);
CREATE TABLE IF NOT EXISTS signed (seed TEXT NOT NULL, player TEXT NOT NULL, club INTEGER NOT NULL,
    wage INTEGER NOT NULL, since INTEGER NOT NULL, PRIMARY KEY (seed, player));
CREATE TABLE IF NOT EXISTS refused (club INTEGER NOT NULL, player TEXT NOT NULL, week INTEGER NOT NULL,
    PRIMARY KEY (club, player));
"""
# schema changes after the first release, applied in order; PRAGMA user_version counts how many have run
MIGRATIONS = [
    """ALTER TABLE club RENAME COLUMN budget TO balance;
    UPDATE club SET balance = balance * 100;
    UPDATE signed SET wage = wage * 100;
    CREATE TABLE person (id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT 'Founder',
        cash INTEGER NOT NULL DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
    INSERT INTO person (token) SELECT token FROM club;
    ALTER TABLE club ADD COLUMN owner INTEGER;
    ALTER TABLE club ADD COLUMN manager INTEGER;
    UPDATE club SET owner = (SELECT id FROM person WHERE person.token = club.token);
    UPDATE club SET manager = owner;
    ALTER TABLE club ADD COLUMN members INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN member_fee INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN reputation INTEGER NOT NULL DEFAULT 10;
    ALTER TABLE club ADD COLUMN wage_budget INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN transfer_budget INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN owner_debt INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN owner_rate INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE ledger (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, week INTEGER NOT NULL, day INTEGER NOT NULL,
        category TEXT NOT NULL, amount INTEGER NOT NULL, balance INTEGER NOT NULL, memo TEXT NOT NULL DEFAULT '');
    CREATE INDEX ledger_club ON ledger(club, week);
    CREATE TABLE diary (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, week INTEGER NOT NULL, day INTEGER NOT NULL,
        text TEXT NOT NULL);
    CREATE INDEX diary_club ON diary(club, week);""",
    """ALTER TABLE club ADD COLUMN credit INTEGER NOT NULL DEFAULT 600;
    ALTER TABLE club ADD COLUMN overdraft INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE deposit (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, kind TEXT NOT NULL, principal INTEGER NOT NULL,
        rate INTEGER NOT NULL, opened INTEGER NOT NULL, weeks INTEGER NOT NULL DEFAULT 0, closed INTEGER);
    CREATE TABLE loan (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, principal INTEGER NOT NULL, balance INTEGER NOT NULL,
        rate INTEGER NOT NULL, weeks INTEGER NOT NULL, payment INTEGER NOT NULL, opened INTEGER NOT NULL,
        paid INTEGER NOT NULL DEFAULT 0, missed INTEGER NOT NULL DEFAULT 0, security INTEGER, closed INTEGER);
    CREATE TABLE property (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, plot TEXT NOT NULL, club INTEGER NOT NULL,
        tenure TEXT NOT NULL, price INTEGER NOT NULL, since INTEGER NOT NULL, let_out INTEGER NOT NULL DEFAULT 0,
        tenant_rent INTEGER NOT NULL DEFAULT 0, sold INTEGER);
    CREATE UNIQUE INDEX property_plot ON property(seed, plot) WHERE sold IS NULL;""",
    """CREATE TABLE facility (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, prop INTEGER NOT NULL, type TEXT NOT NULL,
        level INTEGER NOT NULL DEFAULT 0, target INTEGER NOT NULL, status TEXT NOT NULL, started INTEGER NOT NULL,
        ready_week INTEGER NOT NULL, cost INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0, payment INTEGER NOT NULL,
        value INTEGER NOT NULL DEFAULT 0, dep INTEGER NOT NULL DEFAULT 0, price TEXT NOT NULL DEFAULT 'normal',
        staff INTEGER NOT NULL DEFAULT 0, demolished INTEGER);
    CREATE INDEX facility_club ON facility(club);
    CREATE TABLE business_week (facility INTEGER NOT NULL, week INTEGER NOT NULL, customers INTEGER NOT NULL,
        revenue INTEGER NOT NULL, cogs INTEGER NOT NULL, wanted INTEGER NOT NULL, PRIMARY KEY (facility, week));
    CREATE TABLE noncash (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, week INTEGER NOT NULL, category TEXT NOT NULL,
        amount INTEGER NOT NULL, memo TEXT NOT NULL DEFAULT '');
    CREATE INDEX noncash_club ON noncash(club, week);""",
    """CREATE TABLE sponsor_offer (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, company TEXT NOT NULL, slot TEXT NOT NULL,
        fee INTEGER NOT NULL, weeks INTEGER NOT NULL, bonus_promotion INTEGER NOT NULL, bonus_title INTEGER NOT NULL,
        appearances INTEGER NOT NULL, max_fee INTEGER NOT NULL, made INTEGER NOT NULL, expires INTEGER NOT NULL,
        countered INTEGER, status TEXT NOT NULL);
    CREATE INDEX sponsor_offer_club ON sponsor_offer(club, status);
    CREATE TABLE sponsor_deal (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, company TEXT NOT NULL, slot TEXT NOT NULL,
        fee INTEGER NOT NULL, weeks INTEGER NOT NULL, start INTEGER NOT NULL, end_week INTEGER NOT NULL,
        bonus_promotion INTEGER NOT NULL, bonus_title INTEGER NOT NULL, appearances INTEGER NOT NULL, ended INTEGER);
    CREATE INDEX sponsor_deal_club ON sponsor_deal(club);
    CREATE TABLE sponsor_pitch (club INTEGER NOT NULL, company TEXT NOT NULL, slot TEXT NOT NULL, week INTEGER NOT NULL,
        PRIMARY KEY (club, company, week));""",
    """CREATE TABLE holding (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, owner INTEGER NOT NULL, nation TEXT NOT NULL,
        ticker TEXT NOT NULL, shares INTEGER NOT NULL, cost INTEGER NOT NULL, UNIQUE (kind, owner, nation, ticker));
    CREATE TABLE trade (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, owner INTEGER NOT NULL, week INTEGER NOT NULL,
        nation TEXT NOT NULL, ticker TEXT NOT NULL, shares INTEGER NOT NULL, price INTEGER NOT NULL, fee INTEGER NOT NULL);
    CREATE TABLE person_ledger (id INTEGER PRIMARY KEY, person INTEGER NOT NULL, week INTEGER NOT NULL, kind TEXT NOT NULL,
        amount INTEGER NOT NULL, memo TEXT NOT NULL);
    CREATE INDEX person_ledger_person ON person_ledger(person);""",
    """CREATE TABLE staff (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, club INTEGER, role TEXT NOT NULL, name TEXT NOT NULL,
        age INTEGER NOT NULL, attrs TEXT NOT NULL, licence TEXT NOT NULL, ambition INTEGER NOT NULL, loyalty INTEGER NOT NULL,
        wage INTEGER NOT NULL, contract_end INTEGER NOT NULL, joined INTEGER NOT NULL, city TEXT, days_left INTEGER NOT NULL,
        advert INTEGER);
    CREATE INDEX staff_club ON staff(club);
    CREATE INDEX staff_advert ON staff(advert);
    CREATE TABLE advert (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, role TEXT NOT NULL, max_wage INTEGER NOT NULL,
        licence TEXT NOT NULL, posted INTEGER NOT NULL, closes INTEGER NOT NULL, status TEXT NOT NULL);
    CREATE TABLE applicant (advert INTEGER NOT NULL, staff INTEGER PRIMARY KEY, interviewed INTEGER NOT NULL DEFAULT 0,
        refused INTEGER);
    ALTER TABLE seen ADD COLUMN judging_ability INTEGER NOT NULL DEFAULT 10;
    ALTER TABLE seen ADD COLUMN judging_potential INTEGER NOT NULL DEFAULT 10;
    UPDATE club SET scout_days = 5;""",
    """CREATE TABLE player_state (seed TEXT NOT NULL, player TEXT NOT NULL, attrs TEXT NOT NULL,
        fitness INTEGER NOT NULL DEFAULT 90, fatigue INTEGER NOT NULL DEFAULT 0, sharpness INTEGER NOT NULL DEFAULT 50,
        morale INTEGER NOT NULL DEFAULT 12, happiness INTEGER NOT NULL DEFAULT 12, form REAL NOT NULL DEFAULT 6.0,
        injury TEXT, injury_weeks INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (seed, player));
    ALTER TABLE signed ADD COLUMN type TEXT NOT NULL DEFAULT 'semi-pro';
    ALTER TABLE signed ADD COLUMN end_week INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN signing_fee INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN app_bonus INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN goal_bonus INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN cs_bonus INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN win_bonus INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE signed ADD COLUMN release_clause INTEGER;
    ALTER TABLE signed ADD COLUMN promo_rise INTEGER NOT NULL DEFAULT 0;
    UPDATE signed SET type = CASE WHEN wage > 0 THEN 'semi-pro' ELSE 'amateur' END, end_week = since + 52;""",
    """CREATE TABLE training_plan (club INTEGER NOT NULL, day INTEGER NOT NULL, slot INTEGER NOT NULL, session TEXT NOT NULL,
        intensity TEXT NOT NULL, PRIMARY KEY (club, day, slot));
    ALTER TABLE player_state ADD COLUMN progress TEXT;
    ALTER TABLE player_state ADD COLUMN focus TEXT;
    ALTER TABLE player_state ADD COLUMN position TEXT;
    ALTER TABLE player_state ADD COLUMN pos_progress REAL NOT NULL DEFAULT 0;
    ALTER TABLE player_state ADD COLUMN age INTEGER;
    ALTER TABLE player_state ADD COLUMN last_sessions INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE club ADD COLUMN familiarity REAL NOT NULL DEFAULT 0;""",
    """CREATE TABLE tactic (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, name TEXT NOT NULL, formation TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 0, familiarity REAL NOT NULL DEFAULT 0, instructions TEXT NOT NULL, roles TEXT NOT NULL,
        lineup TEXT NOT NULL, bench TEXT NOT NULL, setpieces TEXT NOT NULL);
    CREATE INDEX tactic_club ON tactic(club);""",
    """CREATE TABLE youth (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, club INTEGER NOT NULL, name TEXT NOT NULL,
        district TEXT NOT NULL, age INTEGER NOT NULL, position TEXT NOT NULL, attrs TEXT NOT NULL, potential INTEGER NOT NULL,
        personality TEXT NOT NULL, progress TEXT, joined INTEGER NOT NULL, status TEXT NOT NULL);
    CREATE INDEX youth_club ON youth(club, status);
    ALTER TABLE club ADD COLUMN last_intake INTEGER;""",
    """CREATE TABLE world (seed TEXT PRIMARY KEY, week INTEGER NOT NULL, last_tick TEXT, ticking REAL);
    INSERT INTO world (seed, week) SELECT seed, MAX(week) FROM club GROUP BY seed;
    UPDATE club SET week = (SELECT week FROM world WHERE world.seed = club.seed);""",
    """ALTER TABLE club ADD COLUMN ai INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE league (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, tier TEXT NOT NULL, area TEXT NOT NULL, name TEXT NOT NULL,
        size INTEGER NOT NULL, UNIQUE (seed, tier, area));
    CREATE TABLE league_club (league INTEGER NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL,
        PRIMARY KEY (league, season, club));
    CREATE INDEX league_club_club ON league_club(club, season);
    CREATE TABLE fixture (id INTEGER PRIMARY KEY, league INTEGER NOT NULL, season INTEGER NOT NULL, week INTEGER NOT NULL,
        home INTEGER NOT NULL, away INTEGER NOT NULL, home_goals INTEGER, away_goals INTEGER, played INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX fixture_league ON fixture(league, season, week);
    CREATE INDEX fixture_home ON fixture(home);
    CREATE INDEX fixture_away ON fixture(away);""",
    """CREATE TABLE match (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, week INTEGER NOT NULL, kind TEXT NOT NULL, fixture INTEGER,
        home INTEGER NOT NULL, away INTEGER NOT NULL, home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL, data TEXT NOT NULL);
    CREATE INDEX match_home ON match(home);
    CREATE INDEX match_away ON match(away);""",
    """ALTER TABLE player_state ADD COLUMN banned INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE player_state ADD COLUMN yellows INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE fixture ADD COLUMN match INTEGER;
    ALTER TABLE club ADD COLUMN ticket_price INTEGER;
    CREATE TABLE player_season (seed TEXT NOT NULL, player TEXT NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL,
        apps INTEGER NOT NULL DEFAULT 0, starts INTEGER NOT NULL DEFAULT 0, minutes INTEGER NOT NULL DEFAULT 0,
        goals INTEGER NOT NULL DEFAULT 0, assists INTEGER NOT NULL DEFAULT 0, yellow INTEGER NOT NULL DEFAULT 0,
        red INTEGER NOT NULL DEFAULT 0, rating_sum REAL NOT NULL DEFAULT 0, PRIMARY KEY (seed, player, season, club));""",
    """ALTER TABLE club ADD COLUMN dormant INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE tie (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, season INTEGER NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL,
        round INTEGER NOT NULL, week INTEGER NOT NULL, home INTEGER NOT NULL, away INTEGER NOT NULL, home_goals INTEGER,
        away_goals INTEGER, pens TEXT, winner INTEGER, match INTEGER);
    CREATE INDEX tie_week ON tie(seed, week);
    CREATE TABLE season_result (league INTEGER NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL, position INTEGER NOT NULL,
        points INTEGER NOT NULL, outcome TEXT NOT NULL, PRIMARY KEY (league, season, club));
    CREATE TABLE promotion_entry (league INTEGER NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL, PRIMARY KEY (league, season, club));
    CREATE TABLE promoted (league INTEGER NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL, PRIMARY KEY (league, season, club));
    CREATE TABLE qualifier_entry (league INTEGER NOT NULL, season INTEGER NOT NULL, club INTEGER NOT NULL, PRIMARY KEY (league, season, club));""",
    """ALTER TABLE person ADD COLUMN username TEXT;
    CREATE UNIQUE INDEX person_username ON person(username) WHERE username IS NOT NULL;
    ALTER TABLE person ADD COLUMN pw TEXT;
    ALTER TABLE person ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE person ADD COLUMN failed INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE person ADD COLUMN locked_until REAL;
    ALTER TABLE person ADD COLUMN had_club INTEGER NOT NULL DEFAULT 0;
    UPDATE person SET had_club = 1 WHERE id IN (SELECT owner FROM club WHERE owner IS NOT NULL);
    CREATE TABLE session (token TEXT PRIMARY KEY, person INTEGER NOT NULL, created REAL NOT NULL);
    CREATE INDEX session_person ON session(person);
    ALTER TABLE club ADD COLUMN ready INTEGER NOT NULL DEFAULT 0;""",
    """CREATE TABLE transfer_bid (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, player TEXT NOT NULL, buyer INTEGER NOT NULL,
        seller INTEGER NOT NULL, fee INTEGER NOT NULL, asking INTEGER, status TEXT NOT NULL, week INTEGER NOT NULL,
        expires INTEGER NOT NULL);
    CREATE INDEX transfer_bid_buyer ON transfer_bid(buyer, status);
    CREATE INDEX transfer_bid_seller ON transfer_bid(seller, status);
    ALTER TABLE signed ADD COLUMN listed INTEGER NOT NULL DEFAULT 0;""",
    """CREATE TABLE cup (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, city TEXT NOT NULL, season INTEGER NOT NULL, name TEXT NOT NULL,
        winner INTEGER, UNIQUE (seed, city, season));
    CREATE TABLE cup_tie (id INTEGER PRIMARY KEY, cup INTEGER NOT NULL, round INTEGER NOT NULL, week INTEGER NOT NULL,
        home INTEGER NOT NULL, away INTEGER NOT NULL, home_goals INTEGER, away_goals INTEGER, pens TEXT, winner INTEGER, match INTEGER);
    CREATE INDEX cup_tie_week ON cup_tie(week);
    CREATE TABLE friendly (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, week INTEGER NOT NULL, home INTEGER NOT NULL,
        away INTEGER NOT NULL, match INTEGER);""",
    """CREATE TABLE chat (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, person INTEGER NOT NULL, text TEXT NOT NULL, created REAL NOT NULL);
    CREATE INDEX chat_seed ON chat(seed, id);""",
    """CREATE TABLE notification (id INTEGER PRIMARY KEY, club INTEGER NOT NULL, week INTEGER NOT NULL, text TEXT NOT NULL,
        link TEXT NOT NULL, created REAL NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX notification_club ON notification(club, seen);
    ALTER TABLE player_state ADD COLUMN last_talk INTEGER;
    CREATE TABLE season_award (league INTEGER NOT NULL, season INTEGER NOT NULL, award TEXT NOT NULL, player TEXT NOT NULL,
        club INTEGER NOT NULL, value REAL NOT NULL, PRIMARY KEY (league, season, award));
    CREATE TABLE player_loan (id INTEGER PRIMARY KEY, seed TEXT NOT NULL, player TEXT NOT NULL, parent INTEGER NOT NULL,
        borrower INTEGER NOT NULL, start INTEGER NOT NULL, until INTEGER NOT NULL, wage INTEGER NOT NULL, share INTEGER NOT NULL,
        fee INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
    CREATE INDEX player_loan_parent ON player_loan(parent, active);
    ALTER TABLE transfer_bid ADD COLUMN kind TEXT NOT NULL DEFAULT 'transfer';
    ALTER TABLE transfer_bid ADD COLUMN loan_weeks INTEGER;
    ALTER TABLE transfer_bid ADD COLUMN share INTEGER;""",
    """ALTER TABLE club ADD COLUMN colors TEXT;
    CREATE TABLE tenure (id INTEGER PRIMARY KEY, person INTEGER NOT NULL, club INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER,
        how TEXT);
    CREATE INDEX tenure_person ON tenure(person);
    INSERT INTO tenure (person, club, start) SELECT owner, id, 1 FROM club WHERE ai = 0 AND owner IS NOT NULL;""",
    # applicant rows outlived their staff rows, and reused staff ids then matched the stale rows: clean up, re-link
    """DELETE FROM applicant WHERE NOT EXISTS (SELECT 1 FROM staff s WHERE s.id = applicant.staff AND s.club IS NULL
        AND s.advert = applicant.advert);
    INSERT INTO applicant (advert, staff) SELECT advert, id FROM staff WHERE club IS NULL AND advert IS NOT NULL
        AND id NOT IN (SELECT staff FROM applicant);""",
    """ALTER TABLE club ADD COLUMN talk TEXT;
    ALTER TABLE club ADD COLUMN talk_week INTEGER;""",
    """CREATE TABLE player_history (seed TEXT NOT NULL, player TEXT NOT NULL, week INTEGER NOT NULL, overall INTEGER NOT NULL,
        attrs TEXT NOT NULL, PRIMARY KEY (seed, player, week));""",
    "ALTER TABLE club ADD COLUMN objective TEXT;",
    "ALTER TABLE staff ADD COLUMN auto INTEGER NOT NULL DEFAULT 1;",
    "CREATE TABLE planner_save (club INTEGER PRIMARY KEY, data TEXT NOT NULL, week INTEGER NOT NULL);",
    "ALTER TABLE club ADD COLUMN focus_auto INTEGER NOT NULL DEFAULT 0;",
    "ALTER TABLE club ADD COLUMN review TEXT;",
    "ALTER TABLE transfer_bid ADD COLUMN rounds INTEGER NOT NULL DEFAULT 0;",
]

_lock = threading.RLock()
_con: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _con
    if _con is None:
        GAME_DB.parent.mkdir(parents=True, exist_ok=True)
        _con = sqlite3.connect(GAME_DB, check_same_thread=False, isolation_level=None)
        _con.row_factory = sqlite3.Row
        _con.execute("PRAGMA journal_mode = WAL")  # the web app and the daily tick use the file at the same time
        _con.execute("PRAGMA busy_timeout = 15000")
        _con.executescript(SCHEMA)
        cols = {r[1] for r in _con.execute("PRAGMA table_info(club)")}
        if "budget" not in cols and "balance" not in cols:  # databases from before signing
            _con.execute("ALTER TABLE club ADD COLUMN budget INTEGER NOT NULL DEFAULT 5000")
        version = _con.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            try:
                _con.executescript(f"BEGIN; {sql}; PRAGMA user_version = {i}; COMMIT;")
            except sqlite3.Error:
                if _con.in_transaction:  # leave the file as it was, never half-migrated or locked
                    _con.execute("ROLLBACK")
                raise
        if version == 0:  # once every table exists
            _settle_old_clubs(_con)
    return _con


def _settle_old_clubs(con: sqlite3.Connection) -> None:
    """Clubs from before the finance update: give them local fees and budgets, and open their ledger with the
    balance they already had, so the ledger explains every cent from here on."""
    from world import finance
    for c in con.execute("SELECT * FROM club").fetchall():
        wages = con.execute("SELECT COALESCE(SUM(wage), 0) FROM signed WHERE club = ?", (c["id"],)).fetchone()[0]
        fee = finance.default_member_fee(c["seed"], c["district"])
        budget = max(wages, round5(local_income(c["seed"], c["district"]) / 52 * 100))
        con.execute("UPDATE club SET member_fee = ?, wage_budget = ? WHERE id = ?", (fee, budget, c["id"]))
        c = con.execute("SELECT * FROM club WHERE id = ?", (c["id"],)).fetchone()
        con.execute("UPDATE club SET members = ? WHERE id = ?", (finance.member_target(c) // 3, c["id"]))
        if c["balance"]:
            con.execute("INSERT INTO ledger (club, week, day, category, amount, balance, memo) VALUES (?,?,1,'opening',?,?,?)",
                        (c["id"], c["week"], c["balance"], c["balance"], "balance before the ledger began"))


def run(sql: str, args=()) -> list[sqlite3.Row]:
    with _lock:
        return db().execute(sql, args).fetchall()


_depth = threading.local()


class transaction:
    """`with game.transaction():` makes several writes all-or-nothing (money must never half-move). Nested blocks
    join the outer one: only the outermost commits or rolls back."""

    def __enter__(self):
        _lock.acquire()
        d = getattr(_depth, "n", 0)
        if d == 0:
            db().execute("BEGIN IMMEDIATE")
        _depth.n = d + 1

    def __exit__(self, exc_type, *_):
        try:
            _depth.n -= 1
            if _depth.n == 0:
                db().execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            _lock.release()


def city_of(seed: str, rid: str) -> str | None:
    reg = gen.region(seed, rid)
    return reg.parent_id if reg.level == "district" else None


class GameError(ValueError):
    """A move the rules don't allow; the message is shown to the player."""


def person(token: str | None) -> sqlite3.Row | None:
    if not token:
        return None
    rows = run("SELECT * FROM person WHERE token = ?", (token,))
    return rows[0] if rows else None


def club(token: str | None) -> sqlite3.Row | None:
    """The club this browser's person owns or manages."""
    me = person(token)
    if not me:
        return None
    rows = run("SELECT * FROM club WHERE (owner = ? OR manager = ?) AND ai = 0 ORDER BY id LIMIT 1", (me["id"], me["id"]))
    return rows[0] if rows else None


def club_by_id(cid: int) -> sqlite3.Row:
    return run("SELECT * FROM club WHERE id = ?", (cid,))[0]


def roles(c: sqlite3.Row, token: str | None) -> set[str]:
    """Which hats this browser wears at the club: 'owner', 'manager', both or none."""
    me = person(token)
    return {r for r in ("owner", "manager") if me and c[r] == me["id"]}


def local_income(seed: str, rid: str) -> float:
    """Yearly income per person in a place, in F$: the inverse of gen.wealth_for, so it follows real GDP."""
    return 10 ** ((gen.region(seed, rid).wealth + 75) / 30)


def round5(cents: float) -> int:
    """Round to whole F$ 5 (in cents)."""
    return int(round(cents / 500)) * 500


def found_club(seed: str, district: str, name: str, token: str | None = None) -> str:
    """Found a club owned and managed by this account's person (created if new, for scripts and tests). Returns the
    person's token. A first-time founder brings personal savings worth three years of local income (someone who
    sold a club brings the proceeds instead); the club starts with nothing."""
    from world import finance  # finance builds on this module
    name = " ".join(name.split())
    if not 3 <= len(name) <= 40:
        raise GameError("Club name: 3 to 40 characters.")
    if gen.region(seed, district).level != "district":
        raise GameError("Clubs are founded in a district.")
    # clubs never disappear (a sold or abandoned club plays on, run by the game), so a name is taken for good
    if run("SELECT 1 FROM club WHERE seed = ? AND LOWER(name) = LOWER(?)", (seed, name)):
        raise GameError("A club with that name already exists in this world. Pick another.")
    me = person(token)
    if me and club(token):
        raise GameError("You already run a club.")
    if not me:
        token = secrets.token_urlsafe(24)
        run("INSERT INTO person (token, cash) VALUES (?, 0)", (token,))
        me = person(token)
    if not me["had_club"]:
        run("UPDATE person SET cash = cash + ?, had_club = 1 WHERE id = ?", (round5(local_income(seed, district) * 3 * 100), me["id"]))
    from world import tick
    run("""INSERT INTO club (token, seed, district, name, scout_days, balance, owner, manager, member_fee, wage_budget, week)
           VALUES (?,?,?,?,?,0,?,?,?,?,?)""",
        (secrets.token_urlsafe(24), seed, district, name, SCOUT_DAYS, me["id"], me["id"],
         finance.default_member_fee(seed, district), round5(local_income(seed, district) / 52 * 100), tick.world_week(seed)))
    c = club(token)
    run("UPDATE club SET members = ? WHERE id = ?", (finance.member_target(c) // 3, c["id"]))  # founding members
    run("INSERT INTO tenure (person, club, start, how) VALUES (?,?,?, 'founded')", (me["id"], c["id"], c["week"]))
    return token


def wage_ask(c: sqlite3.Row, p: dict) -> int:
    """Weekly wage (cents) a footballer wants from this club, relative to local weekly income: weak amateurs play
    for free, the best locals want around half a week's income; ambition varies; locals take less."""
    from world import players
    week = local_income(c["seed"], p["district"]) / 52 * 100
    base = max(0, (p["overall"] - 30) / 35) ** 2 * 0.6 * week
    ambition = 0.8 + (p.get("ambition") or players.personality(c["seed"], p["id"])["ambition"]) / 20 * 0.7
    home = 0.6 if p["district"] == c["district"] else 0.85 if same_city(c, p["district"]) else 1.0
    return round5(base * ambition * home)


def ask_hint(c: sqlite3.Row, p: dict, looks: int) -> tuple[int, int]:
    """The scouts' guess at the asking wage (cents): a range containing it, narrower with more looks."""
    ask = wage_ask(c, p)
    if ask == 0:
        return 0, round5(2000 / looks)
    width = ask * 0.8 / looks
    below = gen.rng(c["token"], p["id"], "ask", looks).uniform(0, width)
    return max(0, round5(ask - below - 250)), round5(ask - below + width + 250)


def signed_by(seed: str, pid: str) -> sqlite3.Row | None:
    rows = run("SELECT s.*, c.name AS club_name FROM signed s JOIN club c ON c.id = s.club WHERE s.seed = ? AND s.player = ?",
               (seed, pid))
    return rows[0] if rows else None


def squad(c: sqlite3.Row) -> list[dict]:
    """The club's own players: it knows their attributes exactly (potential stays a best-scouted estimate)."""
    from world import players, staff
    out = []
    for r in run("SELECT * FROM signed WHERE club = ?", (c["id"],)):
        players.ensure_state(c["seed"], r["player"])
        p = players.true_player(c["seed"], r["player"])
        out.append({**report(c, p, MAX_LOOKS, 20, staff.potential_judge(c)), "contract": dict(r), "wage": r["wage"],
                    "since": r["since"]})
    return sorted(out, key=lambda x: ("GK DF MF FW".index(x["position"]), -x["overall"]))


def player_wages(c: sqlite3.Row) -> int:
    return run("SELECT COALESCE(SUM(wage), 0) FROM signed WHERE club = ?", (c["id"],))[0][0]


def wage_bill(c: sqlite3.Row) -> int:
    """Weekly wages in cents, players and staff: what the owner's wage budget covers."""
    from world import staff
    return player_wages(c) + staff.wage_bill(c)


def spend_manager_day(c: sqlite3.Row) -> None:
    if club_by_id(c["id"])["scout_days"] < 1:
        raise GameError("You have no days left this week. Start the next week.")
    run("UPDATE club SET scout_days = scout_days - 1 WHERE id = ?", (c["id"],))


def same_city(c: sqlite3.Row, district: str) -> bool:
    return city_of(c["seed"], district) == city_of(c["seed"], c["district"])


def can_scout(c: sqlite3.Row, district: str) -> bool:
    """Someone at the club covers this district's city (you in the home city, scouts where they're posted)."""
    from world import staff
    return bool(staff.available_here(c, district))


def _note_judges(c: sqlite3.Row, pid: str, s: dict) -> None:
    """A report is only as good as the best judge who has watched the player."""
    run("""UPDATE seen SET judging_ability = MAX(judging_ability, ?), judging_potential = MAX(judging_potential, ?)
           WHERE club = ? AND player = ?""", (s["judging_ability"], s["judging_potential"], c["id"], pid))


def visit(c: sqlite3.Row, district: str, scout_id: int = 0, position: str = "", max_age: int = 0) -> int:
    """Spend a scouting day in a district; returns how many new footballers were found. A brief (a position, an age
    limit) sends the scout after those first: they're easy to see on a pitch, so it never costs extra."""
    from world import staff
    s = staff.scout_for(c, scout_id, district)
    seen = {r["player"] for r in run("SELECT player FROM seen WHERE club = ? AND district = ?", (c["id"], district))}
    pool = {p["id"]: p for p in gen.footballers(c["seed"], district) if p["id"] not in seen}
    people = list(pool)
    if not people:
        raise GameError("Your scouts have already found everyone who plays here.")
    staff.use_day(c, s, district)
    gen.rng(c["token"], district, "order").shuffle(people)  # each club stumbles on people in its own order
    wanted = lambda pid: (not position or pool[pid]["position"] == position) and (not max_age or pool[pid]["age"] <= max_age)
    people.sort(key=lambda pid: not wanted(pid))  # stable: the brief first, otherwise the club's own order
    found = people[:FOUND_PER_VISIT]
    for pid in found:
        run("INSERT INTO seen (club, player, district) VALUES (?,?,?)", (c["id"], pid, district))
        _note_judges(c, pid, s)
    return len(found)


def scout_player(c: sqlite3.Row, pid: str) -> None:
    """Send someone to watch one particular player (from a transfer list, say): you if he plays in your city,
    otherwise a scout posted to his city with a day left."""
    from world import players, staff
    if looks_at(c, pid):
        raise GameError("Your scouts already know him: watch him again from his page.")
    district = players.base(c["seed"], pid)["district"]
    who = [s for s in staff.available_here(c, district) if s["days_left"] > 0]
    if not who:
        raise GameError("Nobody at your club covers his city with a day left this week.")
    s = who[0]
    staff.use_day(c, s, district)
    run("INSERT INTO seen (club, player, district) VALUES (?,?,?)", (c["id"], pid, district))
    _note_judges(c, pid, s)


def watch(c: sqlite3.Row, pid: str, scout_id: int = 0) -> None:
    """Spend a scouting day watching one footballer again, narrowing the estimates."""
    from world import staff
    rows = run("SELECT looks FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    if not rows:
        raise GameError("Your scouts haven't found this player yet.")
    if rows[0]["looks"] >= MAX_LOOKS:
        raise GameError("Your scouts already know this player as well as they can.")
    district = pid.partition("~")[0]
    s = staff.scout_for(c, scout_id, district)
    staff.use_day(c, s, district)
    run("UPDATE seen SET looks = looks + 1 WHERE club = ? AND player = ?", (c["id"], pid))
    _note_judges(c, pid, s)


def estimate(true: int, looks: int, key: tuple, spread: float = 1.0, judging: int = 10) -> tuple[int, int]:
    """A range that always contains the true value; narrower with more looks and a better judge (1-20; 10 is
    average), placed off-centre at random so the middle of the range isn't the answer."""
    width = round(spread * 36 / (1 + looks) * (1.5 - judging / 20))  # average judge: 18, 12, 9, 7 for 1-4 looks
    below = gen.rng(*map(str, key), looks, judging).randint(0, width)
    return max(1, true - below), min(99, true - below + width)


def report(c: sqlite3.Row, p: dict, looks: int, ja: int = 10, jp: int = 10) -> dict:
    key = (c["token"], p["id"])
    ovr = estimate(p["overall"], looks, key + ("overall",), judging=ja)
    pot = estimate(p["potential"], looks, key + ("potential",), spread=1.6, judging=jp)  # hardest to judge
    return {**p, "looks": looks, "est_overall": ovr,
            "est_potential": (max(pot[0], ovr[0]), max(pot[1], ovr[1])),  # potential is never below current ability
            "est_attrs": {a: estimate(v, looks, key + (a,), judging=ja) for a, v in p["attrs"].items()}}


def seen_row(c: sqlite3.Row, pid: str) -> sqlite3.Row | None:
    rows = run("SELECT * FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    return rows[0] if rows else None


def reports(c: sqlite3.Row, district: str | None = None) -> list[dict]:
    """What the club knows, best estimated players first."""
    sql, args = "SELECT * FROM seen WHERE club = ?", [c["id"]]
    if district:
        sql, args = sql + " AND district = ?", args + [district]
    mine = {r["player"] for r in run("SELECT player FROM signed WHERE club = ?", (c["id"],))}
    from world import players
    out = [{**report(c, players.true_player(c["seed"], r["player"]), r["looks"], r["judging_ability"], r["judging_potential"]),
            "mine": r["player"] in mine} for r in run(sql, args)]
    return sorted(out, key=lambda x: -sum(x["est_overall"]))


def looks_at(c: sqlite3.Row, pid: str) -> int:
    rows = run("SELECT looks FROM seen WHERE club = ? AND player = ?", (c["id"], pid))
    return rows[0]["looks"] if rows else 0
