# Fussball

A web football manager set in a fully fictional, procedurally generated world.
No real leagues, clubs or players. You found a club in a small district, scout local people,
and climb the pyramid: Local League → City → Province → Nation → Continent → World League.

## Status

Early prototype: the world generator. The design lives in [WORLD.md](WORLD.md); open questions are marked **[OPEN]**.
Live at https://fussball.web.id.

The generator (`world/gen.py`) builds the whole world from one seed. Nothing is stored: any region
(world → continent → nation → province → city → district) is rebuilt identically from `(seed, region id)`.
`world/web.py` is a small FastAPI app to browse it.

## Run locally

Python 3.12+:

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt pytest httpx   # Linux/macOS: .venv/bin/pip
.venv/Scripts/python -m uvicorn world.web:app --reload --port 8001
.venv/Scripts/python -m pytest
```

Open http://localhost:8001. Change the seed in the top bar to get a different world.

## Deploy

On the VPS: `bash /opt/fussball/deploy/setup.sh` (pulls, installs, restarts the `fussball` service on 127.0.0.1:8001;
the Cloudflare Tunnel serves it as fussball.web.id).

## Contributing

Ideas and feedback on the world design are welcome:

- Open an issue to discuss an idea or an [OPEN] question.
- Send a pull request for changes to the design docs or, later, the code.
- Keep everything fictional: no real-world club, league, player or country names.
