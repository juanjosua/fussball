# Fussball

A web football manager set in **Fusstopia**: the real Earth's geography with its own, made-up football.
Continents, nations, provinces, cities and districts are real places; every club, league and player is generated.
You found a club in a district, scout local people, and climb the pyramid:
Local League → City → Province → Nation → Continent → World League.

## Status

Early prototype: the world browser. The design lives in [WORLD.md](WORLD.md); open questions are marked **[OPEN]**.
Live at https://fussball.web.id.

- `world/build_db.py` turns GeoNames dumps into `data/world.db`: 6 continents, ~210 nations, ~2,800 provinces,
  ~32,000 cities (15,000+ people) and ~180,000 districts (smaller towns within 30 km of a city).
- `world/osm.py` fetches a city's real suburbs/neighbourhoods from OpenStreetMap the first time someone opens it,
  and caches them.
- `world/gen.py` adds the football side: football culture, wealth, talent leanings, local-sounding people
  (via Faker locales) and club names, all generated from `(seed, place id)`, so nothing is stored.
- `world/web.py` is a small FastAPI app to browse it.

## Run locally

Python 3.12+:

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt pytest httpx   # Linux/macOS: .venv/bin/pip
mkdir -p data/raw && cd data/raw
curl -O https://download.geonames.org/export/dump/countryInfo.txt
curl -O https://download.geonames.org/export/dump/admin1CodesASCII.txt
curl -O https://download.geonames.org/export/dump/cities500.zip && python -m zipfile -e cities500.zip .
cd ../..
.venv/Scripts/python -m world.build_db
.venv/Scripts/python -m uvicorn world.web:app --reload --port 8001
.venv/Scripts/python -m pytest      # tests use a tiny built-in world, no downloads needed
```

Open http://localhost:8001. Changing the seed in the top bar re-rolls the football stats and people, not the map.

## Deploy

On the VPS: `bash /opt/fussball/deploy/setup.sh` (pulls, installs, builds the world DB on first run,
restarts the `fussball` service on 127.0.0.1:8001; the Cloudflare Tunnel serves it as fussball.web.id).
`REBUILD=1 bash /opt/fussball/deploy/setup.sh` refreshes the GeoNames data.

## Data credits

- Places: [GeoNames](https://www.geonames.org), CC BY 4.0.
- City districts: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, ODbL.

## Contributing

- Open an issue to discuss an idea or an [OPEN] question.
- Send a pull request for changes to the design docs or the code.
- Places are real; football is not. No real clubs, leagues or players.
