# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Stops the measurement started by Optimize-Gateway.ps1 or Bench-Model.ps1, with its engine, and nothing else.
.DESCRIPTION
    What is already measured is kept: the same campaign of the optimizer continues where it stopped, a bench adds nothing to the history.
.NOTES
    Exit: 0 stopped or nothing to stop, 1 when the program is still running.
#>
[CmdletBinding()]
param([string]$StateFolder)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
if (-not $StateFolder) { try { $StateFolder = Get-LlmPath 'state' } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow; exit 2 } }
$m = Get-LlmMeasurement $StateFolder
if (-not $m) { Write-Host 'No measurement is running.'; exit 0 }
$p = Get-Process -Id $m.pid
$ErrorActionPreference = 'Continue'; & taskkill /PID $m.pid /T /F 2>&1 | Out-Null; $ErrorActionPreference = 'Stop'   # with its engine: /T takes the programs it started
if (-not $p.WaitForExit(20000)) { Write-Host "Still running: process $($m.pid)" -ForegroundColor Red; exit 1 }
$file = $m.file; $m.PSObject.Properties.Remove('file'); $m.state = 'stopped'; $m.updated = (Get-Date).ToString('s'); Write-LlmJson $file $m
Write-Host "Measurement of $($m.model) stopped."
exit 0
