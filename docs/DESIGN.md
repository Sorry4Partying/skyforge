# SkyForge design

SkyForge answers one planning question: *given tomorrow's flights across the continental US, which
aircraft type should fly each section, and what does a disruption cost?* The answer comes from an
exact MILP. Grok only explains the solver's output. It never decides anything numeric.

The network is **a plausible national hub-and-gateway air network on real US cargo airports**. Airport
locations and rankings are public data. The schedule, fleet, volumes and costs are synthetic.

## 1. Sources

| Item | Source |
| --- | --- |
| Airport ranking and landed weight | FAA, *CY 2023 Qualifying Cargo Airports, Rank Order, and Percent Change from 2022* (final, published 27 August 2024), ranked by landed weight. Used for station choice, gravity weights and the rank shown in tooltips. |
| Airport coordinates and names | OurAirports (public domain). Names are shown as neutral "City, ST" strings. |
| State outlines | US Census cartographic boundaries via us-atlas v3 (ISC licence), vendored in `data/geo/` (licence in `data/geo/LICENSE.md`) and simplified into `src/skyforge/data/us_states.json` and `docs/assets/geo/us-states.json`. |
| Projection | Albers equal-area conic, standard parallels 29.5°N / 45.5°N, central meridian 96°W, implemented in [`geo.py`](../src/skyforge/geo.py) and fitted to a shared 960×600 frame. Routes are great circles (slerp), distances haversine. |

