#!/usr/bin/env bash
set -eu
# Use the event endpoints, never just the final commit of a multi-commit push.
case "$GITHUB_EVENT_NAME" in
  push) base=$BEFORE; head=$GITHUB_SHA ;;
  pull_request)
    head=$PR_HEAD
    base=$(git merge-base "$PR_BASE" "$head") || { echo full=true; exit; } ;;
  *) echo full=true; exit ;;
esac
# "full" governs Android API coverage only. Windows reuse is decided separately
# against the candidate build SHA by reuse-vpn-checks.py.
src=apps/client/src-tauri/src
if git rev-parse --verify --quiet "$base^{commit}" >/dev/null &&
   git diff --quiet "$base" "$head" -- apps/client/android "$src" apps/client/src-tauri/build.rs apps/client/src/connection scripts/engine-lab scripts/libbox scripts/android-smoke.sh \
     ":(exclude)$src/windows.rs" ":(exclude)$src/proxy_windows.rs" ":(exclude)$src/system_proxy.rs" ":(exclude)$src/tray.rs" ":(exclude)$src/lib.rs" \
     ':(exclude)scripts/engine-lab/android-installed.sh' ':(exclude)scripts/engine-lab/emulator-upgrade.sh' &&
   git diff --quiet -I '^[[:space:]]*proxy_windows::[a-z_]+,$' "$base" "$head" -- "$src/lib.rs"; then
  echo full=false
else
  echo full=true
fi
