# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
