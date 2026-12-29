# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Optimises a local LLM on the chosen card, from start to finish, unattended.
.DESCRIPTION
    0. Reads the ResearchTools token budget (config\budget.json): it sets the context and the reading depth.
    1. Checks the card and the RAM. 2. Installs the pinned engine when missing. 3. Finds the model (Ollama tag
    or .gguf file). 4. Tries the settings one by one. 5. Validates the best one: quality, deep context, long
    answer. 6. Writes the report and the model profile.
    The model is never downloaded. Every trial is saved as soon as it ends.
.EXAMPLE
    .\Optimize-Model.ps1 -Model muse-glimmer-1.5
.EXAMPLE
    .\Optimize-Model.ps1 -Model D:\engines\models\swift\Q6_K_XL\model-00001-of-00002.gguf -DryRun
.NOTES
    -Gpu names another card of config\machine.json ('otherGpus'), for example a1000. Without it: the first card. A model that does not fit is refused, never moved.
    Exit codes: 0 valid profile, 2 refusal (validation failed), 1 error.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Model,
    [string]$Draft,
    [string]$Gpu,
    [switch]$DryRun,
    [switch]$KeepRunning
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force

$before = $env:LLM_GPU; if ($Gpu) { $env:LLM_GPU = $Gpu }
try { $cfg = Get-LlmConfig } catch { $env:LLM_GPU = $before; throw }
$mach = $cfg.Machine; $bench = $cfg.Bench
$code = 1; $started = Get-Date
$trials = New-Object System.Collections.ArrayList; $budget = $null; $clock = $false

function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }

function New-Settings([hashtable]$Base, [hashtable]$Changes = @{}) {
    $r = @{}; foreach ($k in $Base.Keys) { $r[$k] = $Base[$k] }
    foreach ($k in $Changes.Keys) { $r[$k] = $Changes[$k] }
    $r
}

function Get-Readings([string]$Name) {
    # One file of raw readings per trial, next to the JSON report.
    Join-Path ($script:report -replace '\.json$', '') ('{0:d2}-{1}.csv' -f ($trials.Count + 1), ($Name -replace '[^\w]+', '-').Trim('-'))
}

function Format-Sensors($k) {
    if (-not $k) { return 'no sensors' }
    '{0}/{1}/{2} W  {3}/{4}/{5} C' -f $k.powerW.min, $k.powerW.mean, $k.powerW.max, $k.temperatureC.min, $k.temperatureC.mean, $k.temperatureC.max
}

function Save-Report([string]$Status, $Validation = $null, $Selected = $null) {
    Write-LlmJson $script:report ([ordered]@{
        model = $mod; status = $Status; start = $started.ToString('s'); finish = (Get-Date).ToString('s')
        engine = "$($cfg.Engines.default) $($cfg.Engines.($cfg.Engines.default).version)"; card = $card
        budget = $budget; tokenUsage = Get-LlmTokenUsage; bench = $bench; trials = @($trials); selected = $Selected; validation = $Validation
    })
}

