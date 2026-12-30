#!/bin/bash
# Build a local-only universal application. No profile, certificate, account or network service is used for signing.
set -euo pipefail
cd "$(dirname "$0")"
version=${1:-0.0.0}
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "需要 x.y.z 版本号" >&2; exit 1; }
out="$PWD/../../backend/var/codex-build/mac"
mkdir -p "$out"
work=$(mktemp -d "$out/build.XXXXXX")
trap 'rm -rf "$work"' EXIT
app="$work/PhaseCodex.app"
contents="$app/Contents"
resources="$contents/Resources"
mkdir -p "$contents/MacOS" "$resources" "$work/PhaseCodex.iconset"
cp Info.plist "$contents/"
for key in CFBundleShortVersionString CFBundleVersion; do plutil -replace "$key" -string "$version" "$contents/Info.plist"; done
cp ../phase-codex/phase-handoff.mjs ../../frontend/src/assets/phase-codex.svg "$resources/"

for arch in arm64 x86_64; do
    swift build -c release --arch "$arch" --product PhaseCodex --force-resolved-versions --jobs 2
    bin=$(swift build -c release --arch "$arch" --show-bin-path)
    cp "$bin/PhaseCodex" "$work/$arch"
done
lipo -create "$work/arm64" "$work/x86_64" -output "$contents/MacOS/PhaseCodex"
lipo "$contents/MacOS/PhaseCodex" -verify_arch arm64 x86_64
cp .build/checkouts/TOMLDecoder/LICENSE.md "$resources/TOMLDecoder-LICENSE.md"
cp ../../LICENSE "$resources/Phase-LICENSE.txt"

for size in 16 32 128 256 512; do
    filename="$work/PhaseCodex.iconset/icon_${size}x$size"
    sips -z "$size" "$size" ../../frontend/src/assets/phase-icon.png --out "$filename.png" >/dev/null
    double=$((size * 2))
    sips -z "$double" "$double" ../../frontend/src/assets/phase-icon.png --out "$filename@2x.png" >/dev/null
done
iconutil -c icns "$work/PhaseCodex.iconset" -o "$resources/PhaseCodex.icns"
# Build inputs can have owner-only permissions (for example, a SwiftPM checkout).
# Normalize the self-contained, public bundle before signing for use from /Applications.
chmod 0755 "$app" "$contents" "$contents/MacOS" "$contents/MacOS/PhaseCodex" "$resources"
chmod 0644 "$contents/Info.plist" "$resources/"*
codesign --force --sign - "$app"
codesign --verify --strict --all-architectures "$app"
ditto -c -k --keepParent "$app" "$work/PhaseCodex.zip"
size=$(stat -f %z "$work/PhaseCodex.zip")
(( size > 0 && size <= 16 * 1024 * 1024 )) || { echo "Mac 助手超出下载大小限制或文件为空" >&2; exit 1; }
mv "$work/PhaseCodex.zip" "$out/PhaseCodex.zip"
echo "$out/PhaseCodex.zip"
