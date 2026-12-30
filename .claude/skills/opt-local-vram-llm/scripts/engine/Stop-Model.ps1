# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Stops the model started by Start-Model.ps1 and checks that the VRAM is released.
.NOTES
    Stops only the server recorded in state\server.json. Ollama is not touched.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
try {
    $mach = (Get-LlmConfig).Machine
    if (Stop-LlmServer $mach) { Write-Host 'Server stopped.' -ForegroundColor Green } else { Write-Host 'No server started by these scripts.' }
    $c = Get-LlmGpu $mach.gpuUuid
    Write-Host "$($c.name): $($c.usedMiB) MiB used out of $($c.totalMiB), $($c.temperatureC) C"
    exit 0
} catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
