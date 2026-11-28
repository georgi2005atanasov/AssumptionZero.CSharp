# Native Windows review campaign analysis

The three returned Windows stages completed: 4 preparation checks, 24 pilot
sessions and 1,014 full-campaign sessions. The full campaign contains 500
alternating timed pairs and five timing-disabled sessions per language. The
pilot is independently audited and excluded from the full-campaign inference.

All 4,161 manifest-listed files passed their SHA-256 checks. The raw audit
validated 1,010 files, 533,311,103 rows and 32,965,768,716 CSV bytes. All four
latency series passed index, duration/timestamp, count and saved-quantile checks.
The 276 returned source hashes match the measured Git blobs. Source/binary
fingerprints agree across preparation, pilot and full stages; Windows binaries
were not returned for independent rehashing. Windows scheduler observations
remain unavailable, never converted to zero.

## Full-campaign observations

| Median across runs | C# | Rust |
| --- | ---: | ---: |
| Process CPU, seconds | 15.781250 | 5.281250 |
| Resident memory, MiB | 101.939453 | 45.226563 |
| Frame processing P50, µs | 1.500 | 1.100 |
| Report application P50, µs | 8.500 | 7.100 |
| Delivery and apply P99.9, µs | 1181.300 | 2615.600 |
| Command to response P50, µs | 13126.400 | 13123.750 |
| Measured commands | 17672 | 17565 |

The CPU paired HL difference (Rust minus C#) is −10.539063 seconds, with a
95% block-10 percentile-bootstrap interval [−10.664063, −10.406250]. Rust uses
less CPU and resident memory in all 500 pairs. Command-response P50 has an
interval spanning zero. All 18 metric conclusions about interval inclusion of
zero agree across IID, block-10 and block-50 resampling (2,000 replicates,
seed 20261127). Narrow/degenerate intervals can reflect stored time resolution;
they do not remove measurement uncertainty.

Windows sender-lateness P99 has a median about 11.42 ms, compared with about
0.0077–0.0079 ms on Linux whole core. Windows generates far fewer commands and
reports. The simulator's Task.Delay-based pacing is a concrete mechanism
hypothesis, consistent with Microsoft's documented clock-resolution limit:
https://learn.microsoft.com/dotnet/api/system.threading.tasks.task.delay
Actual wakeups and a replacement timer were not measured. These runs do not
isolate OS effects or establish equal realised pacing across hosts.

The corrected command-response timer starts **after** command construction,
cancel bookkeeping and tracing, before outbox enqueue, in both clients. The
metric name is retained for compatibility. It includes simulator polling and
transport and is not a pure exchange-service time.

## Reproduction and outputs

Use Python with numpy/pandas, after extracting returned archives safely and
verifying every manifest. The audit only reads recordings and writes derived
files to a fresh directory:

```sh
python scripts/audit-native-review.py RETURN_DIRECTORIES --out NEW_AUDIT_DIRECTORY
python scripts/analyze-review-recordings.py NEW_AUDIT_DIRECTORY
```

`audit-native-review.py` checks Windows metadata and reuses the Linux raw-series
validator. `analyze-review-recordings.py` discovers full phases, excludes groups
below 50 pairs from inference and preserves unavailable resource values as null.
The adaptation reproduced all original Linux statistics and CSVs unchanged.
Two complete Windows CSVs were independently read and checked; deliberately
altered duration/index fixtures were rejected. All 18 Windows HL estimates and
medians were independently recalculated.

Local outputs are under `output/windows-review-2026-11-28/`: combined campaign
report, revised manuscript, figures, per-run summaries, paired effects, work
counts, checksums, diagnostics and a compact evidence ZIP. Raw return archives
and extracted CSVs are excluded from that ZIP and must be preserved separately.
The article retains historical B0 as context and uses corrected results for
its main tables. Plural authorship and an accurate AI-use declaration remain.

Exact Windows CPU/model, RAM and campaign power/background-work notes are still
awaiting author confirmation; the returned notes template was blank. Public
archive/DOI and source publication remain separate pending steps. Do not claim
an additive serialisation/GC/scheduler CPU decomposition from these observations.
No measurement application or measured-source tag was changed by this analysis.

## Original archive digests

- Preparation: `b7b06fbeaeef160cbe767bbe183ae9f99bfa9339f6cdd59ac8e3a46fddac9b2a`
- Pilot: `d585dc5c0a062f9093e7ff0247cfcbcb419b84f5e029ec3001b6cb13993c72f7`
- Full: `7386e64cb0116ad92fb1bdbfe49d3f15045b22f992bbff2c8a356f2635972368`
