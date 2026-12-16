param([int]$RootPid, [long]$StartTicks, [int]$Listener, [ValidateSet('check','stop','launch','spawn')][string]$Action)
$ErrorActionPreference = 'Stop'
if ($Action -eq 'spawn') {
    $file = $env:VERIFY_PID_FILE
    $program = (Get-Command -Name $env:VERIFY_PROGRAM -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    [IO.File]::WriteAllText($file, "starting" + [char]10)
    $process = Start-Process -FilePath $program -ArgumentList $env:VERIFY_ARGS -WorkingDirectory $env:VERIFY_WORKDIR -WindowStyle Hidden -PassThru
    $ticks = $process.StartTime.ToUniversalTime().Ticks
    [IO.File]::WriteAllText($file, "$($process.Id) $ticks" + [char]10)
    exit 0
}
if ($Action -eq 'launch') {
    $mutex = [Threading.Mutex]::new($false, 'Global\PhaseVerifyLabStartup')
    try { $acquired = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $acquired = $true }
    if (-not $acquired) { throw 'Another verification launch is already in progress' }
    try {
        if (-not (Get-CimInstance Win32_Process -Filter "ProcessId = $PID")) { throw 'Cannot verify processes' }
        [Console]::WriteLine('ready')
        [void][Console]::ReadLine() # The launch shell owns the other end of the pipe.
    } finally {
        $mutex.ReleaseMutex()
        $mutex.Dispose()
    }
    exit 0
}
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
