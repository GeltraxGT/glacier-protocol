"""Glacier Protocol core simulation.

This module is a deterministic, standard-library-only *simulation* of a
glacier-shaped deep-storage system.  It stores no data.  A chunk of data is
deposited as shallow "firn", compacts into "ice" as ticks pass, flows
downstream, and eventually calves at the glacier front into an iceberg pool.
A "moraine" index keeps a metadata entry for every chunk ever deposited --
including calved ones -- and retrieval is modelled as drilling a core, whose
latency and cost grow with burial depth.

All prices are illustrative constants chosen for the simulation, not vendor
quotes, and the latency model is invented.  Nothing here measures a real
storage system.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, replace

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
]

#: Deepest a chunk can be buried, in metres.  Depth stops growing here.
MAX_DEPTH_M = 400.0

#: Firn flows downstream at this fraction of the ice flow rate: loose snow
#: near the surface barely moves compared with the ice body beneath it.
FIRN_FLOW_FRACTION = 0.25

#: Illustrative storage prices, USD per GB-month, by chunk state.
STORAGE_RATE_USD_PER_GB_MONTH = {
    "firn": 0.010,
    "ice": 0.0012,
    "calved": 0.0020,
}

#: Illustrative retrieval prices, USD per GB drilled, by chunk state.
RETRIEVAL_RATE_USD_PER_GB = {
    "firn": 0.01,
    "ice": 0.05,
    "calved": 0.02,
}

#: Illustrative flat fee per drill operation, USD, by chunk state.
DRILL_FEE_USD = {
    "firn": 0.02,
    "ice": 0.10,
    "calved": 0.05,
}

_STATES = ("firn", "ice", "calved")


def checksum_for(chunk_id: str, size_gb: float) -> str:
    """Return a deterministic 16-character checksum for a chunk.

    The checksum is the first 16 hex characters of the SHA-256 of
    ``"<chunk_id>:<size_gb>"``.  It identifies the chunk in the moraine
    index; it is not a checksum of any real stored bytes, because the
    simulation stores none.
    """
    payload = f"{chunk_id}:{float(size_gb)!r}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


@dataclass
class Chunk:
    """One simulated chunk of stored data.

    ``state`` is one of ``"firn"`` (freshly deposited, shallow),
    ``"ice"`` (compacted, buried, flowing) or ``"calved"`` (reached the
    glacier front and broken off into the iceberg pool).
    """

    chunk_id: str
    size_gb: float
    deposited_tick: int
    depth_m: float = 0.0
    position_m: float = 0.0
    state: str = "firn"
    access_count: int = 0
    last_access_tick: int | None = None


@dataclass
class MoraineEntry:
    """Metadata debris for one chunk, kept in the index forever.

    Like a real moraine, the entry remains after the chunk itself has
    calved away, so the index can still answer "did this chunk exist,
    how big was it, and where did it end up?".
    """

    chunk_id: str
    size_gb: float
    deposited_tick: int
    state: str
    position_m: float
    depth_m: float
    checksum: str


class Glacier:
    """A deterministic glacier-shaped storage simulation.

    Time moves only when :meth:`advance` is called; one tick is an abstract
    unit (the benchmark treats a tick as a month).  Each tick, in order:

    1. every firn chunk ages by one tick and compacts to ice once it has
       aged ``firn_ticks`` ticks since deposit;
    2. every firn/ice chunk is buried deeper by ``compaction_m_per_tick``
       metres, capped at :data:`MAX_DEPTH_M`;
    3. every firn/ice chunk flows downstream -- ice at
       ``flow_m_per_tick``, firn at :data:`FIRN_FLOW_FRACTION` of that;
    4. a chunk whose position reaches ``front_m`` calves: its state becomes
       ``"calved"`` and its position is pinned at the front;
    5. the moraine index is refreshed from the chunks' new state.

    Calved chunks no longer age, deepen, or move.  Their moraine entries
    persist, and they remain drillable from the iceberg pool.
    """

    def __init__(
        self,
        firn_ticks: int = 3,
        front_m: float = 1000.0,
        flow_m_per_tick: float = 40.0,
        compaction_m_per_tick: float = 8.0,
    ) -> None:
        if isinstance(firn_ticks, bool) or not isinstance(firn_ticks, int):
            raise ValueError("firn_ticks must be an int")
        if firn_ticks < 0:
            raise ValueError("firn_ticks must be >= 0")
        for name, value in (
            ("front_m", front_m),
            ("flow_m_per_tick", flow_m_per_tick),
            ("compaction_m_per_tick", compaction_m_per_tick),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        if front_m <= 0:
            raise ValueError("front_m must be > 0")
        if flow_m_per_tick < 0:
            raise ValueError("flow_m_per_tick must be >= 0")
        if compaction_m_per_tick < 0:
            raise ValueError("compaction_m_per_tick must be >= 0")

        self.firn_ticks = firn_ticks
        self.front_m = float(front_m)
        self.flow_m_per_tick = float(flow_m_per_tick)
        self.compaction_m_per_tick = float(compaction_m_per_tick)

        self._chunks: dict[str, Chunk] = {}
        self._moraine: dict[str, MoraineEntry] = {}
        # Ticks elapsed since each chunk was deposited.  Kept outside Chunk
        # so ageing depends on advance() calls, not on the tick label the
        # caller happened to stamp on the deposit.
        self._age_ticks: dict[str, int] = {}

    # ------------------------------------------------------------------
    # Deposit
    # ------------------------------------------------------------------

    def deposit(self, chunk_id: str, size_gb: float, tick: int) -> Chunk:
        """Deposit a new chunk as firn at the surface (depth/position 0).

        Raises ``ValueError`` for a duplicate ``chunk_id`` (ids are never
        reused, even after the original chunk calves -- the moraine
        remembers it), an empty id, or a non-positive / non-finite size.

        Returns the live :class:`Chunk`; later :meth:`advance` calls mutate
        it in place, so a held reference reflects the chunk's current state.
        """
        if not isinstance(chunk_id, str) or not chunk_id:
            raise ValueError("chunk_id must be a non-empty string")
        if chunk_id in self._chunks:
            raise ValueError(f"duplicate chunk_id: {chunk_id!r}")
        if isinstance(size_gb, bool) or not isinstance(size_gb, (int, float)):
            raise ValueError("size_gb must be a number")
        if not math.isfinite(size_gb) or size_gb <= 0:
            raise ValueError("size_gb must be > 0")

        chunk = Chunk(
            chunk_id=chunk_id,
            size_gb=float(size_gb),
            deposited_tick=tick,
        )
        self._chunks[chunk_id] = chunk
        self._age_ticks[chunk_id] = 0
        self._refresh_moraine(chunk)
        return chunk

    # ------------------------------------------------------------------
    # Time
    # ------------------------------------------------------------------

    def advance(self, ticks: int = 1) -> None:
        """Advance the simulation by ``ticks`` ticks (default 1).

        ``ticks=0`` is a no-op; a negative or non-integer count raises
        ``ValueError``.
        """
        if isinstance(ticks, bool) or not isinstance(ticks, int):
            raise ValueError("ticks must be an int")
        if ticks < 0:
            raise ValueError("ticks must be >= 0")
        for _ in range(ticks):
            self._advance_one_tick()

    def _advance_one_tick(self) -> None:
        for chunk in self._chunks.values():
            if chunk.state == "calved":
                continue
            self._age_ticks[chunk.chunk_id] += 1
            if (
                chunk.state == "firn"
                and self._age_ticks[chunk.chunk_id] >= self.firn_ticks
            ):
                chunk.state = "ice"
            chunk.depth_m = min(
                MAX_DEPTH_M, chunk.depth_m + self.compaction_m_per_tick
            )
            if chunk.state == "ice":
                chunk.position_m += self.flow_m_per_tick
            else:  # firn creeps
                chunk.position_m += self.flow_m_per_tick * FIRN_FLOW_FRACTION
            if chunk.position_m >= self.front_m:
                chunk.state = "calved"
                chunk.position_m = self.front_m
        # The moraine index is updated every tick, calved chunks included.
        for chunk in self._chunks.values():
            self._refresh_moraine(chunk)

    def _refresh_moraine(self, chunk: Chunk) -> None:
        self._moraine[chunk.chunk_id] = MoraineEntry(
            chunk_id=chunk.chunk_id,
            size_gb=chunk.size_gb,
            deposited_tick=chunk.deposited_tick,
            state=chunk.state,
            position_m=chunk.position_m,
            depth_m=chunk.depth_m,
            checksum=checksum_for(chunk.chunk_id, chunk.size_gb),
        )

    # ------------------------------------------------------------------
    # Index
    # ------------------------------------------------------------------

    def moraine(self) -> dict[str, MoraineEntry]:
        """Return a copy of the moraine index, keyed by chunk id.

        Entries exist for every chunk ever deposited, calved or not.
        Mutating the returned dict or its entries does not affect the
        glacier.
        """
        return {
            chunk_id: replace(entry)
            for chunk_id, entry in self._moraine.items()
        }

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------

    def drill_core(self, chunk_id: str, tick: int) -> dict:
        """Drill a core to retrieve a chunk, recording the access.

        Returns a dict with ``chunk_id``, ``found``, ``state``,
        ``latency_hours``, ``retrieval_cost_usd``, ``depth_m`` and
        ``position_m``.  Latency and cost follow the illustrative model:
        shallow firn is fast, deep ice is slow and expensive
        (``6 + depth/20`` hours), and a calved chunk is fished from the
        iceberg pool at a moderate flat latency.

        An unknown id is not an error: it returns ``found=False`` with
        zero latency and cost, ``state=None``, and records nothing.
        """
        chunk = self._chunks.get(chunk_id)
        if chunk is None:
            return {
                "chunk_id": chunk_id,
                "found": False,
                "state": None,
                "latency_hours": 0.0,
                "retrieval_cost_usd": 0.0,
                "depth_m": 0.0,
                "position_m": 0.0,
            }

        chunk.access_count += 1
        chunk.last_access_tick = tick

        if chunk.state == "firn":
            latency_hours = 0.25 + chunk.depth_m / 100.0
        elif chunk.state == "ice":
            latency_hours = 6.0 + chunk.depth_m / 20.0
        else:  # calved: iceberg pool, moderate flat latency
            latency_hours = 3.0

        retrieval_cost_usd = (
            DRILL_FEE_USD[chunk.state]
            + chunk.size_gb * RETRIEVAL_RATE_USD_PER_GB[chunk.state]
        )
        return {
            "chunk_id": chunk.chunk_id,
            "found": True,
            "state": chunk.state,
            "latency_hours": latency_hours,
            "retrieval_cost_usd": retrieval_cost_usd,
            "depth_m": chunk.depth_m,
            "position_m": chunk.position_m,
        }

    # ------------------------------------------------------------------
    # Accounting
    # ------------------------------------------------------------------

    def storage_cost_usd(self, months: float = 1.0) -> float:
        """Storage cost for ``months`` months at the chunks' current states.

        Sums ``size_gb * rate[state] * months`` over every chunk, calved
        chunks included (the iceberg pool still charges rent).  This is a
        snapshot price at current states, not a historical bill: a chunk
        that compacted mid-period is priced entirely at its current rate.
        """
        if isinstance(months, bool) or not isinstance(months, (int, float)):
            raise ValueError("months must be a number")
        if not math.isfinite(months) or months < 0:
            raise ValueError("months must be >= 0")
        return sum(
            chunk.size_gb
            * STORAGE_RATE_USD_PER_GB_MONTH[chunk.state]
            * months
            for chunk in self._chunks.values()
        )

    def stats(self) -> dict:
        """Snapshot counts: chunks by state, total GB, moraine size.

        Counts appear both nested under ``"counts"`` and as flat
        ``"firn"`` / ``"ice"`` / ``"calved"`` keys.
        """
        counts = {state: 0 for state in _STATES}
        total_gb = 0.0
        for chunk in self._chunks.values():
            counts[chunk.state] += 1
            total_gb += chunk.size_gb
        return {
            "counts": counts,
            "firn": counts["firn"],
            "ice": counts["ice"],
            "calved": counts["calved"],
            "total_chunks": len(self._chunks),
            "total_gb": total_gb,
            "moraine_entries": len(self._moraine),
        }
