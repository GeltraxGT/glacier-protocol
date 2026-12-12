# Glacier Protocol

Slow data: deep storage that moves like a glacier. Fresh chunks land as **firn**
(loose, shallow, quick to reach), compact into **ice** as they flow downstream,
and eventually **calve** off the front into a berg pool. A **moraine** of metadata
debris stays behind in the index, so a chunk can always be located — retrieving it
means **drilling a core**, and depth costs time and money.

**Simulation only, with illustrative cost constants — not vendor quotes, not real
storage.** The question it explores: if cold data had a lifecycle shaped like ice,
where would it beat hot and tiered storage, and where would it lose?

**Live demo:** https://geltraxgt.github.io/glacier-protocol/ ·
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Glacier cross-section demo](docs/screenshots/demo.png)
![Chunks flowing downstream and calving](docs/screenshots/calving.gif)
![Drilling a core](docs/screenshots/drill.png)

## How it works

- **Deposit** a chunk: it starts as firn (storage $0.010/GB-month, drill latency
  ~0.25 h + depth).
- **Advance time**: firn compacts to ice after 3 ticks, depth grows (cap 400 m),
  ice flows downstream at 40 m/tick (firn creeps at a quarter rate). Ice is cheap
  to keep ($0.0012/GB-month) and slow to drill (6 h + depth/20, $0.05/GB + fee).
- **Calving**: at the 1000 m front a chunk calves into the berg pool
  ($0.0020/GB-month, 3 h retrieval) and stops moving.
- **Moraine**: every chunk leaves a metadata entry (id, size, state, position,
  depth, checksum) in the index — including after calving, so nothing is lost
  from the catalogue even when it leaves the ice.
- **Drill core**: retrieval latency and cost are functions of state and depth.
  Unknown ids return `found=False` at zero cost; found drills are recorded.

## Benchmark (real run, `bench/results.json`, seed 42)

600 objects, 3,160.5 GB, 36 monthly ticks. Identical seeded access events replayed
against hot storage, tiered storage (hot → infrequent → archive), and the glacier
core. Costs in USD over 36 months; latency in hours.

| pattern | policy | total $ | mean h | p95 h | retrievals |
|---|---|---:|---:|---:|---:|
| never | hot | 2,616.89 | — | — | 0 |
| never | tiered | 364.09 | — | — | 0 |
| never | **glacier** | **217.44** | — | — | 0 |
| cold (0.2%/mo) | hot | 2,616.89 | 0.01 | 0.01 | 48 |
| cold | tiered | 368.61 | 9.27 | 12.00 | 48 |
| cold | **glacier** | **231.59** | 8.38 | 16.00 | 48 |
| warm (5%/mo) | hot | 2,616.89 | 0.01 | 0.01 | 1,093 |
| warm | **tiered** | **467.45** | 10.07 | 12.00 | 1,093 |
| warm | glacier | 531.44 | 8.69 | 16.00 | 1,093 |
| hot (50%/mo) | **hot** | **2,616.89** | 0.01 | 0.01 | 10,779 |
| hot | tiered | 1,386.38 | 10.02 | 12.00 | 10,779 |
| hot | glacier | 3,307.53 | 8.65 | 16.00 | 10,779 |
| disaster (80% at month 30) | hot | 2,616.89 | 0.01 | 0.01 | 496 |
| disaster | tiered | 415.99 | 12.00 | 12.00 | 496 |
| disaster | **glacier** | **294.15** | **3.00** | **3.00** | 496 |

Honest reading:

- **Glacier wins where data is truly cold**: never-accessed costs 12× less than
  hot and ~40% less than tiered; cold is cheapest too. In the disaster pattern it
  is cheapest *and* fastest of the cold options (3 h vs tiered's 12 h) because by
  month 30 everything has calved into the berg pool — the lifecycle front-loads
  the slow years and ends in a moderately retrievable state.
- **Glacier loses warm data to tiered** ($531 vs $467): per-drill fees and ice
  retrieval rates punish regular access. Tiering by age alone is hard to beat
  when access is steady.
- **Glacier loses hot data to everything, including plain hot storage**
  ($3,308 vs $2,617): retrieval fees swamp the storage saving. Putting hot data
  on a glacier is exactly as bad an idea as it sounds.
- Latency is never competitive with hot storage (hours vs minutes), and p95 ice
  drilling (16 h) is worse than tiered archive (12 h). The win is cost on cold
  data, nothing else.
- The constants are illustrative and chosen by us; real deep-archive pricing is
  already near the ice rate, so a real system would have far less headroom than
  this table suggests. See SPEC.md honest limits.

## Run it

```sh
./bin/glacier demo    # deposit -> firn drill -> ice -> calving -> moraine walkthrough
./bin/glacier bench   # regenerate bench/results.json and print the table
python3 -m unittest discover -s tests -v
```

Python 3.10+ standard library only. Exit codes: 0 success, 2 usage, 1 error.

## Layout

- `glacier/core.py` — deterministic simulation core (chunks, flow, calving,
  moraine index, core drilling, cost model)
- `bench/benchmark.py` — hot vs tiered vs glacier under five access patterns
- `bin/glacier` — CLI (`demo|bench`)
- `index.html` — self-contained calving-glacier demo (no external resources)
- `SPEC.md` — protocol specification and honest limits
- `CONTRACT.md` — the binding slice contract this was built against

## Honest limits

Simulation with invented latency and illustrative prices; no real storage,
durability, replication, or integrity beyond a checksum in the moraine. Access
patterns are synthetic. Calving is a metaphor for lifecycle transition, not a
mechanism any real system needs — the useful idea is age-shaped retrieval cost
with a persistent metadata index, and incumbents already implement most of it.

MIT licensed.
