param([int]$RootPid, [long]$StartTicks, [int]$Listener, [ValidateSet('check','stop')][string]$Action)
$ErrorActionPreference = 'Stop'
$root = Get-Process -Id $RootPid -ErrorAction SilentlyContinue
if (-not $root) {
    if ($Listener) { throw 'Process root no longer exists' }
    exit 0
}
if ($root.StartTime.ToUniversalTime().Ticks -ne $StartTicks) { throw 'PID has been reused' }
if ($Listener) {
    for ($i = 0; $i -lt 8 -and $Listener -ne $RootPid; $i++) {
        $child = Get-CimInstance Win32_Process -Filter "ProcessId = $Listener"
        if (-not $child -or $child.CreationDate -lt $root.StartTime) { throw 'Unrelated listener' }
        $Listener = $child.ParentProcessId
    }
    if ($Listener -ne $RootPid) { throw 'Unrelated listener' }
}
if ($Action -eq 'stop' -and -not $root.HasExited) {
    taskkill.exe /PID $RootPid /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Could not stop process tree' }
}