function Invoke-Trial([string]$Name, [hashtable]$Settings) {
    # A failing trial is recorded and set aside; it does not interrupt the next ones.
    $e = [ordered]@{ name = $Name; settings = $Settings; genTokS = 0.0; error = $null; overview = $null }
    try {
        $s = Start-LlmServer -Exe $exe -Arguments (New-LlmArguments $mod $Settings $mach) -Machine $mach -TimeoutS $bench.loadTimeoutS -Name $mod.name
        $e.loadS = $s.loadS; $e.vramMiB = $s.vramMiB
        $e.readings = Get-Readings $Name
        # The n-gram cache remembers answers: a second pass of the same text would be partly copied.
        $v = Measure-LlmSpeed $cfg -Readings $e.readings -Repetitions $(if ($Settings.ngram) { 1 } else { $bench.repetitions })
        $e.hostMemory = Get-LlmHostMemory $s.processId
        if ($Settings.table -eq 'vram') { Assert-LlmHostMemory $e.hostMemory $mach }
        $e.genTokS = $v.genTokS; $e.details = $v.details; $e.sensors = $v.sensors
        $acc = @($v.details | ForEach-Object { if ($null -ne $_.acceptance) { "$($_.id) $([int]($_.acceptance * 100)) %" } }) -join ', '
        $e.overview = Get-LlmOverview ([pscustomobject]$e) $mach
        $watts = "$(Format-Sensors $v.sensors)  $($e.overview.joulesPerToken) J/token"
        Write-Host ("  {0,-34} {1,7:N1} tok/s   {6}   VRAM {2}, RAM {4}, shared {5} MiB   {3}" -f $Name, $v.genTokS, $s.vramMiB, $acc, $e.hostMemory.ramMiB, $e.hostMemory.sharedMiB, $watts)
    } catch {
        $e.error = $_.Exception.Message; $e.genTokS = 0.0
        Write-Host "  ${Name}: FAILED. $($_.Exception.Message)" -ForegroundColor Red
        [void](Get-LlmGpu $mach.gpuUuid)   # a missing card stops everything, instead of failing in a loop
    }
    $o = [pscustomobject]$e; [void]$trials.Add($o); Save-Report 'running'; [void](Save-Overview); $o
}

function Select-Best($Current, [object[]]$Candidates) { Select-LlmBest $Current $Candidates $bench.gainMin }

function Save-Overview {
    # Table of speed, power and temperature: one row per trial, readable in Excel.
    $l = @($trials | Where-Object { -not $_.error } | ForEach-Object { $_.overview })
    if ($l.Count) { $l | Export-Csv -LiteralPath ($script:report -replace '\.json$', '-overview.csv') -NoTypeInformation -Encoding UTF8 -UseCulture }
    $l
}

