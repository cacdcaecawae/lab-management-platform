$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
$output = Join-Path $PSScriptRoot '..\..\backend\var\codex-build'
[void][IO.Directory]::CreateDirectory($output)
$deps = [IO.Directory]::CreateDirectory((Join-Path $output 'deps')).FullName
function Get-VerifiedBuildFile($name, $uri, $sha256) {
    $file = Join-Path $deps $name
    if (-not (Test-Path -LiteralPath $file)) {
        $tls = [Net.ServicePointManager]::SecurityProtocol
        try {
            if ($tls -ne [Net.SecurityProtocolType]::SystemDefault) {
                [Net.ServicePointManager]::SecurityProtocol = $tls -bor [Net.SecurityProtocolType]::Tls12
            }
            Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $file -TimeoutSec 45
        } finally {
            [Net.ServicePointManager]::SecurityProtocol = $tls
        }
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $sha256) {
        throw "Unexpected hash for $name. Check the cached file in $deps."
    }
    return $file
}
$package = Get-VerifiedBuildFile 'tomlyn.0.20.0.nupkg' 'https://api.nuget.org/v3-flatcontainer/tomlyn/0.20.0/tomlyn.0.20.0.nupkg' '0461332816b199e1d082bf3493cc5b4c5ce90dc32fcbea14b1bdef429b504b91'
$license = Get-VerifiedBuildFile 'license.txt' 'https://raw.githubusercontent.com/xoofx/Tomlyn/0.20.0/license.txt' 'd5044cd5e1438c78e9ba08ddc78d2d15d97e27456c0ed1aa653713705e302897'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$toml = Join-Path $deps 'Tomlyn.dll'
$zip = [IO.Compression.ZipFile]::OpenRead($package)
try {
    [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry('lib/netstandard2.0/Tomlyn.dll'), $toml, $true)
} finally { $zip.Dispose() }
$flags = '/nologo', '/codepage:65001', '/optimize+', '/warnaserror+', '/r:System.Security.dll', '/r:System.Web.Extensions.dll'
$flags += '/r:System.Xaml.dll'
foreach ($assembly in 'WindowsBase', 'PresentationCore', 'PresentationFramework') {
    $flags += "/r:$framework\WPF\$assembly.dll"
}
$flags += "/win32icon:$PSScriptRoot\Phase-Codex.ico", "/resource:$PSScriptRoot\Assistant.xaml,Assistant.xaml"
$flags += "/resource:$toml,Tomlyn.dll", "/resource:$license,Tomlyn.License"
$bridge = Join-Path $PSScriptRoot 'phase-handoff.mjs'
$flags += "/resource:$bridge,phase-handoff.mjs"
$source = 'Program.cs', 'Desktop.cs', 'Install.cs', 'Bridge.cs', 'RemoteTab.cs' | ForEach-Object { Join-Path $PSScriptRoot $_ }
$app = Join-Path $output 'PhaseCodex.exe'
$tests = Join-Path $output 'Tests.exe'
& $compiler @flags /target:winexe "/out:$app" @source
if ($LASTEXITCODE) { throw 'Build failed' }
& $compiler @flags /target:exe /main:PhaseCodex.Tests "/out:$tests" @source (Join-Path $PSScriptRoot 'Tests.cs')
if ($LASTEXITCODE) { throw 'Test build failed' }
& $tests
if ($LASTEXITCODE) { throw 'Tests failed' }
Write-Output (Resolve-Path -LiteralPath $app).Path
