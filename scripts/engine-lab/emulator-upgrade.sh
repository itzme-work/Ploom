#!/usr/bin/env bash
# Disposable CI emulator only. No production certificates or user libraries.
set -euo pipefail
[[ "$PLOOM_EXPECTED_API" == 35 && "$(adb shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
pkg=work.itzme.ploom
tools=$(find "$ANDROID_HOME/build-tools" -name apksigner | sort -V | tail -1)
umask 077
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export FIXTURE_PASS=$(openssl rand -hex 20)
keytool -genkeypair -keystore "$tmp/debug.p12" -alias fixture -keyalg RSA -keysize 2048 -validity 2 -dname CN=Fixture -storepass:env FIXTURE_PASS >/dev/null
for apk in previous Ploom-vpn-emulator; do
  "$tools" verify "packages/$apk.apk"
  "$tools" sign --ks "$tmp/debug.p12" --ks-pass env:FIXTURE_PASS --out "$tmp/$apk.apk" "packages/$apk.apk"
  "$tools" verify "$tmp/$apk.apk"
done
unset FIXTURE_PASS
# Remove only the preceding synthetic VPN fixture, before starting the upgrade pair.
packages=$(adb shell pm list packages "$pkg" | tr -d '\r')
if grep -Fxq "package:$pkg" <<< "$packages"; then
  adb uninstall "$pkg" | grep -Fx Success
elif grep -qv '^package:' <<< "$packages" && [[ -n "$packages" ]]; then
  echo 'Cannot determine installed packages' >&2
  exit 1
fi
adb install "$tmp/previous.apk" | grep -F Success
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
timeout 110 node apps/client/e2e/android-library.mjs verify
echo 'Android upgrade verified: certificate rejection, UID, preferences, library and selection'
