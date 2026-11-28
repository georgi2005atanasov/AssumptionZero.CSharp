#!/usr/bin/env bash
# Publish existing reviewed commits and immutable measurement tags. Never force.
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
csharp_root="$(cd -- "$script_dir/.." && pwd)"
rust_root="${RUST_ROOT:-$HOME/CLionProjects/assumption-zero}"
branch="codex/review-measurements"
tag="review-measurements-2026-11-24-v1"

for repo in "$csharp_root" "$rust_root"; do
  git -C "$repo" rev-parse --verify "refs/heads/$branch" >/dev/null
  git -C "$repo" rev-parse --verify "refs/tags/$tag" >/dev/null
done

for repo in "$csharp_root" "$rust_root"; do
  printf 'Publishing %s\n' "$repo"
  git -C "$repo" push --atomic origin "refs/heads/$branch:refs/heads/$branch" "refs/tags/$tag:refs/tags/$tag"
  local_commit="$(git -C "$repo" rev-parse "refs/heads/$branch")"
  remote_commit="$(git -C "$repo" ls-remote origin "refs/heads/$branch" | cut -f1)"
  test "$local_commit" = "$remote_commit"
  local_tag="$(git -C "$repo" rev-parse "refs/tags/$tag")"
  remote_tag="$(git -C "$repo" ls-remote origin "refs/tags/$tag" | cut -f1)"
  test "$local_tag" = "$remote_tag"
  printf 'Verified branch and measurement tag on origin.\n'
done
