"""Synthetic hub-and-spoke air cargo schedule.

One central hub, N spoke stations. Each spoke gets a night bank (spoke -> hub in the
evening, hub -> spoke before dawn after the hub sort) and, for busier spokes, a day
bank. Times are minutes after midnight on a repeating daily cycle. All synthetic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

DAY = 1440


@dataclass(frozen=True)
class Station:
    code: str
    x: float
    y: float
    is_hub: bool = False


@dataclass(frozen=True)
class Flight:
    id: str
    origin: str
    dest: str
    dep: int  # minutes after midnight
    block: int  # block minutes
    demand: float  # tons offered

    @property
    def arr(self) -> int:
        return self.dep + self.block

    @property
    def block_hours(self) -> float:
        return self.block / 60.0


@dataclass(frozen=True)
class FleetType:
    name: str
    capacity: float  # tons
    cost_per_block_hour: float
    count: int


@dataclass
class Schedule:
    hub: str
    stations: dict[str, Station]
    flights: list[Flight]
    min_turn: int = 45  # minutes on ground between arrival and next departure

    def scaled(self, factor: float) -> Schedule:
        return Schedule(
            self.hub,
            self.stations,
            [replace(f, demand=round(f.demand * factor, 1)) for f in self.flights],
            self.min_turn,
        )

    def total_demand(self) -> float:
        return sum(f.demand for f in self.flights)


DEFAULT_FLEET = (
    FleetType("Heavy-90", capacity=90, cost_per_block_hour=14_000, count=2),
    FleetType("Medium-45", capacity=45, cost_per_block_hour=7_500, count=4),
    FleetType("Feeder-18", capacity=18, cost_per_block_hour=3_200, count=6),
)


def generate_schedule(n_spokes: int = 8, seed: int = 21, day_bank_share: float = 0.5) -> Schedule:
    rng = np.random.default_rng(seed)
    hub = Station("HUB", 0.0, 0.0, is_hub=True)
    stations = {"HUB": hub}
    flights: list[Flight] = []
    codes = [f"S{i:02d}" for i in range(1, n_spokes + 1)]
    weights = rng.lognormal(0.0, 0.55, size=n_spokes)
    day_bank = set(np.array(codes)[np.argsort(-weights)[: max(1, int(n_spokes * day_bank_share))]])

    for code, w in zip(codes, weights, strict=True):
        ang, dist = rng.uniform(0, 2 * math.pi), rng.uniform(300, 1500)  # km
        stations[code] = Station(code, dist * math.cos(ang), dist * math.sin(ang))
        block = int(round(35 + dist / 12.0))  # taxi/climb overhead + ~720 km/h cruise
        base = float(np.clip(30 * w, 8, 95))

        def add(
            tag: str, o: str, d: str, dep: int, mult: float, code: str = code, block: int = block, base: float = base
        ) -> None:
            demand = round(base * mult * rng.uniform(0.85, 1.15), 1)
            flights.append(Flight(f"{tag}-{code}", o, d, dep % DAY, block, demand))

        # Night bank: arrive at the hub between ~22:30 and ~00:30 for the sort ...
        arr_target = int(rng.integers(22 * 60 + 30, 24 * 60 + 30))
        add("N-IN", code, "HUB", arr_target - block, 1.0)
        # ... and depart the hub between 03:00 and 04:30 after the sort.
        add("N-OUT", "HUB", code, int(rng.integers(3 * 60, 4 * 60 + 30)), 0.95)
        if code in day_bank:
            add("D-IN", code, "HUB", int(rng.integers(10 * 60, 12 * 60)), 0.45)
            add("D-OUT", "HUB", code, int(rng.integers(14 * 60, 16 * 60)), 0.40)

    flights.sort(key=lambda f: (f.dep, f.id))
    return Schedule("HUB", stations, flights)
