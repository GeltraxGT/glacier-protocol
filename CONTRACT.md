# Glacier Protocol — binding contract

Simulation only. Illustrative cost constants, not vendor quotes. Honest losses required.

## Slice A — core (`glacier/__init__.py`, `glacier/core.py`, `tests/test_core.py`)
Stdlib only, deterministic.
- `Chunk` dataclass: `chunk_id:str, size_gb:float, deposited_tick:int, depth_m:float=0.0,
  position_m:float=0.0, state:str="firn"` (firn|ice|calved), `access_count:int=0`,
  `last_access_tick:int|None=None`.
- `MoraineEntry` dataclass: `chunk_id, size_gb, deposited_tick, state, position_m, depth_m, checksum:str`
  — metadata debris left in the index even after a chunk calves.
- `Glacier(firn_ticks=3, front_m=1000.0, flow_m_per_tick=40.0, compaction_m_per_tick=8.0)`
  - `deposit(chunk_id, size_gb, tick) -> Chunk`; rejects duplicate id, size<=0.
  - `advance(ticks=1)`: age firn->ice after `firn_ticks`; depth grows by compaction while
    firn/ice (cap 400m); position flows downstream (ice faster than firn); chunk reaching
    `front_m` calves (state="calved", position=front). Moraine index updated every tick.
  - `moraine() -> dict[str, MoraineEntry]` (copy).
  - `drill_core(chunk_id, tick) -> dict` with keys `chunk_id, found, state, latency_hours,
    retrieval_cost_usd, depth_m, position_m`. Unknown id: found=False, latency 0, cost 0.
    Latency/cost increase with depth for ice; firn shallow = fast; calved = iceberg pool,
    moderate. Records access on found chunk.
  - `storage_cost_usd(months=1.0) -> float`: sum size*rate[state]*months.
  - `stats() -> dict`: counts by state, total_gb, moraine_entries.
- Rates (USD/GB-month, illustrative): firn 0.010, ice 0.0012, calved 0.0020.
  Retrieval USD/GB: firn 0.01, ice 0.05, calved 0.02; plus per-drill fee 0.10 (ice), 0.02 (firn), 0.05 (calved).
  Latency hours: firn 0.25 + depth/100; ice 6 + depth/20; calved 3.0.
- `checksum_for(chunk_id, size_gb) -> str` sha256 hex prefix (16 chars), deterministic.
Tests cover deposit validation, compaction, flow+calving, moraine persistence after calving,
drill latency ordering (firn<calved<deep ice), unknown id, cost accounting, determinism.

## Slice B — SPEC + bench + CLI (`SPEC.md`, `bench/benchmark.py`, `bin/glacier`, `tests/test_bench_cli.py`)
- SPEC.md RFC-style (explicitly not IETF): model, lifecycle firn->ice->calving, moraine index,
  core drilling, cost model table, access patterns, security/integrity (checksum, moraine
  tampering), honest limits (illustrative constants, no real storage, latency model invented,
  deep-archive incumbents already cheap).
- `bench/benchmark.py`: `run_benchmark(seed=42) -> dict`, `main()` writes `bench/results.json`
  and prints table. Simulate 36 monthly ticks, 600 objects, seeded sizes. Policies:
  `hot` (0.023/GB-mo, retrieval 0, latency 0.01h), `tiered` (hot 1mo -> 0.0125 5mo -> archive
  0.00099, archive retrieval 0.02/GB, latency 12h; IA retrieval 0.01, latency 0.1h),
  `glacier` (real Glacier core: deposit all, advance monthly, drill on access).
  Access patterns per object-month probability: `never` 0.0, `cold` 0.002, `warm` 0.05,
  `hot` 0.5, `disaster` 0.0 except month 30 where 80% accessed once.
  Per pattern x policy: total_cost_usd, mean_latency_hours, p95_latency_hours, retrievals.
  If core missing: raise SystemExit with clear message (never fabricate).
- `bin/glacier` CLI: `demo|bench`, exit 0 success, 2 usage, 1 error. Demo prints a small
  deposit/advance/calve/drill walkthrough using core.
- Tests: skip cleanly if core absent; else benchmark shape, glacier beats hot on `never` cost,
  glacier loses to hot on `hot` latency, disaster spike visible, CLI exit codes via subprocess.

## Slice C — demo (`index.html`, `tests/test_demo.py`)
Self-contained, zero external resources. Canvas/SVG glacier cross-section: firn layer, ice flow
arrows, chunks moving downstream, calving bergs at front, moraine debris line, drill-core
button animating a core sample up with latency/cost readout in words. Controls: deposit chunk,
advance time, drill selected, access-pattern toggle affecting cost counters (glacier vs hot).
Honest "simulation — illustrative costs" label, loading state, keyboard support,
prefers-reduced-motion, status in words not colour alone.
Tests: file exists, label present, no external http(s) resources, key control ids present.

## Integration (coordinator)
Run benchmark -> committed `bench/results.json`; screenshots + GIF headless Chromium;
README with real numbers + honest losses; fresh-clone tests; CI green; Pages 200; exec-bit fix.
