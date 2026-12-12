# Glacier Protocol

```
Title:    Glacier Protocol -- deep storage that moves like a glacier
Status:   Simulation / design sketch. This is an RFC-style document in
          form only; it is explicitly NOT an IETF RFC, not a standard,
          and not a product. Nothing here stores real data.
Version:  0.1
```

## Abstract

Glacier Protocol models deep archival storage as a glacier. New data is
deposited as *firn* -- fresh, loose, near the surface, quick to reach.
Over time firn compacts under its own weight into *ice*: denser, deeper,
cheaper to keep, slower and pricier to retrieve. Ice flows downstream
toward a calving front; a chunk that reaches the front *calves* into an
iceberg pool, where it becomes moderately priced and moderately slow to
recover. Retrieval is *drilling a core*: you pay, and you wait, in
proportion to how deep the chunk is buried. Whatever happens to a chunk,
a *moraine* of metadata debris stays behind in the index, so the system
can always answer "what was here, where did it go, and what did it
checksum to?" -- including for chunks that have calved away.

The point of the metaphor is to make a real storage trade-off legible:
the longer data sits untouched, the cheaper it should be to keep and
the more it should cost -- in money and in hours -- to get back.

## 1. Terminology

- **Chunk** -- one stored object: an id, a size in GB, the tick it was
  deposited, a depth, a downstream position, a state, and access
  bookkeeping (access count, last access tick).
- **Firn** -- the initial state. Shallow, recently deposited, not yet
  compacted. Fast and relatively expensive, like hot storage.
- **Ice** -- the compacted state. Deep, dense, cheap to keep, slow and
  expensive to drill.
- **Calved** -- the state after a chunk reaches the calving front and
  breaks off into the iceberg pool. Moderate price, moderate latency.
- **Moraine** -- the metadata index. One entry per chunk ever deposited,
  retained even after calving: id, size, deposit tick, state, position,
  depth, and a checksum.
- **Drilling a core** -- retrieving a chunk. Returns whether it was
  found, its state, depth and position, and the latency and cost of the
  retrieval.
- **Tick** -- one unit of simulated time. In the benchmark, one tick is
  one month. The core itself is unit-agnostic.

## 2. Model

A glacier is parameterised by:

| Parameter             | Default | Meaning                                        |
| --------------------- | ------- | ---------------------------------------------- |
| `firn_ticks`          | 3       | Ticks a chunk spends as firn before compaction |
| `front_m`             | 1000 m  | Position of the calving front                  |
| `flow_m_per_tick`     | 40 m    | Downstream flow speed (ice faster than firn)   |
| `compaction_m_per_tick` | 8 m   | Depth gained per tick while firn or ice        |

Depth is capped at 400 m. The simulation is deterministic and
stdlib-only: the same deposits and advances always produce the same
states, costs, and latencies. There is no randomness in the core;
randomness lives only in the benchmark's seeded workload generation.

Depositing rejects a duplicate chunk id and a non-positive size. Chunk
ids are therefore unique for the life of a glacier, which is what makes
the moraine a reliable index rather than a log that can be rewritten by
re-depositing over an old id.

## 3. Lifecycle: firn -> ice -> calving

```
deposit --> firn --(firn_ticks)--> ice --(position reaches front)--> calved
              |                      |                                 |
              +---- depth grows -----+---- depth grows (cap 400 m)     |
              +---- flows slowly ----+---- flows faster                |
                                                                     v
                                                              iceberg pool
```

Each `advance(ticks)` step, for every chunk not yet calved:

1. **Ageing/compaction.** A firn chunk older than `firn_ticks` becomes
   ice. While firn or ice, depth grows by `compaction_m_per_tick`
   (capped at 400 m): burial is continuous, so retrieval gets slower
   the longer a chunk sits, not just at the firn/ice boundary.
2. **Flow.** Position moves downstream, ice faster than firn. Flow is
   what guarantees eventual calving: no chunk stays in the glacier
   forever, so no chunk keeps the ice rate forever either.
3. **Calving.** A chunk whose position reaches `front_m` calves: its
   state becomes `calved` and its position is pinned at the front. It
   leaves the glacier body for the iceberg pool.

After every tick the moraine index is updated to match. Calving is not
deletion: the chunk still exists, is still drillable, and still costs
money -- just at iceberg-pool rates. There is deliberately no delete
operation in this version; deep archives that silently drop data are
how archives stop being archives. (A real system would need one, with
retention policy and legal-hold semantics; see Section 9.)

## 4. The moraine index

The moraine is the system's memory. For every chunk ever deposited it
keeps a `MoraineEntry`: chunk id, size, deposit tick, current state,
position, depth, and a checksum (Section 7). Entries are updated as
chunks compact, flow, and calve, and they are **not** removed when a
chunk calves.

