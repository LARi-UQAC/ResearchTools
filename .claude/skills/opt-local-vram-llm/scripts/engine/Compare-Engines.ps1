# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Compares the inference engines and the effect of every setting, unattended, for publication.
.DESCRIPTION
    1. Reads the ResearchTools token budget. 2. Checks the card, the engines and the model. 3. Freezes the
    texts. 4. Measures every engine: base, reference, one setting at a time, in random blocks. 5. Measures the
    combination of the best settings, then the quality. 6. Writes the tables (CSV, Markdown, LaTeX), the method
    and the budget used.
    An interrupted campaign continues with the same -Campaign: the trials that passed are kept.
.EXAMPLE
    .\Compare-Engines.ps1 -Model muse-glimmer-1.5 -DryRun
.EXAMPLE
    .\Compare-Engines.ps1 -Model muse-glimmer-1.5 -Campaign glimmer-publication
.EXAMPLE
    .\Compare-Engines.ps1 -Model muse-glimmer-1.5 -Campaign quick -Engines llama.cpp,strata-turing -NoFactors -Repetitions 1
.EXAMPLE
    .\Compare-Engines.ps1 -Campaign glimmer-publication -ReportOnly
.EXAMPLE
    .\Compare-Engines.ps1 -Model ornith:9b-gpu -Gpu a1000 -Budget writing -Engines llama.cpp,ollama -NoQuality
.NOTES
    -Gpu names another card of config\machine.json ('otherGpus'), for example a1000. Without it: the first card. A model that does not fit is refused, never moved.
    -Budget NAME reads config\budget-NAME.json instead of config\budget.json (coding).
    Exit codes: 0 complete campaign, 2 incomplete campaign (failed trials or thermal stop), 1 error.
#>
[CmdletBinding()]
param(
    [string]$Model,
    [string]$Draft,
    [string]$Campaign,
    [string[]]$Engines,
    [string[]]$Factors,
    [int]$Repetitions,
    [string]$Gpu,
    [string]$Budget,
    [switch]$NoFactors,
    [switch]$NoQuality,
    [switch]$ReportOnly,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'lib\LlmBench.psm1') -Force
