# Review checklist audit — 28 November 2026

The corrected campaigns and the main scientific revisions are complete. The
paper is **not yet submission-ready**: public archiving, rights, author
declarations and journal eligibility remain. The current mandatory SPE form
limits AI to language editing; our disclosed use exceeds that limit (see below). The user deferred author
details and confirmed that no project licence is approved. On 28 November 2026,
the project owner confirmed that the work is theirs and their employer is okay
with it. The employer/IP item is complete on that confirmation; all-author
review remains open.

## Measurement requirements

| Item | Status and evidence |
| --- | --- |
| A1 TCP_NODELAY | Done for the requested Linux check. Successful client socket setsockopt calls in `output/performance-fix-2026-11-22/csharp-nodelay.strace` show the .NET default; documentation corrected. No separate Windows socket trace. |
| A2 GC telemetry | Done. Runtime mode, processor count, total pause counter, bounded generation events and clipped pause distributions are recorded. All 1,050 timed C# sessions are summarised in `output/review-checklist-2026-11-28/gc-generation-summary.csv`. Pause time is not collector CPU time. |
| A3 scheduling and affinity | Done on Linux: 50 single-CPU pairs and 500 whole-core pairs, both clients, process-wide context switches and thread snapshots. getrusage process totals correct the checklist's assumption about `/proc/self/status`. Wakeups are not equated to switches. Windows unavailable counters remain null. |
| A4 asynchronous work | Done with bounded equivalence. Measured commands, reports, fills, accepted/rejected orders and cancellations reconcile; Table 5 now includes medians of within-pair differences. Deterministic steps and paced milliseconds are distinguished. |
| Timer, buffers and baselines | Done. Aligned command timing, preallocated samples without growth/drops, five timing-disabled sessions per language and configuration. The baseline contrasts are descriptive, not isolated instrumentation costs. |
| Frequency and provenance | Done. Linux frequency/policy snapshots retained; performance governor was not forced. Simulator/source/build provenance and local measured-source tags retained. |
| Correctness and B0 | Done. Deterministic trace unchanged; historical B0 retained. Corrected single-CPU results are a sensitivity, not an exact reproduction of B0 instrumentation. |
| Second machine | Done. Native Windows preparation, pilot and 500-pair full campaign audited. Interruption and update-overlap sensitivities retain primary interval zero-inclusion conclusions; unknown confounding remains. |

## Manuscript requirements

The current article is `output/windows-review-2026-11-28/AssumptionZero-revised-Linux-Windows.docx`.

| Original item | Status and location |
| --- | --- |
| B1 neutral title | Done; baseline title. |
| B2 one research question, short future work | Done; introduction and section 9. Old unperformed-experiments table removed; the new Table 5 is measured work. |
| B3 application-latency explanation | Done as a source-supported hypothesis in section 5.1, with paths and measured-revision line references. No invented fixed lookup count or causal CPU attribution. Windows median reversal is explicit. |
| B4 implementation comparison | Done; Table 1 covers scheduling, NODELAY, receive copies, JSON, SBE, maps and release/LTO configuration. |
| B5 all percentiles | Done; P50/P90/P99/P99.9 for all four restored latency metrics, Tables 3a–4b and Figures 2–3. |
| B6 statistics | Done for paired HL, percentile block intervals, rationale, sensitivity and frequentist interpretation. **Practical application threshold remains deferred**; section 4.6 explicitly makes no production-importance claim. A retrospective threshold must not be called prespecified. |
| B7 warmup blocks | Available-data analysis done; Figure 4 uses 25,000-frame blocks in both clients. **The first 50,000 samples were not saved**, so completed warmup remains unproven. |
| B8 AI translation validity | Done; sections 3.3 and 7. |
| B9 repetition | Revised attribution discussion; detailed limitations are in section 7 and the conclusion. |
| B10 abstract | Done; median distinctions and restored command metric. Further shortened to at most 250 words during this audit. |
| B11 counts and contribution | Done; corrected validation counts, per-session versus measured-window decisions, and C1 framed as a reproducible protocol. |
| C AI declaration | Done before References. It truthfully includes AI-assisted analysis code and figures; the supplied proposed denial of this assistance was not copied. Multiple-author “we” retained. Author names and approval remain deferred; SPE policy compatibility is unresolved. |
| G figures | Done; setup, percentile curves, paired intervals, post-cutoff blocks and RSS distributions. Clustering is described without an unmeasured causal explanation. |
| G literature | 36 references; requested replacements/additions included, with corrected publication identity for the coffee paper and a separate DaCapo reference. Targeted primary-source checks retained; a full independent plagiarism or reference certification is not claimed. |
| G table and clock details | Done; separate medians/ranges, paired labels, JSON outside application timer, Linux monotonic and platform CPU counter sources. |
| G reproducibility | Local measured-source tags and source snapshots exist; **public tag verification, archive and DOI remain pending**. |
| D cosmetics | British spelling, acronym expansions, AssumptionZero definition, range dashes, dated campaigns, ratio-of-medians definition, obsolete caption/duplicate text removal, machine/provenance corrections, targeted bibliography metadata and focused keywords addressed. |

## Journal eligibility and data availability

The mandatory SPE Submission Topic and Scope Form was downloaded from the
journal's author guidelines on 28 November 2026. Section 4 limits AI assistance
to language editing and excludes it from software development, analysis and
scientific content. Our disclosed AI use goes beyond language editing.
The current project therefore does not meet that declaration as written.
Human checking or deleting the disclosure would not change its history.

