# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Stops what Start-Gateway.ps1 started, and nothing else.
.NOTES
    Exit: 0 stopped or nothing to stop, 1 when a program is still running, 2 refused (no data folder).
#>
[CmdletBinding()]
param([int]$TimeoutS = 40)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'lib\EngineHome.ps1')
try { $state = Get-LlmPath 'state\gateway.json' } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow; exit 2 }
if (-not (Test-Path -LiteralPath $state)) { Write-Host 'Nothing started by Start-Gateway.ps1.'; exit 0 }
$left = @()
foreach ($x in @(Get-Content -Raw -LiteralPath $state | ConvertFrom-Json | ForEach-Object { $_ })) {
    $p = Get-Process -Id $x.pid -ErrorAction SilentlyContinue
    # a process number can be reused by Windows: the start time proves that it is ours
    if (-not $p -or [Math]::Abs(($p.StartTime - [datetime]$x.startedAt).TotalSeconds) -gt 2) { continue }
    if ($x.name -ne 'front') { try { $null = Invoke-RestMethod "http://127.0.0.1:$($x.port)/shutdown" -Method Post -TimeoutSec 10 } catch { Write-Host "$($x.name) does not answer." } }
    else { & taskkill /PID $p.Id /T /F | Out-Null }
    if (-not $p.WaitForExit($TimeoutS * 1000)) { & taskkill /PID $p.Id /T /F | Out-Null; if (-not $p.WaitForExit(10000)) { $left += $x.name; continue } }
    Write-Host "$($x.name) stopped."
}
if ($left.Count) { Write-Host "Still running: $($left -join ', ')" -ForegroundColor Red; exit 1 }
Remove-Item -LiteralPath $state
exit 0
