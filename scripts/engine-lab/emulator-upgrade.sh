#!/usr/bin/env bash
# Only accept a clean, single-user, disposable GitHub-hosted emulator.
set -euo pipefail
pkg=work.itzme.ploom

fixture_device() {
  [[ ${GITHUB_ACTIONS:-} == true && ${PLOOM_RUNNER:-} == github-hosted ]]
  [[ ${GITHUB_REPOSITORY:-} == itzme-work/Ploom && ${ANDROID_SERIAL:-} =~ ^emulator-[0-9]+$ ]]
  [[ $(adb get-serialno) == "$ANDROID_SERIAL" ]]
  [[ $(adb shell getprop ro.kernel.qemu | tr -d '\r') == 1 ]]
  [[ $(adb shell getprop ro.build.version.sdk | tr -d '\r') == "${PLOOM_EXPECTED_API%%.*}" ]]
  [[ $(adb shell am get-current-user | tr -d '\r') == 0 ]]
}

require_empty_fixture() {
  fixture_device
  local packages
  packages=$(adb shell pm list packages -u | tr -d '\r')
  grep -Fxq package:android <<<"$packages"
  if grep -Fxq "package:$pkg" <<<"$packages" || grep -qv '^package:' <<<"$packages"; then
    echo 'Expected a clean emulator. Refusing to modify existing or unknown package state.' >&2
    return 1
  fi
}

fixture_cert() {
  # SDK 36 reports Signer #1, SDK 37 prefixes the signing scheme.
  local digest
  digest=$("$tools" verify --print-certs "$1" |
    sed -En 's/^(Signer #1|V[23](\.[01])? Signer:) certificate SHA-256 digest: //p' | sort -u)
  [[ "$digest" =~ ^[[:xdigit:]]{64}$ ]] || { echo "Missing or ambiguous APK signer" >&2; return 1; }
  printf '%s\n' "$digest"
}

verify_fixture() {
  fixture_device
  local installed digest
  installed=$(adb shell pm path "$pkg" | tr -d '\r')
  [[ "$installed" =~ ^package:/data/app/[-a-zA-Z0-9_.=/~]+/base\.apk$ ]]
  adb pull "${installed#package:}" "$tmp/installed.apk" >/dev/null
  digest=$(fixture_cert "$tmp/installed.apk")
  [[ "$digest" =~ ^[[:xdigit:]]{64}$ && "$digest" == "$(fixture_cert "$1")" ]] || { echo "Fixture signer mismatch" >&2; return 1; }
  cmp -s "$tmp/installed.apk" "$1"
}

prepare_fixture() {
  ANDROID_SERIAL=$(adb get-serialno)
  export ANDROID_SERIAL
  require_empty_fixture
  tools=$(find "$ANDROID_HOME/build-tools" -name apksigner | sort -V | tail -1)
  umask 077
  tmp=$(mktemp -d)
  if declare -F report_failure >/dev/null; then
    trap 'rc=$?; report_failure "$rc" || true; rm -rf -- "$tmp"; exit "$rc"' EXIT
  else
    trap 'rm -rf -- "$tmp"' EXIT
  fi
  fixture=packages/Ploom-vpn-emulator.apk
  if [[ $PLOOM_EXPECTED_API == 35 && -s packages/previous.apk ]]; then
    upgrade_fixture
    fixture="$tmp/Ploom-vpn-emulator.apk"
  else
    adb install -R "$fixture" | grep -F Success
  fi
}

upgrade_fixture() {
  export FIXTURE_PASS=$(openssl rand -hex 20)
  keytool -genkeypair -keystore "$tmp/debug.p12" -alias fixture -keyalg RSA -keysize 2048 -validity 2 -dname CN=Fixture -storepass:env FIXTURE_PASS >/dev/null
  for apk in previous Ploom-vpn-emulator; do
    "$tools" verify "packages/$apk.apk"
    "$tools" sign --ks "$tmp/debug.p12" --ks-pass env:FIXTURE_PASS --out "$tmp/$apk.apk" "packages/$apk.apk"
    "$tools" verify "$tmp/$apk.apk"
  done
  unset FIXTURE_PASS
  require_empty_fixture
  adb install -R "$tmp/previous.apk" | grep -F Success
  verify_fixture "$tmp/previous.apk"
  timeout 110 node apps/client/e2e/android-library.mjs create
  uid_before=$(adb shell pm list packages -U "$pkg")
  [[ "$uid_before" == *uid:* ]]
  if result=$(adb install -r packages/Ploom-vpn-emulator.apk 2>&1); then
    echo "Unexpected acceptance of mismatched certificate" >&2
    exit 1
  fi
  grep -q INSTALL_FAILED_UPDATE_INCOMPATIBLE <<<"$result"
  adb install -r "$tmp/Ploom-vpn-emulator.apk" | grep -F Success
  [[ "$(adb shell pm list packages -U "$pkg")" == "$uid_before" ]]
  verify_fixture "$tmp/Ploom-vpn-emulator.apk"
  timeout 110 node apps/client/e2e/android-library.mjs verify
  echo 'Android upgrade verified: certificate rejection, UID, preferences, library and selection'
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  [[ $PLOOM_EXPECTED_API == 35 && -s packages/previous.apk ]]
  prepare_fixture
fi
