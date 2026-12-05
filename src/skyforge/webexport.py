"""Export real SkyForge runs to JSON for the animated web dashboard in ``docs/``.

The dashboard does no modelling of its own. Every aircraft it animates, every cost it
counts and every gate-occupancy curve it draws comes from a solve of the
fleet-assignment MILP written here by ``skyforge export-web``. All data is synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import __version__
from .assign import AssignmentResult, Scenario
from .explain import mock_explanation
from .scenarios import compare, run_scenarios, standard_scenarios
from .schedule import DAY, DEFAULT_FLEET, FleetType, Schedule, generate_schedule

PROFILE_STEP = 10  # minutes between samples of the hub ground profile


def sample_profile(events: list[tuple[int, int]], step: int = PROFILE_STEP) -> list[int]:
    """Aircraft on the ground at the hub on a regular grid over one cyclic day.

    The value at minute ``t`` is the ground count after the latest event at or before ``t``;
    before the first event of the day it is the count after the last event (the cycle wraps).
    """
    if not events:
        return [0] * (DAY // step + 1)
    out: list[int] = []
    for t in range(0, DAY + 1, step):
        prior = [n for m, n in events if m <= t]
        out.append(prior[-1] if prior else events[-1][1])
    return out


def _label(sc: Scenario, fleet: tuple[FleetType, ...]) -> str:
    if sc.name == "base":
        return "Base plan"
    if sc.demand_factor != 1.0:
        return f"Peak demand +{round((sc.demand_factor - 1) * 100)}%"
    if sc.hub_gates is not None:
        return f"Hub gates = {sc.hub_gates}"
    lost = [f.name for f, g in zip(fleet, sc.fleet, strict=True) if g.count < f.count]
    return f"AOG: 1x {lost[0]}" if lost else sc.name


def _scenario_payload(
    sched: Schedule, sc: Scenario, res: AssignmentResult, base: AssignmentResult, fleet: tuple[FleetType, ...]
) -> dict[str, Any]:
    caps = {f.name: f.capacity for f in sc.fleet}
    flights: dict[str, dict[str, Any]] = {}
    for fl in sched.flights:
        demand = round(fl.demand * sc.demand_factor, 1)
        assigned = res.assignment.get(fl.id, "CANCELLED")
        carried = 0.0 if assigned == "CANCELLED" else min(demand, caps[assigned])
        flights[fl.id] = {"fleet": assigned, "demand": demand, "carried": round(carried, 1)}
    cmp = compare(base, res)
    return {
        "name": res.scenario,
        "label": _label(sc, fleet),
        "status": res.status,
        "demand_factor": sc.demand_factor,
        "hub_gates": sc.hub_gates,
        "kpis": res.summary(),
        "fleet_available": res.fleet_available,
        "flights": flights,
        "hub_ground": sample_profile(res.hub_ground_profile),
        "delta_vs_base": cmp["delta"],
        "reassigned": sorted(cmp["reassigned_flights"]),
        "explanation": None if res is base else mock_explanation(cmp),
    }


def build_payload(sched: Schedule, fleet: tuple[FleetType, ...] = DEFAULT_FLEET, gates: int = 7) -> dict[str, Any]:
    scenarios = standard_scenarios(fleet, gates=gates)
    results = run_scenarios(sched, scenarios)
    base = results[0]
    return {
        "meta": {
            "project": "skyforge",
            "version": __version__,
            "data": "synthetic",
            "solver": "OR-Tools SCIP (pywraplp)",
            "explainer": "offline template (Grok writes these when XAI_API_KEY is set)",
            "note": "All values are produced by skyforge export-web from a seeded synthetic schedule.",
        },
        "hub": sched.hub,
        "min_turn": sched.min_turn,
        "profile_step": PROFILE_STEP,
        "stations": [{"code": s.code, "x": s.x, "y": s.y, "hub": s.is_hub} for s in sched.stations.values()],
        "fleet": [
            {"name": f.name, "capacity": f.capacity, "cost_per_block_hour": f.cost_per_block_hour, "count": f.count}
            for f in fleet
        ],
        "flights": [
            {"id": f.id, "origin": f.origin, "dest": f.dest, "dep": f.dep, "block": f.block, "demand": f.demand}
            for f in sched.flights
        ],
        "scenarios": {
            res.scenario: _scenario_payload(sched, sc, res, base, fleet)
            for sc, res in zip(scenarios, results, strict=True)
        },
        "order": [r.scenario for r in results],
    }


def write_payload(path: Path, seed: int = 21, spokes: int = 8, gates: int = 7) -> dict[str, Any]:
    payload = build_payload(generate_schedule(n_spokes=spokes, seed=seed), gates=gates)
    payload["meta"]["seed"] = seed
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1) + "\n")
    return payload
