"""Charts for SkyForge (matplotlib, headless): schedule Gantt, scenario costs, fleet utilization.

Run ``skyforge report --out docs/img``. Every figure comes from a live solve of the
fleet-assignment MILP on the synthetic schedule.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from .assign import AssignmentResult  # noqa: E402
from .schedule import DAY, FleetType, Schedule  # noqa: E402

INK = "#1f2933"
MUTED = "#7b8794"
FLEET_COLORS = ["#1d4ed8", "#0d9488", "#f59e0b", "#9333ea", "#dc2626"]
COST_COLORS = {"operating_cost": "#334e68", "spill_cost": "#f0b429", "cancel_cost": "#d64545"}

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.edgecolor": "#cbd2d9",
        "axes.labelcolor": INK,
        "axes.titleweight": "bold",
        "axes.titlesize": 12,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "figure.dpi": 110,
    }
)


def _colors(fleet: tuple[FleetType, ...]) -> dict[str, str]:
    return {f.name: FLEET_COLORS[i % len(FLEET_COLORS)] for i, f in enumerate(fleet)}


def fig_schedule(schedule: Schedule, result: AssignmentResult, fleet: tuple[FleetType, ...]) -> Figure:
    """Gantt of the daily schedule: one row per spoke, bars coloured by assigned fleet type."""
    colors = _colors(fleet)
    spokes = sorted({f.origin if f.dest == schedule.hub else f.dest for f in schedule.flights}, reverse=True)
    row = {s: i for i, s in enumerate(spokes)}
    fig, ax = plt.subplots(figsize=(11, 5.2))
    for f in schedule.flights:
        spoke = f.origin if f.dest == schedule.hub else f.dest
        fleet_name = result.assignment.get(f.id, "?")
        cancelled = fleet_name == "CANCELLED"
        y = row[spoke] + (0.18 if f.dest == schedule.hub else -0.18)
        segments = [(f.dep, f.block)] if f.arr <= DAY else [(f.dep, DAY - f.dep), (0, f.arr - DAY)]
        for start, dur in segments:
            ax.broken_barh(
                [(start / 60, dur / 60)],
                (y - 0.15, 0.3),
                facecolors="white" if cancelled else colors.get(fleet_name, MUTED),
                edgecolor="#d64545" if cancelled else "white",
                hatch="////" if cancelled else None,
                linewidth=1,
            )
        cap = next((ft.capacity for ft in fleet if ft.name == fleet_name), 0.0)
        label = f"{f.demand:.0f}t" + (" !" if f.demand > cap and not cancelled else "")
        ax.text(
            (f.dep + f.block / 2) / 60 % 24,
            y,
            label,
            ha="center",
            va="center",
            fontsize=7,
            color="white" if not cancelled else "#d64545",
        )
    ax.set_yticks(range(len(spokes)), [f"{s}  (in / out)" for s in spokes])
    ax.set_xlim(0, 24)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(2))
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v):02d}:00"))
    ax.set_xlabel("Time of day (bars: upper = spoke→hub, lower = hub→spoke; '!' = demand above capacity)")
    ax.grid(axis="x", color="#eef0f2")
    ax.set_title(
        f"Daily schedule and optimal fleet assignment ({result.scenario}): {len(schedule.flights)} flights", loc="left"
    )
    handles = [Patch(color=c, label=n) for n, c in colors.items()]
    handles.append(Patch(facecolor="white", edgecolor="#d64545", hatch="////", label="Cancelled"))
    ax.legend(handles=handles, loc="upper center", ncol=len(handles), frameon=False, bbox_to_anchor=(0.5, -0.13))
    fig.text(0.01, 0.005, "Synthetic schedule and generic fleet types.", fontsize=8, color=MUTED)
    fig.tight_layout()
    return fig


def fig_scenario_costs(results: list[AssignmentResult]) -> Figure:
    names = [r.scenario for r in results]
    fig, ax = plt.subplots(figsize=(9.5, 4.4))
    bottom = np.zeros(len(results))
    for key, color in COST_COLORS.items():
        vals = np.array([getattr(r, key) for r in results])
        ax.bar(names, vals, bottom=bottom, color=color, label=key.replace("_", " ").capitalize(), width=0.6)
        bottom += vals
    for i, r in enumerate(results):
        ax.text(
            i,
            bottom[i],
            f"{r.total_cost:,.0f}\n{r.load_factor_capture:.1%} carried",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=INK,
        )
    ax.set_ylabel("Daily cost (synthetic units)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("{x:,.0f}"))
    ax.set_ylim(0, float(np.max(bottom)) * 1.18)
    ax.set_title("What each disruption costs: operating vs spill vs cancellations", loc="left")
    ax.legend(frameon=False, loc="upper left", ncol=3)
    fig.tight_layout()
    return fig


def fig_fleet_utilization(schedule: Schedule, results: list[AssignmentResult], fleet: tuple[FleetType, ...]) -> Figure:
    """Aircraft used vs available, and block hours flown, per fleet type and scenario."""
    colors = _colors(fleet)
    names = [r.scenario for r in results]
    x = np.arange(len(names))
    width = 0.8 / len(fleet)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.4))
    for i, ft in enumerate(fleet):
        used = [r.aircraft_used.get(ft.name, 0) for r in results]
        avail = [r.fleet_available.get(ft.name, ft.count) for r in results]
        pos = x - 0.4 + width * (i + 0.5)
        ax1.bar(pos, avail, width=width * 0.9, color="none", edgecolor=colors[ft.name], linewidth=1.2, ls="--")
        ax1.bar(pos, used, width=width * 0.9, color=colors[ft.name], label=ft.name)
        hours = [sum(f.block_hours for f in schedule.flights if r.assignment.get(f.id) == ft.name) for r in results]
        ax2.bar(pos, hours, width=width * 0.9, color=colors[ft.name], label=ft.name)
    for ax in (ax1, ax2):
        ax.set_xticks(x, names, rotation=12)
    ax1.set_ylabel("Aircraft")
    ax1.set_title("Aircraft used (solid) vs available (dashed)", loc="left")
    ax1.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    fig.legend(
        *ax1.get_legend_handles_labels(),
        loc="lower center",
        ncol=len(fleet),
        frameon=False,
        bbox_to_anchor=(0.5, -0.04),
    )
    ax2.set_ylabel("Block hours per day")
    ax2.set_title("Block hours flown by fleet type", loc="left")
    fig.tight_layout()
    return fig


def write_report(
    schedule: Schedule, results: list[AssignmentResult], fleet: tuple[FleetType, ...], out: Path
) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    figs = {
        "schedule": fig_schedule(schedule, results[0], fleet),
        "scenario_costs": fig_scenario_costs(results),
        "fleet_utilization": fig_fleet_utilization(schedule, results, fleet),
    }
    paths = []
    for name, fig in figs.items():
        p = out / f"{name}.png"
        fig.savefig(p, bbox_inches="tight", dpi=130)
        plt.close(fig)
        paths.append(p)
    return paths
