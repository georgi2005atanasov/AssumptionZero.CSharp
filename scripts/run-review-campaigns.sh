#!/usr/bin/env bash
# Full Linux review campaign: CPU 2 (50 pairs), then CPUs 2,3 (500 pairs).
set -euo pipefail
AZ_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
AZ_RUST="${RUST_ROOT:-$HOME/CLionProjects/assumption-zero}"
AZ_RECORDING="${RECORDING_FILE:-$AZ_ROOT/output/performance-fix-2026-11-22/original-recording.azr}"
AZ_PHASE=all
AZ_OUT="$AZ_ROOT/benchmark-results/review-$(date -u +%Y%m%dT%H%M%SZ)-$$"
AZ_DRY_RUN=false
while (($#)); do
    case "$1" in
        --phase|--out|--rust-root|--recording-file)
            if (($# < 2)); then printf 'Missing value for %s\n' "$1" >&2; exit 2; fi
            case "$1" in
                --phase) AZ_PHASE="$2";;
                --out) AZ_OUT="$2";;
                --rust-root) AZ_RUST="$2";;
                --recording-file) AZ_RECORDING="$2";;
            esac
            shift 2;;
        --dry-run) AZ_DRY_RUN=true; shift;;
        --help|-h)
            printf '%s\n' 'Usage: bash scripts/run-review-campaigns.sh [--phase all|single|whole] [--out DIR] [--rust-root DIR] [--recording-file FILE] [--dry-run]' \
              'Defaults: 500,000 frames, 50,000 warmup, 135 seconds per replay, five timing-disabled pairs per configuration.' \
              'all: about 42 hours plus checks/output; single: about 4 hours; whole: about 38 hours.' \
              'Run from any directory. No database is needed. Results are never overwritten.'
            exit 0;;
        *) printf 'Unknown option: %s\n' "$1" >&2; exit 2;;
    esac
done
case "$AZ_PHASE" in all|single|whole) ;; *) printf 'Invalid phase: %s\n' "$AZ_PHASE" >&2; exit 2;; esac
[[ "$(uname -s)" == Linux ]] || { printf 'This launcher requires Linux.\n' >&2; exit 2; }
for AZ_TOOL in python3 taskset flock; do command -v "$AZ_TOOL" >/dev/null || { printf 'Missing tool: %s\n' "$AZ_TOOL" >&2; exit 2; }; done
AZ_RUST="$(realpath -- "$AZ_RUST")"
AZ_RECORDING="$(realpath -- "$AZ_RECORDING")"
AZ_OUT="$(realpath -m -- "$AZ_OUT")"
[[ -f "$AZ_RUST/Cargo.toml" && -f "$AZ_RECORDING" ]] || { printf 'Rust project or replay archive is missing. Use --rust-root and --recording-file.\n' >&2; exit 2; }
[[ ! -e "$AZ_OUT" ]] || { printf 'Output already exists; choose a fresh --out directory: %s\n' "$AZ_OUT" >&2; exit 2; }
# Clear experiment overrides in this launcher only. Keep explicitly selected tool paths.
AZ_CLEARED_OVERRIDES=""
while IFS= read -r AZ_NAME; do
    case "${AZ_NAME^^}" in
        DOTNET_HOST_PATH|CARGO) continue;;
        DOTNET_*|COMPLUS_*|CARGO_PROFILE_*|APP_CPUS|SIMULATOR_CPUS|RUSTFLAGS|CARGO_ENCODED_RUSTFLAGS|RUSTC|RUSTC_WRAPPER|RUSTC_WORKSPACE_WRAPPER|CARGO_TARGET_DIR|CARGO_BUILD_TARGET)
            AZ_CLEARED_OVERRIDES+=" $AZ_NAME"
            unset "$AZ_NAME";;
    esac
