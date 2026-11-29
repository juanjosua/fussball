import pytest

from world import gen

SEED = "test"


def walk(seed, rid="w", depth=3):
    yield gen.region(seed, rid)
    if depth:
        for c in gen.children(seed, rid):
            yield from walk(seed, c.id, depth - 1)


def test_deterministic():
    gen.region.cache_clear()
    a = [r.name for r in walk(SEED)]
    gen.region.cache_clear()
    gen.culture.cache_clear()
    assert a == [r.name for r in walk(SEED)]


def test_seed_changes_world():
    assert [r.name for r in walk("a", depth=2)] != [r.name for r in walk("b", depth=2)]


def test_levels_and_child_counts():
    for r in walk(SEED, depth=4):
        assert r.level == gen.LEVELS[r.id.count(".")]
        if r.level in gen.CHILDREN:
            lo, hi = gen.CHILDREN[r.level]
            assert lo <= r.child_count <= hi
        assert 1 <= r.football_culture <= 100 and 1 <= r.wealth <= 100


def test_populations_split_parent():
    for r in walk(SEED, depth=3):
        kids = gen.children(SEED, r.id)
        if kids:
            assert abs(sum(k.population for k in kids) - r.population) <= len(kids)


def test_deepest_level_is_district():
    city = "w.0.0.0.0"
    district = gen.children(SEED, city)[0]
    assert district.level == "district" and district.child_count == 0
    assert len(gen.locals_sample(SEED, district.id)) == 12
    assert gen.club_names(SEED, district.id)


@pytest.mark.parametrize("bad", ["", "x", "w.", "w.99", "w.0.abc", "w.0.0.0.0.0.0"])
def test_unknown_ids_raise(bad):
    with pytest.raises(KeyError):
        gen.region(SEED, bad)


def test_nations_share_continent_sounds():
    a, b = (gen.culture(SEED, n.id) for n in gen.children(SEED, "w.0")[:2])
    assert len(set(a.onsets) & set(b.onsets)) >= 4


def test_web_pages():
    from fastapi.testclient import TestClient
    from world.web import app
    c = TestClient(app)
    assert c.get("/w/demo").status_code == 200
    assert c.get("/w/demo/w.0.0.0.0.0").status_code == 200
    assert c.get("/w/demo/w.99").status_code == 404
    assert c.get("/w/bad%20seed").status_code == 400
