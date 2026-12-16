$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$output = Join-Path $PSScriptRoot '..\..\backend\var\codex-build'
[void][IO.Directory]::CreateDirectory($output)
$flags = '/nologo', '/codepage:65001', '/optimize+', '/warnaserror+', '/r:System.Security.dll', '/r:System.Web.Extensions.dll'
$source = 'Program.cs', 'Activation.cs', 'Install.cs' | ForEach-Object { Join-Path $PSScriptRoot $_ }
$app = Join-Path $output 'PhaseCodex.exe'
$tests = Join-Path $output 'Tests.exe'
& $compiler @flags /target:winexe "/out:$app" @source
if ($LASTEXITCODE) { throw 'Build failed' }
& $compiler @flags /target:exe /main:PhaseCodex.Tests "/out:$tests" @source (Join-Path $PSScriptRoot 'Tests.cs')
if ($LASTEXITCODE) { throw 'Test build failed' }
& $tests
if ($LASTEXITCODE) { throw 'Tests failed' }
Write-Output (Resolve-Path -LiteralPath $app).Path
