# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Prepares the fast server of local-writer (Ornith on the laptop card) from files already on the disk. Nothing is downloaded, the installed Ollama is not changed.
.DESCRIPTION
    Settings: config\writer.json. The window is the one of the role and cannot be set there. local-writer starts the server by itself at its first request.
.EXAMPLE
    .\Install-Writer.ps1 -DryRun
.NOTES
    Needs the engine: .\Build-Engine.ps1 -Name llama.cpp-rtx. Needs 17 GB free for a moment, keeps about 6.5 GB. Exit: 0 ready, 2 refused, 1 failure.
#>
[CmdletBinding()]
param([switch]$DryRun)
$ErrorActionPreference = 'Stop'
try {
    $python = (Get-Command (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'config\gateway.json') | ConvertFrom-Json).python -ErrorAction Stop).Source
    $more = @(); if ($DryRun) { $more += '--dry-run' }
    & $python -B (Join-Path $PSScriptRoot 'gateway\writer.py') @more | Out-Host
    exit $LASTEXITCODE
} catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
