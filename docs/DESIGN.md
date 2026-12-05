# SkyForge design

SkyForge answers one planning question: *given tomorrow's flights, which aircraft type should fly
each one, and what does a disruption cost?* The answer comes from an exact MILP. Grok only explains
the solver's output. It never decides anything numeric.

## 1. Schedule (synthetic)

`schedule.generate_schedule(n_spokes=8, seed=21)` places one hub and eight spokes 300–1,500 km away
at random bearings. Each spoke gets a **night bank** (spoke → hub arriving 22:30–00:30 for the sort,
hub → spoke departing 03:00–04:30). The heavier half of the spokes also get a lighter **day bank**.
Block time is `35 min + distance / 12 km/min` (taxi and climb overhead plus about 720 km/h cruise).
Offered tons per flight come from a lognormal spoke weight with ±15% noise. The default seed gives
24 flights and 706 t/day.

Fleet types are generic: `Heavy-90` (90 t, 14,000/block hour, 2 aircraft), `Medium-45` (45 t,
7,500/h, 4) and `Feeder-18` (18 t, 3,200/h, 6). The ratios are plausible but not tied to real
aircraft.

## 2. Time-space network

For each station *s* we collect **event times**: departures, and arrivals plus the minimum turn
(45 min), when the aircraft becomes ready again. Events are sorted, and ground arcs connect each event
to the next. The last ground arc wraps to the first event of the day, so the plan repeats daily.
Event nodes are shared by all fleet types, which lets the gate constraint sum across types.

## 3. Formulation

Sets: flights *K*, fleet types *F*, stations *S*, events *i ∈ E(s)*.

| Symbol | Meaning |
| --- | --- |
| `x[k,f] ∈ {0,1}` | flight *k* is flown by type *f* |
| `z[k] ∈ {0,1}` | flight *k* is cancelled |
| `g[f,s,i] ∈ ℤ≥0` | aircraft of type *f* on the ground at *s* after event *i* |
| `c[k,f]` | block hours(k) × hourly cost(f) |
| `σ[k,f] = max(0, d_k − cap_f)` | tons spilled if *f* flies *k* |
| `s = 900`, `P = 60,000`, `ε = 1` | spill price per ton, cancellation penalty, aircraft tie-breaker |

```
min  Σ_{k,f} (c[k,f] + s·σ[k,f])·x[k,f]  +  Σ_k (P + s·d_k)·z[k]  +  ε·Σ_f A_f

s.t. Σ_f x[k,f] + z[k] = 1                                         ∀ k            cover
     g[f,s,i−1] + Σ_{k: ready at (s,i)} x[k,f]
                = g[f,s,i] + Σ_{k: departs at (s,i)} x[k,f]        ∀ f, s, i      balance (i−1 wraps)
     A_f = Σ_s g[f,s,last(s)] + Σ_{k busy at 00:00} x[k,f] ≤ N_f   ∀ f            fleet count
     Σ_f g[f,HUB,i] ≤ G                                            ∀ i ∈ E(HUB)   gates (optional)
```

**Fleet count.** Because the network is cyclic, the number of aircraft of a type equals what crosses
any single time cut. We cut at 00:00, which catches the overnight ground arcs plus every flight still
airborne or turning at midnight (`arr + turn ≥ 1440`). `test_overnight_flight_counts_toward_fleet`
pins this down on a two-flight instance.

**Spill.** Freight above the assigned type's capacity is lost at `s` per ton. This is what makes
gauge matter. Without it the cheapest type would win every flight.

**Cancellation.** `z[k]` keeps every scenario feasible. If the fleet or the gates can't cover the
schedule, the model reports *which* flights it would drop and what that costs, instead of returning
"infeasible". Cancelling also spills the flight's whole demand.

**Tie-breaker.** `ε = 1` per aircraft in use is tiny next to any real cost, so it only chooses between
plans that are otherwise equal. It stops idle aircraft from being reported as used, which makes the
AOG scenario's "aircraft used" meaningful.

**Size.** For the default schedule the model has 72 `x`, 24 `z` and 144 `g` variables. SCIP proves
optimality on all four standard scenarios in about 0.25 s combined on the development machine.

## 4. Scenarios

`scenarios.standard_scenarios()` builds four solves on the same schedule:

| Scenario | Change | What it tests |
| --- | --- | --- |
| `base` | none | reference plan |
| `aog-1xHeavy-90` | one fewer of the largest type | losing large gauge |
| `peak+25%` | demand × 1.25 | gauge and fleet headroom |
| `hub-gates=7` | `G = 7` | ground capacity during the sort |

`compare(base, alt)` returns both summaries, deltas per cost component and tonnage, and every flight
whose type changed. That JSON is all the explainer sees.

## 5. Explainer

`explain.explain_tradeoff` sends the comparison to Grok (`https://api.x.ai/v1`, default model
`grok-4.7`, `temperature=0.2`). The system prompt asks for 4–6 bullets covering what changed, why,
the impact and one action, using only the given numbers. With no `XAI_API_KEY`, `mock_explanation`
fills a deterministic template from the same JSON, so tests, CI and the Pages dashboard need no key.
A unit test patches the client and checks that the request goes to the xAI endpoint with that prompt.

## 6. Dashboard data contract

`skyforge export-web` ([`webexport.py`](../src/skyforge/webexport.py)) writes
`docs/data/skyforge.json`:

| Key | Content |
| --- | --- |
| `stations`, `fleet`, `flights` | the schedule and fleet exactly as solved |
| `scenarios[name].flights` | assigned type (or `CANCELLED`), offered and carried tons per flight |
| `scenarios[name].kpis` | the `AssignmentResult.summary()` the CLI prints |
| `scenarios[name].hub_ground` | aircraft on the ground at the hub every 10 min, sampled from the MILP's `g[·,HUB,·]` values |
| `scenarios[name].delta_vs_base`, `explanation` | the comparison deltas and the offline explanation |

The browser only interpolates between solved states for display. An aircraft's position along its
lane is `(clock − dep) / block`, which is a visual, not a modelled trajectory. Which aircraft *type*
flies each flight, and whether it flies at all, comes from the solve. Tail numbers are not modelled
(see Roadmap: tail assignment).

## 7. Limits

* One day, one hub, fixed departure times. Re-timing banks is the obvious next lever.
* Spill is a linear penalty. There is no recapture onto other flights.
* No maintenance, crew or sort-capacity constraints.
* Synthetic data only. The numbers show how the model behaves, not how any real network performs.

## References

* Hane, C. A., Barnhart, C., Johnson, E. L., Marsten, R. E., Nemhauser, G. L., & Sigismondi, G. (1995).
  The fleet assignment problem: solving a large-scale integer program. *Mathematical Programming*, 70, 211–232.
* Abara, J. (1989). Applying integer linear programming to the fleet assignment problem. *Interfaces*, 19(4), 20–28.
