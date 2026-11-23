# Review corrections A1–A4 and recording readiness

The code phase requested from the November review is implemented. The corrected clients retain the original deterministic trace on the full 500,000-message recording. This document records the socket-option verification, GC and scheduler telemetry, timing boundaries, measured-window work counters, and the validation recordings. The original 500-pair campaign remains unchanged as historical B0.

The earlier experimental allocation, JSON and queue-notification optimizations are **separate** from this baseline. Their frozen binaries and diagnostic results remain under `output/performance-fix-2026-11-22`; the source differences were saved under `output/review-corrections-2026-11-22`. The corrected baseline retains the prior receive path, semaphore notification design and report fingerprints. This prevents an affinity comparison from silently combining several performance optimizations.

## A1 TCP_NODELAY verified

The reviewer correctly observed that the application does not set a C# WebSocket `NoDelay` property explicitly. However, the runtime enables TCP_NODELAY in the underlying transport. A local `strace` of two C# deterministic sessions recorded successful `setsockopt(..., SOL_TCP, TCP_NODELAY, [1], 4) = 0` calls on both client sockets, before their loopback connections, in each session. The trace also distinguishes the simulator's accepted sockets from the client sockets.

Evidence: `output/performance-fix-2026-11-22/csharp-nodelay.strace` and `nodelay-verification/`. This was verified on .NET runtime 10.0.12, Linux. There is no evidence for a missing TCP_NODELAY setting on that tested configuration, so no transport replacement was introduced. Rust continues to set the option explicitly. The documentation now describes this distinction; the paper should not attribute its delivery gap to Nagle without evidence on the runtime actually used in B0.

## A2 GC telemetry enabled

Each C# schema-2 report contains:

- `runtime.server_gc`, GC latency mode at both measurement boundaries, runtime version and `processor_count`.
- The existing per-generation `GC.CollectionCount` deltas and `gc.total_pause_ns`, derived from `GC.GetTotalPauseDuration()` at the boundaries. Collection counts are cumulative by generation, not disjoint pause buckets.
- Raw GC suspend/restart intervals, associated collection number and generation when available, plus clipped measured-window pause summaries by generation. Unknown generation remains null rather than being guessed.
- The listener-enabled flag, number of captured pauses, dropped-pause count, UTC/monotonic measurement anchors, and a configured 200 ms delivery grace period. That grace is used only when the listener is enabled and occurs after the CPU interval and RSS snapshot.

The GC event listener is bounded and preallocated for 4,096 pauses. A campaign rejects dropped pauses. It listens to GC events rather than CPU sampling, and excludes non-GC suspensions. GC notifications are asynchronous; event intervals and the runtime's total-pause counter are separate measurements, not quantities assumed to match exactly. Pauses overlapping a boundary are clipped when summarised. GC pause time is elapsed suspension time, **not GC CPU time**.

Timing-disabled sessions disable detailed latency samples and this event listener. They retain boundary GC counters/total pause, scheduling counters, work counts, trace hashing and reconciliation. Five such sessions per language now run by default. Their comparison with timed sessions estimates the combined cost of the detailed timing/event instrumentation, not the absence of all measurement overhead.

## A3 Scheduler telemetry and physical-core configuration

Both clients record the same schema at warmup completion and the end marker:

- OS thread count and main-thread voluntary/involuntary counters from `/proc/self/status`.
- Individual thread counter snapshots from `/proc/self/task/*/status`.
- Process-wide voluntary/involuntary totals from `getrusage(RUSAGE_SELF)`, and their boundary differences.
- Capture start/end timestamps, measurement source and any read error.

A necessary correction to the review's proposed method is that `/proc/self/status` switch counts belong to the main thread. They are not whole-process totals. Summing only surviving threads can also miss threads that exited. `getrusage(RUSAGE_SELF)` provides the aggregate including all process threads; the main-thread and per-thread observations are retained for inspection. See the [Linux getrusage specification](https://man7.org/linux/man-pages/man2/getrusage.2.html). Snapshots are not atomic across all fields, and their capture timestamps expose the small boundary skew relative to the CPU/GC reads.