Before submitting to SPE, obtain an explicit editorial decision on the actual
AI use, or choose a journal with a compatible policy. No exception or acceptance
has been obtained. Complete the mandatory form only with truthful answers and
actual author approval. The earlier audit did not identify this requirement;
this update corrects that omission. The scientific results have not changed.

The user does not wish to investigate Binance redistribution permission.
No Binance-contact task is assigned. The proposed deposit therefore excludes
the original AZR recording for now, while preserving it privately. This is a
proposed release choice, not a finding that redistribution is prohibited or
that using Testnet invalidates the research. Public access alone does not
establish a redistribution licence.

Without the original input, another researcher cannot exactly replay these
campaigns from the public deposit. Publish the shareable benchmark observations,
analysis, protocol, recorder tools and input hash, and state this limitation.
An editor must decide whether this meets the chosen journal's requirements;
SPE's exception is not automatic. Do not describe a decision not to investigate
as an established legal prohibition or a commercial proprietary restriction.
A newly captured or synthetic stream is not the original experimental input.

The official form is linked from the SPE author guidelines cited below. A local
copy and its checksum are retained in the audit's source-guidance directory;
this third-party form is not repackaged as our own work.

## Publication and author actions still required

1. Resolve remaining rights: a project licence for each repository,
   and redistribution terms for included third-party schema/generated code. Third-party notices and
   the SBE generator's Apache-2.0 text are now present. They do not license the
   project or Binance data. The separate legacy generated codec input provenance
   also needs checking before that set is redistributed.
2. Prepare and publish an approved public repository deposit. It must contain
   supporting benchmark results, analysis scripts, exact source revisions,
   environment/protocol details and checksums. The compact evidence ZIP alone
   omits the large raw measurements and replay input. Exact local candidates are
   listed in `output/review-checklist-2026-11-28/deposit-file-inventory.json`.
3. The proposed deposit excludes the original market recording for now, as
   explained above. State the omission accurately, provide recorder/export tools
   and its hash, and seek the editor's acceptance of this reproducibility limit.
   Restricted hosting also requires deposit rights. A synthetic alternative is
   not the input used for these results; a matching burst profile alone cannot
   establish equal trading work or reproduce the reported measurements.
4. Publish/verify both measured-source tags and the analysis revision on GitHub.
   Existing HTTPS push authentication failed. Do not move the measured tags to
   later documentation commits. Archive later notices beside the immutable code.
5. Reserve the dataset DOI in a Zenodo draft, then publish once rights and author
   metadata are settled. Insert the released version DOI in Data Availability and
   add a dataset reference; test anonymous download and checksum verification.
6. Complete title-page authors/order/affiliations/correspondence/ORCIDs as applicable,
   contributions, funding and conflict declarations. All authors must review the
   code, analysis, figures and text and approve submission. These were deferred,
   not waived, by the user.
7. Finalise the cover letter: disclose overlap with the 8 October 2026 technical
   report and repository text; accurately describe AI use. Only certify paragraph-
   by-paragraph author review after it happened. Check the journal's current
   upload fields, reference format and separate figure requirements. Resolve the
   AI-policy conflict and complete the mandatory Submission Topic and Scope Form
   before any SPE submission.

No new 500-pair campaign is required merely to finish these publication actions.
Stronger claims about additive serialisation/GC/scheduling CPU costs, completed
warmup, equal cross-host pacing or practical production importance require
additional evidence. They remain outside the claims of the revised baseline.

## Verified publication guidance

Checked 28 November 2026:

- [SPE author guidelines](https://onlinelibrary.wiley.com/page/journal/1097024x/homepage/forauthors.html): supporting data in an appropriate public repository is a publication condition; include a data availability statement, link and data citation. Legal/ethical exceptions are editor-dependent. Free-format initial submission does not remove author information or declaration requirements.
- [Zenodo upload guide](https://help.zenodo.org/docs/deposit/create-new-upload/): draft uploads can reserve a DOI; reserving does not publish the record.
- [Zenodo file guide](https://help.zenodo.org/docs/deposit/manage-files/): default maximum 100 files and 50 GB per record. The identified compressed campaign results fit within that size before adding other assets.
- [Zenodo policies](https://about.zenodo.org/policies/): depositors must hold appropriate rights, including for restricted deposits.
- [Binance terms pointer](https://github.com/binance/binance-spot-api-docs/blob/master/PROD-TERMS-OF-USE.md): links to product terms; no affirmative redistribution grant was established by this audit.

The capture endpoint in the historical C# source is
`wss://stream-sbe.testnet.binance.vision/stream?streams=`; the user's Testnet
description agrees with that configuration. The replay archive itself does not
store the capture endpoint. The [TestNet terms](https://www.binance.com/en/about-legal/terms-testnets)
linked by the developer documentation allow free access and describe testing and
engineering use, but incorporate Binance's general terms. Their data-usage
clauses grant rights to Binance over user submissions, not an explicit public
redistribution licence to us. This is an unresolved permission question, not a
finding that academic redistribution is prohibited. Testnet is not a live-market
sample; the paper should not imply otherwise.

No Zenodo deposit, DOI registration, external message or journal submission was
performed in this audit. Local publication candidates are not cleared uploads.
