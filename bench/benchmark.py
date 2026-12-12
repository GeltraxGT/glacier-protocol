#!/usr/bin/env python3
"""Glacier Protocol benchmark: glacier vs hot vs tiered storage policies.

Simulation only. All cost constants are illustrative, not vendor quotes.
See SPEC.md for the model and its honest limits.

Method
------
600 objects with seeded sizes are stored for 36 monthly ticks. For each
access pattern, one seeded set of access events is generated and then
replayed identically against every policy, so policies differ only in
how they price storage/retrieval and how long retrieval takes -- never
in which objects were asked for.

Policies
--------
hot      Flat hot storage: 0.023 USD/GB-month, free retrieval, 0.01 h.
tiered   Hot for month 1, infrequent-access (0.0125 USD/GB-month) for
         months 2-6, then archive (0.00099 USD/GB-month). Retrieval:
         hot tier free / 0.01 h, IA 0.01 USD/GB / 0.1 h,
         archive 0.02 USD/GB / 12 h.
glacier  The real Glacier core (glacier/core.py): deposit every object
         at tick 0, advance one tick per month, drill a core on access.
         Storage is charged after each monthly advance at the rates of
         whatever state (firn/ice/calved) each chunk is then in;
         retrieval cost and latency come from drill_core() itself.

Access patterns (probability an object is accessed in a given month)
--------------------------------------------------------------------
never 0.0, cold 0.002, warm 0.05, hot 0.5, and disaster: 0.0 except
month 30, where each object is accessed once with probability 0.8.

If the Glacier core is not present this module refuses to run: it
raises SystemExit with a clear message rather than fabricating numbers
for a policy it cannot simulate.
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_PATH = Path(__file__).resolve().parent / "results.json"

MONTHS = 36
OBJECTS = 600
DISASTER_MONTH = 30
DISASTER_PROBABILITY = 0.8

# pattern name -> per-object per-month access probability
# (disaster is special-cased: DISASTER_PROBABILITY in DISASTER_MONTH only)
ACCESS_PATTERNS = {
    "never": 0.0,
    "cold": 0.002,
    "warm": 0.05,
    "hot": 0.5,
    "disaster": 0.0,
}

POLICIES = ("hot", "tiered", "glacier")

# Illustrative policy constants (USD). Not vendor quotes.
HOT_RATE_PER_GB_MONTH = 0.023
HOT_RETRIEVAL_PER_GB = 0.0
HOT_LATENCY_HOURS = 0.01

TIERED_HOT_MONTHS = 1
TIERED_IA_MONTHS = 5
TIERED_IA_RATE_PER_GB_MONTH = 0.0125
TIERED_ARCHIVE_RATE_PER_GB_MONTH = 0.00099
TIERED_IA_RETRIEVAL_PER_GB = 0.01
TIERED_IA_LATENCY_HOURS = 0.1
TIERED_ARCHIVE_RETRIEVAL_PER_GB = 0.02
TIERED_ARCHIVE_LATENCY_HOURS = 12.0


def _load_glacier_class():
    """Return the Glacier core class, or refuse clearly if it is absent."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    try:
        from glacier.core import Glacier
    except ImportError as exc:
        raise SystemExit(
            "glacier core not found (glacier/core.py): the benchmark "
            "simulates the real Glacier core and will not fabricate "
            f"results without it. Import error: {exc}"
        ) from exc
    return Glacier


def _object_sizes(seed: int) -> list[float]:
    """Seeded object sizes in GB, shared by every pattern and policy."""
    rng = random.Random(seed)
    return [round(rng.uniform(0.5, 10.0), 3) for _ in range(OBJECTS)]


def _access_events(seed: int, pattern: str) -> list[list[int]]:
    """Seeded access events: per month (1..MONTHS), object indices accessed.

    The same events are replayed against every policy for a pattern.
    """
    rng = random.Random(f"{seed}:{pattern}")
    probability = ACCESS_PATTERNS[pattern]
    events: list[list[int]] = []
    for month in range(1, MONTHS + 1):
        if pattern == "disaster":
            p = DISASTER_PROBABILITY if month == DISASTER_MONTH else 0.0
        else:
            p = probability
        if p <= 0.0:
            events.append([])
        else:
            events.append([i for i in range(OBJECTS) if rng.random() < p])
    return events


def _summarise(storage_cost: float, retrieval_cost: float,
               latencies: list[float]) -> dict:
    if latencies:
        ordered = sorted(latencies)
        mean_latency = sum(ordered) / len(ordered)
        # Nearest-rank p95.
        rank = max(1, math.ceil(0.95 * len(ordered)))
        p95_latency = ordered[rank - 1]
    else:
        # No retrievals: latency is undefined; report 0.0, not a guess.
        mean_latency = 0.0
        p95_latency = 0.0
    return {
        "total_cost_usd": round(storage_cost + retrieval_cost, 4),
        "storage_cost_usd": round(storage_cost, 4),
        "retrieval_cost_usd": round(retrieval_cost, 4),
        "mean_latency_hours": round(mean_latency, 4),
        "p95_latency_hours": round(p95_latency, 4),
        "retrievals": len(latencies),
    }


