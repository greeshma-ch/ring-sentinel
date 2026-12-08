import itertools
import random

from sentinel.entity_graph import EntityGraph, label_free_score


def oracle_components(obs, min_types=2):
    ids = {}
    for acct, dev, ip, em in obs:
        d = ids.setdefault(acct, {"d": set(), "i": set(), "e": set()})
        if dev: d["d"].add(dev)
        if ip: d["i"].add(ip)
        if em: d["e"].add(em)
    parent = {a: a for a in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in itertools.combinations(ids, 2):
        shared = sum(1 for k in "die" if ids[a][k] & ids[b][k])
        if shared >= min_types:
            parent[find(a)] = find(b)
    comps = {}
    for a in ids:
        comps.setdefault(find(a), set()).add(a)
    return {frozenset(c) for c in comps.values()}


def graph_components(g):
    return {frozenset(g._members[r]) for r in g.roots()}


def random_obs(seed, n_accounts=60, n_obs=200):
    rng = random.Random(seed)
    devs = [f"d{i}" for i in range(15)]
    ips = [f"ip{i}" for i in range(15)]
    ems = [f"e{i}" for i in range(20)] + [None]
    return [(f"a{rng.randrange(n_accounts)}", rng.choice(devs), rng.choice(ips), rng.choice(ems))
            for _ in range(n_obs)]


def run(obs, min_types=2):
    g = EntityGraph(min_shared_types=min_types)
    for acct, dev, ip, em in obs:
        g.ingest(acct, device=dev, ip=ip, email=em)
    return g


def test_matches_bruteforce_oracle_on_random_streams():
    for seed in range(40):
        obs = random_obs(seed)
        for min_types in (2, 3):
            assert graph_components(run(obs, min_types)) == oracle_components(obs, min_types)


def test_arrival_order_does_not_change_clusters():
    obs = random_obs(7)
    shuffled = obs[:]
    random.Random(1).shuffle(shuffled)
    assert graph_components(run(obs)) == graph_components(run(shuffled))


def test_single_shared_identifier_does_not_link():
    g = EntityGraph()
    g.ingest("a", device="d1", ip="ip1")
    g.ingest("b", device="d1", ip="ip2")
    assert g.cluster_of("a") != g.cluster_of("b")


def test_ring_is_flagged_and_organic_is_not():
    g = EntityGraph()
    for i in range(8):
        g.ingest(f"ring{i}", device="devR", ip="1.1.1.1", email=f"r{i}@x.com", amount_minor=1000)
    for i in range(10):
        g.ingest(f"org{i}", device=f"dev{i}", ip=f"10.0.0.{i}")
    flagged = g.flagged(threshold=70)
    assert len(flagged) == 1
    assert set(flagged[0]["accounts"]) == {f"ring{i}" for i in range(8)}
    assert flagged[0]["density"] == 1.0


def test_late_identifier_upgrades_edge_weight():
    g = EntityGraph()
    g.ingest("a", device="d", ip="i")
    g.ingest("b", device="d", ip="i")
    before = g.verdict("a")["avg_shared_types"]
    g.ingest("a", email="same@x.com")
    g.ingest("b", email="same@x.com")
    assert g.verdict("a")["avg_shared_types"] > before


def test_score_is_label_free_and_bounded():
    assert 0 <= label_free_score(3, 0.0, 0.0) <= 100
    assert label_free_score(10, 1.0, 3.0) == 100.0
