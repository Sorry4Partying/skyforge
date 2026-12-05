"""Synthetic nationwide air cargo schedule on real US cargo airports.

The network is a plausible national hub-and-gateway air network: two comparable super-hubs
(SDF, MEM), seven regional hubs, 30 gateways and eight California feeder stations. Airport
locations are real (see ``data/airports.json``); every volume, time and cost is synthetic.

Volumes start from a planning day in pieces (Next-Day Air and the air-routed share of 2-Day Air)
and convert to tons at a stated synthetic average of ``KG_PER_PIECE`` kilograms per piece.
Legs heavier than one large freighter are flown as several sections.

Banks (times are minutes after midnight, hub local time, on a repeating daily cycle):

* night inbound: gateway or regional hub -> super-hub, arriving 22:30-00:45 for the sort;
* night outbound: super-hub -> gateway or regional hub, departing 03:15-05:00 after the sort;
* day bank: regional hub <-> super-hub for deferred 2-Day Air (in 10:00-12:00, out 14:00-16:30);
* feeders: California feeder stations <-> their regional hub (in by 21:30, out 05:30-07:00);
* hub transfer: SDF <-> MEM sections that balance the two sorts.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from functools import cache
from importlib import resources
from typing import Any

import numpy as np

from .geo import haversine_km, project

DAY = 1440
KG_PER_PIECE = 2.0  # synthetic average weight per piece

SUPER_HUBS = ("SDF", "MEM")
REGIONAL_HUBS = ("ONT", "OAK", "DFW", "RFD", "IND", "PHL", "MIA")
GATEWAYS = (
    "ORD", "LAX", "RDU", "CVG", "JFK", "ATL", "SEA", "EWR", "IAH", "PHX",
    "PDX", "DEN", "BWI", "BDL", "MCO", "SLC", "BOS", "GSO", "TPA", "SAT",
    "ELP", "CLT", "MSP", "MCI", "DTW", "LAS", "SAN", "SMF", "PIT", "SFO",
)  # fmt: skip
FEEDERS = {
    "BFL": "ONT",
    "PSP": "ONT",
    "BUR": "ONT",
    "SNA": "ONT",
    "LGB": "ONT",
    "SBD": "ONT",
    "FAT": "OAK",
    "SCK": "OAK",
}

# Planning day (synthetic, a peak Monday): pieces moving by air.
PIECES_1DA = 1_900_000
PIECES_2DA = 2_900_000
AIR_SHARE_2DA = 0.60  # the rest of 2-Day Air rides deferred or ground-assisted legs (FlowCast's model)
DAY_BANK_SHARE_2DA = 0.30  # share of air 2DA that flies in the day bank
SECTION_TONS = 95.0  # split legs heavier than this into several sections
CRUISE_KMH = 780.0


@dataclass(frozen=True)
class Station:
    code: str
    kind: str  # "superhub" | "regional" | "gateway" | "feeder"
    name: str = ""
    lon: float = 0.0
    lat: float = 0.0
    x: float = 0.0  # projected frame coordinates (see geo.py)
    y: float = 0.0

    @property
    def is_hub(self) -> bool:
        return self.kind in ("superhub", "regional")


@dataclass(frozen=True)
class Flight:
    id: str
    origin: str
    dest: str
    dep: int  # minutes after midnight
    block: int  # block minutes
    demand: float  # tons offered
    share_1da: float = 1.0  # share of the tons that is Next-Day Air (the rest is 2-Day Air)
    bank: str = "night"

    @property
    def arr(self) -> int:
        return self.dep + self.block

    @property
    def block_hours(self) -> float:
        return self.block / 60.0

    @property
    def pieces(self) -> float:
        return self.demand * 1000.0 / KG_PER_PIECE


@dataclass(frozen=True)
class FleetType:
    name: str
    capacity: float  # tons
    cost_per_block_hour: float
    count: int


@dataclass
class Schedule:
    hubs: tuple[str, ...]
    stations: dict[str, Station]
    flights: list[Flight]
    min_turn: int = 45  # minutes on the ground between arrival and next departure

    @property
    def hub(self) -> str:
        return self.hubs[0]

    def scaled(self, factor: float) -> Schedule:
        return Schedule(
            self.hubs,
            self.stations,
            [replace(f, demand=round(f.demand * factor, 2)) for f in self.flights],
            self.min_turn,
        )

    def total_demand(self) -> float:
        return sum(f.demand for f in self.flights)

    def tons_by_product(self) -> dict[str, float]:
        one = sum(f.demand * f.share_1da for f in self.flights)
        return {"1DA": one, "2DA": self.total_demand() - one}


# Generic fleet: large freighters plus turboprop feeders. Capacities and costs are synthetic.
DEFAULT_FLEET = (
    FleetType("Heavy-100", capacity=100, cost_per_block_hour=16_500, count=48),
    FleetType("Large-65", capacity=65, cost_per_block_hour=11_800, count=34),
    FleetType("Medium-45", capacity=45, cost_per_block_hour=8_200, count=30),
    FleetType("Feeder-12", capacity=12, cost_per_block_hour=2_300, count=10),
)


@cache
def airport_table() -> dict[str, dict[str, Any]]:
    raw = json.loads(resources.files("skyforge").joinpath("data/airports.json").read_text())
    return {r["code"]: r for r in raw}


def _station(code: str, kind: str) -> Station:
    a = airport_table()[code]
    lon, lat = float(a["lon"]), float(a["lat"])
    x, y = project(lon, lat)
    return Station(code, kind, str(a["name"]), lon, lat, round(x, 1), round(y, 1))


def block_minutes(a: Station, b: Station) -> int:
    """Taxi, climb and descent overhead plus great-circle cruise."""
    return int(round(35 + 60 * haversine_km(a.lon, a.lat, b.lon, b.lat) / CRUISE_KMH))


def _weight(code: str) -> float:
    """Gravity weight from FAA landed weight; feeders carry a small synthetic share."""
    lw = airport_table()[code].get("landed_weight_lb_2023")
    floor = 2.0e8  # stations outside the FAA table get a small synthetic weight
    base = float(max(floor, float(lw) if lw else floor)) ** 0.55
    return float(base * (0.08 if code in FEEDERS else 1.0))


def generate_schedule(seed: int = 21, demand_factor: float = 1.0) -> Schedule:
    rng = np.random.default_rng(seed)
    stations: dict[str, Station] = {}
    for c in SUPER_HUBS:
        stations[c] = _station(c, "superhub")
    for c in REGIONAL_HUBS:
        stations[c] = _station(c, "regional")
    for c in GATEWAYS:
        stations[c] = _station(c, "gateway")
    for c in FEEDERS:
        stations[c] = _station(c, "feeder")

    markets = [c for c in stations if c not in SUPER_HUBS]
    w = np.array([_weight(c) for c in markets])
    w = w * rng.lognormal(0.0, 0.12, len(w))
    share = dict(zip(markets, w / w.sum(), strict=True))
    t1 = PIECES_1DA * KG_PER_PIECE / 1000 * demand_factor  # tons
    t2 = PIECES_2DA * AIR_SHARE_2DA * KG_PER_PIECE / 1000 * demand_factor
    mix = dict(zip(markets, rng.lognormal(0.0, 0.18, len(markets)), strict=True))  # local 1DA/2DA mix
    mix_norm = sum(share[c] * mix[c] for c in markets)
    night1 = {c: t1 * s * mix[c] / mix_norm for c, s in share.items()}
    night2 = {c: t2 * (1 - DAY_BANK_SHARE_2DA) * s for c, s in share.items()}

    # Regional catchments: each regional hub's own market, its feeders and the gateways nearest to it.
    def nearest_regional(c: str) -> str:
        s = stations[c]
        return min(REGIONAL_HUBS, key=lambda r: haversine_km(s.lon, s.lat, stations[r].lon, stations[r].lat))

    catch = {r: share[r] for r in REGIONAL_HUBS}
    for c in [*GATEWAYS, *FEEDERS]:
        catch[FEEDERS.get(c) or nearest_regional(c)] += share[c]
    day2 = {r: t2 * DAY_BANK_SHARE_2DA * catch[r] for r in REGIONAL_HUBS}

    flights: list[Flight] = []

    def leg(tag: str, o: str, d: str, dep: int, tons1: float, tons2: float, bank: str, n: int) -> None:
        tons = tons1 + tons2
        block = block_minutes(stations[o], stations[d])
        for k in range(n):
            jitter = int(rng.integers(-6, 7)) + 9 * k
            fid = f"{tag}-{o}-{d}" + (f"-{k + 1}" if n > 1 else "")
            flights.append(
                Flight(fid, o, d, (dep + jitter) % DAY, block, round(tons / n, 2), round(tons1 / tons, 4), bank)
            )

    def pair(
        tag: str,
        a: str,
        b: str,
        dep_in: int,
        dep_out: int,
        load_in: tuple[float, float],
        load_out: tuple[float, float],
        bank: str,
    ) -> None:
        """Inbound a->b and the matching outbound b->a with the same number of sections."""
        n = max(1, math.ceil(max(sum(load_in), sum(load_out)) / SECTION_TONS))
        leg(f"{tag}-IN", a, b, dep_in, *load_in, bank, n)
        leg(f"{tag}-OUT", b, a, dep_out, *load_out, bank, n)

    def hub_split(c: str) -> dict[str, float]:
        s = stations[c]
        inv = {h: haversine_km(s.lon, s.lat, stations[h].lon, stations[h].lat) ** -0.35 for h in SUPER_HUBS}
        tot = sum(inv.values())
        return {h: v / tot for h, v in inv.items()}

    # Feeder volume rides to the regional hub, then on the regional's night sections.
    feeder_load = dict.fromkeys(REGIONAL_HUBS, (0.0, 0.0))
    for f, r in FEEDERS.items():
        a1, a2 = feeder_load[r]
        feeder_load[r] = (a1 + night1[f], a2 + night2[f])
        arr = int(rng.integers(20 * 60, 21 * 60 + 30))
        dep_in = arr - block_minutes(stations[f], stations[r])
        dep_out = int(rng.integers(5 * 60 + 30, 7 * 60))
        pair("F", f, r, dep_in, dep_out, (night1[f], night2[f]), (night1[f] * 0.97, night2[f] * 0.97), "feeder")

    for c in [*REGIONAL_HUBS, *GATEWAYS]:
        l1, l2 = night1[c], night2[c]
        if c in feeder_load:
            l1 += feeder_load[c][0]
            l2 += feeder_load[c][1]
        for h, sh in hub_split(c).items():
            arr = int(rng.integers(22 * 60 + 30, 24 * 60 + 45))
            dep_in = arr - block_minutes(stations[c], stations[h])
            dep_out = int(rng.integers(3 * 60 + 15, 5 * 60))
            m = rng.uniform(0.94, 1.04)
            pair("N", c, h, dep_in, dep_out, (l1 * sh, l2 * sh), (l1 * sh * m, l2 * sh * m), "night")
    for r in REGIONAL_HUBS:
        for h, sh in hub_split(r).items():
            dep_in, dep_out = int(rng.integers(10 * 60, 12 * 60)), int(rng.integers(14 * 60, 16 * 60 + 30))
            pair("D", r, h, dep_in, dep_out, (0.0, day2[r] * sh), (0.0, day2[r] * sh * 0.95), "day")
    # SDF <-> MEM transfer sections balance the two sorts (synthetic 6% of night 1DA each way).
    xfer = 0.06 * t1
    pair("X", "SDF", "MEM", 1 * 60 + 10, 1 * 60 + 20, (xfer, 0.0), (xfer, 0.0), "night")

    flights.sort(key=lambda f: (f.dep, f.id))
    return Schedule(SUPER_HUBS, stations, flights)
