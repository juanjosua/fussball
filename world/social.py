"""The world's news and the managers' chat.

News is put together from what has happened in the world: transfers between clubs, champions, promotions, cup
winners, big wins and new managers. Nothing extra is stored for it.

The chat is one room per world for everyone with an account. Messages are plain text (escaped when shown), up to
500 characters, at most one every 5 seconds per person; admins can delete messages.
"""
import time

from world import finance, game, players
from world.game import GameError

MAX_LEN, MIN_GAP, SHOW = 500, 5, 60


def news(seed: str, limit: int = 40) -> list[dict]:
    out = []
    for b in game.run("""SELECT b.*, x.name AS buyer_name, y.name AS seller_name FROM transfer_bid b JOIN club x ON x.id = b.buyer
                         JOIN club y ON y.id = b.seller WHERE b.seed = ? AND b.status = 'completed' ORDER BY b.id DESC LIMIT 25""", (seed,)):
        out.append({"week": b["week"], "kind": "transfer", "text": f"{players.base(seed, b['player'])['name']} moves from "
                    f"{b['seller_name']} to {b['buyer_name']} for {b['fee'] / 100:,.0f}.", "link": f"/w/{seed}/club/{b['buyer']}"})
    for r in game.run("""SELECT s.*, l.name AS league_name, c.name AS club_name FROM season_result s JOIN league l ON l.id = s.league
                         JOIN club c ON c.id = s.club WHERE l.seed = ? AND s.outcome = 'champion' ORDER BY s.season DESC LIMIT 15""", (seed,)):
        out.append({"week": r["season"] * finance.SEASON_WEEKS - 7, "kind": "champions",
                    "text": f"{r['club_name']} are {r['league_name']} champions (season {r['season']}).", "link": f"/w/{seed}/league/{r['league']}?season={r['season']}"})
    for r in game.run("""SELECT p.*, l.name AS league_name, c.name AS club_name FROM promoted p JOIN league l ON l.id = p.league
                         JOIN club c ON c.id = p.club WHERE l.seed = ? ORDER BY p.season DESC LIMIT 15""", (seed,)):
        out.append({"week": r["season"] * finance.SEASON_WEEKS - 6, "kind": "promotion",
                    "text": f"{r['club_name']} win promotion to the {r['league_name']}.", "link": f"/w/{seed}/league/{r['league']}"})
    for u in game.run("""SELECT u.*, c.name AS club_name FROM cup u JOIN club c ON c.id = u.winner WHERE u.seed = ? ORDER BY u.season DESC LIMIT 10""", (seed,)):
        out.append({"week": (u["season"] - 1) * finance.SEASON_WEEKS + 40, "kind": "cup",
                    "text": f"{u['club_name']} win the {u['name']} (season {u['season']}).", "link": f"/w/{seed}/cup/{u['id']}"})
    for m in game.run("""SELECT m.*, h.name AS home_name, a.name AS away_name FROM match m JOIN club h ON h.id = m.home
                         JOIN club a ON a.id = m.away WHERE m.seed = ? AND m.kind = 'league' AND ABS(m.home_goals - m.away_goals) >= 4
                         ORDER BY m.id DESC LIMIT 10""", (seed,)):
        out.append({"week": m["week"], "kind": "result", "text": f"Big win: {m['home_name']} {m['home_goals']}-{m['away_goals']} {m['away_name']}.",
                    "link": f"/w/{seed}/match/{m['id']}"})
    for c in game.run("""SELECT c.*, p.username FROM club c JOIN person p ON p.id = c.owner WHERE c.seed = ? AND c.ai = 0
                         AND p.username IS NOT NULL ORDER BY c.id DESC LIMIT 10""", (seed,)):
        out.append({"week": c["week"], "kind": "manager", "text": f"{c['username']} runs {c['name']}.", "link": f"/w/{seed}/club/{c['id']}"})
    return sorted(out, key=lambda x: -x["week"])[:limit]


def post(seed: str, person, text: str) -> None:
    text = " ".join((text or "").split())
    if not text:
        raise GameError("Write something first.")
    if len(text) > MAX_LEN:
        raise GameError(f"Keep it under {MAX_LEN} characters.")
    last = game.run("SELECT MAX(created) FROM chat WHERE person = ?", (person["id"],))[0][0]
    if last and time.time() - last < MIN_GAP:
        raise GameError("Slow down a little.")
    game.run("INSERT INTO chat (seed, person, text, created) VALUES (?,?,?,?)", (seed, person["id"], text, time.time()))


def messages(seed: str) -> list[dict]:
    rows = game.run("""SELECT m.*, p.username, c.name AS club FROM chat m JOIN person p ON p.id = m.person
                       LEFT JOIN club c ON c.owner = p.id AND c.ai = 0 AND c.seed = m.seed
                       WHERE m.seed = ? ORDER BY m.id DESC LIMIT ?""", (seed, SHOW))
    return [{**dict(r), "when": time.strftime("%d %b %H:%M", time.gmtime(r["created"]))} for r in rows]


def delete(message_id: int) -> None:
    game.run("DELETE FROM chat WHERE id = ?", (message_id,))
