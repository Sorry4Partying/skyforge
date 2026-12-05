# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.3.0] - 2026-12-04

### Added
- Continental US geography: vendored us-atlas state outlines (ISC), an in-repo Albers projection,
  great-circle routes and haversine block times (`geo.py`, `scripts/build_geo.py`, `make geo`).
- National network on real US cargo airports (FAA CY2023 ranks, OurAirports coordinates): two
  comparable super-hubs (SDF, MEM), seven regional hubs, 30 gateways and eight California feeders.
- Volumes in millions: Next-Day Air 1.9M and 2-Day Air 2.9M pieces per day at a stated 2 kg per
  piece; 258 sections offering 7.49M piece-legs.
- Product-aware spill (2-Day Air is bumped before Next-Day Air, priced 3,000 vs 7,000 per ton) and
  per-hub ramp limits (`hub_gates`); results report piece-legs carried and spilled by product.
- Dashboard rebuilt on the US map with neon IATA labels (collision-avoiding, leader lines, zoom and
  pan, SoCal/East Coast views), ramp rings at both super-hubs, fleet, cost, ramp and airborne panels,
  speed/pause/tour controls and URL parameters. New stills: ramp-limit and SoCal views.
- `network.png` report chart; tests for geography, tonnage-to-pieces consistency, product-aware
  spill and ramp limits.

### Changed
- Generic fleet is now Heavy-100, Large-65, Medium-45 and Feeder-12. Scenarios are base,
  AOG 6× Heavy-100, peak +25% and ramp limit SDF = 44. Accent colour is electric lime.

## [0.2.0] - 2026-12-04

### Added
- Animated web dashboard in `docs/` (vanilla JS, canvas + SVG, no build step) deployed to GitHub
  Pages: aircraft fly the schedule coloured by assigned fleet type, cancelled flights and spill are
  marked, the hub gate ring and ground curve come from the MILP's ground variables, and scenarios
  animate between solved plans.
- `skyforge export-web` writes the dashboard JSON from real solves. `AssignmentResult` now records
  the hub ground profile. `scripts/capture.py` records the screenshot, GIF and MP4 with headless
  Chrome and fails on JS errors.
- `skyforge report`: schedule Gantt, scenario cost breakdown and fleet utilization charts.
- `docs/DESIGN.md` with the full formulation, Dockerfile, Makefile, CONTRIBUTING, issue/PR
  templates and a Pages workflow.
- Strict typing (`mypy --strict` clean). CI runs lint, typecheck, tests, the demo, the chart and
  JSON builds, and a Docker build.

### Changed
- Results record the fleet available per scenario, and `demand_captured` is reported consistently
  between the CLI and the summary JSON.

## [0.1.0] - 2026-12-04

### Added
- Synthetic hub-and-spoke schedule and generic fleet.
- Time-space fleet-assignment MILP with spill, cancellation and hub-gate limits (OR-Tools SCIP/CBC).
- AOG, peak and gate what-ifs, Grok trade-off explainer with an offline fallback, and CLI.