try {
    Write-Step 'Token budget'
    $budget = Get-LlmBudget; Format-LlmBudget $budget | Write-Host

    Write-Step 'Checks'
    if (-not $DryRun) { Assert-LlmPower $mach.gpuUuid; $clock = Lock-LlmClock $mach.gpuUuid }
    $card = Get-LlmGpu $mach.gpuUuid
    Write-Host "  $($card.name), $($card.totalMiB) MiB, ECC $($card.ecc), PCIe $($card.pcie), $($card.temperatureC) C"
    $ram = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
    if ($ram -lt $mach.minFreeRamGB) { Write-Warning ("Free RAM: {0:N1} GB. Slow loading. Free Ollama: ollama ps, then ollama stop <model>." -f $ram) }
    $mod = Resolve-LlmModel -Model $Model -Draft $Draft -OllamaFolder $mach.ollamaFolder
    Write-Host "  $($mod.name): $($mod.architecture), $($mod.sizeGB) GB, speculation: $($mod.speculation), native context $($mod.nativeContext)"
    if ($mach.gpu) { Assert-LlmFits ($mod.sizeGB * 1e9) $mach $mod.name }   # on the first card, a file with an n-gram table may be larger: the table is then read from the SSD
    $table = 'vram'
    if ($mod.sizeGB * 1e9 / 1MB + $mach.vramMarginMiB -gt $card.totalMiB) {
        $table = 'disk'
        Write-Warning 'File larger than the VRAM: the n-gram table will be read from the SSD and will use RAM cache.'
    }
    $exe = Install-LlmEngine -Config $cfg -DryRun:$DryRun
    $ctx = $budget.context
    if ($mod.nativeContext -and $mod.nativeContext -lt $ctx) { throw "The model accepts $($mod.nativeContext) tokens, the budget requires $ctx." }
    $base = @{ context = $ctx; kv = 'f16'; speculation = 'none'; draftTokens = 0; gpuSampler = $false; ngram = $false; table = $table }
    $tokens = switch ($mod.speculation) { 'draft' { $bench.draftTokenLevels } 'mtp' { $bench.mtpTokenLevels } default { @() } }

    if ($DryRun) {
        Write-Step 'Dry run: planned trials'
        Write-Host '  base without speculation'
        $tokens | ForEach-Object { Write-Host "  $($mod.speculation), $_ draft tokens (stops as soon as the speed drops)" }
        Write-Host "  sampling on the GPU`n  n-gram added`n  context: $ctx (budget)`n  validation: quality, depth, long answer"
        Write-Host "`n  Base command:`n  $(Split-Path -Leaf $exe) $((New-LlmArguments $mod $base $mach) -join ' ')"
        exit 0
    }
    $script:report = Get-LlmPath "results\$($mod.name)\$($started.ToString('yyyy-MM-dd-HHmmss')).json"

    Write-Step "Speed (context $ctx, temperature 0, $($bench.repetitions) passes per text)"
    Write-Host '  Power and temperature: min/mean/max during generation'
    $ref = Invoke-Trial 'base' $base
    if ($ref.error) { throw "The base configuration fails: $($ref.error)" }
    $best = $ref
    # The speed rises then falls with the number of draft tokens: stop after the peak.
    $peak = 0.0
    $c = @(foreach ($n in $tokens) {
        $e = Invoke-Trial "$($mod.speculation), $n tokens" (New-Settings $base @{ speculation = $mod.speculation; draftTokens = $n }); $e
        if ($e.error) { continue }
        if ($e.genTokS -lt $peak * (1 - $bench.gainMin)) { break }
        $peak = [math]::Max($peak, $e.genTokS)
    })
    if ($c.Count) { $best = Select-Best $best $c }
    $best = Select-Best $best @(Invoke-Trial '+ GPU sampling' (New-Settings $best.settings @{ gpuSampler = $true }))
    $best = Select-Best $best @(Invoke-Trial '+ n-gram' (New-Settings $best.settings @{ ngram = $true }))

    Write-Step 'Speed, power and temperature together'
    Save-Overview | Format-Table trial, tokS, maxTokS, maxPowerW, maxTemperatureC, joulesPerToken, limit -AutoSize | Out-String -Width 160 | Write-Host
    Write-Host "  Selected : $($best.name)"

    Write-Step 'Budget context'
    $final = New-Settings $best.settings
    $s = Start-LlmServer -Exe $exe -Arguments (New-LlmArguments $mod $final $mach) -Machine $mach -TimeoutS $bench.loadTimeoutS -Name $mod.name
    $free = $card.totalMiB - $s.vramMiB
    Write-Host "  $ctx tokens: $($s.vramMiB) MiB, $free MiB free"
    if ($free -lt $mach.vramMarginMiB) { throw "The budget context leaves only $free MiB of VRAM, required margin $($mach.vramMarginMiB)." }

    Write-Step 'Profile validation (real sampling of the model)'
    $val = [ordered]@{ vramMiB = $s.vramMiB; loadS = $s.loadS }
    $real = Measure-LlmSpeed $cfg -Real -Readings (Get-Readings 'speed-real')
    $val.realSpeed = $real; Write-Host "  Real speed: $($real.genTokS) tok/s"
    $sensor = Start-LlmSampler $mach $bench.sensorMs
    try {
        # Long log, never repeated word for word, with a marker to copy.
        $rows = [math]::Ceiling(@($budget.workloads | Where-Object { $_.id -eq 'plan-step' })[0].inputTokens / 17)
        $text = (1..$rows | ForEach-Object {
            "Measure $_ : couple $(($_ * 37) % 101) Nm, speed $(($_ * 53) % 97) rad/s."
            if ($_ -eq [int]($rows / 3)) { 'Maintenance note: the robot code is 7319.' }
        }) -join "`n"
        $p = Invoke-LlmChat $mach "Here is the log of a robot.`n`n$text`n`nA maintenance note gives the robot code. Copy this code." $cfg.Quality.maxTokens $bench.requestTimeoutS -Effort $bench.reasoningEffort -Real
        $val.depth = [ordered]@{ promptTokens = $p.promptTokens; promptTokS = $p.promptTokS; genTokS = $p.genTokS; markerFound = ($p.text -match '7319') }
        Write-Host "  Depth $($p.promptTokens) tokens: reading $($p.promptTokS) tok/s, marker found: $($val.depth.markerFound)"
        # Reference coding test: the first text of the bench, run to the end of the answer.
        $l = Invoke-LlmChat $mach $bench.prompts[0].text $bench.longGenerationTokens $bench.requestTimeoutS -Real -Effort $bench.reasoningEffort
        $reason = $l.text -match $bench.longGenerationPattern
        $val.long = [ordered]@{ tokens = $l.tokens; genTokS = $l.genTokS; durationS = $l.durationS; finish = $l.finish; patternFound = $reason; text = $l.text }
        Write-Host "  Complete coding test: $($l.tokens) tokens at $($l.genTokS) tok/s, $($l.durationS) s, finish: $($l.finish)"
        $val.quality = Measure-LlmQuality $cfg
        Write-Host "  Quality: $($val.quality.passedCount) out of $($val.quality.total), $($val.quality.secondsPerPass) s per passed task"
        foreach ($t in $val.quality.tasks) { if (-not $t.passed) { Write-Host "    failed: $($t.id)" -ForegroundColor Yellow } }
    } finally { $val.sensors = Stop-LlmSampler $sensor (Get-Readings 'validation') }
    Assert-LlmIsolation -ProcessId $s.processId -Uuid $mach.gpuUuid
    $val.hostMemory = Get-LlmHostMemory $s.processId
    if ($table -eq 'vram') { Assert-LlmHostMemory $val.hostMemory $mach }
    Write-Host "  Power and temperature (min/mean/max): $(Format-Sensors $val.sensors)"
    Write-Host "  Outside the card: RAM $($val.hostMemory.ramMiB) MiB, shared $($val.hostMemory.sharedMiB) MiB"
    $valid = $val.depth.markerFound -and $reason -and $l.tokens -ge $bench.longGenerationMin -and $val.quality.rate -ge $bench.minQualityRate

    $selected = [ordered]@{ settings = $final; genTokS = $real.genTokS; gain = [math]::Round($best.genTokS / $ref.genTokS, 2) }
    Save-Report $(if ($valid) { 'validated' } else { 'refused' }) $val $selected
    Write-Step 'Result'
    Write-Host "  Base $($ref.genTokS) tok/s, selected $($best.genTokS) tok/s (x$($selected.gain)) : $($best.name), context $($final.context)"
    $k = Get-LlmTokenUsage; Write-Host '  Token budget:'; Format-LlmBudget $budget | Write-Host
    Write-Host "  Tokens used: $($k.readTokens) read, $($k.generatedTokens) generated, $($k.total) in total, in $($k.requests) requests"
    Write-Host "  Report : $report"
    if ($valid) {
        $modelProfile = Get-LlmPath "config\models\$($mod.name).json"
        Write-LlmJson $modelProfile ([ordered]@{ model = $mod; settings = $final; engine = $cfg.Engines.default
            budget = $budget; engineVersion = $cfg.Engines.($cfg.Engines.default).version; driver = $card.driver; gpuUuid = $card.uuid
            measure = [ordered]@{ date = (Get-Date).ToString('s'); genTokS = $real.genTokS; quality = $val.quality.rate; report = $report } })
        Write-Host "  Profile saved. Start: .\Start-Model.ps1 -Model $($mod.name)" -ForegroundColor Green
        $code = 0
    } else { Write-Host '  Validation failed: no profile written. See the report.' -ForegroundColor Red; $code = 2 }
} catch {
    Write-Host "`nERROR: $($_.Exception.Message)" -ForegroundColor Red
    if ($script:report) { Save-Report "error : $($_.Exception.Message)" }
} finally {
    if (-not $DryRun -and -not ($KeepRunning -and $code -eq 0)) { [void](Stop-LlmServer $mach) }
    if ($clock) { Unlock-LlmClock $mach.gpuUuid }
    $env:LLM_GPU = $before   # -Gpu holds for this run, not for the window
    Write-Host ("Duration: {0:N1} min" -f ((Get-Date) - $started).TotalMinutes)
}
exit $code
