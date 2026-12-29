# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Gives a local model a score for code, unattended: hidden tests decide, no language model does.
.DESCRIPTION
    Level quick: ten small programs, three times. Level hard: ten harder engineering tasks, three times. Level full: a whole application in seven plans, once, then the best other model gives a
    second opinion, which never changes the order. The score is the number of hidden tests passed. The programs of a model run without network and
    without access to the files of the user (gateway\sandbox.py, installed once with: python gateway\sandbox.py --install). Every run adds one line to
    results\bench\benchmark-history.jsonl (score, spread, time, tok/s, power, temperature, VRAM, RAM, shared memory, jitter, engine, settings, token budget).
    The tested model is the coder. The auditor is the best other model of the ranking. -Audit completes the second opinions that miss or are too old.
    Settings: config\bench-coding.json. Strata uses the settings accepted by Optimize-Gateway.ps1.
.EXAMPLE
    .\Bench-Model.ps1                                            # ranking and list of the models
.EXAMPLE
    .\Bench-Model.ps1 -Model muse-glimmer-1.5
.EXAMPLE
    .\Bench-Model.ps1 -Model muse-glimmer-1.5 -Engine ollama     # strata, llama.cpp, ik_llama.cpp or ollama
.EXAMPLE
    .\Bench-Model.ps1 -Model muse-glimmer-1.5 -Detach            # returns at once; progress in state\bench.json (for rt-dashboard)
.NOTES
    -Gpu names another card of config\machine.json ('otherGpus'), for example a1000. Without it: the first card. A model that does not fit is refused, never moved.
    Exit: 0 finished, 2 refused (card busy, unknown model, engine or level), 1 failure (nothing is added to the history, except when only the second opinion failed: the message says it).
#>
[CmdletBinding()]
param([string]$Model, [string]$Engine = 'strata', [string]$Level = 'quick', [switch]$Ranking, [switch]$Audit, [switch]$DryRun, [switch]$Detach, [string]$Gpu)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
$before = $env:LLM_GPU; if ($Gpu) { $env:LLM_GPU = $Gpu }   # read by Get-LlmMachine and by gateway\profiles.py
try {
    $machine = Get-LlmMachine   # first: an unknown card is refused before anything else
    $python = (Get-Command (Read-LlmJson (Get-LlmPath 'config\gateway.json')).python -ErrorAction Stop).Source
    $program = Join-Path $PSScriptRoot 'gateway\bench.py'
    foreach ($x in $Model, $Engine, $Level) { if ($x -match '[^\w.-]') { Write-Host "REFUSED: '$x' is not a name."; exit 2 } }   # these names go into a command line
    if ($Audit -and ($DryRun -or $Model)) { Write-Host 'REFUSED: -Audit takes no model and no -DryRun.'; exit 2 }
    if ($Audit) { if ($Level -eq 'quick') { $Level = 'full' } }
    elseif ($Ranking -or -not $Model) { $more = @('--level', $Level); if ($Ranking) { $more += '--ranking' }; & $python -B $program @more | Out-Host; exit $LASTEXITCODE }
    if (-not $Audit) {
        $check = & $python -B $program $Model --engine $Engine --level $Level --dry-run | Out-String   # the same checks as the real run, nothing starts
        if ($LASTEXITCODE -ne 0 -or $DryRun) { Write-Host $check.Trim(); exit $LASTEXITCODE }
    }
    $budget = Get-LlmBudget
    $card = Assert-LlmReady $machine (Read-LlmJson (Join-Path $PSScriptRoot 'config\bench-coding.json')).maxUsedVramMiB
    if ($Detach) {
        $logs = Get-LlmPath 'results\bench'; $null = New-Item -ItemType Directory -Force -Path $logs
        $log = Join-Path $logs ('{0:yyyyMMdd-HHmmss}-{1}-{2}.txt' -f (Get-Date), $(if ($Audit) { 'audit' } else { $Model }), $Engine)
        $line = 'powershell -NoProfile -ExecutionPolicy Bypass -File "{0}" {1} -Level {2}' -f $PSCommandPath, $(if ($Audit) { '-Audit' } else { "-Model $Model -Engine $Engine" }), $Level
        $p = Start-LlmDetached -Line $line -Log $log -StateFile (Get-LlmPath 'state\bench.json') -Folder $PSScriptRoot
        Write-Host "Started: process $($p.Id). Progress: state\bench.json. Text: $log"; exit 0
    }
    $file = Join-Path ([IO.Path]::GetTempPath()) "bench-budget-$PID.json"
    Write-LlmJson $file ([ordered]@{ context = $budget.context; source = $budget.source; sha256 = $budget.sha256 })
    try {
        (Get-Process -Id $PID).PriorityClass = $machine.priority   # inherited by the programs started below
        $what = if ($Audit) { @('--audit') } else { @($Model, '--engine', $Engine) }
        & $python -B $program @what --level $Level --context $budget.context --budget $file --gpu $card.name | Out-Host
        exit $LASTEXITCODE
    } finally { Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue }
} catch { if ($_.Exception.Message -like 'REFUSED:*') { Write-Host $_.Exception.Message; exit 2 }; Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 } finally { $env:LLM_GPU = $before }   # -Gpu holds for this run, not for the window
