"""Glacier Protocol: slow data that moves like a glacier.

A deterministic simulation of glacier-shaped deep storage -- firn compacts
to ice, chunks flow downstream and calve, a moraine of metadata stays
behind, and retrieval means drilling a core.  Simulation only; all costs
are illustrative constants, not vendor quotes.  See ``glacier.core``.
"""

from glacier.core import (
    DRILL_FEE_USD,
    FIRN_FLOW_FRACTION,
    MAX_DEPTH_M,
    RETRIEVAL_RATE_USD_PER_GB,
    STORAGE_RATE_USD_PER_GB_MONTH,
    Chunk,
    Glacier,
    MoraineEntry,
    checksum_for,
)

__version__ = "0.1.0"

__all__ = [
    "Chunk",
    "Glacier",
    "MoraineEntry",
    "checksum_for",
    "STORAGE_RATE_USD_PER_GB_MONTH",
    "RETRIEVAL_RATE_USD_PER_GB",
    "DRILL_FEE_USD",
    "MAX_DEPTH_M",
    "FIRN_FLOW_FRACTION",
    "__version__",
]
