# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Thermal guard: stops the engine when the card exceeds the limit, or when the sensor goes silent.
.DESCRIPTION
    Process separate from the measuring script: it protects the card even when that script hangs or closes.
    Two consecutive readings above the limit are required, to ignore an isolated value.
.NOTES
    Exit codes: 0 engine finished normally, 3 engine stopped by the guard, 1 error.
#>
param(
    [Parameter(Mandatory)][int]$Root,
    [Parameter(Mandatory)][int]$MaxC,
    [Parameter(Mandatory)][int]$SensorSilentS,
    [Parameter(Mandatory)][string]$Output,
    [Parameter(Mandatory)][string]$Reader,
    [Parameter(Mandatory)][string]$ReaderArguments
)
$ErrorActionPreference = 'Stop'
function Stop-Engine([string]$Reason, $TemperatureC) {
    # The reason is written before the stop: the measuring script reads it as soon as the engine disappears.
    $o = [ordered]@{ reason = $Reason; temperatureC = $TemperatureC; limitC = $MaxC; processId = $Root; date = (Get-Date).ToString('s') }
    [IO.File]::WriteAllText($Output, (ConvertTo-Json $o), (New-Object Text.UTF8Encoding($false)))
    & taskkill.exe /PID $Root /T /F | Out-Null
}
$target = Get-Process -Id $Root -ErrorAction SilentlyContinue
if (-not $target) { exit 0 }
[void]$target.Handle
$i = New-Object Diagnostics.ProcessStartInfo($Reader, $ReaderArguments)
$i.UseShellExecute = $false; $i.RedirectStandardOutput = $true; $i.CreateNoWindow = $true
$l = [Diagnostics.Process]::Start($i); $code = 0; $streak = 0
try {
    $task = $l.StandardOutput.ReadLineAsync(); $last = [Diagnostics.Stopwatch]::StartNew()
    while (-not $target.HasExited) {
        if ($last.Elapsed.TotalSeconds -gt $SensorSilentS) { Stop-Engine 'temperature sensor silent' $null; $code = 3; break }
        if (-not $task.Wait(250)) { continue }
        $t = 0
        if ([int]::TryParse("$($task.Result)".Trim(), [ref]$t)) {
            $last.Restart()
            if ($t -ge $MaxC) { $streak++ } else { $streak = 0 }
            if ($streak -ge 2) { Stop-Engine 'maximum temperature reached' $t; $code = 3; break }
        }
        if ($null -eq $task.Result) { Start-Sleep -Milliseconds 250 } else { $task = $l.StandardOutput.ReadLineAsync() }
    }
} finally { if (-not $l.HasExited) { $l.Kill() } }
exit $code
