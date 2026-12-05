"""Daily fleet-assignment MILP on a time-space network (OR-Tools, SCIP/CBC).

Classic fleet assignment (Hane et al., 1995) with three planning extensions:

* product-aware spill: tons above the assigned type's capacity are lost, 2-Day Air first
  (``spill_cost_2da`` per ton) and Next-Day Air only after that (``spill_cost_1da``);
* cancellation: a flight may be cancelled at a high penalty, which keeps every
  what-if scenario feasible and makes the cost of infeasibility explicit;
* hub ramp positions: aircraft on the ground at a hub at any moment <= ``hub_gates[hub]``.

Variables
    x[k,f] in {0,1}  flight k flown by fleet type f
    c[k]   in {0,1}  flight k cancelled
    g[f,s,i] >= 0 integer  aircraft of type f on the ground at station s after event i
Constraints
    sum_f x[k,f] + c[k] = 1                          cover
    g_prev + arrivals = g_curr + departures          flow balance at every event node
    wrap-around ground arcs + flights in the air at the count time <= fleet count
    sum_f g[f,h,i] <= hub_gates[h]                   ramp capacity at hub h
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ortools.linear_solver import pywraplp

from .schedule import DAY, KG_PER_PIECE, FleetType, Flight, Schedule


@dataclass
class Scenario:
    name: str = "base"
    fleet: tuple[FleetType, ...] = ()
    demand_factor: float = 1.0
    hub_gates: dict[str, int] | None = None  # hub -> ramp positions
    spill_cost_1da: float = 7_000.0  # per ton of Next-Day Air not carried (14 per piece at 2 kg)
    spill_cost_2da: float = 3_000.0  # per ton of 2-Day Air not carried (6 per piece)
    cancel_cost: float = 80_000.0  # per cancelled flight (on top of its spilled demand)

    def spill(self, fl: Flight, capacity: float) -> tuple[float, float]:
        """(1DA tons, 2DA tons) spilled when ``fl`` flies on an aircraft of ``capacity`` tons."""
        excess = max(0.0, fl.demand - capacity)
        two = fl.demand * (1.0 - fl.share_1da)
        s2 = min(excess, two)
        return excess - s2, s2

    def spill_cost_of(self, fl: Flight, capacity: float) -> float:
        s1, s2 = self.spill(fl, capacity)
        return self.spill_cost_1da * s1 + self.spill_cost_2da * s2

    aircraft_day_cost: float = 1.0  # tie-breaker: prefer plans that tie up fewer aircraft


@dataclass
class AssignmentResult:
    scenario: str
    status: str
    total_cost: float = 0.0
    operating_cost: float = 0.0
    spill_cost: float = 0.0
    cancel_cost: float = 0.0
    tons_offered: float = 0.0
    tons_carried: float = 0.0
    tons_spilled_1da: float = 0.0
    tons_spilled_2da: float = 0.0
    assignment: dict[str, str] = field(default_factory=dict)  # flight id -> fleet name or "CANCELLED"
    aircraft_used: dict[str, int] = field(default_factory=dict)
    fleet_available: dict[str, int] = field(default_factory=dict)
    peak_hub_ground: dict[str, int] = field(default_factory=dict)
    # hub -> [(event minute, aircraft on the ground at the hub after that event)], from the MILP's g variables
    hub_ground_profile: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    solve_seconds: float = 0.0

    @property
    def load_factor_capture(self) -> float:
        return self.tons_carried / self.tons_offered if self.tons_offered else 1.0

    def summary(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "status": self.status,
            "total_cost": round(self.total_cost),
            "operating_cost": round(self.operating_cost),
            "spill_cost": round(self.spill_cost),
            "cancel_cost": round(self.cancel_cost),
            "tons_offered": round(self.tons_offered, 1),
            "tons_carried": round(self.tons_carried, 1),
            "piece_legs_offered": round(self.tons_offered * 1000 / KG_PER_PIECE),
            "piece_legs_carried": round(self.tons_carried * 1000 / KG_PER_PIECE),
            "piece_legs_spilled_1da": round(self.tons_spilled_1da * 1000 / KG_PER_PIECE),
            "piece_legs_spilled_2da": round(self.tons_spilled_2da * 1000 / KG_PER_PIECE),
            "demand_captured": round(self.load_factor_capture, 6),
            "cancelled_flights": sorted(k for k, v in self.assignment.items() if v == "CANCELLED"),
            "flights_flown": sum(1 for v in self.assignment.values() if v != "CANCELLED"),
            "aircraft_used": self.aircraft_used,
            "peak_aircraft_on_ground": self.peak_hub_ground,
        }


def _ready(f: Flight, turn: int) -> int:
    return (f.arr + turn) % DAY


def _wraps(f: Flight, turn: int) -> bool:
    """True if the aircraft is still busy (airborne or turning) at the count time 00:00."""
    return f.arr + turn >= DAY


def solve_assignment(schedule: Schedule, scenario: Scenario, time_limit_s: int = 30) -> AssignmentResult:
    sched = schedule.scaled(scenario.demand_factor) if scenario.demand_factor != 1.0 else schedule
    fleet = scenario.fleet
    solver = pywraplp.Solver.CreateSolver("SCIP") or pywraplp.Solver.CreateSolver("CBC")
    if solver is None:  # pragma: no cover
        raise RuntimeError("no MILP solver available in OR-Tools")
    solver.SetTimeLimit(time_limit_s * 1000)
    turn = sched.min_turn

    # Event nodes per station (shared by all fleet types so gate limits can be summed).
    events: dict[str, list[int]] = defaultdict(list)
    for fl in sched.flights:
        events[fl.origin].append(fl.dep)
        events[fl.dest].append(_ready(fl, turn))
    events = {s: sorted(set(ts)) for s, ts in events.items()}
    idx = {s: {t: i for i, t in enumerate(ts)} for s, ts in events.items()}

    x = {(fl.id, ft.name): solver.BoolVar(f"x_{fl.id}_{ft.name}") for fl in sched.flights for ft in fleet}
    c = {fl.id: solver.BoolVar(f"c_{fl.id}") for fl in sched.flights}
    g = {
        (ft.name, s, i): solver.IntVar(0, ft.count, f"g_{ft.name}_{s}_{i}")
        for ft in fleet
        for s, ts in events.items()
        for i in range(len(ts))
    }

    op_cost: dict[tuple[str, str], float] = {}
    spill_t: dict[tuple[str, str], float] = {}
    for fl in sched.flights:
        solver.Add(sum(x[fl.id, ft.name] for ft in fleet) + c[fl.id] == 1)
        for ft in fleet:
            op_cost[fl.id, ft.name] = fl.block_hours * ft.cost_per_block_hour
            spill_t[fl.id, ft.name] = scenario.spill_cost_of(fl, ft.capacity)

    count_terms: dict[str, list[pywraplp.Variable]] = {}
    for ft in fleet:
        inflow: dict[tuple[str, int], list[pywraplp.Variable]] = defaultdict(list)
        outflow: dict[tuple[str, int], list[pywraplp.Variable]] = defaultdict(list)
        for fl in sched.flights:
            outflow[fl.origin, idx[fl.origin][fl.dep]].append(x[fl.id, ft.name])
            inflow[fl.dest, idx[fl.dest][_ready(fl, turn)]].append(x[fl.id, ft.name])
        for s, ts in events.items():
            n = len(ts)
            for i in range(n):
                prev = g[ft.name, s, (i - 1) % n]  # wrap-around ground arc closes the daily cycle
                solver.Add(prev + sum(inflow[s, i]) == g[ft.name, s, i] + sum(outflow[s, i]))
        # Aircraft count at 00:00: overnight ground arcs (last event -> first event) + busy aircraft.
        on_ground = [g[ft.name, s, len(ts) - 1] for s, ts in events.items()]
        airborne = [x[fl.id, ft.name] for fl in sched.flights if _wraps(fl, turn)]
        solver.Add(sum(on_ground) + sum(airborne) <= ft.count)
        count_terms[ft.name] = on_ground + airborne

    for hub, limit in (scenario.hub_gates or {}).items():
        for i in range(len(events.get(hub, []))):
            solver.Add(sum(g[ft.name, hub, i] for ft in fleet) <= limit)

    obj = solver.Objective()
    for (k, f), v in x.items():
        obj.SetCoefficient(v, op_cost[k, f] + spill_t[k, f])
    cancel_spill = {fl.id: scenario.spill_cost_of(fl, 0.0) for fl in sched.flights}
    for k, v in c.items():
        obj.SetCoefficient(v, scenario.cancel_cost + cancel_spill[k])
    for terms in count_terms.values():
        for v in terms:
            obj.SetCoefficient(v, obj.GetCoefficient(v) + scenario.aircraft_day_cost)
    obj.SetMinimization()

    code = solver.Solve()
    status = {pywraplp.Solver.OPTIMAL: "optimal", pywraplp.Solver.FEASIBLE: "feasible"}.get(code, "infeasible")
    res = AssignmentResult(
        scenario.name, status, tons_offered=sched.total_demand(), fleet_available={f.name: f.count for f in fleet}
    )
    res.solve_seconds = solver.wall_time() / 1000.0
    if status == "infeasible":
        return res

    used: dict[str, int] = {}
    for fl in sched.flights:
        if c[fl.id].solution_value() > 0.5:
            res.assignment[fl.id] = "CANCELLED"
            res.cancel_cost += scenario.cancel_cost
            res.spill_cost += cancel_spill[fl.id]
            s1, s2 = scenario.spill(fl, 0.0)
            res.tons_spilled_1da += s1
            res.tons_spilled_2da += s2
            continue
        for ft in fleet:
            if x[fl.id, ft.name].solution_value() > 0.5:
                res.assignment[fl.id] = ft.name
                res.operating_cost += op_cost[fl.id, ft.name]
                res.spill_cost += spill_t[fl.id, ft.name]
                res.tons_carried += min(fl.demand, ft.capacity)
                s1, s2 = scenario.spill(fl, ft.capacity)
                res.tons_spilled_1da += s1
                res.tons_spilled_2da += s2
    for ft in fleet:
        on_ground = sum(g[ft.name, s, len(ts) - 1].solution_value() for s, ts in events.items())
        airborne = sum(x[fl.id, ft.name].solution_value() for fl in sched.flights if _wraps(fl, turn))
        used[ft.name] = int(round(on_ground + airborne))
    res.aircraft_used = used
    for hub in sched.hubs:
        if hub not in events:
            continue
        prof = [
            (t, int(round(sum(g[ft.name, hub, i].solution_value() for ft in fleet)))) for i, t in enumerate(events[hub])
        ]
        res.hub_ground_profile[hub] = prof
        res.peak_hub_ground[hub] = max(n for _, n in prof)
    res.total_cost = res.operating_cost + res.spill_cost + res.cancel_cost
    return res
