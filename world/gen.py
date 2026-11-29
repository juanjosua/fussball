"""Deterministic world generator.

Everything derives from (seed, region id), so nothing is stored: a region is rebuilt identically
whenever it is asked for. Region ids are paths: "w" is the world, "w.2" its third continent,
"w.2.0.5" the sixth province of that continent's first nation, and so on.
"""
import hashlib
import random
from dataclasses import dataclass
from functools import lru_cache

LEVELS = ["world", "continent", "nation", "province", "city", "district"]
CHILDREN = {"world": (5, 6), "continent": (6, 10), "nation": (4, 8), "province": (3, 8), "city": (4, 10)}
WORLD_POPULATION = 900_000_000

CLIMATES = ["tropical", "arid", "warm temperate", "temperate", "continental", "cold"]
TERRAINS = ["coastal", "plains", "hills", "mountain", "river valley", "forest"]
TERRAIN_BIAS = {"coastal": "strength", "plains": "pace", "hills": "stamina", "mountain": "stamina",
                "river valley": "passing", "forest": "agility"}
ATTRS = ["pace", "stamina", "strength", "agility", "technique", "passing", "vision", "aerial", "composure"]
URBAN_JOBS = ["student", "office worker", "shop assistant", "driver", "cook", "builder", "mechanic", "courier"]
RURAL_JOBS = ["student", "farmer", "fisher", "miner", "carpenter", "herder", "mill worker", "mechanic"]

ONSETS = ["b", "c", "d", "f", "g", "h", "j", "k", "l", "m", "n", "p", "r", "s", "t", "v", "w", "z",
          "br", "dr", "kr", "tr", "st", "sh", "th", "ch", "gr", "pl", "y", "kh", "sv", "ts"]
VOWELS = ["a", "e", "i", "o", "u", "ae", "ai", "ou", "ei", "y", "ia", "oa"]
CODAS = ["n", "r", "s", "l", "k", "m", "t", "nd", "rk", "sh", "x", "th", "ng"]


