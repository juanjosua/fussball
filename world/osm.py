"""Fetch a city's real districts (suburbs, boroughs, quarters) from OpenStreetMap the first time
the city is opened, and cache them. Data (c) OpenStreetMap contributors, ODbL."""
import json
import math
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from world import gen

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
USER_AGENT = "Fussball game prototype (https://fussball.web.id)"
MAX_DISTRICTS = 80
RETRY_AFTER = 600  # seconds to wait before retrying a city whose fetch failed
_failed: dict[str, float] = {}
_running: set[str] = set()
_lock = threading.Lock()


def radius_m(population: int) -> int:
    return int(1000 * min(25, max(4, math.sqrt(population) / 150)))


def fetch(lat: float, lon: float, radius: int, kinds: str) -> list[dict]:
    dlat = radius / 111_000
    dlon = dlat / max(0.2, math.cos(math.radians(lat)))
    bbox = f"{lat - dlat},{lon - dlon},{lat + dlat},{lon + dlon}"
    # a union of exact tag matches in a bounding box is much cheaper for Overpass than regex + around
    q = "[out:json][timeout:150];(" + "".join(f"node[place={k}]({bbox});" for k in kinds.split("|")) + ");out;"
    # public servers are often at capacity: back off (as Overpass asks) and try the next server
    for wait in (0, 15, 30, 60):
        time.sleep(wait)
        for url in OVERPASS:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=170) as resp:
                    return json.load(resp)["elements"]
            except OSError as e:
                last = e
    raise last


def latin_name(tags: dict) -> str | None:
    return tags.get("name:en") or tags.get("name:latin") or tags.get("int_name") or tags.get("name")


def ensure_districts(city: "gen.Region") -> str:
    """Start a background fetch if needed. Returns "done", "pending" or "failed"."""
    if city.lat is None or gen.query("SELECT 1 FROM cache.done WHERE city = ?", (city.id,)):
        return "done"
    with _lock:
        if city.id in _running:
            return "pending"
        if time.time() - _failed.get(city.id, 0) < RETRY_AFTER:
            return "failed"
        _running.add(city.id)
    threading.Thread(target=_fetch_city, args=(city,), daemon=True).start()
    return "pending"


def _fetch_city(city: "gen.Region") -> None:
    try:
        _store(city)
    except Exception as e:  # Overpass busy or offline: show what we have, retry later
        print(f"osm: districts for {city.name} ({city.id}) failed: {e!r}", flush=True)
        _failed[city.id] = time.time()
    finally:
        with _lock:
            _running.discard(city.id)


def _store(city: "gen.Region") -> None:
    radius = radius_m(city.population)
    known = {r["name"].lower() for r in gen.query(
        "SELECT name FROM main.region WHERE parent = ? UNION SELECT name FROM cache.district WHERE parent = ?",
        (city.id, city.id))}
    # only keep places closer to this city than to any other city (big radii overlap neighbours)
    cities = gen.query("""SELECT id, lat, lon FROM main.region WHERE level = 'city'
                          AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?""",
                       (city.lat - 0.5, city.lat + 0.5, city.lon - 0.5, city.lon + 0.5))
    nearest = lambda n: min(cities, key=lambda c: (c["lat"] - n["lat"]) ** 2 + (c["lon"] - n["lon"]) ** 2)["id"]
    picked = {}

    def add(nodes):
        for n in sorted(nodes, key=lambda n: (n["lat"] - city.lat) ** 2 + (n["lon"] - city.lon) ** 2):
            if len(picked) >= MAX_DISTRICTS:
                return
            name = latin_name(n.get("tags", {}))
            if name and name.lower() not in known and name.lower() not in picked and nearest(n) == city.id:
                pop = n["tags"].get("population", "").replace(",", "").replace(".", "")
                picked[name.lower()] = (f"o{n['id']}", city.id, name, int(pop) if pop.isdigit() else None, n["lat"], n["lon"])

    # one request (public Overpass takes ~30-60 s each); prefer big subdivisions, and fall back to
    # neighbourhoods/villages, which is how many countries (e.g. Indonesia) map urban wards
    nodes = fetch(city.lat, city.lon, radius, "suburb|borough|quarter|neighbourhood|village")
    big = {"suburb", "borough", "quarter"}
    add([n for n in nodes if n.get("tags", {}).get("place") in big])
    if len(picked) < 8:
        add([n for n in nodes if n.get("tags", {}).get("place") not in big])

    rows = list(picked.values())
    unknown = [r for r in rows if r[3] is None]
    if unknown:  # spread the rest of the city's people over districts with no population tag
        rest = max(len(unknown) * 1000, city.population - sum(r[3] for r in rows if r[3]))
        rows = [r if r[3] is not None else (*r[:3], rest // len(unknown), *r[4:]) for r in rows]
    gen.write("INSERT OR IGNORE INTO cache.district VALUES (?,?,?,?,?,?)", rows)
    gen.write("INSERT OR REPLACE INTO cache.done VALUES (?, ?)", [(city.id, datetime.now(timezone.utc).isoformat())])
