"""Make a consistent copy of the game database (safe while the site and the clock are running).

    python -m world.backup            # into <game db folder>/backups/, keeping the newest 20

A plain file copy can miss recent changes: in WAL mode they sit in game.db-wal until checkpointed. SQLite's backup
API copies everything.
"""
import sqlite3
from datetime import datetime, timezone

from world import game

KEEP = 20


def backup() -> str:
    folder = game.GAME_DB.parent / "backups"
    folder.mkdir(exist_ok=True)
    dest = folder / f"game-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.db"
    src = sqlite3.connect(game.GAME_DB)
    out = sqlite3.connect(dest)
    src.backup(out)
    out.close()
    src.close()
    for old in sorted(folder.glob("game-*.db"))[:-KEEP]:
        old.unlink()
    return str(dest)


if __name__ == "__main__":
    print(backup())
