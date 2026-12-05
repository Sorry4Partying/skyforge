"""Grok "explain the trade-off" hook.

Given a scenario comparison (pure numbers from the MILP), ask Grok to explain the
trade-off for a network planner. The model is instructed to use only the numbers
provided. Without ``XAI_API_KEY`` a deterministic template explanation is
returned, so everything runs offline.
"""

from __future__ import annotations

import json
import os
from typing import Any

XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"

SYSTEM = (
    "You are SkyForge, an air network planning analyst for a national hub-and-gateway air network. "
    "Explain the trade-off between a base fleet plan and a what-if scenario for a planner in 4-6 "
    "crisp bullets: what changed, why the optimizer made that choice, the cost and service impact "
    "(Next-Day Air and 2-Day Air separately), and one concrete action. Use only the numbers in the "
    "JSON you are given; do not invent data. The data is synthetic."
)


def _m(v: float) -> str:
    a = abs(v)
    sign = "-" if v < 0 else ""
    if a >= 1e6:
        return f"{sign}{a / 1e6:.2f}M"
    if a >= 1e3:
        return f"{sign}{a / 1e3:.0f}k"
    return f"{sign}{a:,.0f}"


def mock_explanation(cmp: dict[str, Any]) -> str:
    b, s, d = cmp["base"], cmp["scenario"], cmp["delta"]
    moved = cmp["reassigned_flights"]
    lines = [
        f"- Scenario '{s['scenario']}' vs base: total cost {d['total_cost']:+,} "
        f"({_m(b['total_cost'])} -> {_m(s['total_cost'])} per day).",
        f"- Operating cost {d['operating_cost']:+,}, spill {d['spill_cost']:+,}, cancellations {d['cancel_cost']:+,}.",
        f"- Piece-legs carried {_m(b['piece_legs_carried'])} -> {_m(s['piece_legs_carried'])} "
        f"({b['demand_captured']:.1%} -> {s['demand_captured']:.1%} of the tons offered). "
        f"Spilled: Next-Day Air {_m(s['piece_legs_spilled_1da'])}, "
        f"2-Day Air {_m(s['piece_legs_spilled_2da'])} piece-legs.",
    ]
    if moved:
        sample = ", ".join(f"{k}: {v['base']}->{v['scenario']}" for k, v in list(moved.items())[:3])
        lines.append(f"- {len(moved)} flights re-fleeted or cancelled, e.g. {sample}.")
    else:
        lines.append("- No flight changes fleet type: the base plan absorbs this scenario.")
    cancelled = s["cancelled_flights"]
    if cancelled:
        shown = ", ".join(cancelled[:4]) + (f" and {len(cancelled) - 4} more" if len(cancelled) > 4 else "")
        lines.append(
            f"- Action: the optimizer cancels {len(cancelled)} sections ({shown}) rather than breach the "
            "constraint. Re-time those banks or shift them to the other super-hub before accepting cancellations."
        )
    elif d["spill_cost"] > 0:
        lines.append(
            "- Action: the binding resource is large-gauge lift. The plan spills 2-Day Air before Next-Day Air; "
            "price a wet-lease or re-time banks so the remaining heavies cover the densest legs."
        )
    else:
        lines.append("- Action: no change needed; keep the base assignment.")
    return "\n".join(lines)


def explain_tradeoff(cmp: dict[str, Any], model: str | None = None) -> tuple[str, str]:
    """Return (explanation, backend_name)."""
    key = os.getenv("XAI_API_KEY")
    if not key:
        return mock_explanation(cmp), "mock"
    from openai import OpenAI

    model = model or os.getenv("XAI_MODEL") or DEFAULT_MODEL
    client = OpenAI(api_key=key, base_url=XAI_BASE_URL)
    resp = client.chat.completions.create(
        model=model,
        temperature=0.2,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(cmp, default=str)},
        ],
    )
    return resp.choices[0].message.content or "", f"xai:{model}"
