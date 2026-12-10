#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
MODE=${1:-plan}
if [[ "$MODE" == prepare ]]; then exec python3 scripts/prepare-aot.py; fi
if [[ "$MODE" == plan ]]; then
  cat <<'EOF'
AOT campaign (nothing starts in plan mode)
  prepare      Build and freeze a new kit; no measurements.
  pilot        4 blocks x 5 variants; about 50-60 minutes with validation/export.
  full         250 blocks x 5 variants; 46h53m replay alone, roughly 2 days overall.
  resume PATH  Resume an interrupted campaign, preserving partial attempts.
  status PATH  Show saved progress.
  analyze PATH Summarize complete blocks.
Variants: JIT default, JIT zero spin, AOT default, AOT zero spin, Rust.
Both C# builds share source-generated JSON; GC event listeners are off.
Keep AC connected and avoid other heavy work. Sleep is inhibited while running.
EOF
  exit 0
fi
if [[ "$MODE" == status ]]; then exec python3 -m json.tool "${2:?Campaign path required}/status.json"; fi
if [[ "$MODE" == analyze ]]; then exec python3 scripts/analyze-aot.py "${2:?Campaign path required}"; fi
if [[ "$MODE" == resume ]]; then
  OUT=$(realpath "${2:?Campaign path required}")
  KIT=$(python3 -c 'import json,sys;from pathlib import Path;p=json.load(open(sys.argv[1]));print(Path(p["paths"]["aot"]).parent.parent)' "$OUT/plan.json")
  BLOCKS=$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1]))["blocks"]))' "$OUT/plan.json")
  EXTRA=(--resume)
else
  KIT=$(cat benchmark-results/aot-latest-kit.txt)
  case "$MODE" in pilot) BLOCKS=4;; full) BLOCKS=250;; *) echo 'Unknown mode; use plan.' >&2; exit 2;; esac
  OUT="$ROOT/benchmark-results/aot-$MODE-$(date -u +%Y%m%dT%H%M%SZ)"
  EXTRA=()
fi
exec systemd-inhibit --what=sleep:idle --mode=block --why='AssumptionZero AOT benchmark' \
  python3 "$KIT/scripts/aot-campaign.py" --kit "$KIT" --out "$OUT" --blocks "$BLOCKS" \
  --jit "$KIT/jit/AssumptionZero.NativeBench" --aot "$KIT/aot/AssumptionZero.NativeBench" \
  --simulator "$KIT/simulator/AssumptionZero.Simulator.dll" --rust "$KIT/rust/assumption-zero" \
  --rust-root "$KIT/rust" --recording "$KIT/original-recording.azr" --dotnet "$KIT/runtime/dotnet" "${EXTRA[@]}"