That persistence buys three things:

- **Answerability.** "Do we have X, and if so where is it and what
  state is it in?" is answered from the index without drilling.
  Drilling an unknown id returns `found=False` with zero latency and
  zero cost -- the moraine knows it was never deposited, so nobody
  pays to drill for data that does not exist.
- **Audit.** After a calving event, the moraine still shows what
  calved, when it was deposited, and what it checksummed to.
- **Honest accounting.** Storage cost and statistics are computed over
  chunks the moraine knows about, including calved ones. Calving can
  never be used to make stored data disappear from the bill or the
  inventory.

`moraine()` returns a copy, so callers cannot mutate the index through
the returned mapping.

## 5. Core drilling (retrieval)

`drill_core(chunk_id, tick)` returns a record with the chunk id,
whether it was found, its state, the retrieval latency in hours, the
retrieval cost in USD, and its depth and position. Drilling a found
chunk records the access (count and tick) on the chunk; access history
is bookkeeping only -- in this version it does not move a chunk back
toward the surface. (Real tiered systems often promote on access; a
glacier that un-compacts whatever you touched would be a different,
also interesting, protocol. See Section 9.)

Latency and cost by state (illustrative constants, Section 6):

- **Firn** is shallow: latency `0.25 + depth/100` hours. Fresh data is
  quick to get back.
- **Ice** is deep: latency `6 + depth/20` hours. At the 400 m depth cap
  that is 26 hours -- plan ahead, or do not bury it.
- **Calved** chunks sit in the iceberg pool at a flat 3 hours: slower
  than firn, far faster than deep ice. Calving is, retrieval-wise, a
  partial thaw.

So the latency ordering is firn < calved < deep ice. The most painful
retrieval in this system is not the oldest data -- it is data old
enough to be deep ice but not yet old enough to have calved.

## 6. Cost model

All figures are **illustrative constants chosen to make the trade-offs
visible. They are not vendor quotes**, and no conclusion in this
document should be read as a claim about any real provider's pricing.

Storage (USD per GB-month):

| State  | Rate   |
| ------ | ------ |
| firn   | 0.010  |
| ice    | 0.0012 |
| calved | 0.0020 |

Retrieval (per drill):

| State  | Per GB | Per-drill fee | Latency (hours)     |
| ------ | ------ | ------------- | ------------------- |
| firn   | 0.01   | 0.02          | 0.25 + depth/100    |
| ice    | 0.05   | 0.10          | 6 + depth/20        |
| calved | 0.02   | 0.05          | 3.0                 |

Storage cost for a period is the sum over chunks of
`size_gb * rate[state] * months`. Note the shape of the table, because
the shape is the protocol: ice is the cheapest state to *keep* and the
most expensive to *retrieve*; calving raises the storage rate above
ice (the iceberg pool is not free) while cutting retrieval cost and
latency. A chunk's lifetime bill is therefore U-shaped in age if it is
ever retrieved, and monotone-cheap only if it never is.

For comparison, the benchmark prices two conventional policies with
their own illustrative constants:

| Policy | Storage (USD/GB-month)              | Retrieval (USD/GB) | Latency |
| ------ | ----------------------------------- | ------------------ | ------- |
| hot    | 0.023 flat                          | 0                  | 0.01 h  |
| tiered | 0.023 (month 1), 0.0125 (months 2-6), 0.00099 (archive) | 0 hot tier, 0.01 IA, 0.02 archive | 0.01 h / 0.1 h / 12 h |

One honest consequence is visible from the rates alone, before any
benchmark runs: the tiered archive rate (0.00099) is cheaper than both
ice (0.0012) and calved (0.0020). Glacier can only win on storage over
a horizon where the tiered policy's expensive hot/IA transition months
still dominate; given enough months, the archive rate wins and keeps
winning, because calved chunks never get cheaper. The benchmark
(Section 8) measures where the crossover falls for its workload; the
rates guarantee it exists.

## 7. Security and integrity

This is a simulation, so this section describes what the model does and
-- mostly -- what a real version would have to add.

**Checksums.** Each moraine entry carries a checksum: the first 16 hex
characters of the SHA-256 of the chunk's id and size
(`checksum_for(chunk_id, size_gb)`), deterministic across runs. In the
simulation this demonstrates the shape of integrity metadata: the
index records what a chunk *should* be, independent of the chunk body.
It is not a real integrity proof -- it covers the id and size, not
content bytes, because the simulation stores no content bytes. A real
system must checksum the actual data at deposit, verify on drill, and
treat a mismatch as data loss to be repaired from redundancy, not as a
surprise to be billed for.

