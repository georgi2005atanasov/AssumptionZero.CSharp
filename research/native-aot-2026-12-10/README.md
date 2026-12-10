# Native AOT campaign: data and extended manuscript

This package accompanies the completed 7–9 December 2026 experiment: 250
five-variant blocks, 1,250 timed runs and six deterministic checks over 47.53
hours. The extended Word manuscript retains the original study and adds the
Native AOT methods, results, discussion and Appendix E (45 rendered pages).

## Files

- `publication-analysis.json`: group summaries and paired differences, including
  exploratory pointwise bootstrap intervals and order/time sensitivity checks.
- `run-summary.csv`: one row per timed run; latency columns use microseconds.
- `audit.json` and `stage-audit.jsonl`: original complete raw-data audit results.
- `response-window-sensitivity.json`: bounds for the 61 excluded first responses.
- `aot-resources.png`: CPU and resident-memory figure.
- `AssumptionZero-extended-NativeAOT.docx`: the full-length manuscript.
- `document-counts.json` and `final-qa.json`: content-preservation and layout checks.
- `requirements.txt`: versions used with Python 3.12.14 for the analysis.
- `SHA256SUMS.json`: SHA-256 digests of the other files in this directory.

## Reproduction and interpretation

The raw campaign and frozen kit are being uploaded to the unpublished Zenodo
draft https://zenodo.org/uploads/24625782; the GitHub
repository contains code and derived results. See [the protocol](../../docs/native-aot.md)
for commands, measurement boundaries and limitations. The source campaign is
`aot-full-20261207T214732Z`; its root manifest has SHA-256
`1d095a70b5bcfc98b4476eb50cd334cee66a4fa216cd259af7e7649b48dbc4d4`.
The frozen kit is `aot-kit-20261206T111718Z-b613`; its manifest has SHA-256
`82f232de7298a85adf89c3a87cb3f149c58fb0368198d690d85fdcbab79369da`.
Measured source snapshots include the original uncommitted AOT work; a later
publication commit does not replace those immutable snapshots.

AOT lowers default-spin CPU by 23.2%, but uses 1.8% more CPU at zero spin.
RSS falls by about 36.7% in either setting, while frame P99 increases. These
percentages compare group medians, distinct from paired median estimates.
The earlier AC-interrupted attempt is described separately and never pooled.

The original market replay input remains omitted from the public archive;
saved observations can be reanalysed, but exact replay needs that private input.
Internal absolute paths in immutable evidence describe the originating machine.
The manuscript records archival status at the time it was written; the eventual
Zenodo record supplies the public release metadata and citation.

Original software and scripts are covered by the repository MIT licence.
Dataset, figure and manuscript reuse terms are specified separately in the
Zenodo release metadata; third-party terms remain separate.
