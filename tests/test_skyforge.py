import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from skyforge.assign import Scenario, solve_assignment
from skyforge.explain import explain_tradeoff
from skyforge.geo import haversine_km, project
from skyforge.scenarios import compare, run_scenarios, standard_scenarios
from skyforge.schedule import (
    DAY,
    DEFAULT_FLEET,
    FEEDERS,
    KG_PER_PIECE,
    PIECES_1DA,
    PIECES_2DA,
    SUPER_HUBS,
    FleetType,
    Flight,
    Schedule,
    Station,
    airport_table,
    generate_schedule,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def sched():
    return generate_schedule()


@pytest.fixture(scope="module")
def results(sched):
    return run_scenarios(sched, standard_scenarios())


def _st(code, kind="gateway", lon=-90.0, lat=38.0):
    x, y = project(lon, lat)
    return Station(code, kind, code, lon, lat, x, y)


# ------------------------------------------------------------------ geography + schedule


def test_projection_and_distances_are_sane():
    a = airport_table()
    sdf, ont = a["SDF"], a["ONT"]
    km = haversine_km(sdf["lon"], sdf["lat"], ont["lon"], ont["lat"])
    assert 2700 < km < 2900  # Louisville to Ontario CA is about 2,800 km
    x_ont, _ = project(ont["lon"], ont["lat"])
    x_sdf, _ = project(sdf["lon"], sdf["lat"])
    assert 0 < x_ont < x_sdf < 960  # west is left in the shared 960x600 frame


def test_stations_are_real_airports(sched):
    table = airport_table()
    assert set(SUPER_HUBS) <= set(sched.stations)
    for st in sched.stations.values():
        assert st.code in table
        assert 24 < st.lat < 50 and -125 < st.lon < -66  # contiguous US
    assert set(FEEDERS) <= {c for c, s in sched.stations.items() if s.kind == "feeder"}


def test_schedule_is_balanced(sched):
    out = Counter(f.origin for f in sched.flights)
    inc = Counter(f.dest for f in sched.flights)
    assert out == inc  # every station sends as many sections as it receives, so a daily cycle exists
    assert all(0 <= f.dep < DAY and f.block > 0 and f.demand > 0 for f in sched.flights)
    assert all(0.0 <= f.share_1da <= 1.0 for f in sched.flights)


def test_tonnage_is_consistent_with_pieces(sched):
    """Air volume is millions of pieces at a stated kg/piece; every piece rides >= 1 leg."""
    tons = sched.tons_by_product()
    pieces = {k: v * 1000 / KG_PER_PIECE for k, v in tons.items()}
    # Every 1DA piece flies at least once (origin->hub) and at most a few legs.
    assert PIECES_1DA <= pieces["1DA"] <= 4 * PIECES_1DA
    assert pieces["2DA"] <= 4 * PIECES_2DA
    assert 1.0e6 < PIECES_1DA < 2.0e6 and 2.0e6 < PIECES_2DA < 3.0e6
    assert sum(f.pieces for f in sched.flights) == pytest.approx(sum(pieces.values()), rel=1e-9)


# ------------------------------------------------------------------ MILP behaviour


def test_base_plan_covers_every_flight(sched, results):
    res = results[0]
    assert res.status == "optimal"
    assert set(res.assignment) == {f.id for f in sched.flights}
    assert "CANCELLED" not in res.assignment.values()
    for ft in DEFAULT_FLEET:
        assert res.aircraft_used[ft.name] <= ft.count
    assert res.tons_carried <= res.tons_offered
    assert res.load_factor_capture > 0.97


def test_heavy_goes_on_dense_legs(sched, results):
    res = results[0]
    dense = sorted(sched.flights, key=lambda f: f.demand, reverse=True)[:10]
    assert Counter(res.assignment[f.id] for f in dense)["Heavy-100"] >= 8


def test_tiny_rotation_respects_fleet_count():
    """One out-and-back needs exactly one aircraft; with zero aircraft it must cancel."""
    st = {"HUB": _st("HUB", "superhub"), "A": _st("A", lon=-85.0)}
    flights = [Flight("out", "HUB", "A", 60, 60, 10), Flight("back", "A", "HUB", 300, 60, 10)]
    sched = Schedule(("HUB",), st, flights)
    one = solve_assignment(sched, Scenario("one", (FleetType("T", 20, 1000, 1),)))
    assert one.assignment == {"out": "T", "back": "T"} and one.aircraft_used == {"T": 1}
    assert one.operating_cost == pytest.approx(2000)
    none = solve_assignment(sched, Scenario("none", (FleetType("T", 20, 1000, 0),)))
    assert set(none.assignment.values()) == {"CANCELLED"}


def test_overnight_flight_counts_toward_fleet():
    """A rotation that is airborne at midnight still needs an aircraft at the count time."""
    st = {"HUB": _st("HUB", "superhub"), "A": _st("A", lon=-85.0)}
    flights = [Flight("late", "HUB", "A", 23 * 60, 120, 5), Flight("early", "A", "HUB", 6 * 60, 120, 5)]
    res = solve_assignment(Schedule(("HUB",), st, flights), Scenario("x", (FleetType("T", 20, 1000, 1),)))
    assert "CANCELLED" not in res.assignment.values() and res.aircraft_used == {"T": 1}


def test_spill_is_product_aware():
    """2-Day Air is bumped before Next-Day Air, and the MILP prices it that way."""
    fl = Flight("f", "HUB", "A", 60, 60, demand=30, share_1da=0.5)
    sc = Scenario()
    assert sc.spill(fl, 20) == (0.0, 10.0)  # 10 t over: all 2DA
    assert sc.spill(fl, 10) == (5.0, 15.0)  # 20 t over: 15 t of 2DA, then 5 t of 1DA
    assert sc.spill_cost_of(fl, 10) == pytest.approx(5 * sc.spill_cost_1da + 15 * sc.spill_cost_2da)
    st = {"HUB": _st("HUB", "superhub"), "A": _st("A", lon=-85.0)}
    flights = [Flight("out", "HUB", "A", 60, 60, 30, 0.5), Flight("back", "A", "HUB", 300, 60, 30, 0.5)]
    res = solve_assignment(Schedule(("HUB",), st, flights), Scenario("s", (FleetType("Small", 20, 1000, 1),)))
    assert res.tons_spilled_2da == pytest.approx(20) and res.tons_spilled_1da == pytest.approx(0)


def test_ramp_limit_is_respected():
    """Two aircraft sit at the hub overnight; a 1-position ramp forces a cancellation pair."""
    st = {"HUB": _st("HUB", "superhub"), "A": _st("A", lon=-85.0), "B": _st("B", lon=-95.0)}
    flights = [
        Flight("a_in", "A", "HUB", 22 * 60, 60, 10),
        Flight("b_in", "B", "HUB", 22 * 60, 60, 10),
        Flight("a_out", "HUB", "A", 4 * 60, 60, 10),
        Flight("b_out", "HUB", "B", 4 * 60, 60, 10),
    ]
    sched = Schedule(("HUB",), st, flights)
    fleet = (FleetType("T", 20, 1000, 2),)
    free = solve_assignment(sched, Scenario("free", fleet))
    assert free.peak_hub_ground["HUB"] == 2 and "CANCELLED" not in free.assignment.values()
    tight = solve_assignment(sched, Scenario("tight", fleet, hub_gates={"HUB": 1}))
    assert tight.peak_hub_ground["HUB"] <= 1
    assert list(tight.assignment.values()).count("CANCELLED") == 2


def test_scenarios_move_in_the_expected_direction(results):
    base, aog, peak, ramp = results
    assert aog.total_cost >= base.total_cost - 1e-6  # fewer aircraft never helps
    assert peak.tons_offered == pytest.approx(base.tons_offered * 1.25, rel=1e-3)
    assert ramp.total_cost >= base.total_cost - 1e-6
    assert ramp.peak_hub_ground["SDF"] <= 44 < base.peak_hub_ground["SDF"]
    # 1DA is protected: under peak, 2DA absorbs the spill first
    assert peak.tons_spilled_2da > peak.tons_spilled_1da


def test_fewer_heavies_increases_spill(sched, results):
    fleet = tuple(replace(f, count=0) if f.name == "Heavy-100" else f for f in DEFAULT_FLEET)
    no_heavy = solve_assignment(sched, Scenario("no-heavy", fleet))
    assert no_heavy.spill_cost > results[0].spill_cost


# ------------------------------------------------------------------ explainer


def test_mock_explainer(results):
    base, aog, *_ = results
    text, backend = explain_tradeoff(compare(base, aog))
    assert backend == "mock"
    assert "aog-6xHeavy-100" in text and "total cost" in text and "M" in text


def test_grok_explainer_uses_xai_endpoint(results, monkeypatch):
    """The live path calls the xAI OpenAI-compatible endpoint (stubbed here, no network)."""
    from types import SimpleNamespace as NS

    import openai

    from skyforge.explain import SYSTEM

    seen = {}

    class FakeClient:
        def __init__(self, api_key, base_url):
            seen["base_url"] = base_url
            self.chat = NS(completions=NS(create=self.create))

        def create(self, **kw):
            seen["model"] = kw["model"]
            seen["messages"] = kw["messages"]
            return NS(choices=[NS(message=NS(content="- explained"))])

    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    base, aog, *_ = results
    text, backend = explain_tradeoff(compare(base, aog), model="grok-test")
    assert text == "- explained" and backend == "xai:grok-test"
    msgs = seen.pop("messages")
    assert seen == {"base_url": "https://api.x.ai/v1", "model": "grok-test"}
    assert msgs[0] == {"role": "system", "content": SYSTEM}
    assert json.loads(msgs[1]["content"])["delta"] == compare(base, aog)["delta"]


# ------------------------------------------------------------------ dashboard contract


def test_web_export_matches_solver(sched, results):
    from skyforge.webexport import build_payload, sample_profile

    p = build_payload(sched)
    assert p["order"][0] == "base" and len(p["order"]) == 4
    assert p["meta"]["data"] == "synthetic" and p["meta"]["kg_per_piece"] == KG_PER_PIECE
    assert p["scenarios"]["base"]["kpis"]["total_cost"] == round(results[0].total_cost)
    assert p["scenarios"]["base"]["kpis"]["piece_legs_carried"] > 5e6  # millions of pieces
    for f in p["flights"]:
        assert f"{f['origin']}-{f['dest']}" in p["routes"]
    for name, s in p["scenarios"].items():
        assert len(s["flights"]) == len(p["flights"]), name
        for idx, demand, carried in s["flights"]:
            assert -1 <= idx < len(p["fleet"]) and 0 <= carried <= demand + 1e-9
        carried = sum(r[2] for r in s["flights"])
        assert carried == pytest.approx(s["kpis"]["tons_carried"], abs=0.5), name
        for hub, prof in s["hub_ground"].items():
            assert max(prof) == s["kpis"]["peak_aircraft_on_ground"][hub], (name, hub)
            if s["hub_gates"] and hub in s["hub_gates"]:
                assert max(prof) <= s["hub_gates"][hub]
    json.dumps(p)
    assert sample_profile([(60, 2), (600, 5)], step=360) == [5, 2, 5, 5, 5]
    committed = json.loads((ROOT / "docs" / "data" / "skyforge.json").read_text())
    assert committed["meta"]["data"] == "synthetic" and committed["order"] == p["order"]
    # same optimum within MIP gap, even if another solver build picks an alternative optimal plan
    for name in p["order"]:
        got, want = committed["scenarios"][name]["kpis"]["total_cost"], p["scenarios"][name]["kpis"]["total_cost"]
        assert got == pytest.approx(want, rel=1e-3), name