$before = $env:LLM_GPU; if ($Gpu) { $env:LLM_GPU = $Gpu }; $task = $Budget; Remove-Variable Budget   # the name of the parameter must not constrain the table read below
$code = 1; $start = Get-Date; $mach = $null; $launched = $false; $clock = $false
function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Split-List([string[]]$L) { @($L | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }

function Invoke-Series([object[]]$Trials, [int]$Rep, [scriptblock]$Choice) {
    # Measures a series of trials; skips those already passed with the same settings; stops after too many thermal stops.
    foreach ($e in $Trials) {
        $f = Join-Path $ctx.folder "trials\$($e.id)-r$Rep.json"
        if (Test-BenchDone $f $e) { $script:done++; continue }
        $t = Get-Date; $r = Invoke-BenchTrial -Ctx $ctx -Trial $e -Workloads @(& $Choice $e) -Repetition $Rep; $script:done++; $script:measurements++
        $script:seconds += ((Get-Date) - $t).TotalSeconds
        $remaining = [math]::Round(($script:planned - $script:done) * $script:seconds / $script:measurements / 60)
        if ($r.error) { Write-Host ("  {0,-44} FAILED: {1}" -f "$($e.id) r$Rep", $r.error) -ForegroundColor Red }
        elseif ($e.role -eq 'quality') { Write-Host ("  {0,-44} measured" -f $e.id) }
        else {
            $k = $r.sensors
            Write-Host ("  {0,-44} {1,6:N1} tok/s  step {2,6:N1} s  {3}/{4}/{5} W  {6}/{7}/{8} C  RAM {9} (peak {10}), shared {11} MiB{12}  about {13} min left" -f "$($e.id) r$Rep", $r.genTokS, $r.stepTimeS, $k.powerW.min, $k.powerW.mean, $k.powerW.max, $k.temperatureC.min, $k.temperatureC.mean, $k.temperatureC.max,
                $r.memory.maxRamMiB, $r.memory.loadPeakRamMiB, $r.memory.maxSharedMiB, $(if ($r.compliant) { '' } else { ', OUT OF LIMITS' }), $remaining)
        }
        if ($r.thermal) { $script:thermalStops++; if ($script:thermalStops -ge $cfg.Comparison.maxThermalStops) { throw "Campaign stopped: $($script:thermalStops) thermal stops. Check the dock cooling." } }
        [void](Get-LlmGpu $mach.gpuUuid)   # a missing card stops everything, instead of failing in a loop
    }
}

try {
    Write-Step 'Token budget'
    if ($task -and $task -notmatch '^[\w-]+$') { throw 'Invalid budget name.' }
    $budgetFile = Get-LlmPath $(if ($task) { "config\budget-$task.json" } else { 'config\budget.json' })
    $budget = Get-LlmBudget $budgetFile; Format-LlmBudget $budget | Write-Host
    $cfg = Get-LlmConfig; $cfg.Comparison = Read-LlmJson (Get-LlmPath 'config\comparison.json'); $mach = $cfg.Machine
    $role = Read-LlmJson $budgetFile; $list = @($cfg.Comparison.engines.PSObject.Properties.Value)   # a budget may describe one role: its window, its texts
    if (Get-LlmProp $role 'fixedWindow') { foreach ($e in $list) { foreach ($f in @(Get-LlmProp $e 'factors') + @((Get-LlmProp $e 'byKind') | Where-Object { $_ } | ForEach-Object { $_.PSObject.Properties.Value } | ForEach-Object { Get-LlmProp $_ 'factors' })) { if ($f) { $f.PSObject.Properties.Remove('context') } } } }
    if (Get-LlmProp $role 'templates') { $cfg.Comparison.templates = $role.templates }; if (Get-LlmProp $role 'prompts') { $cfg.Bench.prompts = @($role.prompts) }
    if ($Campaign -and $Campaign -notmatch '^[\w.-]+$') { throw "Invalid campaign name: letters, digits, dot and dash only." }
    if (-not $Campaign) { $Campaign = "$($start.ToString('yyyy-MM-dd-HHmm'))" }
    $folder = Get-LlmPath "results\comparison\$Campaign"
    if ($ReportOnly) { $r = Write-BenchReport $folder $cfg; Write-Host "  Report rebuilt: $folder"; $code = 0; exit 0 }
    if (-not $Model) { throw 'Give -Model (see ollama list).' }
    if (-not $Repetitions) { $Repetitions = $cfg.Comparison.repetitions }

    Write-Step 'Checks'
    if (-not $DryRun) { Assert-LlmPower $mach.gpuUuid; $clock = Lock-LlmClock $mach.gpuUuid }
    $hardware = Get-BenchHardware $mach; $hardware | Add-Member clockLocked $clock; Write-Host "  $($hardware.card), limit $($hardware.powerLimitW) W out of $($hardware.cardMaxPowerW) W possible, driver $($hardware.driver), stop at $($mach.maxTemperatureC) C, priority $($mach.priority)"
    $mod = Resolve-LlmModel -Model $Model -Draft $Draft -OllamaFolder $mach.ollamaFolder
    $mod | Add-Member converted (Get-BenchConverted $mach $mod)
    Assert-LlmFits ($mod.sizeGB * 1e9) $mach $mod.name
    Write-Host "  $($mod.name): $($mod.architecture) ($($mod.kind)), $($mod.sizeGB) GB, speculation: $($mod.speculation)"
    if ($mod.nativeContext -and $mod.nativeContext -lt $budget.context) { throw "The model accepts $($mod.nativeContext) tokens, the budget requires $($budget.context)." }
    $wanted = if ($Engines) { Split-List $Engines } else { @($cfg.Comparison.engines.PSObject.Properties.Name | Where-Object { $x = Get-LlmProp $cfg.Comparison.onRequest $_; if ($x) { Write-Host "  ${_}: excluded by default. $x" }; -not $x }) }
    $table = @{}; $kept = @()
    foreach ($n in $wanted) {
        $d = Get-LlmProp $cfg.Engines $n; if (-not $d) { throw "Engine '$n' is missing from config\engines.json." }
        $arch = @(Get-LlmProp $d 'architectures' @())
        if ($arch.Count -and $arch -notcontains $mod.architecture) { Write-Host "  ${n}: excluded, it does not support architecture $($mod.architecture)."; continue }
        if ($d.type -eq 'strata-moe' -and -not $mod.converted) { Write-Host "  ${n}: excluded, the model is not converted for it (machine.json, convertedModels)."; continue }
        $exe = Install-LlmEngine -Config $cfg -Name $n -DryRun:$DryRun
        $table[$n] = [pscustomobject]@{ name = $n; type = $d.type; version = $d.version; exe = $exe; environment = Get-LlmProp $d 'environment'; ramCapMiB = Get-LlmProp $d 'ramCapMiB' 0 }; $kept += $n; Write-Host "  $n $($d.version) : $exe"
    }
    if ($kept.Count -eq 0) { throw 'No usable engine for this model.' }
    $trials = @(New-BenchTrials -Comparison $cfg.Comparison -Model $mod -Context $budget.context -Engines $kept -Factors (Split-List $Factors))
    if ($NoFactors) { $trials = @($trials | Where-Object { $_.role -ne 'factor' }) }
    foreach ($e in $trials) { [void](New-BenchArguments $table[$e.engine].type $mod $e.settings $mach) }   # an unknown option is refused before any loading
    $script:planned = $trials.Count * $Repetitions; $script:done = 0; $script:measurements = 0; $script:seconds = 0.0; $script:thermalStops = 0
    Write-Host "  $($trials.Count) settings x $Repetitions repetitions = $($script:planned) trials, about $([math]::Round($script:planned * $cfg.Comparison.estimatedTrialS / 3600, 1)) h (estimate), plus combinations and quality."
    if ($DryRun) {
        Write-Step 'Dry run'
        foreach ($e in $trials) { Write-Host "  $($e.id)" }
        foreach ($n in $kept) { $e = @($trials | Where-Object { $_.engine -eq $n -and $_.role -eq 'reference' })[0]; Write-Host "`n  Reference command, ${n}:`n  $((New-BenchArguments $table[$n].type $mod $e.settings $mach) -join ' ')" }
        $code = 0; exit 0
    }

    $ctx = @{ cfg = $cfg; mod = $mod; budget = $budget; engines = $table; folder = $folder }
    $textsFile = Join-Path $folder 'texts.json'; $campaignFile = Join-Path $folder 'campaign.json'; $launched = $true
    $sha = { param($f) if (-not $f) { return $null }; if ((Split-Path -Leaf $f) -match '^sha256-([0-9a-f]{64})$') { $Matches[1] } else { @(Get-LlmModelFiles $f | ForEach-Object { (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash.ToLower() }) -join ' ' } }
    $fingerprints = [ordered]@{ model = & $sha $mod.files.model; draft = & $sha $mod.files.draft }
    $info = [ordered]@{}; foreach ($n in $kept) { $info[$n] = [pscustomobject]@{ version = $table[$n].version; sha256 = (& $sha $table[$n].exe); environment = $table[$n].environment; ramCapMiB = $table[$n].ramCapMiB } }
    if (Test-Path -LiteralPath $campaignFile) {
        # Continuing: same model, budget and engines, otherwise the trials would not be comparable.
        $a = Read-LlmJson $campaignFile
        if ($a.fingerprints.model -ne $fingerprints.model -or $a.budget.sha256 -ne $budget.sha256) { throw "Campaign '$Campaign' uses another model or another budget. Choose another name." }
        if ([bool](Get-LlmProp $a.hardware 'clockLocked') -ne $clock -or $a.hardware.ecc -ne $hardware.ecc) { throw "Campaign '$Campaign' started with another clock or ECC setting. Continue it under the same conditions." }
        foreach ($p in $a.engines.PSObject.Properties) { if (-not $info.Contains($p.Name)) { $info[$p.Name] = $p.Value } elseif ($info[$p.Name].sha256 -ne $p.Value.sha256) { throw "Engine $($p.Name) has changed since campaign '$Campaign' started." } }
    }
    Write-LlmJson $campaignFile ([ordered]@{ name = $Campaign; start = $start.ToString('s'); model = [pscustomobject]@{ name = $mod.name; architecture = $mod.architecture; kind = $mod.kind; sizeGB = $mod.sizeGB; speculation = $mod.speculation }
        fingerprints = $fingerprints; hardware = $hardware; budget = $budget; engines = $info; repetitions = $Repetitions; bench = $cfg.Bench; comparison = $cfg.Comparison })

    if (-not (Test-Path -LiteralPath $textsFile)) {
        Write-Step 'Preparing the texts'
        $exe = Install-LlmEngine -Config $cfg
        [void](Start-LlmServer -Exe $exe -Arguments (New-LlmArguments $mod @{ context = $budget.context; kv = 'f16'; speculation = 'none'; draftTokens = 0; gpuSampler = $false; ngram = $false; table = 'vram' } $mach) -Machine $mach -TimeoutS $cfg.Bench.loadTimeoutS -Name 'texts')
        try { Write-LlmJson $textsFile @(New-BenchWorkloads $cfg $budget $mod.architecture) } finally { [void](Stop-LlmServer $mach) }
    }
    $texts = @(Read-LlmJson $textsFile | ForEach-Object { $_ })
    foreach ($c in $texts) { if ($c.group -in 'plan-step', 'audit') { Write-Host "  $($c.id): $(@($c.ids).Count) tokens to read, $($c.outputTokens) to write" } }
    $choice = { param($e) $g = @('warmup') + @($cfg.Comparison.workloads.$(if ($e.role -eq 'factor') { 'factor' } else { 'final' })); $texts | Where-Object { $g -contains $_.group } }

    for ($rep = 1; $rep -le $Repetitions; $rep++) {
        Write-Step "Block $rep of $Repetitions"
        Invoke-Series @(Get-BenchOrder $trials $cfg.Bench.seed $rep) $rep $choice
        [void](Write-BenchReport $folder $cfg)
    }
    $readAll = { @(Get-BenchSummary @(Get-ChildItem -LiteralPath (Join-Path $folder 'trials') -Filter '*.json' | ForEach-Object { $x = Read-LlmJson $_.FullName; foreach ($n in 'genTokS', 'stepTimeS', 'workloads', 'admissible', 'memory', 'sensors', 'loadS') { if (-not $x.PSObject.Properties[$n]) { $x | Add-Member $n $null } }; $x })) }
    if (-not $NoFactors) {
        $summary = & $readAll; $comb = @(foreach ($n in $kept) { New-BenchCombination $summary $n $cfg.Bench.gainMin })
        if ($comb.Count) { Write-Step 'Combination of the best settings'; $script:planned += $comb.Count * $Repetitions; for ($rep = 1; $rep -le $Repetitions; $rep++) { Invoke-Series $comb $rep $choice } }
    }
    if (-not $NoQuality) {
        Write-Step 'Answer quality'
        $summary = & $readAll
        $q = @(foreach ($n in $kept) { $b = Select-BenchBest $summary $n; if ($b) { [pscustomobject]@{ id = "${n}__quality"; engine = $n; role = 'quality'; factor = $b.id; level = ''; settings = $(if ($b.settings -is [hashtable]) { $b.settings } else { ConvertTo-BenchTable $b.settings }) } } })
        $script:planned += $q.Count
        if ($q.Count) { Invoke-Series $q 1 { param($e) $texts | Where-Object { $_.group -in 'warmup', 'quality' -or $_.group -like 'coding-*' } } }
    }
    # Strata returns token ids: they are converted to text to judge the answers.
    $missingText = @(Get-ChildItem -LiteralPath (Join-Path $folder 'trials') -Filter '*.json' | Where-Object { $x = Read-LlmJson $_.FullName; -not $x.error -and @($x.workloads | Where-Object { $_.ids -and -not $_.text }).Count })
    if ($missingText.Count) {
        Write-Step 'Converting the answers to text'
        $exe = Install-LlmEngine -Config $cfg
        [void](Start-LlmServer -Exe $exe -Arguments (New-LlmArguments $mod @{ context = 4096; kv = 'f16'; speculation = 'none'; draftTokens = 0; gpuSampler = $false; ngram = $false; table = 'vram' } $mach) -Machine $mach -TimeoutS $cfg.Bench.loadTimeoutS -Name 'texts')
        $toText = { param([int[]]$Ids) (Invoke-BenchApi $mach '/detokenize' @{ tokens = @($Ids) } $cfg.Bench.requestTimeoutS).content }; $cache = @{}
        try { foreach ($f in $missingText) { Write-LlmJson $f.FullName (Add-BenchText (Read-LlmJson $f.FullName) $toText $cache) } } finally { [void](Stop-LlmServer $mach) }
    }

    Write-Step 'Result'
    $r = Write-BenchReport $folder $cfg
    foreach ($n in $r.ranking) { $b = $r.bestSettings[$n]; Write-Host ("  {0,-16} step {1,6:N1} s, {2,6:N1} tok/s, {3} J/token, at most {4} W and {5} C: {6}" -f $n, $b.stepTimeS.mean, $b.genTokS.mean, $b.joulesPerToken, $b.maxPowerW, $b.maxTemperatureC, $b.trial) }
    foreach ($k in $r.quality.Keys) { Write-Host "  ${k}: $(@($r.quality[$k] | Where-Object { $_.passed }).Count) tasks passed out of $(@($r.quality[$k]).Count)" }
    foreach ($g in @($r.coding | Group-Object engine, mode)) { $ok = @($g.Group | Where-Object { $_.passed }); Write-Host "  coding, $($g.Name): $($ok.Count) of $($g.Count) programs correct, $([math]::Round(($g.Group | Measure-Object timeS -Sum).Sum / [math]::Max(1, $ok.Count), 1)) s per correct program" }
    Write-Host '  Token budget:'; Format-LlmBudget $budget | Write-Host
    Write-Host "  Tokens used: $($r.tokenUsage.read) read, $($r.tokenUsage.generated) generated, $($r.tokenUsage.total) in total"
    Write-Host "  Files : $folder"
    $code = if (@($r.failures).Count) { Write-Host "  $(@($r.failures).Count) failed trials: run the same command again to retry them." -ForegroundColor Yellow; 2 } else { 0 }
} catch {
    Write-Host "`nERROR: $($_.Exception.Message)" -ForegroundColor Red
    if ($_.Exception.Message -match 'thermal') { $code = 2 }
} finally {
    if ($launched) { [void](Stop-LlmServer $mach) }
    if ($clock) { Unlock-LlmClock $mach.gpuUuid }
    $env:LLM_GPU = $before   # -Gpu holds for this run, not for the window
    Write-Host ("Duration: {0:N1} min" -f ((Get-Date) - $start).TotalMinutes)
}
exit $code
