# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-26

<#
.SYNOPSIS
  Option "keep_models_loaded": the writer and the reviewer are loaded once, before the first plan, and stay in VRAM.

.DESCRIPTION
  Dot-sourced by aider-plan.ps1 only when "ollama.keep_models_loaded" is true in context-budget.json. Without it the
  driver unloads one model before it loads the other, as it always did, which is right for a card that holds one model.

  Nothing here starts a process: it speaks to the address of the models only.
#>

function Get-DeclaredContext([string]$settingsPath, [string]$tag) {
    # Purpose: the num_ctx that model-settings.yml sends for one model. A model loaded with another window would be
    #          loaded a second time at the first request.
    # Inputs:  settingsPath, path of model-settings.yml; tag, full name of the model.
    # Outputs: [int], 0 when the file or the entry declares none.
    if (-not (Test-Path -LiteralPath $settingsPath)) { return 0 }
    $inEntry = $false
    foreach ($line in (Get-Content -LiteralPath $settingsPath -Encoding UTF8)) {
        if ($line -match '^\s*-\s+name:\s*(\S+)') { $inEntry = ($Matches[1] -eq $tag); continue }
        if ($inEntry -and $line -match '^\s+num_ctx:\s*(\d+)') { return [int]$Matches[1] }
    }
    return 0
}

function Send-ModelRequest([string]$apiBase, [hashtable]$body, [int]$timeoutSec) {
    # Purpose: one request to /api/generate without a prompt, which loads or unloads a model.
    # Inputs:  apiBase, address; body, the request; timeoutSec, limit in seconds.
    # Outputs: None. Raises the error of Invoke-RestMethod when the address refuses.
    $json = $body | ConvertTo-Json -Compress -Depth 4
    $null = Invoke-RestMethod -Uri "$apiBase/api/generate" -Method Post -Body $json -ContentType "application/json" -TimeoutSec $timeoutSec -ErrorAction Stop
}

function Get-ResidencyProblems($loaded, [string[]]$names) {
    # Purpose: say why the models are not all entirely in VRAM.
    # Inputs:  loaded, the "models" list of /api/ps; names, the models without their provider prefix.
    # Outputs: [string[]], one line per problem, empty when every model is entirely in VRAM.
    $problems = @()
    foreach ($name in $names) {
        $entry = @($loaded | Where-Object { $_ -and ($_.name -eq $name -or $_.name -eq "${name}:latest") })[0]
        if ($null -eq $entry) {
            $problems += "'$name' is not loaded any more: another model took its place (OLLAMA_MAX_LOADED_MODELS must be at least $($names.Count))"
        } elseif ([long]$entry.size_vram -le 0) {
            $problems += "'$name' has no part in VRAM"
        } elseif ([long]$entry.size_vram -lt [long]$entry.size) {
            $problems += ("'{0}' does not fit: {1} MiB are outside the VRAM" -f $name, [math]::Ceiling(([long]$entry.size - [long]$entry.size_vram) / 1MB))
        }
    }
    return , $problems
}

function Initialize-ResidentModels([string]$apiBase, [string[]]$tags, [string]$settingsPath, [int]$timeoutSec) {
    # Purpose: load every model once and prove that all of them are in VRAM at the same time.
    # Inputs:  apiBase, address of the models; tags, full names (ollama_chat/...); settingsPath, model-settings.yml;
    #          timeoutSec, limit for each load in seconds.
    # Outputs: [string[]], the problems. Empty means that every model is loaded and stays. When there is a problem,
    #          the models are unloaded again, so nothing is left behind.
    $names = @($tags | Where-Object { $_ } | Select-Object -Unique)
    $short = @($names | ForEach-Object { $_ -replace '^ollama(_chat)?/', '' })
    $problems = @()
    for ($i = 0; $i -lt $names.Count; $i++) {
        $body = @{ model = $short[$i]; keep_alive = -1; stream = $false }
        $ctx = Get-DeclaredContext $settingsPath $names[$i]
        if ($ctx -gt 0) { $body.options = @{ num_ctx = $ctx } }
        $watch = [System.Diagnostics.Stopwatch]::StartNew()
        try {
            Send-ModelRequest $apiBase $body $timeoutSec
            Write-Host ("  loaded {0} in {1:N0} s" -f $short[$i], $watch.Elapsed.TotalSeconds)
        } catch {
            $problems += "'$($short[$i])' could not be loaded: $($_.Exception.Message)"
            break
        }
    }
    if ($problems.Count -eq 0) {
        try {
            $state = Invoke-RestMethod -Uri "$apiBase/api/ps" -TimeoutSec 15 -ErrorAction Stop
            $problems = Get-ResidencyProblems @($state.models) $short
        } catch { $problems += "the loaded models cannot be read: $($_.Exception.Message)" }
    }
    if ($problems.Count -gt 0) {
        foreach ($name in $short) {
            try { Send-ModelRequest $apiBase @{ model = $name; keep_alive = 0 } 60 } catch { Write-Host "  (could not unload ${name})" -ForegroundColor Yellow }
        }
    }
    return , $problems
}
