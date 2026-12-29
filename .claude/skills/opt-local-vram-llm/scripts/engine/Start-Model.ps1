# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Starts an already optimised model, on the card of config\machine.json only.
.EXAMPLE
    .\Start-Model.ps1                          # lists the profiles
.EXAMPLE
    .\Start-Model.ps1 -Model muse-glimmer-1.5
.NOTES
    -Gpu names another card of config\machine.json ('otherGpus'), for example a1000. Without it: the first card. A model that does not fit is refused, never moved.
    A model started by these scripts is replaced. Ollama is never stopped.
    Reasoning is set per request: "reasoning_effort": "low" ... "xhigh".
#>
[CmdletBinding()]
param([string]$Model, [switch]$Images, [string]$Gpu)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
$before = $env:LLM_GPU; if ($Gpu) { $env:LLM_GPU = $Gpu }
try {
    $profiles = @(Get-ChildItem (Get-LlmPath 'config\models') -Filter *.json -ErrorAction SilentlyContinue)
    if (-not $Model) {
        if (-not $profiles.Count) { Write-Host 'No profile. Run: .\Optimize-Model.ps1 -Model <name>'; exit 2 }
        foreach ($f in $profiles) { $p = Read-LlmJson $f.FullName; Write-Host ('{0,-32} {1,7:N1} tok/s   context {2}   quality {3:P0}' -f $f.BaseName, $p.measure.genTokS, $p.settings.context, $p.measure.quality) }
        exit 0
    }
    $name = $Model -replace '[^\w.-]+', '-'
    $filePath = Get-LlmPath "config\models\$name.json"
    if (-not (Test-Path -LiteralPath $filePath)) { throw "No profile for '$name'. Run: .\Optimize-Model.ps1 -Model $Model" }
    $cfg = Get-LlmConfig; $mach = $cfg.Machine; $p = Read-LlmJson $filePath
    $card = Get-LlmGpu $mach.gpuUuid
    $stale = @()
    if ($p.engineVersion -ne $cfg.Engines.($p.engine).version) { $stale += 'engine' }
    if ($p.driver -ne $card.driver) { $stale += 'driver' }
    if ($p.gpuUuid -ne $card.uuid) { $stale += 'card' }
    if ($stale.Count) { Write-Warning "Changed since the measurement ($($stale -join ', ')): run Optimize-Model.ps1 again." }
    $exe = Install-LlmEngine -Config $cfg -Name $p.engine
    Write-Host "Loading $name on $($card.name)..."
    $s = Start-LlmServer -Exe $exe -Arguments (New-LlmArguments $p.model $p.settings $mach -Images:$Images) -Machine $mach -TimeoutS $cfg.Bench.loadTimeoutS -Name $name
    Write-Host "Ready in $($s.loadS) s. VRAM: $($s.vramMiB) MiB on $($card.name) only." -ForegroundColor Green
    Write-Host "OpenAI API: http://$($mach.host):$($mach.port)/v1   Interface: http://$($mach.host):$($mach.port)   Stop: .\Stop-Model.ps1"
    exit 0
} catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 } finally { $env:LLM_GPU = $before }   # -Gpu holds for this run, not for the window
