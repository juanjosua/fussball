#!/usr/bin/env bash
# Install or update Fussball on the VPS: bash /opt/fussball/deploy/setup.sh
# Add REBUILD=1 to re-download GeoNames and rebuild data/world.db.
set -euo pipefail
cd /opt/fussball
git pull --ff-only
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
if [ ! -f data/world.db ] || [ "${REBUILD:-}" = 1 ]; then
  mkdir -p data/raw
  for f in countryInfo.txt admin1CodesASCII.txt cities500.zip; do
    curl -fsS -o "data/raw/$f" "https://download.geonames.org/export/dump/$f"
  done
  (cd data/raw && python3 -m zipfile -e cities500.zip .)
  .venv/bin/python -m world.build_db
fi
cp deploy/fussball.service /etc/systemd/system/fussball.service
systemctl daemon-reload
systemctl enable -q fussball
systemctl restart fussball
sleep 6
curl -fsS -o /dev/null http://127.0.0.1:8001/w/fussball && echo "fussball up"
