"""``skyforge demo``: build a schedule, assign fleets, run what-ifs, explain trade-offs."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .explain import explain_tradeoff
from .scenarios import compare, run_scenarios, standard_scenarios
from .schedule import DEFAULT_FLEET, generate_schedule


def _fmt_t(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def cmd_demo(args: argparse.Namespace) -> int:
    sched = generate_schedule(n_spokes=args.spokes, seed=args.seed)
    print(
        f"Synthetic schedule: {len(sched.flights)} flights, {len(sched.stations) - 1} spokes, "
        f"{sched.total_demand():,.0f} t/day offered"
    )
    print("Fleet: " + ", ".join(f"{f.count}x {f.name} ({f.capacity:.0f} t)" for f in DEFAULT_FLEET))

    results = run_scenarios(sched, standard_scenarios(gates=args.gates))
    base = results[0]

    print("\nBase assignment")
    print(f"  {'flight':<10} {'route':<10} {'dep':>5} {'arr':>5} {'tons':>6}  fleet")
    for f in sched.flights:
        print(
            f"  {f.id:<10} {f.origin + '-' + f.dest:<10} {_fmt_t(f.dep):>5} {_fmt_t(f.arr % 1440):>5} "
            f"{f.demand:>6.1f}  {base.assignment[f.id]}"
        )

    print("\nScenarios")
    print(f"  {'scenario':<18} {'total cost':>11} {'spill':>8} {'cancel':>8} {'captured':>9}  aircraft used")
    for r in results:
        s = r.summary()
        print(
            f"  {s['scenario']:<18} {s['total_cost']:>11,} {s['spill_cost']:>8,} {s['cancel_cost']:>8,} "
            f"{r.load_factor_capture:>9.1%}  {s['aircraft_used']}"
        )

    for alt in results[1:]:
        text, backend = explain_tradeoff(compare(base, alt), args.model)
        print(f"\nTrade-off: {alt.scenario}  [{backend}]")
        print(text)
    print("\n(all data synthetic)")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .viz import write_report

    sched = generate_schedule(n_spokes=args.spokes, seed=args.seed)
    results = run_scenarios(sched, standard_scenarios(gates=args.gates))
    for p in write_report(sched, results, DEFAULT_FLEET, Path(args.out)):
        print(f"wrote {p}")
    return 0


def cmd_export_web(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .webexport import write_payload

    payload = write_payload(Path(args.out), seed=args.seed, spokes=args.spokes, gates=args.gates)
    for name in payload["order"]:
        k = payload["scenarios"][name]["kpis"]
        print(f"  {name:<18} cost={k['total_cost']:>9,}  captured={k['demand_captured']:.1%}")
    print(f"wrote {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="skyforge", description="Air network planning on OR-Tools + Grok.")
    p.add_argument("--version", action="version", version=f"skyforge {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="schedule -> fleet assignment -> what-ifs -> Grok explanation")
    d.add_argument("--seed", type=int, default=21)
    d.add_argument("--spokes", type=int, default=8)
    d.add_argument("--gates", type=int, default=7, help="hub gate limit for the gate scenario")
    d.add_argument("--model", default=None)
    d.set_defaults(func=cmd_demo)
    r = sub.add_parser("report", help="write charts to docs/img (needs skyforge[viz])")
    r.add_argument("--seed", type=int, default=21)
    r.add_argument("--spokes", type=int, default=8)
    r.add_argument("--gates", type=int, default=7)
    r.add_argument("--out", default="docs/img")
    r.set_defaults(func=cmd_report)
    w = sub.add_parser("export-web", help="solve every scenario and write the dashboard JSON")
    w.add_argument("--seed", type=int, default=21)
    w.add_argument("--spokes", type=int, default=8)
    w.add_argument("--gates", type=int, default=7)
    w.add_argument("--out", default="docs/data/skyforge.json")
    w.set_defaults(func=cmd_export_web)
    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
