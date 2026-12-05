"""What-if scenarios and side-by-side comparison."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .assign import AssignmentResult, Scenario, solve_assignment
from .schedule import DEFAULT_FLEET, FleetType, Schedule

DEFAULT_GATES = {"SDF": 44}  # SDF ramp positions in the ramp scenario (base plan peaks at 49)
DEFAULT_AOG = 6  # large freighters out of service in the AOG scenario


def standard_scenarios(
    fleet: tuple[FleetType, ...] = DEFAULT_FLEET,
    gates: dict[str, int] | None = None,
    aog: int = DEFAULT_AOG,
) -> list[Scenario]:
    gates = dict(DEFAULT_GATES if gates is None else gates)
    heavy = max(fleet, key=lambda f: f.capacity)
    aog_fleet = tuple(replace(f, count=max(0, f.count - aog)) if f is heavy else f for f in fleet)
    ramp = ", ".join(f"{h}={n}" for h, n in gates.items())
    return [
        Scenario("base", fleet),
        Scenario(f"aog-{aog}x{heavy.name}", aog_fleet),
        Scenario("peak+25%", fleet, demand_factor=1.25),
        Scenario(f"ramp-{ramp}", fleet, hub_gates=gates),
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
            "piece_legs_carried": alt.summary()["piece_legs_carried"] - base.summary()["piece_legs_carried"],
            "piece_legs_spilled_1da": alt.summary()["piece_legs_spilled_1da"]
            - base.summary()["piece_legs_spilled_1da"],
            "piece_legs_spilled_2da": alt.summary()["piece_legs_spilled_2da"]
            - base.summary()["piece_legs_spilled_2da"],
        },
        "reassigned_flights": changed,
    }
