"""The world of Fusstopia: real geography, generated football.

Places (continents, nations, provinces, cities, districts) are real and come from data/world.db
(built by world/build_db.py from GeoNames, OpenStreetMap and World Bank GDP). Nation wealth follows
real GDP per capita; football stats, footballers and clubs are generated deterministically from
(seed, place id), so nothing about them is stored.
"""
import hashlib
import math
import os
import random
import sqlite3
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from anyascii import anyascii
from faker import Faker
from faker.config import AVAILABLE_LOCALES

ROOT = Path(__file__).resolve().parent.parent
DB = Path(os.environ.get("FUSSBALL_DB", ROOT / "data" / "world.db"))

LEVELS = ["world", "continent", "nation", "province", "city", "district"]
ATTRS = ["pace", "stamina", "strength", "agility", "technique", "passing", "vision", "aerial", "composure"]
TERRAIN_BIAS = {"mountain": "stamina", "highland": "stamina", "hills": "strength", "lowland": "pace"}
URBAN_JOBS = ["student", "office worker", "shop assistant", "driver", "cook", "builder", "mechanic", "courier"]
RURAL_JOBS = ["student", "farmer", "fisher", "miner", "carpenter", "herder", "mill worker", "mechanic"]
SPREAD = {"nation": 15, "province": 8, "city": 8, "district": 6}  # how far a place's stats drift from its parent
NATIVE_SCRIPT = {"ar", "fa", "he", "th", "am"}  # shortcut: anyascii mangles these scripts, so names stay native; add proper romanisation later
FAMILY_FIRST = {"zh", "ja", "ko", "vi", "hu"}
CLUB_PATTERNS = {
    "en": ["{p} FC", "{p} United", "{p} Town", "{p} Rovers", "{p} Athletic", "{p} Wanderers"],
    "es": ["CD {p}", "Deportivo {p}", "Atlético {p}", "Club {p}", "{p} CF", "Unión {p}"],
    "pt": ["EC {p}", "{p} FC", "Sport {p}", "Atlético {p}", "União {p}"],
    "de": ["FC {p}", "SV {p}", "TSV {p}", "SC {p}", "VfB {p}", "Eintracht {p}"],
    "fr": ["FC {p}", "AS {p}", "Stade {p}", "Olympique {p}", "US {p}"],
    "it": ["AC {p}", "US {p}", "{p} Calcio", "SS {p}", "Virtus {p}"],
    "nl": ["VV {p}", "SC {p}", "{p} Boys", "FC {p}"],
    "id": ["PS {p}", "Persatuan {p}", "{p} FC", "Putra {p}", "Bintang {p}"],
    "tr": ["{p}spor", "{p} Belediyespor", "{p} Gençlik"],
    "ru": ["FK {p}", "{p} Dinamo", "Torpedo {p}", "Lokomotiv {p}"],
    "ja": ["{p} FC", "FC {p}", "{p} SC"],
    "ar": ["Al {p} SC", "{p} Club", "Ittihad {p}"],
}
CLUB_PATTERNS["default"] = ["{p} FC", "FC {p}", "{p} SC", "{p} United", "Sporting {p}"]

_db_lock = threading.Lock()
_fake_lock = threading.Lock()


