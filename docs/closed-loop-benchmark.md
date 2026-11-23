# Controlled exchange comparison

This benchmark adds a complete local order cycle to the recorded SBE replay:
market update → strategy/risk → reserve funds → send order over WebSocket →
exchange acknowledgement/fill/rejection → account and inventory update → next decision.
Both clients connect to the same C# exchange implementation. No Binance endpoint,
API key, or live account is used. PostgreSQL can supply the saved recording, or `--recording-file` can load a portable archive. Both are loaded before client measurement.

## Prepare, then measure

Build while other applications may still be open:

```bash
/home/sparrow/RiderProjects/AssumptionZero/scripts/run-closed-loop-benchmark.sh prepare
```

Then close applications as desired and run from the terminal:

```bash
/home/sparrow/RiderProjects/AssumptionZero/scripts/run-closed-loop-benchmark.sh run \
  --max-messages 500000 \
  --target-duration-seconds 600 \
  --app-cpus 2 \
  --simulator-cpus 0,4,6,8,10,12,14
```

The CPU IDs are for the development machine. The launcher checks available CPUs
and rejects sharing physical cores, including SMT siblings, between client and
simulator. Omit affinity options on another machine or choose its CPU topology.
`PG_CONNECTION`, `RUST_ROOT`, and `DOTNET_HOST_PATH` can override local setup.
Pass `--rust-root` explicitly if the Rust checkout is not the sibling `assumption-zero` directory.
On Windows/macOS invoke `python scripts/closed-loop-benchmark.py` directly and omit CPU affinity options.
Use `prepare --offline` only when all build dependencies are already cached.
The launcher preserves explicit database settings; its local default uses the
installed database at 172.17.0.2. It never prints connection credentials.

Default workload: **500,000 total messages per run**, first **50,000 warmup**,
then **450,000 measured**. The original relative arrival times are scaled to
**600 seconds for the complete replay**, including warmup. Warmup duration is
therefore determined by the recording, not fixed at exactly 60 seconds.

Before timing, each language replays the whole prefix twice using deterministic
barriers. All four event/command hashes and final account/order states must match.
Then each language runs five timing-disabled sessions, followed by five measured
runs each, alternating C#→Rust and Rust→C#. The twenty paced runs take about
**three hours twenty minutes**, plus preflight and cleanup. Each session starts a fresh process,
exchange ledger, and order ID sequence.

`prepare` saves hashes of source/configuration files and binaries. `run` refuses
changed builds until preparation is repeated. It does not compile during the
benchmark. Results go to a unique `benchmark-results/...-closed-loop-*` directory,
with a `.tar.gz` archive beside it. Return that archive for analysis. A failed run
has a `-FAILED.tar.gz` name and no successful comparison summary.

For a quick functional check, without performance conclusions:

```bash
/home/sparrow/RiderProjects/AssumptionZero/scripts/run-closed-loop-benchmark.sh check \
  --max-messages 10000
```

Use `--help` or `run --dry-run` to inspect options. `--recording demo
--max-messages 120` uses an in-memory fixture and needs no database.

## Execution model

There are separate loopback WebSockets for market data and order/report traffic.
One client state owner processes the book, signals, risk reservations, orders,
execution reports, and balances. Socket tasks never mutate that state. C# uses
bounded SPSC rings; Rust uses bounded Tokio channels with one producer and one
consumer per channel. Capacity is 8,192 packets. Overflow, disconnection, invalid
sequence, or failed reconciliation aborts the session. There is no reconnect or
recovery protocol in this version. Identical immediately repeated reports are
idempotent; stale/out-of-order or conflicting repeats fail closed.

In **deterministic mode**, each market step has a report watermark and a command
batch barrier. Reports due at that step are applied before its market update.
Synthetic delays use replay steps. This checks reproducibility; it is not a
latency benchmark.

In **paced asynchronous mode**, the market loop does not wait for each order.
A separate exchange loop advances pending executions and processes commands.
Delays use monotonic milliseconds. Rust explicitly enables TCP_NODELAY. On .NET 10.0.12 Linux, syscall tracing verified that ClientWebSocket enables it through its default HTTP transport on both client sockets; it is not an absent-option defect on that runtime.
After the last market frame, new decisions stop, outstanding commands drain,
scheduled fills complete, and resting orders are cancelled. Both ledgers must
agree with zero exchange holds, client reservations, or active orders.

The `mixed` scenario acknowledges valid placements immediately, rejects every
eighth placement, leaves every fourth placement resting, and fills the other
orders after four units. Even-numbered eligible placements with quantity > 1
partially fill after two units. Cancellation may win or lose a fill race.
Replacement is cancel-confirm-then-place, never an assumed atomic replace.
The `rest` scenario leaves accepted orders resting until cancellation/drain.
The fee is 0.1% of quote notional, charged in quote currency. Buys reserve fees
as well as principal. Exchange accounting is independent of client risk code.

Delays are scheduled minimums, not guaranteed wall-clock latency: socket queues,
exchange polling, and OS scheduling add time. Fills use submitted prices and
scripted quantities; there is no historical queue-position or matching model.

## What the measurements mean

Per-client JSON includes process CPU, RSS after reconciliation but before report
construction, allocation bytes, frame processing time, report application time,
server-event creation to client application time, command creation to response
application time, queue high-water estimates, workload counts, readiness reasons,
and final state. C# also records collection counts. Separate drain CPU/time fields
keep final cleanup out of the steady measurement interval. Sample CSVs preserve
observation order and accompany percentile summaries.

