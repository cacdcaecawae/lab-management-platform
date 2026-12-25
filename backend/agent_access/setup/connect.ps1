# Connects Codex or Claude Code on this computer to Phase: <address> <connect code> <codex|claude>.
# The key is never printed: what is printed here ends up in the conversation with the AI.
param([string]$site, [string]$code, [string]$client)

$utf8 = New-Object Text.UTF8Encoding $false
try { [Console]::OutputEncoding = $utf8 } catch { }

try {
    $ErrorActionPreference = 'Stop'

    # First whatever can fail without using up the code.
    if ($client -eq 'codex') {
        $folder = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
        if (-not (Test-Path -LiteralPath $folder -PathType Container)) { throw "没有找到 Codex 的配置文件夹 $folder" }
        $config = Join-Path $folder 'config.toml'
        foreach ($file in $config, "$config.phase") { [IO.File]::OpenWrite($file).Close() }
        Remove-Item -LiteralPath "$config.phase"
    } elseif ($client -eq 'claude') {
        # The program itself: a claude.ps1 may be blocked by the execution policy.
        $claude = Get-Command claude -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $claude) { throw '没有找到 claude 命令' }
    } else {
        throw '命令最后要填 codex 或 claude'
    }

    $form = @{ code = $code; client = $client; computer = [Environment]::MachineName }
    $key, $name = (Invoke-RestMethod "$site/api/agent/connect/" -Method Post -Body $form).Trim() -split "`n"

    if ($client -eq 'codex') {
        # Replaced, never added a second time: Codex reads nothing from a file with the same table twice.
        $own = $false
        $lines = [IO.File]::ReadAllLines($config) | Where-Object {
            if ($_ -match '^[ \t]*\[') { $own = $_ -match '^[ \t]*\[mcp_servers\.phase(\.http_headers)?\]' }
            -not $own
        }
        $lines = @($lines) + '' + '[mcp_servers.phase]' + "url = `"$site/api/mcp/`"" + "http_headers = { Authorization = `"Bearer $key`" }"
        [IO.File]::WriteAllLines("$config.phase", [string[]]$lines, $utf8)
        try { Copy-Item -LiteralPath "$config.phase" -Destination $config -Force } finally { Remove-Item -LiteralPath "$config.phase" }
    } else {
        $ErrorActionPreference = 'Continue'  # a program that writes to stderr would stop the script otherwise
        & $claude mcp remove --scope user phase *> $null
        & $claude mcp add --scope user --transport http phase "$site/api/mcp/" --header "Authorization: Bearer $key" *> $null
        if ($LASTEXITCODE) { throw 'claude mcp add 没有成功' }
        $ErrorActionPreference = 'Stop'
    }

    # The first call that gets through turns the ten-minute key into a lasting one.
    $null = Invoke-RestMethod "$site/api/mcp/" -Method Post -ContentType 'application/json' -Headers @{ Authorization = "Bearer $key" } `
        -Body '{"jsonrpc":"2.0","id":1,"method":"ping"}'
    "已接入：$name"
} catch {
    "没有接入：" + $(if ($_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }).Trim()
}
