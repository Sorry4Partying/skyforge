"""Export real SkyForge runs to JSON for the animated web dashboard in ``docs/``.

The dashboard does no modelling of its own. Every aircraft it animates, every cost it counts and
every ramp-occupancy curve it draws comes from a solve of the fleet-assignment MILP written here by
``skyforge export-web``. Airport locations are real; every volume, time and cost is synthetic.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import __version__
from .assign import AssignmentResult, Scenario
from .explain import mock_explanation
from .geo import project, projected_arc
from .scenarios import compare, run_scenarios, standard_scenarios
from .schedule import DAY, DEFAULT_FLEET, KG_PER_PIECE, FleetType, Schedule, airport_table, generate_schedule

PROFILE_STEP = 10  # minutes between samples of the hub ground profile


def sample_profile(events: list[tuple[int, int]], step: int = PROFILE_STEP) -> list[int]:
    """Aircraft on the ground at a hub on a regular grid over one cyclic day.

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
        return f"Peak season +{round((sc.demand_factor - 1) * 100)}%"
    if sc.hub_gates:
        return "Ramp limit: " + ", ".join(f"{h} {n} positions" for h, n in sc.hub_gates.items())
    lost = [(f.name, f.count - g.count) for f, g in zip(fleet, sc.fleet, strict=True) if g.count < f.count]
    return f"AOG: {lost[0][1]}× {lost[0][0]}" if lost else sc.name


def _scenario_payload(
    sched: Schedule, sc: Scenario, res: AssignmentResult, base: AssignmentResult, fleet: tuple[FleetType, ...]
) -> dict[str, Any]:
    caps = {f.name: f.capacity for f in sc.fleet}
    index = {f.name: i for i, f in enumerate(fleet)}
    rows = []
    for fl in sched.flights:
        demand = fl.demand * sc.demand_factor
        assigned = res.assignment.get(fl.id, "CANCELLED")
        carried = 0.0 if assigned == "CANCELLED" else min(demand, caps[assigned])
        rows.append([index.get(assigned, -1), round(demand, 2), round(carried, 2)])
    cmp = compare(base, res)
    return {
        "name": res.scenario,
        "label": _label(sc, fleet),
        "status": res.status,
        "demand_factor": sc.demand_factor,
        "hub_gates": sc.hub_gates,
        "kpis": res.summary(),
        "fleet_available": res.fleet_available,
        "flights": rows,
        "hub_ground": {h: sample_profile(p) for h, p in res.hub_ground_profile.items()},
        "delta_vs_base": cmp["delta"],
        "reassigned": sorted(cmp["reassigned_flights"]),
        "explanation": None if res is base else mock_explanation(cmp),
        "solve_seconds": round(res.solve_seconds, 3),
    }


def build_payload(
    sched: Schedule,
    fleet: tuple[FleetType, ...] = DEFAULT_FLEET,
    gates: dict[str, int] | None = None,
    aog: int | None = None,
) -> dict[str, Any]:
    scenarios = standard_scenarios(fleet, gates=gates) if aog is None else standard_scenarios(fleet, gates, aog)
    results = run_scenarios(sched, scenarios)
    base = results[0]
    routes: dict[str, list[list[float]]] = {}
    for f in sched.flights:
        key = f"{f.origin}-{f.dest}"
        if key not in routes:
            so, sd = sched.stations[f.origin], sched.stations[f.dest]
            routes[key] = projected_arc(so.lon, so.lat, sd.lon, sd.lat, 18)
    roles = {s.code: s.kind for s in sched.stations.values()}
    airports = []
    for code, a in airport_table().items():
        x, y = project(float(a["lon"]), float(a["lat"]))
        airports.append(
            {
                "code": code,
                "name": a["name"],
                "x": round(x, 1),
                "y": round(y, 1),
                "rank": a["faa_cargo_rank_2023"],
                "state": a["state"],
                "role": roles.get(code),
                "prominent": code == "ONT",
                "mustLabel": a["state"] == "CA" or code in roles,
            }
        )
    tons = sched.tons_by_product()
    return {
        "meta": {
            "project": "skyforge",
            "version": __version__,
            "data": "synthetic",
            "solver": "OR-Tools SCIP (pywraplp)",
            "kg_per_piece": KG_PER_PIECE,
            "explainer": "offline template (Grok writes these when XAI_API_KEY is set)",
            "note": "Airport locations and FAA cargo ranks are real public data. The schedule, fleet, volumes and "
            "costs are synthetic, produced by skyforge export-web from a seeded generator.",
        },
        "hubs": list(sched.hubs),
        "min_turn": sched.min_turn,
        "profile_step": PROFILE_STEP,
        "airports": airports,
        "stations": [
            {"code": s.code, "kind": s.kind, "name": s.name, "x": s.x, "y": s.y} for s in sched.stations.values()
        ],
        "fleet": [
            {"name": f.name, "capacity": f.capacity, "cost_per_block_hour": f.cost_per_block_hour, "count": f.count}
            for f in fleet
        ],
        "offered": {
            "tons": {k: round(v, 1) for k, v in tons.items()},
            "pieces": {k: round(v * 1000 / KG_PER_PIECE) for k, v in tons.items()},
        },
        "routes": routes,
        "flights": [
            {
                "id": f.id,
                "origin": f.origin,
                "dest": f.dest,
                "dep": f.dep,
                "block": f.block,
                "demand": f.demand,
                "share_1da": f.share_1da,
                "bank": f.bank,
            }
            for f in sched.flights
        ],
        "scenarios": {
            res.scenario: _scenario_payload(sched, sc, res, base, fleet)
            for sc, res in zip(scenarios, results, strict=True)
        },
        "order": [r.scenario for r in results],
    }


def write_payload(path: Path, seed: int = 21, gates: dict[str, int] | None = None) -> dict[str, Any]:
    payload = build_payload(generate_schedule(seed=seed), gates=gates)
    payload["meta"]["seed"] = seed
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
    return payload
