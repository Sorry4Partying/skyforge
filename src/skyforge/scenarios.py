"""What-if scenarios and side-by-side comparison."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .assign import AssignmentResult, Scenario, solve_assignment
from .schedule import DEFAULT_FLEET, FleetType, Schedule


def standard_scenarios(fleet: tuple[FleetType, ...] = DEFAULT_FLEET, gates: int = 7) -> list[Scenario]:
    heavy = max(fleet, key=lambda f: f.capacity)
    aog = tuple(replace(f, count=max(0, f.count - 1)) if f is heavy else f for f in fleet)
    return [
        Scenario("base", fleet),
        Scenario(f"aog-1x{heavy.name}", aog),
        Scenario("peak+25%", fleet, demand_factor=1.25),
        Scenario(f"hub-gates={gates}", fleet, hub_gates=gates),
    ]


def run_scenarios(schedule: Schedule, scenarios: list[Scenario]) -> list[AssignmentResult]:
    return [solve_assignment(schedule, s) for s in scenarios]


def compare(base: AssignmentResult, alt: AssignmentResult) -> dict[str, Any]:
    changed = {
        k: {"base": base.assignment.get(k), "scenario": v}
        for k, v in alt.assignment.items()
        if base.assignment.get(k) != v
    }
    return {
        "base": base.summary(),
        "scenario": alt.summary(),
        "delta": {
            "total_cost": round(alt.total_cost - base.total_cost),
            "operating_cost": round(alt.operating_cost - base.operating_cost),
            "spill_cost": round(alt.spill_cost - base.spill_cost),
            "cancel_cost": round(alt.cancel_cost - base.cancel_cost),
            "tons_carried": round(alt.tons_carried - base.tons_carried, 1),
        },
        "reassigned_flights": changed,
    }
