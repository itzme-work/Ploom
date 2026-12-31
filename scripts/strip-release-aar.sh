#!/usr/bin/env bash
# Only the release AAR. Leave embedded resources, dynamic symbols and JNI intact.
set -euo pipefail
aar=$(realpath "${1:?libbox.aar}")
bin="${ANDROID_NDK_HOME:?}/toolchains/llvm/prebuilt/linux-x86_64/bin"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
lib=jni/arm64-v8a/libbox.so
unzip -q "$aar" "$lib"
"$bin/llvm-nm" -D "$lib" > before
test -s before
"$bin/llvm-strip" --strip-debug "$lib"
"$bin/llvm-nm" -D "$lib" > after
cmp before after
zip -q "$aar" "$lib"
unzip -p "$aar" "$lib" | cmp "$lib" -
