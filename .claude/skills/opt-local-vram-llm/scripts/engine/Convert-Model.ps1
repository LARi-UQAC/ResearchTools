# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Prepares a model file (GGUF) for the Strata engines, then Optimize-Gateway.ps1 can tune it. Nothing is downloaded.
.EXAMPLE
    .\Convert-Model.ps1 -Name swift-new -Path C:\LLM\downloads\swift\model-00001-of-00002.gguf -DryRun
.EXAMPLE
    .\Convert-Model.ps1 -Name glimmer-new -Path C:\models\glimmer.gguf -Draft C:\models\glimmer-draft.gguf
.EXAMPLE
    .\Convert-Model.ps1 -Name swift-new -Path ...-00001-of-00002.gguf -DraftFolder C:\LLM\downloads\swift-dflash2 -DraftSha256 <checksum of the model page>
.NOTES
    A step already done is not done again. Writes about the size of the model on the disk. Do not run it during a speed measurement.
    Exit: 0 ready, 2 refused, 1 failure.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Name, [Parameter(Mandatory)][string]$Path, [string]$Draft, [string]$DraftFolder, [string]$DraftSha256, [switch]$DryRun)
$ErrorActionPreference = 'Stop'
try {
    $python = (Get-Command (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'config\gateway.json') | ConvertFrom-Json).python -ErrorAction Stop).Source
    $more = @(); if ($Draft) { $more += '--draft', $Draft }; if ($DraftFolder) { $more += '--draft-folder', $DraftFolder.TrimEnd('\') }; if ($DraftSha256) { $more += '--draft-sha256', $DraftSha256 }; if ($DryRun) { $more += '--dry-run' }
    & $python -B (Join-Path $PSScriptRoot 'gateway\convert.py') $Name $Path @more | Out-Host
    exit $LASTEXITCODE
} catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
