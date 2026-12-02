#!/usr/bin/env bash
# Install or update Fussball on the VPS: bash /opt/fussball/deploy/setup.sh
# data/world.db is built on a dev machine (python -m world.build_db) and copied here, e.g.:
#   scp -P 20500 data/world.db root@<vps>:/opt/fussball/data/world.db.new && ssh ... mv world.db.new world.db
set -euo pipefail
cd /opt/fussball
# back up the game first, before new code lands (new templates with old running code fail until the restart) (SQLite backup API: a plain copy can miss changes still in the WAL file)
if [ -e /var/lib/private/fussball/game.db ]; then
  systemd-run --quiet --wait --pipe -p DynamicUser=yes -p User=fussball -p StateDirectory=fussball     -p WorkingDirectory=/opt/fussball -E FUSSBALL_GAME_DB=/var/lib/fussball/game.db     /opt/fussball/.venv/bin/python -m world.backup || echo "backup failed"
fi
git pull --ff-only
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[ -f data/world.db ] || { echo "missing data/world.db: build it locally and copy it here"; exit 1; }
systemctl restart fussball || true  # new code serves straight away; units are refreshed below
cp deploy/fussball.service deploy/fussball-tick.service deploy/fussball-tick.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q fussball
# hourly check: a world moves on once everyone is ready, or when its week has run out
systemctl enable -q --now fussball-tick.timer
systemctl restart fussball
sleep 6
curl -fsS -o /dev/null http://127.0.0.1:8001/w/fussball && echo "fussball up"
