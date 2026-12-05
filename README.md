# SkyForge

**The MILP decides what flies. Grok explains why.** SkyForge is an air-network planning engine: a
time-space fleet-assignment MILP with what-if scenarios and Grok-written trade-off explanations.

[![CI](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml/badge.svg)](https://github.com/Sorry4Partying/skyforge/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Grok](https://img.shields.io/badge/LLM-Grok%20(xAI%20API)-black)
![OR-Tools](https://img.shields.io/badge/MILP-OR--Tools%20SCIP-4285F4)
![mypy](https://img.shields.io/badge/mypy-strict-2a6db2)

**The problem.** A national air network's night sort is a puzzle with hard edges. Hundreds of
sections converge on two super-hubs; each needs an aircraft type that is big enough for its freight,
cheap enough to fly, and actually sitting at the right station after its last turn, while each hub
ramp only holds so many aircraft. When freighters go AOG, peak season lands or a ramp shrinks,
planners need the new optimal plan *and* a clear reason why it changed.

**Why Grok.** The solver finds the cheapest feasible assignment but can't tell you why it chose
it. SkyForge diffs each what-if against the base plan (cost components, piece-legs spilled by
product, cancellations, re-fleeted sections) and hands Grok only those numbers to explain in planner
language: what changed, why the optimizer did it, and one concrete action.

[![Animated SkyForge dashboard: aircraft fly 258 solved sections over a neon map of the continental United States, coloured by the fleet type the MILP assigned, while the SDF and MEM ramp rings fill during the night sort and scenarios animate between solved plans](docs/img/dashboard.gif)](https://sorry4partying.github.io/skyforge/)

<sub>**[Open the live dashboard →](https://sorry4partying.github.io/skyforge/)** · [MP4](docs/img/dashboard.mp4) ·
stills: [base](docs/img/dashboard.png), [ramp limit](docs/img/dashboard-ramp.png), [SoCal zoom](docs/img/dashboard-socal.png).
Every aircraft, cost and curve is read from `docs/data/skyforge.json`, written by `skyforge export-web` from real
MILP solves (seed 21). Airport locations and FAA CY2023 cargo ranks are public data; the schedule, generic fleet
types, volumes and costs are **synthetic**.</sub>

## The network at a glance

| | |
| --- | --- |
| Map | Contiguous US, Albers equal-area (29.5°/45.5°), us-atlas state outlines, great-circle routes |
| Stations | 2 super-hubs (SDF, MEM), 7 regional hubs (ONT, OAK, DFW, RFD, IND, PHL, MIA), 30 gateways, 8 California feeders, all at real airport coordinates |
| Volume | Next-Day Air 1.9M pieces/day, 2-Day Air 2.9M (60% by air), at a stated 2 kg per piece |
| Schedule | 258 sections on 166 routes: night inbound 22:30–00:45, sort, dawn outbound, a regional day bank and feeders; 14,986 t = 7.49M piece-legs offered |
| Fleet | Generic Heavy-100 ×48, Large-65 ×34, Medium-45 ×30, Feeder-12 ×10 |
| Model | Time-space fleet-assignment MILP, product-aware spill (2DA bumps before 1DA), per-hub ramp limits; SCIP, 0.2–1.4 s per scenario |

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
    "You are SkyForge, an air network planning analyst for a national hub-and-gateway air network. "
    "Explain the trade-off between a base fleet plan and a what-if scenario for a planner in 4-6 "
    "crisp bullets: what changed, why the optimizer made that choice, the cost and service impact "
    "(Next-Day Air and 2-Day Air separately), and one concrete action. Use only the numbers in the "
    "JSON you are given; do not invent data. The data is synthetic."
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
| Aircraft on great-circle routes | One glyph per airborne section at the current schedule time, coloured by the fleet type the MILP assigned and sized by its capacity, with a fading trail from the origin |
| Red ring around an aircraft | Spill: offered tons above the assigned type's capacity (2-Day Air is bumped first) |
| Red dashed route and ✕ | A section the MILP cancelled, shown during its scheduled window |
| Rings at SDF and MEM | Aircraft on the ramp now, read from the MILP's ground-arc variables; fuchsia when the ramp limit is reached |
| Lime pulse | Sections re-fleeted versus the previous view when you switch scenarios |
| KPI counters | Piece-legs carried (M), daily cost (M), tons captured, Next-Day Air spilled, aircraft in use, cancellations; they tween between solved plans |
| Cost bars | Operating, spill and cancellation cost per scenario (click a row to switch) |
| Ramp chart | Aircraft on the ground at each super-hub over 24 h with the ramp-limit line and a clock cursor |
| Fleet bars and airborne stack | Aircraft used vs available (AOG hatched) and aircraft airborne through the day by type |
| Explainer | The comparison explanation from the same run (offline template on Pages, Grok with a key) |
| Neon IATA labels | FAA CY2023 top cargo airports plus every major California airport (ONT prominent); collision-avoiding placement with leader lines; scroll to zoom, drag to pan, **SoCal** / **East Coast** buttons |

The clock runs at 20, 40 or 90 schedule-minutes per second (pause and an auto tour are on the toolbar).
URL parameters: `?view=ramp-SDF%3D44`, `?zoom=socal`, `?t=1290` (start minute), `?demo=tour`. `make web` regenerates the JSON; `make preview` records the screenshot, GIF and MP4 with
headless Chrome ([`scripts/capture.py`](scripts/capture.py), which fails on any JS console error).

## The model

A daily, cyclic fleet-assignment model on a time-space network, after Hane et al. (1995):

```
min  Σ_k Σ_f (c_kf + s₂·σ₂_kf + s₁·σ₁_kf)·x_kf + Σ_k (P + s₂·d₂_k + s₁·d₁_k)·z_k + ε·(aircraft in use)
s.t. Σ_f x_kf + z_k = 1                                   ∀ sections k       (fly with one type, or cancel)
     g_f,s,i−1 + Σ_{k arr at (s,i)} x_kf = g_f,s,i + Σ_{k dep at (s,i)} x_kf    ∀ f, s, i  (flow balance)
     Σ_s g_f,s,last + Σ_{k busy at 00:00} x_kf ≤ N_f      ∀ types f          (fleet count)
     Σ_f g_f,h,i ≤ G_h                                    ∀ hubs h, events i (ramp positions, optional)
     x, z ∈ {0,1},  g ∈ ℤ≥0
```

`c_kf` is block hours × the type's hourly cost. Excess freight `max(0, d_k − cap_f)` bumps 2-Day Air
first (`σ₂`, 3,000 per ton) and only then Next-Day Air (`σ₁`, 7,000 per ton); `P` is the cancellation
penalty. Arrivals become available after the 45-minute turn, and wrap-around ground arcs close the
daily cycle. Derivation, sources, sizes and limits are in **[docs/DESIGN.md](docs/DESIGN.md)**.

```mermaid
flowchart LR
    S[Synthetic schedule on real<br/>US airports: night + day banks] --> M
    F[Fleet: types, capacity,<br/>cost per block hour, count] --> M
    M[Fleet-assignment MILP<br/>time-space network<br/>OR-Tools SCIP] --> R[Plan: fleet per flight,<br/>cost, spill, ground profile]
    W[What-if scenarios<br/>AOG · peak · ramp limit] --> M
    R --> C[scenarios.compare]
    C --> G[Grok explainer<br/>xAI API · offline fallback]
    R --> J[export-web JSON] --> D[Animated dashboard<br/>GitHub Pages]
    G --> P((Planner))
```

## What it finds

<table>
<tr>
<td colspan="2"><img src="docs/img/network.png" alt="US map of the solved base schedule, routes coloured by assigned fleet type"><br><sub>Base plan on the US map: route colour is the largest type the MILP put on that route, width is tonnage.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/img/scenario_costs.png" alt="Daily cost per scenario split into operating, spill and cancellation"><br><sub>Cost per scenario. A 44-position ramp at SDF costs as much as peak season because it forces ten cancellations.</sub></td>
<td width="50%"><img src="docs/img/fleet_utilization.png" alt="Aircraft used versus available per fleet type and scenario"><br><sub>Aircraft used vs available, and block hours, per type and scenario.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/img/schedule.png" alt="Aircraft airborne by type over 24 hours and aircraft on the ground at SDF and MEM"><br><sub>Banks: night inbound, sort (49 aircraft on each super-hub ramp), dawn outbound and a lighter day bank.</sub></td>
</tr>
</table>

From `skyforge demo` (seed 21, offline explainer; **synthetic data**):

| Scenario | Cost / day | Piece-legs carried | 1DA spilled | 2DA spilled | Cancelled | Tons captured |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| base | 7.95M | 7.42M | 0 | 71k | 0 | 99.1% |
| AOG: 6× Heavy-100 | 8.16M | 7.37M | 0 | 125k | 0 | 98.3% |
| peak +25% | 10.56M | 8.92M | 0 | 442k | 0 | 95.3% |
| ramp limit SDF = 44 | 10.47M | 7.15M | 74k | 271k | 10 | 95.4% |

How to read it: losing six heavies *lowers* operating cost, because smaller aircraft are cheaper to
fly, but spill grows by more than that saving. The product-aware spill keeps Next-Day Air whole in
every scenario except the ramp limit, where the optimizer cancels ten sections into SDF rather than
breach the ramp; that points to re-timing the SDF day bank or moving it to MEM before buying ramp
space or aircraft. All four solves take about 2.5 s together on the development machine.

<details>
<summary>Example explanation (<code>ramp-SDF=44</code>, offline template)</summary>

```text
- Scenario 'ramp-SDF=44' vs base: total cost +2,517,828 (7.95M -> 10.47M per day).
- Operating cost -528,260, spill +2,246,088, cancellations +800,000.
- Piece-legs carried 7.42M -> 7.15M (99.1% -> 95.4% of the tons offered). Spilled: Next-Day Air 74k, 2-Day Air 271k piece-legs.
- 21 flights re-fleeted or cancelled, e.g. N-OUT-SDF-SMF: Medium-45->CANCELLED, N-OUT-MEM-TPA: Heavy-100->Large-65, N-OUT-SDF-SAN: Medium-45->CANCELLED.
- Action: the optimizer cancels 10 sections (D-IN-OAK-SDF, D-IN-ONT-SDF, D-OUT-SDF-OAK, D-OUT-SDF-ONT and 6 more) rather than breach the constraint. Re-time those banks or shift them to the other super-hub before accepting cancellations.
```
</details>

## Layout

| Module | Responsibility |
| --- | --- |
| `geo.py` | Albers projection, great circles and haversine (no GIS dependencies) |
| `schedule.py` | Real-airport stations, seeded synthetic banks, product mix and generic fleet types |
| `assign.py` | The time-space fleet-assignment MILP (SCIP, CBC fallback) and its result, including the hub ground profile |
| `scenarios.py` | AOG / peak / ramp what-ifs and the base-vs-scenario comparison |
| `explain.py` | Grok trade-off explainer (xAI API) with an offline template |
| `viz.py` | Static charts (`skyforge report`) |
| `webexport.py` | Scenario solves → dashboard JSON (`skyforge export-web`) |
| `cli.py` | `demo`, `report`, `export-web` |

Tests cover geography (real coordinates, distances), schedule balance and tonnage-to-pieces
consistency, MILP invariants on tiny hand-checkable instances (one rotation needs exactly one
aircraft; zero aircraft forces cancellation; 2DA spills before 1DA; a one-position ramp forces a
cancellation pair), scenario monotonicity, the explainer and the dashboard export. `make check` runs ruff, mypy --strict, pytest and the demo.
`docker build -t skyforge . && docker run --rm -e XAI_API_KEY skyforge` runs the demo in a container.

## Roadmap

- [x] Continental US network on real cargo airports, millions of pieces, two air products
- [x] Fleet-assignment MILP with product-aware spill, cancellation and per-hub ramp limits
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
