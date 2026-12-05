"""Charts for SkyForge (matplotlib, headless): network map, bank timeline, scenario costs, fleet use.

Run ``skyforge report --out docs/img``. Every figure comes from a live solve of the fleet-assignment
MILP on the synthetic schedule. Maps use the vendored contiguous-US basemap (Albers equal-area).
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

from .assign import AssignmentResult  # noqa: E402
from .geo import projected_arc  # noqa: E402
from .schedule import DAY, KG_PER_PIECE, FleetType, Schedule  # noqa: E402

BG = "#05060c"
INK = "#e8ecff"
MUTED = "#8a90b2"
FLEET_COLORS = ["#ff2bd6", "#22e4ff", "#00ff9c", "#e6ff3d", "#a855f7"]
COST_COLORS = {"operating_cost": "#2f7bff", "spill_cost": "#a855f7", "cancel_cost": "#ff2bd6"}

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "figure.facecolor": BG,
        "axes.facecolor": BG,
        "savefig.facecolor": BG,
        "axes.edgecolor": "#2a2f55",
        "axes.labelcolor": INK,
        "text.color": INK,
        "axes.titleweight": "bold",
        "axes.titlesize": 12,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "figure.dpi": 110,
    }
)


def millions(v: float, _pos: int | None = None) -> str:
    if abs(v) >= 1e6:
        return f"{v / 1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"{v / 1e3:.0f}k"
    return f"{v:,.0f}"


def _colors(fleet: tuple[FleetType, ...]) -> dict[str, str]:
    return {f.name: FLEET_COLORS[i % len(FLEET_COLORS)] for i, f in enumerate(fleet)}


@cache
def _basemap() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(resources.files("skyforge").joinpath("data/us_states.json").read_text())
    return data


def fig_network(schedule: Schedule, result: AssignmentResult, fleet: tuple[FleetType, ...]) -> Figure:
    """US map of the night network: one arc per route, coloured by the largest fleet type assigned."""
    geo = _basemap()
    colors = _colors(fleet)
    order = {f.name: i for i, f in enumerate(fleet)}
    fig, ax = plt.subplots(figsize=(11, 7))
    for s in geo["states"]:
        for ring in s["rings"]:
            xy = np.asarray(ring).reshape(-1, 2)
            ax.plot(xy[:, 0], xy[:, 1], color="#22e4ff", lw=0.35, alpha=0.35)
    for ring in geo["nation"]:
        xy = np.asarray(ring).reshape(-1, 2)
        ax.fill(xy[:, 0], xy[:, 1], color="#0d0f24", zorder=0)
        ax.plot(xy[:, 0], xy[:, 1], color="#a855f7", lw=0.9)
    routes: dict[tuple[str, str], tuple[float, str]] = {}
    for f in schedule.flights:
        key = (min(f.origin, f.dest), max(f.origin, f.dest))
        a = result.assignment.get(f.id, "CANCELLED")
        tons, best = routes.get(key, (0.0, "CANCELLED"))
        if a != "CANCELLED" and (best == "CANCELLED" or order[a] < order[best]):
            best = a
        routes[key] = (tons + f.demand, best)
    tmax = max(t for t, _ in routes.values())
    segs, widths, cols = [], [], []
    for (o, d), (tons, best) in routes.items():
        so, sd = schedule.stations[o], schedule.stations[d]
        segs.append(projected_arc(so.lon, so.lat, sd.lon, sd.lat, 16))
        widths.append(0.4 + 3.2 * np.sqrt(tons / tmax))
        cols.append(colors.get(best, "#ff3c78"))
    ax.add_collection(LineCollection(segs, linewidths=widths, colors=cols, alpha=0.7, zorder=2))
    size = {"superhub": 160, "regional": 70, "gateway": 18, "feeder": 10}
    for s in schedule.stations.values():
        ax.scatter(s.x, s.y, s=size[s.kind], c="#ffffff" if s.kind == "superhub" else "#22e4ff", zorder=4)
        if s.kind != "feeder":
            ax.annotate(
                s.code,
                (s.x, s.y),
                xytext=(4, 4),
                textcoords="offset points",
                fontsize=8.5 if s.kind in ("superhub", "regional") else 6.5,
                fontweight="bold" if s.kind in ("superhub", "regional") else "normal",
                color=INK,
                zorder=5,
            )
    w, h = geo["frame"]
    ax.set_xlim(0, w)
    ax.set_ylim(h, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    handles = [Line2D([0], [0], color=c, lw=3, label=n) for n, c in colors.items()]
    ax.legend(handles=handles, frameon=False, loc="lower left", fontsize=8.5, labelcolor=INK)
    ax.set_title(
        f"Daily schedule ({result.scenario}): {len(schedule.flights)} flights, "
        f"{millions(result.tons_carried * 1000 / KG_PER_PIECE)} piece-legs carried (synthetic)",
        loc="left",
    )
    fig.tight_layout()
    return fig


def fig_banks(schedule: Schedule, result: AssignmentResult, fleet: tuple[FleetType, ...]) -> Figure:
    """Aircraft airborne by fleet type through the day, plus aircraft on the ground at each super-hub."""
    colors = _colors(fleet)
    t = np.arange(0, DAY, 5)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    bottom = np.zeros(len(t))
    for ft in fleet:
        airborne = np.zeros(len(t))
        for f in schedule.flights:
            if result.assignment.get(f.id) != ft.name:
                continue
            d0, d1 = f.dep, f.dep + f.block
            airborne += ((t >= d0) & (t < d1)) | ((t + DAY >= d0) & (t + DAY < d1))
        ax1.fill_between(t / 60, bottom, bottom + airborne, color=colors[ft.name], alpha=0.75, label=ft.name, lw=0)
        bottom += airborne
    ax1.set_ylabel("Aircraft airborne")
    ax1.legend(frameon=False, ncols=len(fleet), fontsize=8.5, loc="upper center")
    ax1.set_title("Banks: night inbound, sort, dawn outbound, day bank", loc="left")
    for hub, prof in result.hub_ground_profile.items():
        xs = [m / 60 for m, _ in prof] + [24]
        ys = [n for _, n in prof] + [prof[-1][1]]
        ax2.step(xs, ys, where="post", label=hub, lw=1.8, color="#ff2bd6" if hub == "SDF" else "#22e4ff")
    ax2.set_ylabel("On the ground")
    ax2.set_xlabel("Time of day (hub local)")
    ax2.legend(frameon=False, fontsize=8.5)
    ax2.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(2))
    ax2.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{int(v):02d}:00"))
    for ax in (ax1, ax2):
        ax.grid(alpha=0.12)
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
            f"{millions(r.total_cost)}\n{r.load_factor_capture:.1%} carried",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=INK,
        )
    ax.set_ylabel("Daily cost (synthetic units)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(millions))
    ax.set_ylim(0, float(np.max(bottom)) * 1.2)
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
        "network": fig_network(schedule, results[0], fleet),
        "schedule": fig_banks(schedule, results[0], fleet),
        "scenario_costs": fig_scenario_costs(results),
        "fleet_utilization": fig_fleet_utilization(schedule, results, fleet),
    }
    paths = []
    for name, fig in figs.items():
        p = out / f"{name}.png"
        fig.savefig(p, bbox_inches="tight", dpi=120)
        plt.close(fig)
        paths.append(p)
    return paths