On this host, Linux topology confirms that logical CPUs **2 and 3 are siblings of one physical core**. Both clients use the same affinity in each configuration; the simulator remains on **0,4,6,8,10,12,14**. The launcher refuses overlap between simulator and client physical cores. Processor count is recorded because the runtime can behave differently with one versus two available logical CPUs.

The full-recording deterministic validation observed 15–16 C# OS threads and one Rust OS thread. This is evidence about these runs, not a fixed thread count for every session. An asynchronous continuation is not necessarily a separate OS thread or exactly one context switch; use the recorded counters rather than assuming that correspondence.

On non-Linux systems the added context-switch telemetry is explicitly unavailable, not zero. The existing native CPU/memory and shared nanosecond clocks remain available for Windows/Mac replication; native execution on those machines has not been performed here.

## Timer and sample-buffer corrections

Command-to-response timing now begins at the same semantic boundary in both implementations: after command construction, cancellation bookkeeping and trace hashing, immediately before adding the command to the outbound list. It ends when the first matching response has been applied and balances reconciled, before execution trace formatting. It does not measure time to full fill. Responses after the measured end marker are excluded from latency samples, so the number of response samples can be smaller than the measured command count.

Timing storage is reserved before replay: one measured-frame capacity for frame samples, and one total-frame capacity each for report, delivery and command-response samples, in both languages. Each metric also stores its start timestamp. CSV rows contain `metric,index,nanoseconds,start_monotonic_ns,end_monotonic_ns`. The coordinator rejects any run whose timing buffers grew. This makes reserved-buffer memory part of the declared measurement design; RSS is not directly comparable with the old dynamically growing-buffer campaign without that qualification.

Protocol clocks use host-wide nanoseconds, including explicit Stopwatch-frequency conversion where required. The simulator's sender-lateness values are also converted to nanoseconds. The launcher records CPU governor, driver, frequency snapshots in kHz, energy preference and topology before and after a campaign. Frequency snapshots are not an average frequency over every sample. Simulator revision, simulator binary hash, all source/binary hashes and the recording hash are retained in provenance.

## A4 Workload differences analysed

The deterministic schedule advances the exchange by replay steps: a partial fill is due after two steps and a full fill after four. The asynchronous schedule uses two/four **milliseconds**, with additional polling, queues and OS scheduling. Four replay steps do not represent a fixed four milliseconds. Pending intents prevent new actions until responses arrive; changed response timing changes which subsequent market updates can create commands. Fill/cancel races and the scripted placement ordinal then affect subsequent work.

Therefore **equivalence holds for the deterministic schedule only**. Both asynchronous clients must still reconcile independently with the exchange, but identical market frames do not imply identical order/report work or final trading state.

The existing 500 B0 pairs permit paired analysis of whole-session counts:

| Whole-session counter | Median paired difference, Rust − C# | Minimum | Maximum |
|---|---:|---:|---:|
| Commands | −83 | −3,566 | 2,551 |
| Reports | −55 | −5,031 | 3,738 |
| Accepted orders | −66 | −2,061 | 1,386 |
| Fill events | 41 | −1,505 | 1,215 |
| Decisions | 0 | 0 | 0 |
| Ready decisions | 0 | 0 | 0 |

The difference of the two command medians is −141; it is not the median paired difference, −83. These old outputs do not contain enough information to reconstruct measured-window command and fill counts. No such reconstruction is claimed. All 500 paired differences are saved in `output/review-corrections-2026-11-22/a4-b0-paired-work.json`.

The corrected clients snapshot commands created and unique reports applied at the warmup/end boundaries. Reports are classified into acknowledgements, rejections, fill events (partial/full) and cancellations. Reports are counted once after successful validation, so idempotent duplicates do not inflate the counters. Output separates `warmup_work`, `measured_work`, `drain_work` and `total_work`, including decisions/readiness. A response applied inside the measured window counts there even if its command was created during warmup: these are window-based operation counts, not command-cohort statistics.

The coordinator checks whole-session event counts against the independent exchange, and emits per-pair measured-window differences in `closed-loop-comparison.json`. `scripts/analyze-closed-loop.py` produces summaries and preserves all paired values. CPU, RSS, GC pause and context-switch summaries keep timed and timing-disabled sessions separate.