def rng(seed: str, *parts) -> random.Random:
    digest = hashlib.sha256(":".join([seed, *map(str, parts)]).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def clamp(v: float) -> int:
    return max(1, min(100, round(v)))


@dataclass(frozen=True)
class Culture:
    id: str
    name: str
    onsets: tuple
    vowels: tuple
    codas: tuple
    syllables: tuple  # (min, max) per word
    coda_chance: float
    place_suffixes: tuple
    club_words: tuple


BLOCKED = ("shit", "fuk", "fuc", "cunt", "nig", "dick", "cock", "piss", "slut", "whor", "rape", "nazi", "kkk", "tits")


def word(r: random.Random, c: Culture, syllables: int | None = None) -> str:
    while True:  # re-roll rude words; stays deterministic because it keeps drawing from the same rng
        n = syllables or r.randint(*c.syllables)
        parts = [r.choice(c.onsets) + r.choice(c.vowels) for _ in range(n)]
        if r.random() < c.coda_chance:
            parts[-1] += r.choice(c.codas)
        w = "".join(parts)
        if not any(b in w for b in BLOCKED):
            return w.capitalize()


def _finish(r: random.Random, cid: str, onsets, vowels, codas, syllables, coda_chance) -> Culture:
    base = Culture(cid, "", tuple(onsets), tuple(vowels), tuple(codas), syllables, coda_chance, (), ())
    return Culture(cid, word(r, base, 2), base.onsets, base.vowels, base.codas, syllables, coda_chance,
                   tuple(word(r, base, 1).lower() for _ in range(3)),
                   tuple(word(r, base, r.randint(1, 2)) for _ in range(4)))


@lru_cache(maxsize=4096)
def culture(seed: str, cid: str) -> Culture:
    """Continents (and the world) get a family; each nation mutates its continent's family,
    so neighbouring nations share sound roots."""
    r = rng(seed, "culture", cid)
    depth = cid.count(".")
    if depth <= 1:
        return _finish(r, cid, r.sample(ONSETS, 10), r.sample(VOWELS, 4), r.sample(CODAS, 4),
                       (r.choice([1, 2]), r.choice([2, 3, 3, 4])), r.uniform(0.15, 0.6))
    family = culture(seed, cid.rsplit(".", 1)[0])
    onsets = list(family.onsets)
    for _ in range(3):
        onsets[r.randrange(len(onsets))] = r.choice(ONSETS)
    vowels = list(family.vowels)
    vowels[r.randrange(len(vowels))] = r.choice(VOWELS)
    lo, hi = family.syllables
    return _finish(r, cid, onsets, vowels, family.codas, (lo, max(lo, hi + r.choice([-1, 0, 0, 1]))),
                   min(0.8, max(0.05, family.coda_chance + r.uniform(-0.15, 0.15))))


@dataclass(frozen=True)
class Region:
    id: str
    level: str
    name: str
    culture_id: str
    population: int
    football_culture: int
    wealth: int
    climate: str | None
    terrain: str | None
    urban: int | None  # 0 rural .. 100 dense city; cities and districts only
    talent_bias: tuple
    child_count: int

    @property
    def parent_id(self) -> str | None:
        return self.id.rsplit(".", 1)[0] if "." in self.id else None


def _child_count(r: random.Random, level: str) -> int:
    return r.randint(*CHILDREN[level]) if level in CHILDREN else 0


@lru_cache(maxsize=65536)
def region(seed: str, rid: str) -> Region:
    """Build one region from its parent. Raises KeyError for ids that do not exist."""
    if rid == "w":
        r = rng(seed, rid)
        return Region("w", "world", word(r, culture(seed, "w"), 2), "w", WORLD_POPULATION, 50, 50,
                      None, None, None, (), _child_count(r, "world"))

    parent_id, _, idx = rid.rpartition(".")
    if not parent_id or not idx.isdigit():
        raise KeyError(rid)
    parent = region(seed, parent_id)
    i = int(idx)
    if i >= parent.child_count:
        raise KeyError(rid)

    level = LEVELS[LEVELS.index(parent.level) + 1]
    r = rng(seed, rid)
    weights = [rng(seed, parent_id, "w", k).uniform(0.3, 3) for k in range(parent.child_count)]
    population = max(200, round(parent.population * weights[i] / sum(weights)))
    cid = rid if level in ("continent", "nation") else ".".join(rid.split(".")[:3])
    c = culture(seed, cid)

    if level == "continent":
        # spread continents across climate bands like latitudes, with a little jitter
        band = round(i * (len(CLIMATES) - 1) / max(1, parent.child_count - 1)) + r.choice([-1, 0, 0, 1])
        climate, terrain, urban = CLIMATES[max(0, min(len(CLIMATES) - 1, band))], None, None
        football, wealth = r.uniform(30, 85), r.uniform(20, 85)
    else:
        football = parent.football_culture + r.gauss(0, 12)
        wealth = parent.wealth + r.gauss(0, 12)
        k = CLIMATES.index(parent.climate)
        climate = CLIMATES[max(0, min(len(CLIMATES) - 1, k + r.choice([-1, 0, 0, 1])))] if level == "nation" else parent.climate
        keep = {"province": 0.0, "city": 0.6, "district": 0.8}  # chance to inherit parent's terrain
        terrain = None
        if level in keep:
            terrain = parent.terrain if parent.terrain and r.random() < keep[level] else r.choice(TERRAINS)
        urban = None
        if level == "city":
            urban = clamp(r.uniform(25, 100))
        elif level == "district":
            urban = clamp(parent.urban + r.gauss(0, 25))

    bias = (TERRAIN_BIAS[terrain], r.choice(ATTRS)) if terrain else ()
    name = word(r, c)
    if level in ("province", "city", "district") and r.random() < 0.35:
        name += r.choice(c.place_suffixes)
    return Region(rid, level, name, cid, population, clamp(football), clamp(wealth), climate, terrain, urban,
                  tuple(dict.fromkeys(bias)), _child_count(r, level))


def children(seed: str, rid: str) -> list[Region]:
    return [region(seed, f"{rid}.{i}") for i in range(region(seed, rid).child_count)]


def ancestors(seed: str, rid: str) -> list[Region]:
    parts = rid.split(".")
    return [region(seed, ".".join(parts[:n])) for n in range(1, len(parts))]


def locals_sample(seed: str, rid: str, n: int = 12) -> list[dict]:
    """A few residents of a district: just names, age and job for now (no football attributes yet)."""
    reg = region(seed, rid)
    c = culture(seed, reg.culture_id)
    r = rng(seed, rid, "people")
    jobs = URBAN_JOBS if (reg.urban or 0) >= 50 else RURAL_JOBS
    return [{"name": f"{word(r, c)} {word(r, c)}", "age": r.randint(15, 34), "job": r.choice(jobs)} for _ in range(n)]


def club_names(seed: str, rid: str, n: int = 4) -> list[str]:
    reg = region(seed, rid)
    c = culture(seed, reg.culture_id)
    r = rng(seed, rid, "clubs")
    styles = [lambda: f"{reg.name} {r.choice(c.club_words)}", lambda: f"{r.choice(c.club_words)} {reg.name}",
              lambda: f"{word(r, c)} {r.choice(c.club_words)}"]
    return list(dict.fromkeys(r.choice(styles)() for _ in range(n * 2)))[:n]
