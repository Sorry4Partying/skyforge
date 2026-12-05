"""Daily fleet-assignment MILP on a time-space network (OR-Tools, SCIP/CBC).

Classic fleet assignment (Hane et al., 1995) with three planning extensions:

* spill: demand above the assigned type's capacity is lost at ``spill_cost`` per ton;
* cancellation: a flight may be cancelled at a high penalty, which keeps every
  what-if scenario feasible and makes the cost of infeasibility explicit;
* hub gates: aircraft on the ground at the hub at any moment <= ``hub_gates``.

Variables
    x[k,f] in {0,1}  flight k flown by fleet type f
    c[k]   in {0,1}  flight k cancelled
    g[f,s,i] >= 0 integer  aircraft of type f on the ground at station s after event i
Constraints
    sum_f x[k,f] + c[k] = 1                          cover
    g_prev + arrivals = g_curr + departures          flow balance at every event node
    wrap-around ground arcs + flights in the air at the count time <= fleet count
    sum_f g[f,HUB,i] <= hub_gates                    gate capacity
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ortools.linear_solver import pywraplp

from .schedule import DAY, FleetType, Flight, Schedule


@dataclass
class Scenario:
    name: str = "base"
    fleet: tuple[FleetType, ...] = ()
    demand_factor: float = 1.0
    hub_gates: int | None = None
    spill_cost: float = 900.0  # per ton of demand not carried
    cancel_cost: float = 60_000.0  # per cancelled flight (on top of its spilled demand)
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
    assignment: dict[str, str] = field(default_factory=dict)  # flight id -> fleet name or "CANCELLED"
    aircraft_used: dict[str, int] = field(default_factory=dict)
    fleet_available: dict[str, int] = field(default_factory=dict)
    peak_hub_ground: int = 0
    # (event minute, aircraft on the ground at the hub after that event), from the MILP's g variables
    hub_ground_profile: list[tuple[int, int]] = field(default_factory=list)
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
            "demand_captured": round(self.load_factor_capture, 6),
            "cancelled_flights": sorted(k for k, v in self.assignment.items() if v == "CANCELLED"),
            "aircraft_used": self.aircraft_used,
            "peak_aircraft_on_ground_at_hub": self.peak_hub_ground,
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
            spill_t[fl.id, ft.name] = max(0.0, fl.demand - ft.capacity)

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

    if scenario.hub_gates is not None and sched.hub in events:
        for i in range(len(events[sched.hub])):
            solver.Add(sum(g[ft.name, sched.hub, i] for ft in fleet) <= scenario.hub_gates)

    obj = solver.Objective()
    for (k, f), v in x.items():
        obj.SetCoefficient(v, op_cost[k, f] + scenario.spill_cost * spill_t[k, f])
    demand = {fl.id: fl.demand for fl in sched.flights}
    for k, v in c.items():
        obj.SetCoefficient(v, scenario.cancel_cost + scenario.spill_cost * demand[k])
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
            res.spill_cost += scenario.spill_cost * fl.demand
            continue
        for ft in fleet:
            if x[fl.id, ft.name].solution_value() > 0.5:
                res.assignment[fl.id] = ft.name
                res.operating_cost += op_cost[fl.id, ft.name]
                res.spill_cost += scenario.spill_cost * spill_t[fl.id, ft.name]
                res.tons_carried += min(fl.demand, ft.capacity)
    for ft in fleet:
        on_ground = sum(g[ft.name, s, len(ts) - 1].solution_value() for s, ts in events.items())
        airborne = sum(x[fl.id, ft.name].solution_value() for fl in sched.flights if _wraps(fl, turn))
        used[ft.name] = int(round(on_ground + airborne))
    res.aircraft_used = used
    if sched.hub in events:
        res.hub_ground_profile = [
            (t, int(round(sum(g[ft.name, sched.hub, i].solution_value() for ft in fleet))))
            for i, t in enumerate(events[sched.hub])
        ]
        res.peak_hub_ground = max(n for _, n in res.hub_ground_profile)
    res.total_cost = res.operating_cost + res.spill_cost + res.cancel_cost
    return res
