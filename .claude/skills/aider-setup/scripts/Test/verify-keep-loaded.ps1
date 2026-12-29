# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-26

<#
.SYNOPSIS
  Offline checks of the option keep_models_loaded: both models loaded once, or a refusal that says why. No model, no network.
.DESCRIPTION
  Invoke-RestMethod is replaced by a function that plays an address holding a given amount of VRAM. Exit 0 when every
  check passes, 1 otherwise.
#>
$ErrorActionPreference = "Stop"
$scripts = Split-Path $PSScriptRoot -Parent
. (Join-Path $scripts "aider-keep-loaded.ps1")
$script:bad = 0
function Check([string]$name, [bool]$ok) { if ($ok) { "  ok    $name" } else { $script:bad++; "  FAIL  $name" } }

$script:room = 0; $script:slots = 2; $script:down = $false; $script:models = @(); $script:sent = @()
function Invoke-RestMethod {
    param($Uri, $Method, $Body, $ContentType, $TimeoutSec, $ErrorAction)
    if ($script:down) { throw "connection refused" }
    if ($Uri -like "*/api/ps") { return [pscustomobject]@{ models = $script:models } }
    $q = $Body | ConvertFrom-Json; $script:sent += $q
    if ($q.keep_alive -eq 0) { $script:models = @($script:models | Where-Object { $_.name -ne "$($q.model):latest" }); return }
    $script:models = @($script:models | Select-Object -Last ($script:slots - 1)); if ($script:slots -eq 1) { $script:models = @() }
    $free = $script:room - [long](@($script:models | Measure-Object size_vram -Sum).Sum)
    $script:models += [pscustomobject]@{ name = "$($q.model):latest"; size = 20GB; size_vram = [math]::Max([long]0, [math]::Min([long]20GB, [long]$free)) }
}
function Reset([long]$room, [int]$slots) { $script:room = $room; $script:slots = $slots; $script:down = $false; $script:models = @(); $script:sent = @() }

$settings = [IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($settings, "- name: ollama_chat/writer`n  extra_params:`n    num_ctx: 65536`n- name: ollama_chat/reviewer`n  extra_params:`n    num_ctx: 49152`n")
    $tags = @("ollama_chat/writer", "ollama_chat/reviewer")

    Reset 48GB 2; $p = Initialize-ResidentModels "http://x" $tags $settings 5
    Check "both fit: no problem, both loaded" ($p.Count -eq 0 -and $script:models.Count -eq 2)
    Check "each one is loaded once, for good, with its own window" ($script:sent.Count -eq 2 -and @($script:sent | Where-Object { $_.keep_alive -ne -1 }).Count -eq 0 -and $script:sent[0].options.num_ctx -eq 65536 -and $script:sent[1].options.num_ctx -eq 49152)

    Reset 30GB 2; $p = Initialize-ResidentModels "http://x" $tags $settings 5
    Check "too little VRAM: refused, and the MiB outside are named" ($p.Count -eq 1 -and $p[0] -match "'reviewer' does not fit: 10240 MiB")
    Check "too little VRAM: nothing stays loaded" ($script:models.Count -eq 0)

    Reset 48GB 1; $p = Initialize-ResidentModels "http://x" $tags $settings 5
    Check "one model only allowed: refused, and the setting is named" ($p.Count -eq 1 -and $p[0] -match "'writer' is not loaded any more.*OLLAMA_MAX_LOADED_MODELS")

    Reset 48GB 2; $script:down = $true; $p = Initialize-ResidentModels "http://x" $tags $settings 5
    Check "address down: refused" ($p.Count -eq 1 -and $p[0] -match "could not be loaded")

    Reset 48GB 2; $p = Initialize-ResidentModels "http://x" @($tags[0], $tags[0]) $settings 5
    Check "same model twice: loaded once" ($p.Count -eq 0 -and $script:sent.Count -eq 1)
    Check "unknown model: no window invented" ((Get-DeclaredContext $settings "ollama_chat/other") -eq 0)
} finally { Remove-Item -LiteralPath $settings -Force }

$driver = [IO.File]::ReadAllText((Join-Path $scripts "aider-plan.ps1"))
Check "option absent from the configuration means off" ($driver -match 'keepModelsLoaded = \(\$budget\.ollama\.PSObject\.Properties\.Name -contains "keep_models_loaded"\) -and')
$errors = $null; $null = [System.Management.Automation.Language.Parser]::ParseInput($driver, [ref]$null, [ref]$errors)
Check "the driver still parses" ($errors.Count -eq 0)
if ($script:bad) { "$($script:bad) check(s) failed"; exit 1 }; "all checks passed"; exit 0
