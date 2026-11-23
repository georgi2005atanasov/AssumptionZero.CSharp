# Windows and Mac replication — 22 November 2026

The Linux fixes and measurements are documented in [the investigation report](review-corrections-2026-11-22.md). Windows and macOS execution still needs to happen on those physical machines. The code contains native CPU/memory measurements and shared nanosecond clocks for both operating systems, but a Linux test is not evidence that either native build has passed.

## Get the exact inputs

Use the accompanying `replication-kit.zip`. It contains the original 500,000-frame recording, two source patches, base revision IDs, and these instructions. The patches include the fixes; a fresh clone alone does not include them. The recording needs no PostgreSQL server on either destination machine.

Install Git, Python 3, .NET SDK 10, and Rust with its native compiler prerequisites. This Linux investigation used .NET SDK **10.0.401**, runtime **10.0.12**, and Rust **1.98.1**. Use matching versions where available and record any difference. On Windows use a native Windows terminal and the native MSVC Rust toolchain, not WSL; on Mac use the native architecture, not Rosetta. Keep both machines plugged in and prevent sleep during the run.

Extract the kit into an empty directory. Open a terminal there and run:

```sh
git clone https://github.com/georgi2005atanasov/AssumptionZero.CSharp.git csharp
git -C csharp checkout a9568ffa9e426787e41d58c1a0e1be5e5d21dbe1
git -C csharp apply ../csharp.patch
git clone https://github.com/georgi2005atanasov/assumption_zero.git rust
git -C rust checkout cedf707a92b42ec9f096edd5f21593743354f9d9
git -C rust apply ../rust.patch
cd csharp
```

The commands below use `python`; use `python3` on Mac if that is its installed command. All commands are single lines so they work in PowerShell and a Mac terminal. If a specified revision is unavailable from the remote, transfer the local checkout from the development machine instead of substituting another revision.

## Build and check correctness

```sh
python scripts/closed-loop-benchmark.py prepare --rust-root ../rust
python scripts/closed-loop-benchmark.py check --rust-root ../rust --recording-file ../original-recording.azr --max-messages 500000 --target-duration-seconds 135 --out ../correctness
```

The correctness check repeats each language twice. All four runs must reconcile and have this trace hash:

```text
1a6a1e51f739fb3e2e020a20568c5c58e51300d6cc72db292443d406b524ca2a
```

Expected per deterministic run: **500,000 frames; 109,052 commands; 183,687 reports; 75,801 accepted orders; 74,634 fills; 327,306 decisions; 80,495 ready decisions**. Compare final account/order state as well as the hash. The coordinator automatically enforces agreement between the local runs. A run that fails correctness is not an accepted performance result.

## Record the corrected default baseline

Close other heavy applications after preparation. Do not build while timing. Do not copy Linux CPU numbers to Windows or Mac. Omit CPU affinity on both machines; describe this policy when comparing against the pinned Linux diagnostic results.

First use the runtime defaults:

```sh
python scripts/closed-loop-benchmark.py run --rust-root ../rust --recording-file ../original-recording.azr --max-messages 500000 --target-duration-seconds 135 --repetitions 5 --out ../default-runtime
```

The first review phase requires the corrected default baseline. If separately investigating the earlier thread-pool hypothesis, run this optional experiment in a different output directory:

```sh
python scripts/closed-loop-benchmark.py run --rust-root ../rust --recording-file ../original-recording.azr --max-messages 500000 --target-duration-seconds 135 --repetitions 5 --threadpool-spin-limit 0 --out ../spin-zero
```

Make sure neither `DOTNET_ThreadPool_UnfairSemaphoreSpinLimit` nor `COMPlus_ThreadPool_UnfairSemaphoreSpinLimit` is inherited from an earlier experiment when measuring runtime defaults. The second command sets the C# child setting explicitly; it does not change the simulator's runtime. Leave other runtime settings at their normal defaults and retain provenance.

Each campaign has four deterministic checks, ten paced runs with detailed timing disabled, and ten timed paced runs in alternating language order. The paced portion takes approximately **45 minutes per campaign**, plus correctness checks and cleanup. If running both configurations, use reverse configuration order on Mac or repeat in reverse order on the same machine to check for heat/order effects. Five repetitions are a starting replication, not a new 500-pair publication campaign.

The default launcher duration remains 600 seconds for existing workflows. The explicit **135** above is necessary to reproduce the paper's workload rate. The first 50,000 messages are warmup; the measured interval covers the remaining 450,000 messages and is approximately 121.73 seconds for this recording.

## Return these results

Keep `correctness.tar.gz`, `default-runtime.tar.gz`, and, if run, `spin-zero.tar.gz`, plus a note with the machine model, CPU, RAM, OS version, power mode, native architecture, and whether any other workload was active. A failure archive ends in `-FAILED.tar.gz`; retain it for debugging, but do not use it as an accepted measurement.

The files include CPU, resident memory, allocations, collection counts where supported, latency samples, work counts, exchange reconciliation, source/binary hashes, toolchain details, archive hash, runtime settings, and process-affinity policy. The recording's sequence/time/payload hash must be:

```text
ef1d6c12aa3100693bdb1d6cf6cb82dfef676d3d285c940388ccb710a38941dc
```

Compare C# and Rust **within each machine first**. Show median and range across repetitions, together with commands, reports, accepted orders and fills. The asynchronous trading workload can change when scheduling changes even though market frames are identical. Do not treat a faster run with fewer reports as an equal-work speedup.

Then compare the within-machine results across hosts. Different hardware and OSes change together here, so the three-machine experiment cannot isolate an OS effect from a CPU effect. Record native timing/memory failures explicitly; never replace an unavailable measurement with zero.

The spin-zero configuration is an experimental option, not a universal recommendation. Check CPU and latency together before choosing it for an application.

Linux context-switch totals are recorded with getrusage and per-thread /proc snapshots. The current Windows/macOS reports explicitly mark those counters unavailable; they must not be compared as zero.