CPU includes socket, JSON/protocol, hashing, queue, and runtime work. Frame samples
cover market decode through strategy/risk/command creation; report and command
latencies include different portions of the round trip. Command timing ends at
the first acknowledgement, rejection, or cancel response, not at full fill.
Server-to-application timestamps use a shared host clock in nanoseconds: CLOCK_MONOTONIC on Linux/macOS and QPC on Windows. Sender lateness is also converted to nanoseconds.
Do not interpret simulated exchange delay as strategy computation time.

Baselines disable per-event timing samples and Rust allocation counting, while
retaining reconciliation, hashes, workload counters, and boundary clock reads. They quantify the added
measurement cost, not all cost of the simulated harness. C# managed allocation
bytes and Rust requested allocator bytes are different measures, not a universal
cross-language allocation ratio. RSS contains runtime and sample-buffer memory;
the baseline helps expose that contribution.

Asynchronous scheduling can change the number and order of cancellations, fills,
and later decisions. **Equal market-frame count does not guarantee equal work.**
Compare accepted orders, fill events, commands, reports, ready decisions, sender
lateness, and queue occupancy before CPU or latency conclusions. Raw results are
saved, but the coordinator deliberately does not publish speedup ratios or a
rewrite verdict. A successful exit proves protocol completion/reconciliation and
preflight equivalence; it is not automatic certification of a performance claim.

## Recording and readiness limits

The 100 configured symbols remain in place. The selected recording contains 99;
LRCUSDT has no messages. Coverage counts are written for every symbol. The saved
feed contains quotes and depth changes, not trades or original depth snapshots.
Starting books are estimated using the existing replay model. Balances start at
1 billion USDT and 100 units of every base asset; precision comes from observed
SBE exponents, not fetched exchange filters. There is no order minimum-notional
rule beyond this declared synthetic setup.

Readiness requires a valid book, 100 OFI observations, and five seconds of event
time since its signal warmup began. An estimated book can lose valid depth or
become crossed and be reseeded; reseeding resets signal warmup. The final number
of ready instruments is not the number that traded during the session. Reports
include ready, book-unready, warming, and signal-fault decision counts for each
symbol; they do not force readiness to improve apparent workload coverage.

Development validation of 500,000 messages produced matching C#/Rust traces,
75,801 accepted orders and 74,634 fill events per deterministic replay, with
80,495 ready decisions and no signal-memory faults. Five instruments were ready
at the endpoint. These are correctness observations, not quiet-machine timing
results. Full order cycles improve the evidence beyond the old market-only
report, but still do not establish production execution quality, maximum
capacity, or a reason to rewrite an adequate C# system.

## WebSocket keep-alive regression

The first ten-minute attempt exposed a Rust transport bug after the server's
normal two-minute keep-alive: an empty Pong was passed to the JSON decoder.
The Rust readers now distinguish application messages from Ping/Pong controls
on both channels, including the manifest handshake. Disconnects and malformed
application data still fail the session. Regression tests exercise frequent
server keep-alives, real Ping/Pong exchanges, and both client implementations.
The failed archive remains diagnostic evidence; restart the comparison with
rebuilt binaries rather than combine partial results from different builds.

Run the launcher as your normal user. Its selected `DOTNET_HOST_PATH` now also
applies to the coordinator's C# child processes, keeping the runtime consistent.

## Repeating the paper workload on Windows and macOS

The paper's complete replay was **135 seconds**, not the launcher's 600-second
default. Use the same `.azr` archive on every host. See
[the replication instructions](cross-machine-replication-2026-11-22.md) for exact
commands, tool versions, acceptance checks, and the separate runtime experiment.
The archive preserves recording identity, sequence, elapsed arrival times, message
types, and payloads. Export once on the database host:

```sh
dotnet AssumptionZero.Simulator/bin/Release/net10.0/AssumptionZero.Simulator.dll export fc401a92-7803-486e-8940-5db1eebc790c original-recording.azr --max-messages 500000
```

`--threadpool-spin-limit 0` sets `DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0`
only in C# client processes. It is an explicitly labelled runtime experiment,
not the default configuration. Keep its output separate from default-runtime
results. Provenance records the requested setting, relevant inherited runtime
settings, host details, binary/source hashes, and the archive hash.

## Review corrections and fresh recordings

The current closed-loop schema is version 2. See
[the A1–A4 correction record](review-corrections-2026-11-22.md) for verification,
measurement boundaries, GC/context-switch telemetry, and the fresh pilot results.
Context-switch totals use Linux `getrusage(RUSAGE_SELF)`; `/proc/self/status`
contains main-thread counters, which are retained separately alongside per-thread
snapshots. Other platforms report unavailable context-switch telemetry explicitly.

Timing samples reserve space before the replay and include start/end monotonic
timestamps in the CSV. The coordinator rejects sample-buffer growth, missing
Linux scheduling telemetry, GC pause-buffer drops, and client/exchange event-count
mismatches. Per-run work is split into warmup, measurement, and drain, with paired
Rust-minus-C# differences in the comparison summary. Exact equivalence holds only
for the deterministic schedule.

`--baseline-repetitions` defaults to 5 and can be set explicitly for a pilot.
Timing-disabled sessions omit per-event latency arrays and the C# GC event listener,
while retaining boundary counters, total runtime GC pause duration, work counters,
traces and reconciliation. Thus the comparison estimates the combined cost of
detailed timing and GC event collection. It does not eliminate all instrumentation.

Use `python scripts/analyze-closed-loop.py RESULTS_DIRECTORY` after a successful
campaign for per-configuration summaries and paired measurement-window work
differences. Analysis preserves timed and timing-disabled sessions as separate groups.
