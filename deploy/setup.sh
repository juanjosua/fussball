#!/usr/bin/env bash
# Install or update Fussball on the VPS: bash /opt/fussball/deploy/setup.sh
# data/world.db is built on a dev machine (python -m world.build_db) and copied here, e.g.:
#   scp -P 20500 data/world.db root@<vps>:/opt/fussball/data/world.db.new && ssh ... mv world.db.new world.db
set -euo pipefail
cd /opt/fussball
git pull --ff-only
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[ -f data/world.db ] || { echo "missing data/world.db: build it locally and copy it here"; exit 1; }
cp deploy/fussball.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q fussball
# the week now moves on when every manager is ready, not on a timer
systemctl disable -q --now fussball-tick.timer 2>/dev/null || true
rm -f /etc/systemd/system/fussball-tick.timer /etc/systemd/system/fussball-tick.service
systemctl restart fussball
sleep 6
curl -fsS -o /dev/null http://127.0.0.1:8001/w/fussball && echo "fussball up"
