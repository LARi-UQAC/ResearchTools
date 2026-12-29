# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Finds the fastest settings of a model on the Strata engines of the RTX 8000, unattended and without any language model to decide.
.DESCRIPTION
    1. Reads the ResearchTools token budget: it sets the context and the lengths of the standard step.
    2. Checks the card, its power, its free memory and the RAM. 3. Runs gateway\tune.py, which measures, compares and decides by the rules of
    config\tuning.json, then tries the other engines of the bench (llama.cpp, ik_llama.cpp, Ollama) and names the best one, unless -SkipEngines.
    4. Writes a report. With -Apply, Start-Gateway.ps1 uses the accepted settings. With -Bench too, the model then
    codes the ten test programs and takes its place in the ranking (Bench-Model.ps1).
    With -Set, gateway\settune.py does it for the models of one skill together on the card (config\settune.json), and -Apply writes config\gateway.json.
    Optimize-Model.ps1 does the same for llama.cpp. Compare-Engines.ps1 compares engines.
.EXAMPLE
    .\Optimize-Gateway.ps1                             # lists the models
.EXAMPLE
    .\Optimize-Gateway.ps1 -Model swift-qwen4 -DryRun  # shows what would be measured
.EXAMPLE
    .\Optimize-Gateway.ps1 -Model swift-qwen4 -Apply
.EXAMPLE
    .\Optimize-Gateway.ps1 -Set coding -Apply          # the two models of aider-setup, measured together (after each model alone)
.EXAMPLE
    .\Optimize-Gateway.ps1 -Model swift-qwen4 -Detach  # returns at once; progress in state\tuning.json (for rt-dashboard)
.NOTES
    -Gpu names another card of config\machine.json ('otherGpus'), for example a1000. Without it: the first card. A model that does not fit is refused, never moved.
    -Start plain begins with the plain settings of the engine instead of the best known ones. The same -Campaign name continues an interrupted run.
    Exit: 0 finished, 2 refused (card busy, unknown model, or the new settings failed the final test), 1 failure.
#>
[CmdletBinding()]
param([string]$Model, [string]$Set, [ValidateSet('best', 'plain')][string]$Start = 'best', [string]$Campaign, [switch]$Apply, [switch]$Bench, [switch]$SkipEngines, [switch]$DryRun, [switch]$Detach, [string]$Gpu)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
$before = $env:LLM_GPU; if ($Gpu) { $env:LLM_GPU = $Gpu }   # read by Get-LlmMachine and by gateway\profiles.py
try {
    $machine = Get-LlmMachine   # first: an unknown card is refused before anything else
    $settings = Read-LlmJson (Join-Path $PSScriptRoot 'config\tuning.json')
    $known = @($settings.models.PSObject.Properties.Name)
    $added = Get-LlmPath 'config\converted.json'
    if (Test-Path -LiteralPath $added) { $known += @((Read-LlmJson $added).PSObject.Properties.Name) }
    $sets = @((Read-LlmJson (Join-Path $PSScriptRoot 'config\settune.json')).sets.PSObject.Properties.Name)
    if ($Set) {
        if ($Model -or $Bench -or $PSBoundParameters.ContainsKey('Start')) { Write-Host 'REFUSED: -Set takes no model, no -Start and no -Bench.'; exit 2 }
        if ($sets -notcontains $Set) { Write-Host "Sets: $($sets -join ', ')"; exit 2 }
    } elseif (-not $Model -or $known -notcontains $Model) { Write-Host "Models: $($known -join ', ')`nSets (-Set): $($sets -join ', ')"; exit 2 }
    if ($Campaign -match '[\\/:"&|<>^%\s]') { Write-Host 'REFUSED: a campaign name holds letters, digits, dots and dashes only.'; exit 2 }
    if ($Bench -and -not $Apply) { Write-Host 'REFUSED: -Bench needs -Apply, else the bench would not use the new settings.'; exit 2 }
    $python = (Get-Command (Read-LlmJson (Get-LlmPath 'config\gateway.json')).python -ErrorAction Stop).Source
    $budget = Get-LlmBudget
    $step = $budget.workloads | Where-Object { $_.id -eq $settings.workload }
    if (-not $step) { throw "Workload '$($settings.workload)' of config\tuning.json is not in config\budget.json." }
    Write-Host "Token budget: a standard step reads $($step.inputTokens) and writes $($step.outputTokens) tokens, context $($budget.context). Source: $($budget.source)"
    if (-not $Campaign) { $Campaign = '{0:yyyyMMdd-HHmmss}-{1}' -f (Get-Date), $(if ($Set) { "set-$Set" } else { $Model }) }
    if (-not $DryRun) {
        $null = Assert-LlmReady $machine $settings.maxUsedVramMiB
    }
    if ($Detach -and -not $DryRun) {
        $logs = Get-LlmPath 'results\tuning'; $null = New-Item -ItemType Directory -Force -Path $logs
        $log = Join-Path $logs "$Campaign.txt"
        $line = 'powershell -NoProfile -ExecutionPolicy Bypass -File "{0}" {1} -Campaign {2}{3}' -f $PSCommandPath, $(if ($Set) { "-Set $Set" } else { "-Model $Model -Start $Start" }), $Campaign, $(if ($Apply) { ' -Apply' }) + $(if ($Bench) { ' -Bench' }) + $(if ($SkipEngines) { ' -SkipEngines' })
        $p = Start-LlmDetached -Line $line -Log $log -StateFile (Get-LlmPath 'state\tuning.json') -Folder $PSScriptRoot
        Write-Host "Started: process $($p.Id), campaign $Campaign. Progress: state\tuning.json. Text: $log"; exit 0
    }
    $file = Join-Path ([IO.Path]::GetTempPath()) "tuning-budget-$PID.json"
    Write-LlmJson $file ([ordered]@{ workload = $step.id; inputTokens = $step.inputTokens; outputTokens = $step.outputTokens; context = $budget.context; source = $budget.source; sha256 = $budget.sha256 })
    try {
        (Get-Process -Id $PID).PriorityClass = $machine.priority   # inherited by the programs started below
        $more = @(); if ($Apply) { $more += '--apply' }; if ($DryRun) { $more += '--dry-run' }; if ($SkipEngines -and -not $Set) { $more += '--skip-engines' }
        if ($Set) { $what = @((Join-Path $PSScriptRoot 'gateway\settune.py'), $Set) } else { $what = @((Join-Path $PSScriptRoot 'gateway\tune.py'), $Model, '--start', $Start) }
        & $python -B @what --context $budget.context --budget $file --campaign $Campaign @more | Out-Host
        $code = $LASTEXITCODE
        if ($code -eq 0 -and $Bench -and -not $DryRun) { & (Join-Path $PSScriptRoot 'Bench-Model.ps1') -Model $Model | Out-Host; $code = $LASTEXITCODE }
        exit $code
    } finally { Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue }
} catch { if ($_.Exception.Message -like 'REFUSED:*') { Write-Host $_.Exception.Message; exit 2 }; Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 } finally { $env:LLM_GPU = $before }   # -Gpu holds for this run, not for the window