`make geo` rebuilds the package geo files from the vendored us-atlas file (and from fresh FAA and
OurAirports downloads if `FAA=` and `OURAIRPORTS=` are given). The same pipeline feeds
[FlowCast](https://github.com/Sorry4Partying/flowcast), so both projects draw the same map.

## 2. Network and schedule (synthetic)

| Role | Stations |
| --- | --- |
| Super-hubs (2) | SDF, MEM: comparable night sorts; every market is split between them by inverse distance^0.35 |
| Regional hubs (7) | ONT, OAK, DFW, RFD, IND, PHL, MIA: own market plus a day bank and feeder catchment |
| Gateways (30) | the remaining high-ranked FAA cargo airports in the contiguous US |
| Feeders (8) | BFL, PSP, BUR, SNA, LGB, SBD → ONT; FAT, SCK → OAK |

`schedule.generate_schedule(seed=21)` builds one planning day:

* **Volume.** Next-Day Air (1DA) 1.9M pieces and 2-Day Air (2DA) 2.9M pieces, of which 60% moves by
  air (the rest rides deferred or ground-assisted legs, as in FlowCast). At a synthetic **2 kg per
  piece** that is 3,800 t of 1DA and 3,480 t of air 2DA.
* **Market shares.** Gravity on FAA CY2023 landed weight^0.55 with 12% lognormal noise; feeders get a
  0.08 weight. Each market has its own lognormal 1DA/2DA mix.
* **Banks.** Night inbound arrives at the super-hubs 22:30–00:45 and departs back 03:15–05:00. Each
  regional hub runs a day bank (2DA only, 30% of air 2DA) into both super-hubs. Feeders arrive at
  their regional hub 20:00–21:30 and return after dawn. Six percent of night 1DA crosses between SDF
  and MEM on transfer sections.
* **Sections.** A leg heavier than 95 t is split into several sections, and every inbound leg gets
  an outbound partner with the same number of sections, so each station sends as many aircraft as
  it receives (`test_schedule_is_balanced`).
* **Block time** is `35 min + distance / 780 km/h`.

The default seed gives **258 sections on 166 routes** (208 night, 34 day, 16 feeder) offering
**14,986 t of piece-legs per day**: 7.49M piece-legs (4.04M 1DA, 3.46M 2DA), because every piece
flies at least into a hub and out again. Blocks range from 38 to 281 minutes.

Fleet types are generic and their numbers synthetic:

| Type | Capacity | Cost / block hour | Count |
| --- | ---: | ---: | ---: |
| Heavy-100 | 100 t | 16,500 | 48 |
| Large-65 | 65 t | 11,800 | 34 |
| Medium-45 | 45 t | 8,200 | 30 |
| Feeder-12 | 12 t | 2,300 | 10 |

## 3. Time-space network

For each station *s* we collect **event times**: departures, and arrivals plus the minimum turn
(45 min), when the aircraft becomes ready again. Events are sorted, and ground arcs connect each event
to the next. The last ground arc wraps to the first event of the day, so the plan repeats daily.
Event nodes are shared by all fleet types, which lets the ramp constraint sum across types.

## 4. Formulation

Sets: sections *K*, fleet types *F*, stations *S*, events *i ∈ E(s)*, ramp-limited hubs *H*.

| Symbol | Meaning |
| --- | --- |
| `x[k,f] ∈ {0,1}` | section *k* is flown by type *f* |
| `z[k] ∈ {0,1}` | section *k* is cancelled |
| `g[f,s,i] ∈ ℤ≥0` | aircraft of type *f* on the ground at *s* after event *i* |
| `c[k,f]` | block hours(k) × hourly cost(f) |
| `σ₂[k,f], σ₁[k,f]` | 2DA and 1DA tons bumped if *f* flies *k* (2DA first, see below) |
| `s₂ = 3,000`, `s₁ = 7,000` | spill price per ton of 2DA and 1DA (6 and 14 per piece) |
| `P = 80,000`, `ε = 1` | cancellation penalty, aircraft tie-breaker |

```
min  Σ_{k,f} (c[k,f] + s₂·σ₂[k,f] + s₁·σ₁[k,f])·x[k,f]  +  Σ_k (P + s₂·d₂_k + s₁·d₁_k)·z[k]  +  ε·Σ_f A_f

s.t. Σ_f x[k,f] + z[k] = 1                                         ∀ k               cover
     g[f,s,i−1] + Σ_{k: ready at (s,i)} x[k,f]
                = g[f,s,i] + Σ_{k: departs at (s,i)} x[k,f]        ∀ f, s, i         balance (i−1 wraps)
     A_f = Σ_s g[f,s,last(s)] + Σ_{k busy at 00:00} x[k,f] ≤ N_f   ∀ f               fleet count
     Σ_f g[f,h,i] ≤ G_h                                            ∀ h ∈ H, i ∈ E(h) ramp positions
```

**Product-aware spill.** If a section offers `d = d₁ + d₂` tons and flies on capacity `cap`, the excess
`e = max(0, d − cap)` bumps 2DA first: `σ₂ = min(e, d₂)`, then `σ₁ = e − σ₂`. Because both are
constants per (section, type) pair, the objective stays linear. 1DA costs more than twice as much to
spill, so the optimizer protects it: in the base and peak scenarios no 1DA is spilled at all
(`test_spill_is_product_aware`, `test_scenarios_move_in_the_expected_direction`).

**Fleet count.** Because the network is cyclic, the number of aircraft of a type equals what crosses
any single time cut. We cut at 00:00, which catches the overnight ground arcs plus every section still
airborne or turning at midnight (`arr + turn ≥ 1440`). `test_overnight_flight_counts_toward_fleet`
pins this down on a two-section instance.

**Ramp limit.** `hub_gates` maps any hub to its ramp positions. The super-hubs each hold 49 aircraft
during the base sort, so `SDF = 44` binds. `test_ramp_limit_is_respected` checks a two-aircraft hub
with one position.

**Cancellation.** `z[k]` keeps every scenario feasible. If the fleet or the ramp can't cover the
schedule, the model reports *which* sections it would drop and what that costs, instead of returning
"infeasible". Cancelling also spills the section's whole demand.

**Tie-breaker.** `ε = 1` per aircraft in use only chooses between plans that are otherwise equal, so
idle aircraft are not reported as used.

**Size.** 1,032 `x`, 258 `z` and 1,884 `g` variables. SCIP proves optimality in 0.2–1.4 s per
scenario on the development machine (about 2.5 s for all four, including model build).

## 5. Scenarios and results

`scenarios.standard_scenarios()` builds four solves on the same schedule (seed 21, **synthetic**):

| Scenario | Change | Cost / day | Tons captured | 1DA spilled | 2DA spilled | Cancelled |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `base` | none | 7.95M | 99.1% | 0 | 71k piece-legs | 0 |
| `aog-6xHeavy-100` | 6 fewer of the largest type | 8.16M | 98.3% | 0 | 125k | 0 |
| `peak+25%` | demand × 1.25 | 10.56M | 95.3% | 0 | 442k | 0 |
| `ramp-SDF=44` | `G_SDF = 44` | 10.47M | 95.4% | 74k | 271k | 10 |

How to read it. Losing six heavies *lowers* operating cost (smaller aircraft are cheaper per hour)
but spill grows by more. Peak season fills the fleet: every Heavy-100 flies, and the extra volume
spills as 2DA. A 44-position ramp at SDF is the most expensive change for its size: the optimizer
cancels ten day-bank and night sections into SDF and re-fleets others, and some 1DA spills because
whole sections disappear.

`compare(base, alt)` returns both summaries, deltas per cost component, piece-legs and every section
whose type changed. That JSON is all the explainer sees.

## 6. Explainer

`explain.explain_tradeoff` sends the comparison to Grok (`https://api.x.ai/v1`, default model
`grok-4.7`, `temperature=0.2`). The system prompt asks for 4–6 bullets covering what changed, why,
the impact and one action, using only the given numbers. With no `XAI_API_KEY`, `mock_explanation`
fills a deterministic template from the same JSON, so tests, CI and the Pages dashboard need no key.
A unit test patches the client and checks that the request goes to the xAI endpoint with that prompt.

## 7. Dashboard data contract

`skyforge export-web` ([`webexport.py`](../src/skyforge/webexport.py)) writes
`docs/data/skyforge.json` (about 116 KB):

| Key | Content |
| --- | --- |
| `meta` | version, solver, `kg_per_piece`, `data: "synthetic"` |
| `airports` | every airport in `airports.json`, projected, with FAA rank, network role, `prominent` (ONT) and `mustLabel` (California and network stations) |
| `stations`, `fleet`, `flights` | the schedule and fleet exactly as solved |
| `routes["O-D"]` | the great-circle polyline in frame coordinates |
| `scenarios[name].flights` | one row per section: `[fleet index or −1 if cancelled, offered t, carried t]` |
| `scenarios[name].kpis` | the `AssignmentResult.summary()` the CLI prints, including piece-legs |
| `scenarios[name].hub_ground` | aircraft on the ground at SDF and MEM every 10 min, sampled from the MILP's `g` values |
| `scenarios[name].delta_vs_base`, `explanation` | the comparison deltas and the offline explanation |

The browser only interpolates between solved states for display. An aircraft's position along its
route is `(clock − dep) / block`, which is a visual, not a modelled trajectory. Which aircraft *type*
flies each section, whether it flies at all, and how many aircraft sit on each hub ramp comes from
the solve. Labels use the shared `usmap.js` placer: priority super-hub > regional > gateway > other by
FAA rank, 12 directions × 6 radii, leader lines when a label has to move far, and labels scale with zoom.

## 8. Limits

* One day, fixed departure times. Re-timing banks is the obvious next lever.
* Spill is a linear penalty. There is no recapture onto other sections or the other super-hub.
* No maintenance, crew, slot or sort-capacity constraints. Tail numbers are not modelled.
* Synthetic data only. The numbers show how the model behaves, not how any real network performs.

## References

* Hane, C. A., Barnhart, C., Johnson, E. L., Marsten, R. E., Nemhauser, G. L., & Sigismondi, G. (1995).
  The fleet assignment problem: solving a large-scale integer program. *Mathematical Programming*, 70, 211–232.
* Abara, J. (1989). Applying integer linear programming to the fleet assignment problem. *Interfaces*, 19(4), 20–28.
* Federal Aviation Administration (2024). *CY 2023 Qualifying Cargo Airports, Rank Order, and Percent Change from 2022.*
* OurAirports open data; us-atlas v3 (M. Bostock, ISC licence).
