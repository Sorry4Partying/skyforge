from collections import Counter
from dataclasses import replace

import pytest

from skyforge.assign import Scenario, solve_assignment
from skyforge.explain import explain_tradeoff
from skyforge.scenarios import compare, run_scenarios, standard_scenarios
from skyforge.schedule import DAY, DEFAULT_FLEET, FleetType, Flight, Schedule, Station, generate_schedule


@pytest.fixture(scope="module")
def sched():
    return generate_schedule()


def test_schedule_is_balanced(sched):
    # Every spoke has as many departures as arrivals, so a daily cycle exists.
    out = Counter(f.origin for f in sched.flights)
    inc = Counter(f.dest for f in sched.flights)
    assert out == inc
    assert all(0 <= f.dep < DAY and f.block > 0 and f.demand > 0 for f in sched.flights)


def test_base_plan_covers_every_flight(sched):
    res = solve_assignment(sched, Scenario("base", DEFAULT_FLEET))
    assert res.status == "optimal"
    assert set(res.assignment) == {f.id for f in sched.flights}
    assert "CANCELLED" not in res.assignment.values()
    for ft in DEFAULT_FLEET:
        assert res.aircraft_used[ft.name] <= ft.count
    assert res.tons_carried <= res.tons_offered


def test_heavy_goes_on_dense_legs(sched):
    res = solve_assignment(sched, Scenario("base", DEFAULT_FLEET))
    densest = max(sched.flights, key=lambda f: f.demand)
    assert res.assignment[densest.id] == "Heavy-90"


def test_tiny_rotation_respects_fleet_count():
    """One out-and-back needs exactly one aircraft; with zero aircraft it must cancel."""
    st = {"HUB": Station("HUB", 0, 0, True), "A": Station("A", 1, 0)}
    flights = [Flight("out", "HUB", "A", 60, 60, 10), Flight("back", "A", "HUB", 300, 60, 10)]
    sched = Schedule("HUB", st, flights)
    one = solve_assignment(sched, Scenario("one", (FleetType("T", 20, 1000, 1),)))
    assert one.assignment == {"out": "T", "back": "T"} and one.aircraft_used == {"T": 1}
    assert one.operating_cost == pytest.approx(2000)
    none = solve_assignment(sched, Scenario("none", (FleetType("T", 20, 1000, 0),)))
    assert set(none.assignment.values()) == {"CANCELLED"}


def test_overnight_flight_counts_toward_fleet():
    """A rotation that is airborne at midnight still needs an aircraft at the count time."""
    st = {"HUB": Station("HUB", 0, 0, True), "A": Station("A", 1, 0)}
    flights = [Flight("late", "HUB", "A", 23 * 60, 120, 5), Flight("early", "A", "HUB", 6 * 60, 120, 5)]
    res = solve_assignment(Schedule("HUB", st, flights), Scenario("x", (FleetType("T", 20, 1000, 1),)))
    assert "CANCELLED" not in res.assignment.values() and res.aircraft_used == {"T": 1}


def test_scenarios_move_in_the_expected_direction(sched):
    base, aog, peak, gates = run_scenarios(sched, standard_scenarios(gates=7))
    assert aog.total_cost >= base.total_cost - 1e-6  # fewer aircraft never helps
    assert peak.tons_offered == pytest.approx(base.tons_offered * 1.25, rel=1e-3)
    assert gates.total_cost >= base.total_cost - 1e-6
    assert gates.peak_hub_ground <= 7


def test_fewer_heavies_increases_spill(sched):
    fleet = tuple(replace(f, count=0) if f.name == "Heavy-90" else f for f in DEFAULT_FLEET)
    base = solve_assignment(sched, Scenario("base", DEFAULT_FLEET))
    no_heavy = solve_assignment(sched, Scenario("no-heavy", fleet))
    assert no_heavy.spill_cost > base.spill_cost


def test_mock_explainer(sched):
    base, aog, *_ = run_scenarios(sched, standard_scenarios())
    text, backend = explain_tradeoff(compare(base, aog))
    assert backend == "mock"
    assert "aog-1xHeavy-90" in text and "total cost" in text


def test_grok_explainer_uses_xai_endpoint(sched, monkeypatch):
    """The live path calls the xAI OpenAI-compatible endpoint (stubbed here, no network)."""
    from types import SimpleNamespace as NS

    import openai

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
    base, aog, *_ = run_scenarios(sched, standard_scenarios())
    text, backend = explain_tradeoff(compare(base, aog), model="grok-test")
    assert text == "- explained" and backend == "xai:grok-test"
    msgs = seen.pop("messages")
    assert seen == {"base_url": "https://api.x.ai/v1", "model": "grok-test"}
    import json

    from skyforge.explain import SYSTEM

    assert msgs[0] == {"role": "system", "content": SYSTEM}
    assert json.loads(msgs[1]["content"])["delta"] == compare(base, aog)["delta"]


def test_web_export_matches_solver(sched):
    import json
    from pathlib import Path

    from skyforge.webexport import build_payload, sample_profile

    p = build_payload(sched)
    assert p["order"][0] == "base" and len(p["order"]) == 4
    base = solve_assignment(sched, Scenario("base", DEFAULT_FLEET))
    assert p["scenarios"]["base"]["kpis"]["total_cost"] == round(base.total_cost)
    for name, s in p["scenarios"].items():
        assert {f["id"] for f in p["flights"]} == set(s["flights"]), name
        for a in s["flights"].values():
            assert 0 <= a["carried"] <= a["demand"] + 1e-9
        carried = sum(a["carried"] for a in s["flights"].values())
        assert carried == pytest.approx(s["kpis"]["tons_carried"], abs=0.2), name
        assert max(s["hub_ground"]) == s["kpis"]["peak_aircraft_on_ground_at_hub"], name
        if s["hub_gates"] is not None:
            assert max(s["hub_ground"]) <= s["hub_gates"]
    json.dumps(p)
    assert sample_profile([(60, 2), (600, 5)], step=360) == [5, 2, 5, 5, 5]
    committed = json.loads((Path(__file__).resolve().parents[1] / "docs" / "data" / "skyforge.json").read_text())
    assert committed["meta"]["data"] == "synthetic" and committed["order"] == p["order"]