## Verification and fresh validation recordings

Full-recording correctness: twice per language on CPUs 2–3, all four runs reconciled and produced:

```text
Trace SHA-256: 1a6a1e51f739fb3e2e020a20568c5c58e51300d6cc72db292443d406b524ca2a
Frames: 500000
Commands: 109052
Reports: 183687
Accepted: 75801
Fill events: 74634
Decisions: 327306
Ready decisions: 80495
```

The original sequence/time/payload hash remains `ef1d6c12aa3100693bdb1d6cf6cb82dfef676d3d285c940388ccb710a38941dc`. Raw full-recording checks are in `output/review-corrections-2026-11-22/full-correctness`.

Two **validation pilots**, each using the first 100,000 messages (10,000 warmup), a 27-second target and two timed pairs, completed successfully. Each also contains four deterministic preflights and five timing-disabled sessions per language: **28 paced sessions in total**. These are short recording-validation runs, not the full 500,000-frame publication campaigns. The prefix has its own event-time distribution, so its pacing is not a substitute for the full replay.

The table reports measured-window medians. CPU is process CPU time in seconds; switches are process-wide counts. Full ranges, individual observations, RSS, latency and paired work differences are retained in each pilot’s `analysis.json` and `analysis.md`.

| Client CPUs | Language | Detailed timing | Runs | CPU s | Voluntary switches | Involuntary switches | GC pause ms |
|---|---|---|---:|---:|---:|---:|---:|
| 2 | C# | Off | 5 | 10.977 | 117,794 | 3,857,555 | 9.699 |
| 2 | C# | On | 2 | 10.837 | 115,360 | 3,504,270 | 13.194 |
| 2 | Rust | Off | 5 | 2.188 | 52,508 | 28 | n/a |
| 2 | Rust | On | 2 | 2.206 | 52,729 | 32 | n/a |
| 2–3 | C# | Off | 5 | 12.616 | 163,290 | 1,033,566 | 11.209 |
| 2–3 | C# | On | 2 | 12.907 | 164,074 | 1,164,268 | 14.335 |
| 2–3 | Rust | Off | 5 | 2.200 | 52,854 | 2 | n/a |
| 2–3 | Rust | On | 2 | 2.204 | 52,735 | 2 | n/a |

C# used workstation GC (`server_gc=false`), Interactive latency mode and processor counts of one and two respectively. The CPU policy snapshots record `amd-pstate-epp`, governor `powersave`, and energy preference `balance_performance`; the policy was observed rather than forcibly changed.

C# recorded substantially more context switches than Rust in both configurations. In these short runs, giving C# both sibling logical CPUs reduced involuntary switches but increased process CPU consumption. This is useful scheduler evidence, not a decomposition of CPU seconds by cause. GC suspension is measured in milliseconds here, but that does not measure the CPU cost of allocation or collection. The two timed pairs are insufficient for a stable overhead estimate: variation and asynchronous work differences can even make a timed median lower than its timing-disabled median.

All runs reconciled. The audit checked **1,461,719 CSV rows** against their recorded durations and report sample counts, and verified work-window sums, valid process counters, no scheduler read errors, no sample-buffer growth and no dropped GC pauses. Sources, binaries, recording hash, simulator hash and selected runtime environment settings are identical across configurations. Evidence: `output/review-corrections-2026-11-22/recording-validation.json`.

Raw outputs and summaries: `output/review-corrections-2026-11-22/single-logical-cpu/` and `whole-physical-core/`. The accompanying `validation-results.zip` includes both pilot directories, the full-recording deterministic checks, the A1 trace, A4 paired analysis and test results. `replication-kit.zip` contains the original replay archive, applicable source patches, revision/hash manifest and Windows/Mac instructions.

Validation: **62 C# tests passed, zero failures or skips**, including isolated PostgreSQL, cross-language WebSocket, reconciliation, timing-buffer and scheduling tests. The Rust Release suite passed **21 tests**. Python launcher/helper suites passed **20 tests**. Release builds completed without warnings or errors. Native Windows and macOS builds remain to be validated on those machines.

## Start both full Linux campaigns

