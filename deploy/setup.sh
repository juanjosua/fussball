#!/usr/bin/env bash
# Install or update Fussball on the VPS: bash /opt/fussball/deploy/setup.sh
set -euo pipefail
cd /opt/fussball
git pull --ff-only
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
cp deploy/fussball.service /etc/systemd/system/fussball.service
systemctl daemon-reload
systemctl enable -q fussball
systemctl restart fussball
sleep 2
curl -fsS -o /dev/null http://127.0.0.1:8001/w/fussball && echo "fussball up"