def _run_hot(sizes: list[float], events: list[list[int]]) -> dict:
    storage = sum(sizes) * HOT_RATE_PER_GB_MONTH * MONTHS
    retrieval = 0.0
    latencies: list[float] = []
    for month_events in events:
        for idx in month_events:
            retrieval += sizes[idx] * HOT_RETRIEVAL_PER_GB
            latencies.append(HOT_LATENCY_HOURS)
    return _summarise(storage, retrieval, latencies)


def _tiered_terms(month: int) -> tuple[float, float, float]:
    """(storage rate/GB-month, retrieval USD/GB, latency hours) for a month."""
    if month <= TIERED_HOT_MONTHS:
        return HOT_RATE_PER_GB_MONTH, HOT_RETRIEVAL_PER_GB, HOT_LATENCY_HOURS
    if month <= TIERED_HOT_MONTHS + TIERED_IA_MONTHS:
        return (TIERED_IA_RATE_PER_GB_MONTH,
                TIERED_IA_RETRIEVAL_PER_GB,
                TIERED_IA_LATENCY_HOURS)
    return (TIERED_ARCHIVE_RATE_PER_GB_MONTH,
            TIERED_ARCHIVE_RETRIEVAL_PER_GB,
            TIERED_ARCHIVE_LATENCY_HOURS)


def _run_tiered(sizes: list[float], events: list[list[int]]) -> dict:
    total_gb = sum(sizes)
    storage = 0.0
    retrieval = 0.0
    latencies: list[float] = []
    for month in range(1, MONTHS + 1):
        rate, retrieval_per_gb, latency = _tiered_terms(month)
        storage += total_gb * rate
        for idx in events[month - 1]:
            retrieval += sizes[idx] * retrieval_per_gb
            latencies.append(latency)
    return _summarise(storage, retrieval, latencies)


def _run_glacier(glacier_cls, sizes: list[float],
                 events: list[list[int]]) -> dict:
    glacier = glacier_cls()
    ids = [f"object-{i:04d}" for i in range(len(sizes))]
    for chunk_id, size_gb in zip(ids, sizes):
        glacier.deposit(chunk_id, size_gb, tick=0)
    storage = 0.0
    retrieval = 0.0
    latencies: list[float] = []
    for month in range(1, MONTHS + 1):
        glacier.advance(1)
        storage += glacier.storage_cost_usd(months=1.0)
        for idx in events[month - 1]:
            result = glacier.drill_core(ids[idx], tick=month)
            retrieval += result["retrieval_cost_usd"]
            latencies.append(result["latency_hours"])
    return _summarise(storage, retrieval, latencies)


def run_benchmark(seed: int = 42) -> dict:
    """Run every access pattern against every policy. Deterministic per seed.

    Raises SystemExit if the Glacier core is absent -- no fabricated
    glacier numbers, ever.
    """
    glacier_cls = _load_glacier_class()
    sizes = _object_sizes(seed)
    patterns: dict[str, dict[str, dict]] = {}
    for pattern in ACCESS_PATTERNS:
        events = _access_events(seed, pattern)
        patterns[pattern] = {
            "hot": _run_hot(sizes, events),
            "tiered": _run_tiered(sizes, events),
            "glacier": _run_glacier(glacier_cls, sizes, events),
        }
    return {
        "seed": seed,
        "months": MONTHS,
        "objects": OBJECTS,
        "total_gb": round(sum(sizes), 3),
        "disaster_month": DISASTER_MONTH,
        "note": ("Simulation with illustrative cost constants, not vendor "
                 "quotes. Mean/p95 latency are 0.0 when a policy had no "
                 "retrievals."),
        "patterns": patterns,
    }


def format_table(results: dict) -> str:
    lines = [
        f"Glacier Protocol benchmark: {results['objects']} objects, "
        f"{results['total_gb']} GB, {results['months']} months, "
        f"seed {results['seed']}",
        "Simulation only -- illustrative costs, not vendor quotes.",
        "",
        f"{'pattern':<10} {'policy':<8} {'total $':>10} {'storage $':>10} "
        f"{'retrieval $':>12} {'mean h':>8} {'p95 h':>8} {'retrievals':>11}",
    ]
    for pattern, policies in results["patterns"].items():
        for policy in POLICIES:
            m = policies[policy]
            lines.append(
                f"{pattern:<10} {policy:<8} {m['total_cost_usd']:>10.2f} "
                f"{m['storage_cost_usd']:>10.2f} "
                f"{m['retrieval_cost_usd']:>12.2f} "
                f"{m['mean_latency_hours']:>8.2f} "
                f"{m['p95_latency_hours']:>8.2f} "
                f"{m['retrievals']:>11d}"
            )
    return "\n".join(lines)


def main() -> int:
    results = run_benchmark()
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n",
                            encoding="utf-8")
    print(format_table(results))
    print(f"\nWrote {RESULTS_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
