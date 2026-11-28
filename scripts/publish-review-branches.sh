#!/usr/bin/env bash
# Fast-forward master and remove only an already-merged remote review branch.
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
csharp_root="$(cd -- "$script_dir/.." && pwd)"
rust_root="${RUST_ROOT:-$HOME/CLionProjects/assumption-zero}"
branch="master"
review_branch="codex/review-measurements"
tag="review-measurements-2026-11-24-v1"

for repo in "$csharp_root" "$rust_root"; do
  git -C "$repo" rev-parse --verify "refs/heads/$branch" >/dev/null
  git -C "$repo" rev-parse --verify "refs/tags/$tag" >/dev/null
done

for repo in "$csharp_root" "$rust_root"; do
  printf 'Publishing %s\n' "$repo"
  git -C "$repo" fetch --prune origin
  if ! git -C "$repo" merge-base --is-ancestor "refs/remotes/origin/$branch" "refs/heads/$branch"; then
    printf 'Remote master contains work not merged locally. Stopping.\n' >&2
    exit 1
  fi
  remote_review="$(git -C "$repo" ls-remote --heads origin "refs/heads/$review_branch" | cut -f1)"
  push_options=(--atomic)
  refspecs=("refs/heads/$branch:refs/heads/$branch" "refs/tags/$tag:refs/tags/$tag")
  if [[ -n "$remote_review" ]]; then
    if ! git -C "$repo" merge-base --is-ancestor "$remote_review" "refs/heads/$branch"; then
      printf 'Remote review branch contains work not merged into local master. Stopping.\n' >&2
      exit 1
    fi
    # The lease protects deletion against a concurrent update; master is not forced.
    push_options+=("--force-with-lease=refs/heads/$review_branch:$remote_review")
    refspecs+=(":refs/heads/$review_branch")
  fi
  git -C "$repo" push "${push_options[@]}" origin "${refspecs[@]}"
  local_commit="$(git -C "$repo" rev-parse "refs/heads/$branch")"
  remote_commit="$(git -C "$repo" ls-remote origin "refs/heads/$branch" | cut -f1)"
  test "$local_commit" = "$remote_commit"
  local_tag="$(git -C "$repo" rev-parse "refs/tags/$tag")"
  remote_tag="$(git -C "$repo" ls-remote origin "refs/tags/$tag" | cut -f1)"
  test "$local_tag" = "$remote_tag"
  test -z "$(git -C "$repo" ls-remote --heads origin "refs/heads/$review_branch")"
  printf 'Verified master and measurement tag; remote review branch is absent.\n'
done
