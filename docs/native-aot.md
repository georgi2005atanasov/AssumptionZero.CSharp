# Native AOT comparison

The benchmark has five variants: C# JIT with default or zero thread-pool spin,
C# Native AOT with default or zero spin, and Rust. Both C# variants compile the
same closed-loop source and use the same generated JSON metadata. This estimates
the deployment-mode contrast without confounding it with JSON generation.

The full campaign has 250 blocks and 1,250 timed runs. Each run processes the
original 500,000-frame recording over a 135-second target, excluding the first
50,000 frames. Clients use logical CPUs 2 and 3. Replay alone takes 46 hours
53 minutes; validation, startup, compression and export extend the elapsed time.
This is a fixed-rate comparison, not a saturation benchmark.

## Completed campaign and analysis

The campaign `benchmark-results/aot-full-20261207T214732Z` completed all 250
blocks (1,250 timed runs) on 9 December 2026 after 47.53 hours. Six deterministic
full-recording checks agreed. The publication audit on 10 December verified
all raw stream hashes and recomputed all four timing distributions in every
run, covering 849,188,555 samples. It also checked the frozen kit, completion,
event counters, runtime settings and recorded host conditions.

| Configuration | CPU median (s) | RSS median (MiB) | Frame P99 median (µs) |
| --- | ---: | ---: | ---: |
| JIT default | 50.048 | 129.51 | 24.291 |
| JIT zero spin | 18.237 | 129.55 | 31.309 |
| AOT default | 38.428 | 81.99 | 29.726 |
| AOT zero spin | 18.573 | 81.95 | 34.325 |
| Rust | 8.828 | 45.31 | 29.796 |

AOT reduces default-spin CPU by 23.2%, but uses 1.8% more CPU than JIT at zero
spin (ratios of group medians). AOT reduces RSS by about 36.7% in either setting
and raises frame P99. The deployment contrast therefore depends on waiting
configuration. It is not a direct measurement of JIT compilation cost.

Derived evidence is in `output/aot-analysis-2026-12-10/`. The source campaign is
unchanged. `audit-aot-results.py` audits all primary raw files; the separate
`analyze-aot-publication.py` computes paired medians, pointwise bootstrap
intervals, time-quarter and relative-order diagnostics. It preserves complete
two-block reverse-order cycles when resampling. The primary circular segment
contains five cycles, with one and 25 cycles used as sensitivity checks.

The earlier `aot-full-20261206T112112Z` attempt stopped after 159 blocks on AC
loss. Its report-level descriptive comparison is retained separately and is
not pooled with the completed campaign. Its raw streams were not included in
the primary full audit. No benchmark was rerun for this analysis.

## Start a prepared campaign

From the repository root, with the laptop connected to AC power:

```bash
bash scripts/run-aot.sh full
```

This uses the kit recorded in `benchmark-results/aot-latest-kit.txt`. No build
runs during measurement. Keep the terminal open; the command inhibits sleep
and idle suspension while it runs. The first six full-recording deterministic
checks must match each other and the historical signature before any timed block.

For a shorter separate pilot (four blocks, approximately an hour):

```bash
bash scripts/run-aot.sh pilot
```

The pilot is optional and its results must remain separate from the full campaign.
`bash scripts/run-aot.sh plan` only prints the plan; it starts nothing.

## Interruption and progress

The command prints the current stage. Its result directory is
`benchmark-results/aot-full-<UTC timestamp>` or `aot-pilot-<UTC timestamp>`.
A completed stage has client and exchange reports, raw samples compressed without
loss, launch metadata, host endpoints and a checksum manifest. Raw byte hashes
are retained and compression is verified before removing the uncompressed copy.

Use the actual result path in these commands:

```bash
bash scripts/run-aot.sh status /absolute/path/to/campaign
bash scripts/run-aot.sh resume /absolute/path/to/campaign
bash scripts/run-aot.sh analyze /absolute/path/to/campaign
```

Ctrl+C stops the coordinator and client process group. On resumption, any
unfinished five-variant block is preserved under `interrupted/` and repeated in
full. Completed blocks remain unchanged and their hashes are checked. New host
conditions and the interruption remain visible in the evidence; resumption does
not turn an interrupted experiment into an uninterrupted one. The summary uses
only complete blocks. Do not select runs based on whether their results look good.

Keep AC connected and avoid other heavy workloads. Power is sampled every 30
seconds and at stage boundaries. A detected AC loss or within-stage CPU policy
change stops the campaign; already recorded data are retained. The launcher
requires 30 GiB free at start and stops below 5 GiB. Sampling cannot exclude all
background activity or brief changes between observations.

## Rebuild the kit after changing source

```bash
bash scripts/run-aot.sh prepare
```

Preparation builds and freezes the programs but does not run benchmarks. The kit
includes source snapshots, the working-tree patch, compiler information, the
recording, dependencies, the coordinator's .NET host/runtime, and checksum
manifests. The measured source includes the snapshot and patch, not just HEAD.
Preparation pins SDK 10.0.401/runtime 10.0.12 to match this experiment. The pinned
ILCompiler emits a NuGet security advisory; its warning is retained in the build
log. This research executable targets local simulated exchange use, not live
trading deployment. Review version changes as a new experimental treatment.

## Interpretation and checks

- Seeded variant order reverses in adjacent blocks. Each variant receives 250
  repetitions and the same mean position in the full design.
- JIT and AOT use source-generated packet and report serialization. Packet tests
  compare exact bytes with the original serializer, including null fields.
- GC event listeners are off for both C# deployment modes; resource, collection
  and runtime total-pause counters remain. Original historical results had the
  listener enabled and are a separate campaign.
- Native AOT removes JIT compilation, not garbage collection. Runtime evidence
  records whether dynamic code is supported/compiled, requested spin settings,
  GC configuration and CPU affinity. A requested spin override is not a measured
  count of spin iterations.
- Every timed run must finish and reconcile balances and report/work counters.
  Different asynchronous work counts remain part of the interpretation.
- The basic analyzer reports run-level summaries and paired block differences.
  The completed publication analysis above adds raw-data verification,
  time/order diagnostics, work counts and block-bootstrap sensitivity.
- A two-day repeat improves precision on this recording. It does not broaden
  workload diversity, establish production capacity, or measure live-network
  performance.

The NativeBench executable reuses the production closed-loop client source.
Live execution and database capture are outside this executable's supported
AOT scope. Reflection warnings in unused library paths do not establish AOT
support for those other modes.