def rng(seed: str, *parts) -> random.Random:
    digest = hashlib.sha256(":".join([seed, *map(str, parts)]).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def clamp(v: float) -> int:
    return max(1, min(99, round(v)))


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


_con: sqlite3.Connection | None = None


def query(sql: str, args=()) -> list[sqlite3.Row]:
    global _con
    with _db_lock:
        if _con is None:
            _con = connect()
        return _con.execute(sql, args).fetchall()


def raw(rid: str) -> sqlite3.Row:
    rows = query("SELECT * FROM region WHERE id = ?", (rid,))
    if not rows:
        raise KeyError(rid)
    return rows[0]


@dataclass(frozen=True)
class Region:
    id: str
    parent_id: str | None
    level: str
    name: str
    population: int
    country: str | None
    lat: float | None
    lon: float | None
    football_culture: int
    wealth: int
    climate: str | None
    terrain: str | None
    urban: int | None  # 1 rural .. 99 dense city; cities and districts only
    talent_bias: tuple
    locale: str


def climate_at(lat: float) -> str:
    a = abs(lat)
    return "tropical" if a < 23.5 else "subtropical" if a < 35 else "temperate" if a < 50 else "continental" if a < 62 else "cold"


def terrain_at(elevation: int | None) -> str | None:
    if elevation is None:
        return None
    return "mountain" if elevation > 1500 else "highland" if elevation > 600 else "hills" if elevation > 200 else "lowland"


def wealth_for(gdp_per_capita: float) -> int:
    """Log scale: ~$1k -> 15, $10k -> 45, $50k -> 66, $150k -> 80."""
    return clamp(30 * math.log10(gdp_per_capita) - 75)


def urban_for(population: int) -> int:
    return clamp(25 * math.log10(max(population, 1)) - 80)


@lru_cache(maxsize=512)
def locale_for(country: str | None) -> str:
    """Faker locale for a nation: its own language first, then a neighbour's, then English."""
    if not country:
        return "en_US"
    rows = query("SELECT langs FROM region WHERE id = ?", (country,))
    langs, _, neighbours = (rows[0]["langs"] or "|").partition("|") if rows else ("", "", "")
    codes = [l.split("-")[0] for l in langs.split(",") if l]
    for lang in codes:
        for loc in (f"{lang}_{country}", lang):
            if loc in AVAILABLE_LOCALES:
                return loc
    for lang in codes:
        for loc in sorted(AVAILABLE_LOCALES):
            if loc.startswith(f"{lang}_"):
                return loc
    for n in filter(None, neighbours.split(",")):
        rows = query("SELECT langs FROM region WHERE id = ?", (n,))
        for lang in [l.split("-")[0] for l in ((rows[0]["langs"] or "").split("|")[0].split(",") if rows else [])]:
            if f"{lang}_{n}" in AVAILABLE_LOCALES:
                return f"{lang}_{n}"
    return "en_US"


@lru_cache(maxsize=65536)
def region(seed: str, rid: str) -> Region:
    """Raises KeyError for ids that do not exist."""
    row = raw(rid)
    parent = region(seed, row["parent"]) if row["parent"] else None
    r = rng(seed, rid)
    level = row["level"]
    if parent is None or level == "continent":
        football, wealth = (50, 50) if parent is None else (r.uniform(30, 85), r.uniform(25, 80))
        # population-weighted GDP of the nations below (the world: of all nations)
        g = query("""SELECT SUM(population * gdp) / SUM(population) FROM region
                     WHERE level = 'nation' AND gdp IS NOT NULL AND (? = 'w' OR parent = ?)""", (rid, rid))[0][0]
        if g:
            wealth = wealth_for(g)
    else:
        sd = SPREAD[level]  # drift from the parent, pulled slightly toward 50 so deep places don't pile up at the limits
        football = 50 + (parent.football_culture - 50) * 0.9 + r.gauss(0, sd)
        wealth = 50 + (parent.wealth - 50) * 0.9 + r.gauss(0, sd)
        if level == "nation" and row["gdp"]:
            wealth = wealth_for(row["gdp"])  # real; nations without World Bank data keep the generated value

    climate = climate_at(row["lat"]) if row["lat"] is not None else None
    terrain = terrain_at(row["elevation"]) if level in ("city", "district") else None
    if level == "district" and row["src"] == "osm":
        terrain = parent.terrain
    urban = None
    if level == "city" or (level == "district" and row["src"] == "geonames"):
        urban = urban_for(row["population"] or 0)
    elif level == "district":
        urban = clamp(parent.urban + r.gauss(0, 8))
    bias = tuple(dict.fromkeys([TERRAIN_BIAS[terrain], r.choice(ATTRS)])) if terrain else ()
    country = row["country"] or (parent.country if parent else None)
    return Region(rid, row["parent"], level, row["name"], row["population"] or 0, country, row["lat"], row["lon"],
                  clamp(football), clamp(wealth), climate, terrain, urban, bias, locale_for(country))


def children(seed: str, rid: str) -> list[Region]:
    region(seed, rid)  # raises KeyError for unknown ids
    rows = query("SELECT id FROM region WHERE parent = ? ORDER BY population DESC, name", (rid,))
    return [region(seed, x["id"]) for x in rows]


def ancestors(seed: str, rid: str) -> list[Region]:
    out, reg = [], region(seed, rid)
    while reg.parent_id:
        reg = region(seed, reg.parent_id)
        out.append(reg)
    return out[::-1]


@lru_cache(maxsize=128)
def _faker(locale: str) -> Faker:
    return Faker(locale)


def person_name(r: random.Random, locale: str) -> str:
    lang = locale.split("_")[0]
    with _fake_lock:
        f = _faker(locale)
        f.seed_instance(r.getrandbits(32))
        if lang == "ja":
            given, family = f.first_romanized_name_male(), f.last_romanized_name()
        else:
            given, family = f.first_name_male(), f.last_name()
    name = f"{family} {given}" if lang in FAMILY_FIRST else f"{given} {family}"
    return name if lang in NATIVE_SCRIPT else anyascii(name)


POSITIONS = [("GK", 10), ("DF", 35), ("MF", 35), ("FW", 20)]
# how much each attribute counts toward a position's overall rating
WEIGHTS = {
    "GK": {"agility": 3, "aerial": 2, "composure": 2, "strength": 1, "vision": 1},
    "DF": {"strength": 2, "aerial": 2, "pace": 1, "composure": 1, "stamina": 1, "passing": 1},
    "MF": {"passing": 3, "vision": 2, "stamina": 2, "technique": 2, "composure": 1},
    "FW": {"pace": 2, "technique": 2, "composure": 2, "agility": 1, "strength": 1, "aerial": 1},
}


def overall(position: str, attrs: dict) -> int:
    w = WEIGHTS[position]
    return clamp(sum(attrs[a] * k for a, k in w.items()) / sum(w.values()))


@lru_cache(maxsize=4096)
def footballers(seed: str, rid: str) -> tuple:
    """Every amateur footballer living in a district (true values; managers only see scouted estimates).
    How many depends on population and football culture; skill on culture, wealth and the local talent bias."""
    reg = region(seed, rid)
    if reg.level != "district":
        return ()
    r = rng(seed, rid, "footballers")
    n = round(min(40, max(6, reg.population / 1500 * reg.football_culture / 50)))
    jobs = URBAN_JOBS if (reg.urban or 0) >= 50 else RURAL_JOBS
    base = 20 + reg.football_culture * 0.25
    out = []
    for i in range(n):
        age = r.randint(16, 34)
        roll = r.random()
        gem = 35 if roll < 0.001 else 20 if roll < 0.011 else 0  # rare hidden talents
        youth = max(0, 24 - age)
        ability = base + gem + r.gauss(0, 8) - youth * 1.5
        attrs = {}
        for a in ATTRS:
            v = ability + r.gauss(0, 9) + (8 if a in reg.talent_bias else 0)
            if a in ("technique", "passing"):  # richer places have better pitches and coaching
                v += (reg.wealth - 50) * 0.1
            attrs[a] = clamp(v)
        pos = r.choices([p for p, _ in POSITIONS], [w for _, w in POSITIONS])[0]
        now = overall(pos, attrs)
        out.append({
            "id": f"{rid}~{i}", "district": rid, "name": person_name(r, reg.locale), "age": age,
            "job": r.choice(jobs), "position": pos, "attrs": attrs, "overall": now,
            "potential": clamp(max(now, now + youth * r.uniform(1, 3.5) + r.gauss(0, 4))),
        })
    return tuple(out)


def footballer(seed: str, pid: str) -> dict:
    """Raises KeyError for ids that do not exist."""
    rid, _, i = pid.partition("~")
    people = footballers(seed, rid)
    if not i.isdigit() or int(i) >= len(people):
        raise KeyError(pid)
    return people[int(i)]


def club_names(seed: str, rid: str, n: int = 4) -> list[str]:
    reg = region(seed, rid)
    r = rng(seed, rid, "clubs")
    patterns = CLUB_PATTERNS.get(reg.locale.split("_")[0], CLUB_PATTERNS["default"])
    return [p.format(p=reg.name) for p in r.sample(patterns, min(n, len(patterns)))]
