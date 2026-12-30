#!/bin/bash
# Release tag runner only. Never import a certificate or submit a build on a developer's Mac.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted &&
   ${GITHUB_EVENT_NAME:-} == push && ${GITHUB_REF:-} == refs/tags/v* ]] || exit 1
: "${MAC_CERTIFICATE:?}" "${MAC_CERTIFICATE_PASSWORD:?}" "${MAC_SIGN_IDENTITY:?}"
: "${MAC_NOTARY_KEY:?}" "${MAC_NOTARY_ID:?}" "${MAC_NOTARY_ISSUER:?}"
umask 077
work=$(mktemp -d "$RUNNER_TEMP/phase-sign.XXXXXX")
chain="$work/build.keychain-db"
cleanup() {
    security delete-keychain "$chain" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT
password=$(openssl rand -hex 32)
printf '%s' "$MAC_CERTIFICATE" | base64 -D > "$work/certificate.p12"
printf '%s' "$MAC_NOTARY_KEY" | base64 -D > "$work/key.p8"
security create-keychain -p "$password" "$chain"
security unlock-keychain -p "$password" "$chain"
security import "$work/certificate.p12" -k "$chain" -P "$MAC_CERTIFICATE_PASSWORD" -T /usr/bin/codesign
security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$chain" >/dev/null
file=backend/var/codex-build/mac/PhaseCodex.zip
ditto -x -k "$file" "$work"
app="$work/PhaseCodex.app"
codesign --keychain "$chain" --force --timestamp --options runtime --sign "$MAC_SIGN_IDENTITY" "$app"
codesign --verify --strict "$app"
ditto -c -k --keepParent "$app" "$work/submit.zip"
xcrun notarytool submit "$work/submit.zip" --wait --key "$work/key.p8" \
    --key-id "$MAC_NOTARY_ID" --issuer "$MAC_NOTARY_ISSUER"
xcrun stapler staple "$app"
xcrun stapler validate "$app"
spctl --assess --type execute "$app"
ditto -c -k --keepParent "$app" "$work/signed.zip"
mv "$work/signed.zip" "$file"
