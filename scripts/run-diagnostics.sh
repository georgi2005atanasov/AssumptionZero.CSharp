#!/usr/bin/env bash
set -euo pipefail
AZ_DIAGNOSTIC_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
  cat <<'HELP'
Usage: bash scripts/run-diagnostics.sh [options]
  (no arguments)      Full Linux diagnostic campaign: about 44 hours paced time plus checks.
  --mode diagnostics  Spin, work classes and profiles only: about 6 hours plus checks.
  --mode smoke        Short setup verification; results are not research measurements.
  --resume DIRECTORY  Resume the saved schedule; partial stages restart in a fresh folder.
  --dry-run           Display the schedule without recording.
  --without-perf      Explicitly omit native profiles; evidence remains incomplete.
  prepare             Build and freeze a new kit after code changes.
  check               Verify the prepared kit and prerequisites.
  pack --out DIR      Recreate the return ZIP for an existing result directory.

Use mains power and close competing workloads. The launcher blocks idle/suspend
while running. Native profiling may ask for your Linux password at the start;
only perf is elevated, and no global kernel or power settings are changed.
HELP
  exit 0
fi
AZ_DIAGNOSTIC_ARGS=("$@")
if [[ "${1:-}" != prepare && "${1:-}" != check && "${1:-}" != pack && "${1:-}" != run ]]; then
  AZ_DIAGNOSTIC_ARGS=(run "$@")
fi
case " ${AZ_DIAGNOSTIC_ARGS[*]} " in
  *' --dry-run '*) exec python3 "$AZ_DIAGNOSTIC_ROOT/scripts/diagnostic-campaign.py" "${AZ_DIAGNOSTIC_ARGS[@]}";;
esac
if [[ "${AZ_DIAGNOSTIC_ARGS[0]}" == run ]]; then
  exec systemd-inhibit --what=idle:sleep --mode=block --who=AssumptionZero \
    --why='Recording Linux diagnostic experiments' \
    python3 "$AZ_DIAGNOSTIC_ROOT/scripts/diagnostic-campaign.py" "${AZ_DIAGNOSTIC_ARGS[@]}"
fi
exec python3 "$AZ_DIAGNOSTIC_ROOT/scripts/diagnostic-campaign.py" "${AZ_DIAGNOSTIC_ARGS[@]}"
