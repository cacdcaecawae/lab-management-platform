#!/bin/sh
# Connects Codex or Claude Code on this computer to Phase: <address> <connect code> <codex|claude>.
# The key is never printed: what is printed here ends up in the conversation with the AI.

stop() { echo "没有接入：$1"; exit 1; }

# A function, so that nothing runs before the whole file has arrived through the pipe.
main() {
  site=$1 code=$2 client=$3
  umask 077

  # First whatever can fail without using up the code.
  case $client in
    codex)
      folder=${CODEX_HOME:-$HOME/.codex}
      [ -d "$folder" ] || stop "没有找到 Codex 的配置文件夹 $folder"
      config=$folder/config.toml new=$folder/config.toml.phase
      trap 'rm -f "$new"' EXIT
      # In a subshell: dash would end here without a word.
      ( : > "$new" && : >> "$config" ) 2>/dev/null || stop "写不了 $config" ;;
    claude) command -v claude >/dev/null || stop "没有找到 claude 命令" ;;
    *) stop "命令最后要填 codex 或 claude" ;;
  esac

  # WSL has the name of its Windows but a configuration of its own.
  # The name goes through a pipe: Git Bash's curl would send a Chinese argument as GBK.
  answer=$(printf %s "${COMPUTERNAME:-$(uname -n)${WSL_DISTRO_NAME:+ ($WSL_DISTRO_NAME)}}" | curl -sS -w '%{http_code}' --data-urlencode "code=$code" \
    --data-urlencode "client=$client" --data-urlencode computer@- "$site/api/agent/connect/") || stop "连不上 $site"
  key=$(printf %s "$answer" | sed -n 1p)
  name=$(printf %s "$answer" | sed -n 2p)
  [ "$(printf %s "$answer" | tail -n 1)" = 200 ] || stop "$key"

  if [ "$client" = codex ]; then
    # Replaced, never added a second time: Codex reads nothing from a file with the same table twice.
    chmod 600 "$config"
    PHASE_KEY=$key awk -v url="$site/api/mcp/" '
      /^[ \t]*\[/ { own = /^[ \t]*\[mcp_servers\.phase(\.http_headers)?\]/ }
      !own
      END { printf "\n[mcp_servers.phase]\nurl = \"%s\"\nhttp_headers = { Authorization = \"Bearer %s\" }\n", url, ENVIRON["PHASE_KEY"] }
    ' "$config" > "$new" && cat "$new" > "$config" || stop "写不了 $config"
  else
    claude mcp remove --scope user phase </dev/null >/dev/null 2>&1
    claude mcp add --scope user --transport http phase "$site/api/mcp/" --header "Authorization: Bearer $key" </dev/null >/dev/null \
      || stop "claude mcp add 没有成功"
  fi

  # The first call that gets through turns the ten-minute key into a lasting one.
  printf 'header = "Authorization: Bearer %s"\n' "$key" | curl -fsS -K - -H 'Content-Type: application/json' \
    --data '{"jsonrpc":"2.0","id":1,"method":"ping"}' "$site/api/mcp/" >/dev/null || stop "配置已写好，但连不上 $site"
  echo "已接入：$name"
}

main "${1:-}" "${2:-}" "${3:-}"
