"""``skyforge demo``: build a schedule, assign fleets, run what-ifs, explain trade-offs."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .explain import _m, explain_tradeoff
from .scenarios import DEFAULT_GATES, compare, run_scenarios, standard_scenarios
from .schedule import AIR_SHARE_2DA, DEFAULT_FLEET, KG_PER_PIECE, PIECES_1DA, PIECES_2DA, generate_schedule


def _fmt_t(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _gates(spec: str | None) -> dict[str, int]:
    """``"SDF=44,MEM=46"`` -> ``{"SDF": 44, "MEM": 46}``."""
    if not spec:
        return dict(DEFAULT_GATES)
    out = {}
    for part in spec.split(","):
        hub, _, n = part.partition("=")
        out[hub.strip().upper()] = int(n)
    return out


def cmd_demo(args: argparse.Namespace) -> int:
    sched = generate_schedule(seed=args.seed)
    tons = sched.tons_by_product()
    kinds: dict[str, int] = {}
    for st in sched.stations.values():
        kinds[st.kind] = kinds.get(st.kind, 0) + 1
    print(
        f"Synthetic schedule on real US airports: {len(sched.flights)} flights, "
        f"{kinds.get('superhub', 0)} super-hubs, {kinds.get('regional', 0)} regional hubs, "
        f"{kinds.get('gateway', 0)} gateways, {kinds.get('feeder', 0)} feeders"
    )
    print(
        f"Planning day: 1DA {_m(PIECES_1DA)} pieces, 2DA {_m(PIECES_2DA)} pieces "
        f"({AIR_SHARE_2DA:.0%} by air) at {KG_PER_PIECE:g} kg/piece"
    )
    print(
        f"Flight legs offer {sched.total_demand():,.0f} t/day = {_m(sched.total_demand() * 1000 / KG_PER_PIECE)} "
        f"piece-legs (1DA {_m(tons['1DA'] * 1000 / KG_PER_PIECE)}, 2DA {_m(tons['2DA'] * 1000 / KG_PER_PIECE)}); "
        "each piece flies into a hub and out again"
    )
    print("Fleet: " + ", ".join(f"{f.count}x {f.name} ({f.capacity:.0f} t)" for f in DEFAULT_FLEET))

    results = run_scenarios(sched, standard_scenarios(gates=_gates(args.gates)))
    base = results[0]

    if args.flights:
        print("\nBase assignment")
        print(f"  {'flight':<18} {'dep':>5} {'arr':>5} {'tons':>6}  fleet")
        for f in sched.flights:
            print(
                f"  {f.id:<18} {_fmt_t(f.dep):>5} {_fmt_t(f.arr % 1440):>5} {f.demand:>6.1f}  {base.assignment[f.id]}"
            )

    print("\nScenarios")
    print(
        f"  {'scenario':<22} {'total cost':>11} {'spill':>10} {'cancel':>9} {'carried':>7} {'1DA spill':>9} "
        f"{'2DA spill':>9} {'cxl':>4}  solve"
    )
    for r in results:
        s = r.summary()
        print(
            f"  {s['scenario']:<22} {s['total_cost']:>11,} {s['spill_cost']:>10,} {s['cancel_cost']:>9,} "
            f"{_m(s['piece_legs_carried']):>7} {_m(s['piece_legs_spilled_1da']):>9} "
            f"{_m(s['piece_legs_spilled_2da']):>9} "
            f"{len(s['cancelled_flights']):>4}  {r.solve_seconds:.1f}s"
        )
    print(
        "\nAircraft used / peak on the ground at the super-hubs (base): "
        + str(base.aircraft_used)
        + " / "
        + str(base.peak_hub_ground)
    )

    for alt in results[1:]:
        text, backend = explain_tradeoff(compare(base, alt), args.model)
        print(f"\nTrade-off: {alt.scenario}  [{backend}]")
        print(text)
    print("\n(airport locations are real; schedule, fleet, volumes and costs are synthetic)")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .viz import write_report

    sched = generate_schedule(seed=args.seed)
    results = run_scenarios(sched, standard_scenarios(gates=_gates(args.gates)))
    for p in write_report(sched, results, DEFAULT_FLEET, Path(args.out)):
        print(f"wrote {p}")
    return 0


def cmd_export_web(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .webexport import write_payload

    payload = write_payload(Path(args.out), seed=args.seed, gates=_gates(args.gates))
    for name in payload["order"]:
        k = payload["scenarios"][name]["kpis"]
        print(f"  {name:<22} cost={k['total_cost']:>11,}  captured={k['demand_captured']:.1%}")
    print(f"wrote {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="skyforge", description="Air network planning on OR-Tools + Grok.")
    p.add_argument("--version", action="version", version=f"skyforge {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    gates_help = "ramp positions for the ramp scenario, e.g. SDF=44 or SDF=44,MEM=46"
    d = sub.add_parser("demo", help="schedule -> fleet assignment -> what-ifs -> Grok explanation")
    d.add_argument("--seed", type=int, default=21)
    d.add_argument("--gates", default=None, help=gates_help)
    d.add_argument("--flights", action="store_true", help="print the full base assignment")
    d.add_argument("--model", default=None)
    d.set_defaults(func=cmd_demo)
    r = sub.add_parser("report", help="write charts to docs/img (needs skyforge[viz])")
    r.add_argument("--seed", type=int, default=21)
    r.add_argument("--gates", default=None, help=gates_help)
    r.add_argument("--out", default="docs/img")
    r.set_defaults(func=cmd_report)
    w = sub.add_parser("export-web", help="solve every scenario and write the dashboard JSON")
    w.add_argument("--seed", type=int, default=21)
    w.add_argument("--gates", default=None, help=gates_help)
    w.add_argument("--out", default="docs/data/skyforge.json")
    w.set_defaults(func=cmd_export_web)
    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
