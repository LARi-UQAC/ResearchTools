# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Starts one or two optimised models in the VRAM of the RTX 8000, behind an Ollama-compatible address.
.EXAMPLE
    .\Start-Gateway.ps1                  # lists the sets of config\gateway.json
.EXAMPLE
    .\Start-Gateway.ps1 -Set coding
.NOTES
    Nothing is loaded on another card. Ollama is not touched. Stop: .\Stop-Gateway.ps1
    Exit: 0 ready, 1 failure (what was started is stopped), 2 refused (unknown set, or already running).
#>
[CmdletBinding()]
param([string]$Set)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
. (Join-Path $PSScriptRoot 'lib\EngineHome.ps1')
try { $settings = Get-LlmPath 'config\gateway.json'; $state = Get-LlmPath 'state\gateway.json'; $logs = Get-LlmPath 'results\gateway'; $cfg = Read-LlmJson $settings }
catch { Write-Host $_.Exception.Message -ForegroundColor Yellow; exit 2 }
Write-Host "Settings: $settings"
if (-not $Set -or -not $cfg.sets.$Set) {
    foreach ($s in $cfg.sets.PSObject.Properties) { Write-Host ('{0,-10} {1}' -f $s.Name, $s.Value.description) }
    exit 2
}
foreach ($m in $cfg.sets.$Set.models) {   # no engine named: Strata
    if ($m.engine -and $m.engine -ne 'strata' -and -not $cfg.engines.$($m.engine)) { Write-Host "$($m.name): unknown engine '$($m.engine)'. Known: strata, $($cfg.engines.PSObject.Properties.Name -join ', ')" -ForegroundColor Yellow; exit 2 }
}
if (Test-Path -LiteralPath $state) { Write-Host 'Already started. Run .\Stop-Gateway.ps1 first.' -ForegroundColor Yellow; exit 2 }
try { $python = Get-LlmPython } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow; exit 2 }
$folder = Join-Path $PSScriptRoot 'gateway'
New-Item -ItemType Directory -Force -Path $logs, (Split-Path $state) | Out-Null
$started = @()

function Save-State { ConvertTo-Json -Depth 4 -InputObject @($script:started) | Set-Content -LiteralPath $state -Encoding utf8 }

function Start-Part([string]$Name, [int]$Port, [string[]]$Arguments) {
    <# Purpose: start one Python program in the background and record it. Inputs: name, port, arguments. Output: the process. #>
    $line = ((@($python) + $Arguments) | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -join ' '
    $safe = Join-Path $logs ($Name -replace '[^\w.-]+', '-')
    # Through cmd and without -Redirect: the program must not inherit our output, else a caller that reads it waits until the model stops.
    $p = Start-Process -FilePath $env:ComSpec -ArgumentList "/d /s /c `"$line > `"$safe.out.txt`" 2> `"$safe.err.txt`"`"" -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    $script:started += [pscustomobject]@{ name = $Name; pid = $p.Id; port = $Port; startedAt = $p.StartTime.ToString('o') }
    Save-State
    $p
}

try {
    $routes = @()
    # Window: the one of the role of each model (key context of the model), else the one of the set, else the default of llmserve.py.
    foreach ($m in $cfg.sets.$Set.models) {
        Write-Host "Loading $($m.name)..."; $window = @($m.context, $cfg.sets.$Set.context) | Where-Object { $_ } | Select-Object -First 1; $context = @(if ($window) { '--ctx'; "$window" })
        $env:LLMSERVE_RAM_MIB = "$($m.ramMiB)"   # RAM cap of this engine, read by llmserve.py
        $label = $m.name -replace '[^\w.-]+', '-'
        $program = if ($m.engine -and $m.engine -ne 'strata') {   # --back: port of the engine itself, one for each
            @('llamaserve.py', $m.profile, $label, '--engine', $cfg.engines.$($m.engine), '--ram', "$($m.ramMiB)", '--back', "$($m.port + 1000)")
        } else { @('llmserve.py', $m.profile, '--label', $label) }
        $p = Start-Part $m.name $m.port ($program + @('--port', "$($m.port)") + $context + @($m.options))
        $end = (Get-Date).AddSeconds($cfg.loadTimeoutS); $ready = $null
        while (-not $ready) {
            if ($p.HasExited) { throw "$($m.name) did not start: $(Get-Content -Raw -LiteralPath (Join-Path $logs "$label.out.txt")) $(Get-Content -Tail 3 -LiteralPath (Join-Path $logs "$label.err.txt"))" }
            if ((Get-Date) -gt $end) { throw "$($m.name) is not ready after $($cfg.loadTimeoutS) s." }
            Start-Sleep -Milliseconds 500
            try { $ready = Invoke-RestMethod "http://127.0.0.1:$($m.port)/health" -TimeoutSec 5 } catch { $ready = $null }
        }
        Write-Host ("  ready in {0:N0} s, {1} MiB of VRAM. OpenAI address: http://127.0.0.1:{2}/v1" -f $ready.load_s, $ready.vram_mib, $m.port) -ForegroundColor Green
        $routes += "$($m.name)=$($m.port)"
    }
    $null = Start-Part 'front' $cfg.frontPort (@('ollamafront.py', '--port', "$($cfg.frontPort)") + $routes)
    $end = (Get-Date).AddSeconds(20); $ok = $false
    while (-not $ok) {
        if ((Get-Date) -gt $end) { throw 'The Ollama-compatible address does not answer.' }
        Start-Sleep -Milliseconds 300
        try { $null = Invoke-RestMethod "http://127.0.0.1:$($cfg.frontPort)/api/version" -TimeoutSec 5; $ok = $true } catch { $ok = $false }
    }
    Write-Host "Ollama address: http://127.0.0.1:$($cfg.frontPort)   Stop: .\Stop-Gateway.ps1"
    exit 0
} catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    & (Join-Path $PSScriptRoot 'Stop-Gateway.ps1') | Out-Null
    exit 1
}