On the validated Linux machine, start the complete sequence with:

```sh
cd /home/sparrow/RiderProjects/AssumptionZero
bash scripts/run-review-campaigns.sh
```

For an unattended run that survives closing the terminal, use:

```sh
cd /home/sparrow/RiderProjects/AssumptionZero
mkdir -p benchmark-results
nohup bash scripts/run-review-campaigns.sh > "benchmark-results/campaign-$(date -u +%Y%m%dT%H%M%SZ).log" 2>&1 < /dev/null &
```

Keep the computer powered and disable automatic suspend for the run. Closing the terminal is supported by the `nohup` command; sleeping or shutting down the computer is not. Allow roughly **42 hours plus checks and output**, and budget about **100 GB free disk space** for raw samples and compressed copies. Avoid builds, source edits and competing workloads while recording.

The launcher builds both clients once, verifies the exact replay archive and the CPU 2–3 physical-core relationship, then runs 50 pairs on CPU 2 followed by 500 pairs on CPUs 2–3. Each configuration includes five timing-disabled pairs and deterministic preflight checks. The simulator uses CPUs 0,4,6,8,10,12,14. The launcher clears the earlier spin-limit overrides for both configurations. It neither requires PostgreSQL nor contacts Binance.

Results go into a new `benchmark-results/review-<UTC timestamp>-<PID>/` directory. Read `status.txt` for the current stage and the per-stage logs for progress. Each accepted campaign has its raw `.tar.gz` archive and an additional `-analysis.tar.gz` containing `analysis.json` and `analysis.md`. A failed run is retained and stops the sequence; it is not treated as an accepted campaign.

`--dry-run` validates the input and layout and prints the commands without building or recording. `--phase single` or `--phase whole` runs only that configuration; `--out`, `--rust-root` and `--recording-file` override locations. Output directories must be new. After an interruption, rerun the affected configuration into a fresh directory; this launcher does not resume an incomplete campaign or combine its partial pairs. Completed results remain untouched.

## Full campaign commands

Run from the C# repository with the prepared, unchanged working trees. Use an explicit .NET host path if the default system installation differs from the tested one. Keep the machine on power and avoid competing workloads. These commands preserve the single-logical-CPU and whole-core configurations separately and include five timing-disabled sessions per language:

```sh
python3 scripts/closed-loop-benchmark.py prepare --rust-root /home/sparrow/CLionProjects/assumption-zero
python3 scripts/closed-loop-benchmark.py run --rust-root /home/sparrow/CLionProjects/assumption-zero --recording-file output/performance-fix-2026-11-22/original-recording.azr --max-messages 500000 --target-duration-seconds 135 --repetitions 50 --baseline-repetitions 5 --app-cpus 2 --simulator-cpus 0,4,6,8,10,12,14 --out benchmark-results/review-single-cpu-50
python3 scripts/closed-loop-benchmark.py run --rust-root /home/sparrow/CLionProjects/assumption-zero --recording-file output/performance-fix-2026-11-22/original-recording.azr --max-messages 500000 --target-duration-seconds 135 --repetitions 500 --baseline-repetitions 5 --app-cpus 2,3 --simulator-cpus 0,4,6,8,10,12,14 --out benchmark-results/review-whole-core-500
```

The paced portions take approximately **4 h 7.5 min** and **37 h 52.5 min**, respectively, plus deterministic preflight and output. They are the next campaign phase, not a completed result of this code-validation task. Source/binary hashes must stay unchanged between configurations. The active runtime spin setting must remain identical; do not mix the earlier spin-zero experiment into this comparison.

The new baseline starts from the current refactored heads (C# `a9568ffa9e426787e41d58c1a0e1be5e5d21dbe1`, Rust `cedf707a92b42ec9f096edd5f21593743354f9d9`) plus the saved correction patches. The paper used older revisions. A comparison with historical B0 also changes telemetry/buffer design and potentially runtime/kernel versions; the clean affinity comparison is between the two freshly measured corrected configurations. Do not present it as an isolated language or OS effect.

The next publication campaign should archive/tag its final reviewed source state and keep the raw results with provenance. The saved correction patches and source hashes identify this validated working-tree baseline.