done < <(compgen -e)
export AZ_CLEARED_OVERRIDES
export DOTNET_ROLL_FORWARD=LatestPatch
AZ_PROTOCOL=(python3 "$AZ_ROOT/scripts/review-protocol.py")
"${AZ_PROTOCOL[@]}" preflight --rust-root "$AZ_RUST" --recording-file "$AZ_RECORDING"
AZ_LAUNCHER=(python3 "$AZ_ROOT/scripts/closed-loop-benchmark.py")
AZ_COMMON=(--rust-root "$AZ_RUST" --recording-file "$AZ_RECORDING" --max-messages 500000 --target-duration-seconds 135 --baseline-repetitions 5 --simulator-cpus 0,4,6,8,10,12,14)
az_command() { printf ' '; printf '%q ' "$@"; printf '\n'; }
if "$AZ_DRY_RUN"; then
    az_command "${AZ_LAUNCHER[@]}" prepare --rust-root "$AZ_RUST"
    if [[ "$AZ_PHASE" != whole ]]; then az_command "${AZ_LAUNCHER[@]}" run "${AZ_COMMON[@]}" --repetitions 50 --app-cpus 2 --out "$AZ_OUT/single-cpu-50"; fi
    if [[ "$AZ_PHASE" != single ]]; then az_command "${AZ_LAUNCHER[@]}" run "${AZ_COMMON[@]}" --repetitions 500 --app-cpus 2,3 --out "$AZ_OUT/whole-core-500"; fi
    exit 0
fi
mkdir -p -- "$AZ_ROOT/benchmark-results" "$(dirname -- "$AZ_OUT")"
exec 9>"$AZ_ROOT/benchmark-results/review-campaign.lock"
flock -n 9 || { printf 'Another review campaign launcher is already running.\n' >&2; exit 2; }
mkdir -- "$AZ_OUT"
AZ_STAGE=preparation
az_finish() {
    AZ_EXIT=$?
    trap - EXIT
    printf '%s stage=%s exit=%s\n' "$(date -u +%FT%TZ)" "$AZ_STAGE" "$AZ_EXIT" >> "$AZ_OUT/status.txt"
    if ((AZ_EXIT)); then printf 'Stopped during %s (exit %s). Results retained in %s\n' "$AZ_STAGE" "$AZ_EXIT" "$AZ_OUT" >&2; fi
    exit "$AZ_EXIT"
}
trap az_finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
printf 'Results: %s\nKeep the machine on power and awake; avoid builds, source edits and competing workloads during recording.\n' "$AZ_OUT"
printf '%s stage=preparation\n' "$(date -u +%FT%TZ)" > "$AZ_OUT/status.txt"
"${AZ_PROTOCOL[@]}" preflight --rust-root "$AZ_RUST" --recording-file "$AZ_RECORDING" --out "$AZ_OUT"
"${AZ_LAUNCHER[@]}" prepare --rust-root "$AZ_RUST" 2>&1 | tee "$AZ_OUT/prepare.log"
az_run() {
    AZ_STAGE="$1"
    printf '%s stage=%s\n' "$(date -u +%FT%TZ)" "$AZ_STAGE" >> "$AZ_OUT/status.txt"
    "${AZ_LAUNCHER[@]}" run "${AZ_COMMON[@]}" --repetitions "$2" --app-cpus "$3" --out "$AZ_OUT/$1" 2>&1 | tee "$AZ_OUT/$1.log"
    AZ_PREVIOUS=()
    if [[ "$AZ_STAGE" == whole-core-500 && -f "$AZ_OUT/single-cpu-50/requirements-validation.json" ]]; then
        AZ_PREVIOUS=(--previous "$AZ_OUT/single-cpu-50")
    fi
    "${AZ_PROTOCOL[@]}" validate --out "$AZ_OUT/$1" --affinity "$3" "${AZ_PREVIOUS[@]}" 2>&1 | tee "$AZ_OUT/$1-validation.log"
    python3 "$AZ_ROOT/scripts/analyze-closed-loop.py" "$AZ_OUT/$1" 2>&1 | tee "$AZ_OUT/$1-analysis.log"
    # The underlying launcher archives raw results before analysis; preserve both summaries separately.
    tar -czf "$AZ_OUT/$1-analysis.tar.gz" -C "$AZ_OUT/$1" analysis.json analysis.md requirements-validation.json
}
if [[ "$AZ_PHASE" != whole ]]; then az_run single-cpu-50 50 2; fi
if [[ "$AZ_PHASE" != single ]]; then az_run whole-core-500 500 2,3; fi
AZ_STAGE=complete
printf 'Campaign complete. Results and analysis: %s\n' "$AZ_OUT"
