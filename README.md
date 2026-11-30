# Fussball

A web football manager set in **Fusstopia**: the real Earth's geography with its own, made-up football.
Continents, nations, provinces, cities and districts are real places; every club, league and player is generated.
You found a club in a district, scout local people, and climb the pyramid:
Local League → City → Province → Nation → Continent → World League.

## Status

Early prototype: the world browser, footballers, scouting, signing and club finances.
The club side is specified in [CLUB.md](CLUB.md): owner (finance, bank, property, facilities, sponsors, stock market)
and manager (squad, tactics, training, academy, staff) are built; matches and leagues come next. The design lives in [WORLD.md](WORLD.md); open questions are marked **[OPEN]**.
Live at https://fussball.web.id.

- `world/build_db.py` builds `data/world.db`: 6 continents, ~210 nations, ~2,800 provinces (GeoNames),
  ~32,000 cities (15,000+ people) and ~580,000 districts (nearby GeoNames towns plus real neighbourhoods,
  wards and localities from Overture Maps, which is mostly OpenStreetMap). Nation wealth comes from
  World Bank GDP per capita (PPP).
- `world/fetch_districts.py` downloads the Overture districts (about 4.6 million places, 1-2 minutes).
- `world/gen.py` adds the football side: football culture, sub-national wealth, talent leanings,
  local-sounding people (via Faker locales) and club names, all generated from `(seed, place id)`.
- `world/gen.py` also generates every district's amateur footballers (true attributes, overall, hidden potential).
- `world/game.py` keeps managers' state in `data/game.db` (env `FUSSBALL_GAME_DB`): a club tied to a browser
  cookie (no accounts yet), 3 scout days a week, and what each club's scouts have found. Scouting a district finds
  up to 10 footballers per day, only inside the club's home city; watching a player again narrows the estimate ranges.
  Clubs start with a budget and weekly sponsor income (both from district wealth); a scouted player signs if the weekly
  wage offered meets his hidden ask (higher for better and more ambitious players, lower for locals), otherwise he
  refuses until next week. A player can belong to only one club per world; your own players' attributes are exact.
- `world/web.py` is a small FastAPI app to browse it.

## Run locally

Python 3.12+:

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt pytest httpx   # Linux/macOS: .venv/bin/pip
.venv/Scripts/pip install -r requirements-build.txt                 # only needed to build the data
mkdir -p data/raw && cd data/raw
curl -O https://download.geonames.org/export/dump/countryInfo.txt
curl -O https://download.geonames.org/export/dump/admin1CodesASCII.txt
curl -O https://download.geonames.org/export/dump/cities500.zip && python -m zipfile -e cities500.zip .
curl -o gdp_ppp.json "https://api.worldbank.org/v2/country/all/indicator/NY.GDP.PCAP.PP.CD?format=json&mrnev=1&per_page=400"
cd ../..
.venv/Scripts/python -m world.fetch_districts   # ~470 MB CSV
.venv/Scripts/python -m world.build_db          # ~1 minute, ~95 MB database
.venv/Scripts/python -m uvicorn world.web:app --reload --port 8001
.venv/Scripts/python -m pytest      # tests use a tiny built-in world, no downloads needed
```

Open http://localhost:8001. Players sign up with a username and password (one club each). The week moves on when every manager in the world
is ready, or after 24 hours at the latest (`world/tick.py`, an hourly systemd timer); admins see all accounts at /admin (`python -m world.accounts admin <username>`).

## The browser app

Browsers get a React single-page app (`frontend/`, built into `world/static/app/` and committed, so the server needs no
Node). It draws the shell (top bar, menus, the Continue button), the portal dashboard, the tactics screen and the
animated match viewer from JSON in `world/api.py`; every other page is the normal server route fetched as a fragment
(`X-Fragment: 1` makes `base.html` render only the heading and content). Requests that don't ask for HTML (tests,
curl) still get whole pages. It is laid out for a phone held sideways first.

```
cd frontend && npm install && npm run build   # after changing anything in frontend/src
npm run dev                                   # optional hot reload on :5173, proxying to the API on :8011
```
Run the web app with `FUSSBALL_DEV=1` to get a button that moves the week on by itself. Matches and leagues: [MATCHES.md](MATCHES.md).
Pages change without a full reload (`world/static/boost.js`, no framework: plain links and forms still work without JavaScript). Changing the seed in the top bar re-rolls the football stats and people, not the map.

## Deploy

Build `data/world.db` locally and copy it to `/opt/fussball/data/world.db` on the VPS (the build needs more
memory and downloads than the small VPS should do). Then on the VPS: `bash /opt/fussball/deploy/setup.sh`
(pulls, installs, restarts the `fussball` service on 127.0.0.1:8001; the Cloudflare Tunnel serves it as fussball.web.id).

## Data credits

- Places: [GeoNames](https://www.geonames.org), CC BY 4.0.
- Districts: [Overture Maps Foundation](https://overturemaps.org) divisions, built mostly from
  © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL).
- Nation wealth: [World Bank](https://data.worldbank.org/indicator/NY.GDP.PCAP.PP.CD) GDP per capita, PPP (CC BY 4.0).

## Contributing

- Open an issue to discuss an idea or an [OPEN] question.
- Send a pull request for changes to the design docs or the code.
- Places are real; football is not. No real clubs, leagues or players.