**Moraine tampering.** The moraine is the system's source of truth for
existence, state, and billing, which makes it the obvious target. In
the simulation, `moraine()` hands out a copy and duplicate-id deposits
are rejected, so casual mutation and id-reuse are closed off. Nothing
here defends against an attacker who can write to the process or the
underlying storage: there is no authentication, no authorisation, no
signing of moraine entries, and no append-only log. A real version
would need, at minimum: authenticated deposit/drill operations,
signed or hash-chained moraine entries so tampering is detectable,
separation between who can deposit and who can drill, and encryption
at rest -- deep archives are exactly where "we forgot what was in
there" meets "someone else found out".

**Access-pattern leakage.** Drill latency reveals depth, and depth
reveals age. Anyone who can time retrievals can infer how old data is
and roughly when it was deposited. That is inherent to any tiered
system with observable latency, and worth stating rather than hiding.

## 8. Access patterns and the benchmark

`bench/benchmark.py` replays seeded access patterns against three
policies -- `hot`, `tiered`, and `glacier` (the real core: deposit all
objects, advance monthly, drill on access) -- over 36 monthly ticks
with 600 objects of seeded sizes. For each pattern, one set of access
events is generated and replayed identically against every policy, so
policies differ only in pricing and latency, never in workload. Per
pattern and policy it reports total cost, mean latency, p95 latency,
and retrieval count (mean/p95 are reported as 0.0 when nothing was
retrieved, rather than invented).

Access patterns, as probability an object is accessed in a month:

| Pattern  | Probability                        | Represents                  |
| -------- | ---------------------------------- | --------------------------- |
| never    | 0.0                                | Write-once compliance data  |
| cold     | 0.002                              | Rare audit / legal discovery |
| warm     | 0.05                               | Occasional reference data   |
| hot      | 0.5                                | Data that was never archival |
| disaster | 0.0, except 80% in month 30        | Restore-everything event    |

The disaster pattern exists to punish averages: a policy can look
brilliant for 29 months and then present one enormous bill and a
multi-hour wait in month 30, which is precisely when you can least
afford either. Any honest reading of the results must look at the
disaster row, not just the never row.

Expected shape, stated in advance so the benchmark can prove it wrong:
glacier should beat hot decisively on cost for `never`/`cold`, lose
decisively on latency (and, through per-drill fees, plausibly on cost)
for `hot`, and show a visible cost/latency spike under `disaster`.
Measured numbers live in `bench/results.json`, generated by running
the benchmark; they are not quoted in this spec, so the spec cannot
drift away from what the code actually does. If the Glacier core is
absent, the benchmark refuses to run rather than fabricating a glacier
row.

## 9. Honest limits and non-goals

- **No real storage.** Chunks are metadata records. No bytes are
  stored, replicated, erasure-coded, or recovered. Durability,
  availability, and repair -- the hard parts of archival storage --
  are entirely out of scope.
- **Illustrative constants.** Every rate, fee, and latency is invented
  to expose trade-off shapes. Real deep-archive incumbents are already
  very cheap, with mature durability and compliance stories; nothing
  here demonstrates an advantage over them, and the archive-rate
  comparison in Section 6 shows a regime where this model loses on
  storage alone.
- **Invented latency model.** Latency as a linear function of depth is
  a metaphor with units. Real retrieval latency is dominated by media,
  robotics, queueing, and restore bandwidth, none of which behave like
  drilling through ice.
- **Uniform flow.** Every chunk flows and compacts at the same rate
  regardless of size or access history. Real glaciers surge, stall,
  and have crevasses; real archives have hot spots. Access does not
  promote a chunk in this version, so frequently-drilled ice stays
  expensive forever -- a policy choice a real system would revisit.
- **No deletion, retention, or legal hold.** Data only accumulates.
  Real archives need expiry, and getting expiry wrong in either
  direction is a compliance incident.
- **Single glacier, single front.** No replication across sites, no
  federation, no partial failure. If the glacier melts, so does the
  archive.
- **Benchmark scope.** 600 objects, 36 months, five synthetic access
  patterns, one seed by default. It compares pricing shapes under
  stated assumptions; it is not evidence about any real workload.

## 10. Open questions

- Should drilling promote a chunk (a "melt shaft" back toward firn),
  and if so, how much access should it take?
- Should flow speed depend on chunk size or on total glacier mass?
- What should happen to calved chunks eventually -- a second front, a
  melt pool with an expiry policy, or permanent iceberg storage?
- Can moraine entries be hash-chained cheaply enough that tampering is
  detectable without slowing deposits?

## 11. Running it

```
bin/glacier demo    # deposit / advance / calve / drill walkthrough
bin/glacier bench   # benchmark table; writes bench/results.json
python3 bench/benchmark.py
python3 -m unittest discover -s tests -v
```

Exit codes for `bin/glacier`: 0 success, 2 usage error, 1 runtime
error (including a missing Glacier core, in which case both `demo` and
`bench` refuse clearly instead of fabricating output).
