# SkyForge

**The MILP decides what flies. Grok explains why.** SkyForge is an air-network planning engine: a
time-space fleet-assignment MILP with what-if scenarios and Grok-written trade-off explanations.

[![CI](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml/badge.svg)](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Grok](https://img.shields.io/badge/LLM-Grok%20(xAI%20API)-black)
![OR-Tools](https://img.shields.io/badge/MILP-OR--Tools%20SCIP-4285F4)
![mypy](https://img.shields.io/badge/mypy-strict-2a6db2)

**The problem.** A cargo airline's night bank is a puzzle with hard edges. Every flight needs an
aircraft type that is big enough for its freight, cheap enough to fly, and actually sitting at
the right station after its last turn, while the hub only has so many gates during the sort.
When an aircraft goes AOG or demand spikes, planners need the new optimal plan *and* a clear
reason why it changed.

**Why Grok.** The solver finds the cheapest feasible assignment but can't tell you why it chose
it. SkyForge diffs each what-if against the base plan (cost components, spill, cancellations,
re-fleeted flights) and hands Grok only those numbers to explain in planner language: what
changed, why the optimizer did it, and one concrete action.

[![Animated SkyForge dashboard: aircraft fly the hub-and-spoke schedule coloured by the fleet type the MILP assigned, the hub gate ring fills during the night sort, and scenarios animate between solved plans](docs/img/dashboard.gif)](https://sorry4partying.github.io/skyforge/)

<sub>**[Open the live dashboard →](https://sorry4partying.github.io/skyforge/)** · [MP4](docs/img/dashboard.mp4) · [still](docs/img/dashboard.png).
Every aircraft, cost and curve is read from `docs/data/skyforge.json`, written by `skyforge export-web` from real
MILP solves on the synthetic schedule (seed 21). Fleet types are generic, not real aircraft. All data is synthetic.</sub>

## Quick start

```bash
git clone https://github.com/Sorry4Partying/skyforge.git && cd skyforge
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

skyforge demo                      # schedule -> MILP -> 4 what-ifs -> explanations, fully offline
skyforge report --out docs/img     # static charts
skyforge export-web                # re-solve every scenario -> docs/data/skyforge.json
make serve                         # animated dashboard at http://localhost:8000

export XAI_API_KEY=...             # from console.x.ai (never commit it); explanations now come from Grok
skyforge demo
```

Without a key, a deterministic template writes the explanations from the same comparison JSON, so
everything runs in CI and offline.

## Built with Grok

The explainer calls Grok through the **xAI API's OpenAI-compatible endpoint** with the official
`openai` SDK. This is the actual code from [`src/skyforge/explain.py`](src/skyforge/explain.py):

```python
XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"  # override with XAI_MODEL

SYSTEM = (
    "You are SkyForge, an air network planning analyst. Explain the trade-off between a base "
    "fleet plan and a what-if scenario for a planner in 4-6 crisp bullets: what changed, why the "
    "optimizer made that choice, the cost and service impact, and one concrete action. Use only "
    "the numbers in the JSON you are given; do not invent data. The data is synthetic."
)


def explain_tradeoff(cmp: dict[str, Any], model: str | None = None) -> tuple[str, str]:
    key = os.getenv("XAI_API_KEY")
    if not key:
        return mock_explanation(cmp), "mock"
    model = model or os.getenv("XAI_MODEL") or DEFAULT_MODEL
    client = OpenAI(api_key=key, base_url=XAI_BASE_URL)
    resp = client.chat.completions.create(
        model=model,
        temperature=0.2,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(cmp, default=str)},
        ],
    )
    return resp.choices[0].message.content or "", f"xai:{model}"
```

`cmp` is the output of `scenarios.compare(base, alt)`: both plans' summaries, the cost and tonnage
deltas, and every flight whose fleet type changed. Grok never sees anything the solver didn't produce.

## The animated dashboard

`docs/` is a self-contained static web app (vanilla JS, canvas + SVG, no build step, no server) that
GitHub Pages deploys on every push. Each animation maps to a solved quantity:

| What moves | What it encodes |
| --- | --- |
| Aircraft on curved lanes | One glyph per airborne flight at the current schedule time, coloured by the fleet type the MILP assigned and sized by that type's capacity |
| Red dashed lane and ✕ | A flight the MILP cancelled, shown during its scheduled window |
| Purple ring around an aircraft | Spill: offered tons above the assigned type's capacity |
| Hub gate ring and the green step curve | Aircraft on the ground at the hub, read from the MILP's ground-arc variables; the gold tick / dashed line is the gate limit in the gate scenario |
| Gantt playhead and gold outlines | The 24 h assignment; gold marks flights re-fleeted or cancelled versus base |
| Scenario buttons | Four separate solves. Aircraft colours, KPI counters and the hub curve tween between the solved plans |
| Explainer panel | The comparison explanation from the same run (offline template on Pages, Grok with a key) |

The clock runs at 45 schedule-minutes per second and fast-forwards (labelled on screen) when nothing
is airborne. `make web` regenerates the JSON; `make preview` records the screenshot, GIF and MP4 with
headless Chrome ([`scripts/capture.py`](scripts/capture.py), which fails on any JS console error).

## The model

A daily, cyclic fleet-assignment model on a time-space network, after Hane et al. (1995):

```
min  Σ_k Σ_f (c_kf + s·spill_kf)·x_kf + Σ_k (P + s·d_k)·z_k + ε·(aircraft in use)
s.t. Σ_f x_kf + z_k = 1                                   ∀ flights k        (fly with one type, or cancel)
     g_f,s,i−1 + Σ_{k arr at (s,i)} x_kf = g_f,s,i + Σ_{k dep at (s,i)} x_kf    ∀ f, s, i  (flow balance)
     Σ_s g_f,s,last + Σ_{k busy at 00:00} x_kf ≤ N_f      ∀ types f          (fleet count)
     Σ_f g_f,HUB,i ≤ G                                    ∀ hub events i     (gates, optional)
     x, z ∈ {0,1},  g ∈ ℤ≥0
```

`c_kf` is block hours × the type's hourly cost, `spill_kf = max(0, d_k − cap_f)` is priced at `s`
per ton, and `P` is the cancellation penalty. Arrivals become available after the minimum turn, and
wrap-around ground arcs close the daily cycle. The cancellation option keeps every scenario feasible
and puts a price on infeasibility. Derivation, sizes and limits are in **[docs/DESIGN.md](docs/DESIGN.md)**.

```mermaid
flowchart LR
    S[Synthetic schedule<br/>night + day banks] --> M
    F[Fleet: types, capacity,<br/>cost per block hour, count] --> M
    M[Fleet-assignment MILP<br/>time-space network<br/>OR-Tools SCIP] --> R[Plan: fleet per flight,<br/>cost, spill, ground profile]
    W[What-if scenarios<br/>AOG · peak · hub gates] --> M
    R --> C[scenarios.compare]
    C --> G[Grok explainer<br/>xAI API · offline fallback]
    R --> J[export-web JSON] --> D[Animated dashboard<br/>GitHub Pages]
    G --> P((Planner))
```

## What it finds

<table>
<tr>
<td width="50%"><img src="docs/img/scenario_costs.png" alt="Daily cost per scenario split into operating, spill and cancellation"><br><sub>Cost per scenario. Capping the hub at 7 gates costs far more than losing a heavy, because it forces two cancellations.</sub></td>
<td width="50%"><img src="docs/img/fleet_utilization.png" alt="Aircraft used versus available per fleet type and scenario"><br><sub>Aircraft used vs available per type and scenario.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/img/schedule.png" alt="24-hour Gantt of the base assignment"><br><sub>Base assignment over the 24 h cycle: night bank into the hub, sort, outbound before dawn, and a lighter day bank.</sub></td>
</tr>
</table>

From `skyforge demo` (seed 21, offline explainer; **synthetic data**):

| Scenario | Total cost / day | Spill | Cancellations | Demand captured | Aircraft used |
| --- | ---: | ---: | ---: | ---: | --- |
| base | 301,997 | 15,570 | 0 | 97.6% | 2 Heavy, 3 Medium, 6 Feeder |
| AOG: 1x Heavy-90 | 321,007 | 51,480 | 0 | 91.9% | 1 Heavy, 3 Medium, 6 Feeder |
| peak +25% | 342,270 | 38,070 | 0 | 95.2% | 2 Heavy, 4 Medium, 6 Feeder |
| hub gates = 7 | 430,383 | 35,370 | 120,000 | 94.4% | 2 Heavy, 3 Medium, 5 Feeder |

How to read it: losing one heavy *lowers* operating cost, because smaller aircraft are cheaper to
fly, but spill grows by more than that saving. The night bank genuinely needs 8 aircraft on the
ground at once, so a 7-gate cap makes the optimizer cancel the thinnest rotation (S03). That points
to re-timing the bank before buying gates or aircraft. All four solves take about a quarter of a
second together on the development machine.

<details>
<summary>Example explanation (<code>hub-gates=7</code>, offline template)</summary>

```text
- Scenario 'hub-gates=7' vs base: total cost +128,387 (301,997 -> 430,383).
- Operating cost -11,413, spill +19,800, cancellations +120,000; tons carried -22.0.
- Demand captured 97.6% -> 94.4%.
- 2 flights re-fleeted or cancelled, e.g. N-OUT-S03: Feeder-18->CANCELLED, N-IN-S03: Feeder-18->CANCELLED.
- Action: the optimizer prefers cancelling N-IN-S03, N-OUT-S03 over breaching the constraint. Test re-timing those banks before accepting cancellations.
```
</details>

## Layout

| Module | Responsibility |
| --- | --- |
| `schedule.py` | Seeded synthetic stations, banked flights and generic fleet types |
| `assign.py` | The time-space fleet-assignment MILP (SCIP, CBC fallback) and its result, including the hub ground profile |
| `scenarios.py` | AOG / peak / gate what-ifs and the base-vs-scenario comparison |
| `explain.py` | Grok trade-off explainer (xAI API) with an offline template |
| `viz.py` | Static charts (`skyforge report`) |
| `webexport.py` | Scenario solves → dashboard JSON (`skyforge export-web`) |
| `cli.py` | `demo`, `report`, `export-web` |

Tests cover MILP invariants on tiny hand-checkable instances (one rotation needs exactly one
aircraft; zero aircraft forces cancellation), scenario monotonicity, gate limits, the explainer and
the dashboard export. `make check` runs ruff, mypy --strict, pytest and the demo.
`docker build -t skyforge . && docker run --rm -e XAI_API_KEY skyforge` runs the demo in a container.

## Roadmap

- [x] Synthetic hub-and-spoke schedule and generic fleet
- [x] Fleet-assignment MILP with spill, cancellation and hub-gate limits
- [x] What-if scenarios with Grok-explained trade-offs
- [x] Charts, animated dashboard on GitHub Pages, Docker, strict typing
- [ ] Schedule building: let the model choose departure times inside bank windows
- [ ] Hub sort-capacity constraints coupled to inbound bank timing
- [ ] Tail assignment / maintenance routing on top of the fleet plan
- [ ] Expose SkyForge tools over MCP and plug into the [FlowCast](https://github.com/Sorry4Partying/flowcast)
  agent, with FlowCast forecasts as SkyForge demand inputs

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [CHANGELOG](CHANGELOG.md). MIT licensed. All data in
this repository is synthetic.
