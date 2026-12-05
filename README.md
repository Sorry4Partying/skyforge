# SkyForge

**Air network planning: a fleet-assignment MILP that tells you what to fly, and Grok that tells you why.**

[![CI](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml/badge.svg)](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Grok](https://img.shields.io/badge/LLM-Grok%20(xAI)-black)
![OR-Tools](https://img.shields.io/badge/solver-OR--Tools%20SCIP-4285F4)

SkyForge is the air-network module of the [FlowCast](https://github.com/Sorry4Partying/flowcast)
planning stack. It builds a hub-and-spoke cargo schedule, assigns fleet types with a time-space
MILP, stress-tests the plan with what-if scenarios (aircraft on ground, demand peaks, hub gate
limits), and has Grok explain each trade-off in planner language, grounded only in the solver's
numbers.

> Everything here runs on **synthetic** schedules and fleets generated from a seed. Fleet types
> are generic (`Heavy-90`, `Medium-45`, `Feeder-18`), not real aircraft specs.

## How it works

```mermaid
flowchart LR
    S[Synthetic schedule<br/>night + day banks] --> M
    F[Fleet: types, capacity,<br/>cost per block hour, count] --> M
    M[Fleet-assignment MILP<br/>time-space network<br/>OR-Tools SCIP] --> R[Plan: fleet per flight,<br/>cost, spill, aircraft used]
    W[What-if scenarios<br/>AOG · peak · hub gates] --> M
    R --> C[Scenario comparison]
    C --> G[Grok explainer<br/>xAI API · mock fallback]
    G --> P((Planner))
```

### The model

A daily, cyclic fleet-assignment model on a time-space network (in the tradition of Hane et al., 1995):

| | |
| --- | --- |
| **Decision** | `x[k,f]`: flight *k* flown by fleet type *f*; `c[k]`: flight cancelled; `g[f,s,i]`: aircraft of type *f* on the ground at station *s* after event *i* |
| **Cover** | each flight is flown by exactly one type or cancelled |
| **Flow balance** | at every station event: ground-in + arrivals (after minimum turn) = ground-out + departures, with wrap-around arcs closing the daily cycle |
| **Fleet count** | overnight ground arcs + aircraft airborne or turning at 00:00 ≤ fleet size |
| **Hub gates** | aircraft on the ground at the hub at any moment ≤ gate limit (optional) |
| **Objective** | block-hour operating cost + spill cost (tons above type capacity) + cancellation penalty |

The cancellation option keeps every scenario feasible and puts a price on the alternative.

## Quick start

```bash
git clone https://github.com/Sorry4Partying/skyforge.git
cd skyforge
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

skyforge demo      # offline: deterministic explainer
pytest             # 9 tests, no network needed

export XAI_API_KEY=...         # optional: real Grok explanations (never commit keys)
export XAI_MODEL=grok-4.7      # optional; default
skyforge demo
```

## Example output

From a real local run of `skyforge demo` (seed 21, offline explainer). Every number comes from **synthetic data**:

```text
Synthetic schedule: 24 flights, 8 spokes, 706 t/day offered
Fleet: 2x Heavy-90 (90 t), 4x Medium-45 (45 t), 6x Feeder-18 (18 t)

Base assignment
  flight     route        dep   arr   tons  fleet
  N-OUT-S04  HUB-S04    03:16 05:34   72.0  Heavy-90
  N-OUT-S02  HUB-S02    04:25 05:43   64.3  Heavy-90
  D-IN-S02   S02-HUB    10:07 11:25   30.4  Medium-45
  N-IN-S04   S04-HUB    20:25 22:43   80.9  Heavy-90
  N-IN-S01   S01-HUB    22:09 00:17   38.4  Medium-45
  ...

Scenarios
  scenario            total cost    spill   cancel  captured  aircraft used
  base                   301,997   15,570        0     97.5%  {'Heavy-90': 2, 'Medium-45': 3, 'Feeder-18': 6}
  aog-1xHeavy-90         321,007   51,480        0     91.9%  {'Heavy-90': 1, 'Medium-45': 3, 'Feeder-18': 6}
  peak+25%               342,270   38,070        0     95.2%  {'Heavy-90': 2, 'Medium-45': 4, 'Feeder-18': 6}
  hub-gates=7            430,383   35,370  120,000     94.4%  {'Heavy-90': 2, 'Medium-45': 3, 'Feeder-18': 5}

Trade-off: aog-1xHeavy-90  [mock]
- Scenario 'aog-1xHeavy-90' vs base: total cost +19,010 (301,997 -> 321,007).
- Operating cost -16,900, spill +35,910, cancellations +0; tons carried -39.9.
- 2 flights re-fleeted or cancelled, e.g. N-OUT-S02: Heavy-90->Medium-45, N-IN-S02: Heavy-90->Medium-45.

Trade-off: hub-gates=7  [mock]
- Scenario 'hub-gates=7' vs base: total cost +128,387 (301,997 -> 430,383).
- 2 flights re-fleeted or cancelled, e.g. N-OUT-S03: Feeder-18->CANCELLED, N-IN-S03: Feeder-18->CANCELLED.
- Action: the optimizer prefers cancelling N-IN-S03, N-OUT-S03 over breaching the constraint. Test re-timing those banks before accepting cancellations.
```

How to read it: losing one heavy lowers operating cost, because smaller aircraft are cheaper to fly,
but spill grows by more than that saving. Capping the hub at 7 gates is far more expensive than
either. The night bank genuinely needs 8 aircraft on the ground at once, so the optimizer cancels
the thinnest rotation. That points to re-timing the bank before you buy gates or aircraft.

## Layout

```
src/skyforge/
  schedule.py   # synthetic stations, flights, fleet types
  assign.py     # time-space fleet-assignment MILP
  scenarios.py  # AOG / peak / gate what-ifs and comparisons
  explain.py    # Grok trade-off explainer (xAI API) + offline fallback
  cli.py
tests/          # MILP invariants on tiny hand-checkable networks, scenario monotonicity, explainer
```

## Roadmap

- [x] Synthetic hub-and-spoke schedule and generic fleet
- [x] Fleet-assignment MILP with spill, cancellation and hub-gate limits
- [x] What-if scenarios with Grok-explained trade-offs
- [ ] Schedule building: let the model choose departure times inside bank windows
- [ ] Hub sort-capacity constraints coupled to inbound bank timing
- [ ] Tail assignment / maintenance routing on top of the fleet plan
- [ ] Expose SkyForge tools over MCP and plug into the FlowCast agent, with FlowCast forecasts as SkyForge demand inputs

## License

[MIT](LICENSE)
