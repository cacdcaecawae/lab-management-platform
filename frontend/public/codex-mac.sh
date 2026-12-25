#!/bin/bash
# Phase「本地 Codex → Mac」: writes the Phase provider and the member's own key for ChatGPT's Codex, then opens ChatGPT.
# Run it again after changing the key. Usage: curl -fsSL https://<site>/codex-mac.sh | bash -s https://<site>
fail() { echo "没有保存：$1" >&2; exit 1; }

main() {
  set -eu
  local site=${1:-} dir=${CODEX_HOME:-$HOME/.codex} key='' file new
  file=$dir/config.toml
  [[ $site =~ ^https://[][A-Za-z0-9.:-]+$ ]] || fail '命令不完整，请回到网页重新复制。'
  # Codex reads the file when it starts, and ChatGPT may write it while open.
  if pgrep -f '(ChatGPT|Codex)\.app/Contents/MacOS/' >/dev/null; then fail 'ChatGPT 还开着，按 ⌘ Q 退出后重新运行。'; fi
  pkill -f '(ChatGPT|Codex)\.app/Contents/Resources/codex' || true
  # Only spellings the edit below understands. A second Phase table would stop Codex from starting.
  if [ -f "$file" ] && grep -Eq '^[[:space:]]*(model_providers[[:space:]]*=|(model_providers\.)?["'"'"']?phase["'"'"']?[[:space:]]*[.=])' "$file"; then
    fail "请先手动移除 $file 里原有的 phase 提供商。"
  fi
  printf 'Phase 密钥：'
  IFS= read -rs key </dev/tty || true
  echo
  key=${key//[[:space:]]/}
  [[ $key =~ ^[A-Za-z0-9_-]{43}$ ]] || fail '密钥不完整，请重新复制。'

  umask 077
  mkdir -p "$dir"
  touch "$file"
  new=$(mktemp "$dir/config.toml.XXXXXX")
  # The key goes through the environment: arguments are visible to other programs.
  SITE=$site KEY=$key awk '
    function phase() {
      print "name = \"Phase\""
      print "base_url = \"" ENVIRON["SITE"] "/codex/v1\""
      print "wire_api = \"responses\""
      print "experimental_bearer_token = \"" ENVIRON["KEY"] "\""
      print "http_headers = { \"x-openai-actor-authorization\" = \"local-image-extension\" }"
      print "supports_standalone_web_search = true"
    }
    BEGIN { print "model_provider = \"phase\"" }
    /^[ \t]*\[/ {
      table = $0
      gsub(/[ \t\r"\047]|#.*/, "", table)
      if (table == "[model_providers.phase]") { found = 1; print; phase(); next }
    }
    table == "" && /^[ \t]*"?model_provider"?[ \t]*=/ { next }
    table == "[model_providers.phase.http_headers]" { next }
    table == "[model_providers.phase]" && /^[ \t]*(name|base_url|wire_api|env_key|experimental_bearer_token|http_headers|supports_standalone_web_search)[ \t]*=/ { next }
    { print }
    END { if (!found) { print "\n[model_providers.phase]"; phase() } }
  ' "$file" >"$new"
  cp "$file" "$file.phase.bak"
  chmod 600 "$file.phase.bak"
  cat "$new" >"$file" # keeps a linked file linked
  chmod 600 "$file"
  rm -f "$new"
  echo '已保存，正在打开 ChatGPT。请新建对话使用 Phase。'
  open -a ChatGPT
}

main "$@" # last line, so a cut-off download does nothing
