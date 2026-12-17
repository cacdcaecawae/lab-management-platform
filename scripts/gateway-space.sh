#!/usr/bin/env bash
# Run on the Linux host containing the ledger. For separate hosts pipe --sample into --receive on Phase.
set -euo pipefail
export LC_ALL=C

fail() { echo "$1" >&2; exit 1; }
sample() {
    [[ -f "$1" ]] || fail "Missing Magpie ledger file"
    local bytes blocks available total blocksize
    bytes=$(stat -Lc %s -- "$1") || exit 1
    blocks=$(stat -f -c '%a %b %S' -- "$1") || exit 1
    read -r available total blocksize <<< "$blocks"
    echo "$(date -u +%s) $bytes $((available * blocksize)) $((total * blocksize))"
}

case "${1:-}" in
    --sample) [[ $# == 2 ]] || fail "Expected --sample LEDGER"; sample "$2"; exit ;;
    --receive)
        [[ $# == 1 ]] || fail "Unexpected options"
        IFS= read -r -n 80 line || fail "No sample"
        if IFS= read -r -n 1 extra; then fail "Expected a single sample"; fi
        ;;
    *) [[ $# == 1 ]] || fail "Usage: bash scripts/gateway-space.sh LEDGER"
       line=$(sample "$1") ;;
esac

[[ "$line" =~ ^[1-9][0-9]{9}(\ (0|[1-9][0-9]{0,15})){3}$ ]] || fail "Invalid sample"
read -r stamp ledger free capacity <<< "$line"
now=$(date -u +%s)
(( stamp >= now - 300 && stamp <= now + 300 && capacity > 0 && capacity < 9007199254740992 && free <= capacity && ledger <= capacity )) || fail "Check clock and disk sizes"
dir=$(dirname "$0")/../run/codex
file=$dir/gateway-space
[[ ! -L $file && ( ! -e $file || -f $file ) ]] || fail "Invalid sample file"
[[ $1 == --receive || ! $1 -ef $file ]] || fail "Ledger cannot be the sample file"
tmp=$(mktemp "$dir/.gateway-space.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
# Keep one reading per UTC day. A replacement never exposes a partial file to the web process.
if [[ -f $file ]]; then
    awk -v today="$((stamp / 86400))" 'int($1/86400)<today && int($1/86400)>=today-7' "$file" | tail -n 7 > "$tmp"
fi
echo "$line" >> "$tmp"
chmod 644 "$tmp"
mv -T -- "$tmp" "$file"
