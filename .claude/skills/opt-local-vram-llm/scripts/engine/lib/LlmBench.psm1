# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

# ==============================================================================
# LlmBench.psm1 - Comparison of engines and settings, for publication.
# Principle: the same token ids for every engine, a fresh engine for every
# trial, one setting changed at a time, random order inside each block.
# ==============================================================================
Set-StrictMode -Version 2.0
Import-Module (Join-Path $PSScriptRoot 'LlmTools.psm1')
$script:Inv = [Globalization.CultureInfo]::InvariantCulture
$script:Utf8 = New-Object System.Text.UTF8Encoding($false)
$script:Memory = $null

# -------------------------------------------------------------- Trial plan ---

function ConvertTo-BenchTable($Item) { $h = @{}; foreach ($p in $Item.PSObject.Properties) { $h[$p.Name] = $p.Value }; $h }

function New-BenchTrials {
    <# Purpose: build the list of trials. Inputs: comparison configuration, model, context taken from the budget,
       requested engines, requested factors (all when empty). Output: trials (id, engine, role, factor, level,
       settings). Roles: base (no speculation), reference, factor. Details: `byKind.moe` and `byKind.dense` of an
       engine complete or replace its settings and levels, because the two kinds of model have different limits (small
       kernels for the first, memory bandwidth for the second). An empty list removes a factor. #>
    param([Parameter(Mandatory)]$Comparison, [Parameter(Mandatory)]$Model, [Parameter(Mandatory)][int]$Context, [Parameter(Mandatory)][string[]]$Engines, [string[]]$Factors)
    foreach ($name in $Engines) {
        $c = Get-LlmProp $Comparison.engines $name
        if (-not $c) { throw "Engine '$name' is missing from config\comparison.json." }
        $ref = ConvertTo-BenchTable $c.reference; $levels = [ordered]@{}; foreach ($f in $c.factors.PSObject.Properties) { $levels[$f.Name] = @($f.Value) }
        $own = Get-LlmProp (Get-LlmProp $c 'byKind') (Get-LlmProp $Model 'kind' '')
        if ($own) {
            foreach ($x in @((Get-LlmProp $own 'reference') | Where-Object { $_ } | ForEach-Object { $_.PSObject.Properties })) { $ref[$x.Name] = $x.Value }
            foreach ($x in @((Get-LlmProp $own 'factors') | Where-Object { $_ } | ForEach-Object { $_.PSObject.Properties })) { $levels[$x.Name] = @($x.Value) }
        }
        if ($ref.context -eq 'budget') { $ref.context = $Context }
        if ($ref.speculation -eq 'model') { $ref.speculation = $Model.speculation }
        $create = { param($Role, $Factor, $Level, $Settings) [pscustomobject]@{ id = $(if ($Role -eq 'factor') { "${name}__$Factor-$Level" -replace '[^\w.-]', '.' } else { "${name}__$Role" }); engine = $name; role = $Role; factor = $Factor; level = "$Level"; settings = $Settings } }
        if ($ref.speculation -in 'draft', 'mtp') { $b = $ref.Clone(); $b.speculation = 'none'; & $create 'base' '' '' $b }
        & $create 'reference' '' '' $ref
        foreach ($factorName in $levels.Keys) {
            $f = [pscustomobject]@{ Name = $factorName; Value = $levels[$factorName] }
            if ($Factors -and $Factors -notcontains $f.Name) { continue }
            if ($ref.speculation -notin 'draft', 'mtp' -and $Comparison.speculationFactors -contains $f.Name) { continue }
            foreach ($v in $f.Value) {
                if ($ref.ContainsKey($f.Name) -and "$($ref[$f.Name])" -eq "$v") { continue }
                $r = $ref.Clone(); $r[$f.Name] = $v; & $create 'factor' $f.Name $v $r
            }
        }
    }
}

function Get-BenchOrder {
    <# Purpose: shuffle the trials of one block. The same block number and seed always give the same order. #>
    param([Parameter(Mandatory)][object[]]$Trials, [Parameter(Mandatory)][int]$Seed, [Parameter(Mandatory)][int]$Block)
    $h = New-Object Random ($Seed * 1000 + $Block); $l = [object[]]$Trials.Clone()   # copy: the received list must not change
    for ($i = $l.Count - 1; $i -gt 0; $i--) { $j = $h.Next($i + 1); $t = $l[$i]; $l[$i] = $l[$j]; $l[$j] = $t }
    $l
}

# -------------------------------------------------------------------- Workloads ---

function Invoke-BenchApi($Machine, [string]$FilePath, $Body, [int]$TimeoutS) { Invoke-LlmHttp "http://$($Machine.host):$($Machine.port)$FilePath" $Body $TimeoutS }

function New-BenchWorkloads {
    <# Purpose: freeze the campaign texts, as text and as token ids. The llama.cpp server must be running. Inputs:
       configuration, budget, architecture of the model. Output: workloads (id, group, output size, ids, text). The model template contains
       the current date: without this freeze, two days would give two different texts. #>
    param([Parameter(Mandatory)]$Config, [Parameter(Mandatory)]$Budget, [string]$Architecture)
    $m = $Config.Machine; $d = $Config.Bench.requestTimeoutS
    $render = { param($Text, $Effort) (Invoke-BenchApi $m '/apply-template' @{ messages = @(@{ role = 'user'; content = $Text }); chat_template_kwargs = @{ reasoning_effort = $Effort } } $d).prompt }
    $tokens = { param($Text) @((Invoke-BenchApi $m '/tokenize' @{ content = $Text; add_special = $false; parse_special = $true } $d).tokens) }
    $create = { param($Id, $Group, $Output, $Text, $Effort) $t = & $render $Text $Effort; [pscustomobject]@{ id = $Id; group = $Group; outputTokens = $Output; ids = @(& $tokens $t); text = $t } }
    $eff = $Config.Bench.reasoningEffort
    & $create 'warmup' 'warmup' 32 'Say hello.' $eff
    foreach ($p in $Config.Bench.prompts) { & $create $p.id 'short' $Config.Bench.maxTokens $p.text $eff }
    $corpus = [IO.File]::ReadAllText((Get-LlmPath $Config.Comparison.corpus), $script:Utf8); $cj = @(& $tokens $corpus)
    foreach ($c in $Budget.workloads) {
        $g = $Config.Comparison.templates.($c.id).Replace('{task}', $Config.Bench.prompts[0].text)
        $frame = @(& $tokens (& $render $g.Replace('{corpus}', '') $eff)).Count; $n = $c.inputTokens - $frame
        if ($n -le 0) { throw "Budget '$($c.id)' is too small: the frame already takes $frame tokens." }
        if ($n -gt $cj.Count) { throw "Corpus too short: $($cj.Count) tokens, $n needed for '$($c.id)'." }
        $excerpt = (Invoke-BenchApi $m '/detokenize' @{ tokens = @($cj[0..($n - 1)]) } $d).content
        $o = & $create $c.id $c.id $c.outputTokens $g.Replace('{corpus}', $excerpt) $eff
        if ([math]::Abs($o.ids.Count - $c.inputTokens) -gt 0.01 * $c.inputTokens) { throw "Workload '$($c.id)': $($o.ids.Count) tokens instead of $($c.inputTokens)." }
        $o
    }
    foreach ($t in $Config.Quality.tasks) { & $create "q-$($t.id)" 'quality' $Config.Quality.maxTokens $t.prompt $Config.Quality.reasoningEffort }
    # Coding tasks, once per mode. Some templates have no 'off' level: the answer is then started after the thinking.
    $c = $Config.Coding; $marks = $c.thinkingOff.PSObject.Properties | Where-Object { $Architecture -like $_.Name } | Select-Object -First 1
    foreach ($mode in $c.maxTokens.PSObject.Properties) {
        if ($mode.Name -eq 'off' -and -not $marks) { throw "config\coding.json, thinkingOff: no entry for architecture '$Architecture'." }
        foreach ($t in $c.tasks) {
            $x = & $create "c-$($mode.Name)-$($t.id)" "coding-$($mode.Name)" $mode.Value $t.prompt $(if ($mode.Name -eq 'off') { $marks.Value.effort } else { $mode.Name })
            if ($mode.Name -eq 'off' -and $marks.Value.start -and -not $x.text.EndsWith($marks.Value.start)) { $x.text += $marks.Value.start; $x.ids = @(& $tokens $x.text) }
            $x
        }
    }
}

# ----------------------------------------------------------------------- Memory ---

$script:MemoryCode = {
    param($Root, $File, $PeriodMs, $MaxRam, $MaxShared)
    $streak = 0
    while ($true) {
        try {
            $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, WorkingSetSize, PeakWorkingSetSize -OperationTimeoutSec 20)
            $tree = @($Root); for ($i = 0; $i -lt $tree.Count; $i++) { $parent = $tree[$i]; $tree += @($all | Where-Object { $_.ParentProcessId -eq $parent -and $tree -notcontains [int]$_.ProcessId } | ForEach-Object { [int]$_.ProcessId }) }
            $mine = @($all | Where-Object { $tree -contains [int]$_.ProcessId })
            if (@($mine | Where-Object { $_.ProcessId -eq $Root }).Count -eq 0) { break }
            $gpu = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -OperationTimeoutSec 20 | Where-Object { $_.Name -match '^pid_(\d+)_' -and $tree -contains [int]$Matches[1] })
            $ram = [int](($mine | Measure-Object WorkingSetSize -Sum).Sum / 1MB); $part = if ($gpu.Count) { [int](($gpu | Measure-Object SharedUsage -Sum).Sum / 1MB) } else { 0 }
            $peak = [int](($mine | Measure-Object PeakWorkingSetSize -Sum).Sum / 1KB)  # Windows gives this one in KB
            [IO.File]::AppendAllText($File, "$((Get-Date).ToString('yyyy/MM/dd HH:mm:ss.fff', [Globalization.CultureInfo]::InvariantCulture)),$ram,$part,$peak`r`n")
            # Two consecutive readings above a limit: the engine is stopped at once, not reported afterwards.
            if (($MaxRam -and $ram -gt $MaxRam) -or ($MaxShared -and $part -gt $MaxShared)) { $streak++ } else { $streak = 0 }
            if ($streak -ge 2) {
                [IO.File]::WriteAllText($File + '.stop', "MEMORY STOP: RAM $ram MiB (limit $MaxRam), shared GPU memory $part MiB (limit $MaxShared).")
                & taskkill.exe /PID $Root /T /F | Out-Null; break
            }
        } catch { [IO.File]::AppendAllText($File + '.errors', "$($_.Exception.Message)`r`n") }
        Start-Sleep -Milliseconds $PeriodMs
    }
}

function Initialize-BenchMemory {
    # The first counter query of a session takes up to 20 s: it is made before the engine starts, not during loading.
    [void]@(Get-CimInstance Win32_Process -Property ProcessId, PeakWorkingSetSize -OperationTimeoutSec 60)
    [void]@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -OperationTimeoutSec 60)
}

function Start-BenchMemory([int]$Root, [string]$File, [int]$PeriodMs, [int]$MaxRam = 0, [int]$MaxShared = 0) {
    <# Purpose: record continuously, from launch, the RAM and shared GPU memory of the engine and its child
       processes, and stop the engine above a limit in MiB (0: no limit). The reason goes to <File>.stop. #>
    foreach ($f in $File, "$File.stop") { if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f } }
    $ps = [powershell]::Create(); [void]$ps.AddScript($script:MemoryCode.ToString()).AddArgument($Root).AddArgument($File).AddArgument($PeriodMs).AddArgument($MaxRam).AddArgument($MaxShared)
    [pscustomobject]@{ ps = $ps; task = $ps.BeginInvoke(); file = $File }
}

function Stop-BenchMemory($Reading, [datetime]$Ready) {
    <# Purpose: stop the recording and summarise it. Input: time when the model was ready. Output: peaks in MiB
       while loading and afterwards. The loading peak is the one kept by Windows since launch, read at the first
       reading after the model is ready: nothing is lost between two readings. Error: no reading at all, or none
       after loading. #>
    $Reading.ps.Stop(); $Reading.ps.Dispose()
    $l = @(if (Test-Path -LiteralPath $Reading.file) { Get-Content -LiteralPath $Reading.file | ForEach-Object { $c = $_ -split ','; [pscustomobject]@{ t = [datetime]::ParseExact($c[0], 'yyyy/MM/dd HH:mm:ss.fff', $script:Inv); ram = [int]$c[1]; part = [int]$c[2]; peak = [int]$c[3] } } })
    if ($l.Count -eq 0) { throw 'No memory reading for this trial.' }
    $max = { param($Batch, $Field) if (@($Batch).Count) { ($Batch | Measure-Object $Field -Maximum).Maximum } else { $null } }
    $after = @($l | Where-Object { $_.t -ge $Ready })
    if ($after.Count -eq 0) { throw 'No memory reading after loading for this trial.' }
    [pscustomobject][ordered]@{ readings = $l.Count; loadPeakRamMiB = $after[0].peak; maxRamMiB = & $max $after 'ram'; maxSharedMiB = & $max $l 'part' }
}

# ---------------------------------------------------------------------- Sensors ---

function Select-BenchReadings {
    <# Purpose: keep the card readings taken between two times. Inputs: CSV rows, start, end. #>
    param([AllowEmptyCollection()][string[]]$Rows, [datetime]$Start, [datetime]$Finish)
    $t = [datetime]::MinValue
    @($Rows | Where-Object { [datetime]::TryParseExact(("$_" -split ',')[0].Trim(), 'yyyy/MM/dd HH:mm:ss.fff', $script:Inv, 'None', [ref]$t) -and $t -ge $Start -and $t -le $Finish })
}

# --------------------------------------------------------------------- Adapters ---

function New-BenchArguments {
    <# Purpose: translate the common settings into the options of one engine. Inputs: engine type, model, settings,
       machine. Output: arguments. Error: setting unknown to this engine. #>
    param([Parameter(Mandatory)][string]$Type, [Parameter(Mandatory)]$Model, [Parameter(Mandatory)][hashtable]$Settings, [Parameter(Mandatory)]$Machine)
    $r = $Settings; $x = { param($v) [Convert]::ToString($v, $script:Inv) }
    $known = @{
        llama  = 'context speculation kv table ngram gpuSampler flash draftTokens pMin draftKv batch microBatch threads'
        ik     = 'context speculation kv table ngram gpuSampler flash draftTokens pMin draftKv batch microBatch threads'
        strata = 'context speculation kv kvSwa draftTokens suffix prefillChunk fastExp'
        'strata-moe' = 'context speculation kv draftTokens pMin prefillChunk vramReserveMiB'
        ollama = 'context speculation kv flash microBatch threads'
    }[$Type]
    if (-not $known) { throw "Unknown engine type: $Type" }
    foreach ($k in $r.Keys) { if ($k -like 'env:*' -and $Type -ne 'ollama') { continue }; if (($known -split ' ') -notcontains $k) { throw "Setting '$k' is unknown to engine $Type." } }
    switch ($Type) {
        'llama' { return New-LlmArguments $Model $r $Machine }
        'ik' {
            if ($r.table -ne 'vram') { throw "ik_llama.cpp: only table = 'vram' is supported." }
            if ($r.ContainsKey('gpuSampler') -and $r.gpuSampler) { throw "ik_llama.cpp has no sampling on the card." }
            $a = @('-m', $Model.files.model, '--alias', $Model.name, '-ngl', '99', '-c', "$($r.context)", '-np', '1', '-fa', $(if ($r.ContainsKey('flash') -and -not $r.flash) { 'off' } else { 'on' }),
                '-ctk', $r.kv, '-ctv', $r.kv, '--jinja', '--host', $Machine.host, '--port', "$($Machine.port)", '--no-mmap', '-ot', 'token_embd=CUDA0', '-cram', "$($Machine.cacheRamMiB)", '--ctx-checkpoints', "$($Machine.checkpoints)")
            if ($r.speculation -eq 'draft') {
                $t = (Get-LlmDraftType $Model.files.draft) -replace '^draft-', '' -replace '^simple$', 'draft' -replace '^dflash2$', 'dflash'
                $o = "${t}:n_max=$($r.draftTokens)"; if ($r.ContainsKey('pMin')) { $o += ",p_min=$(& $x $r.pMin)" }
                $a += @('-md', $Model.files.draft, '-ngld', '99', '--spec-type', $o)
            } elseif ($r.speculation -eq 'mtp') { $a += @('--spec-type', "mtp:n_max=$($r.draftTokens)") }
            if ($r.ContainsKey('ngram') -and $r.ngram) { $a += @('--spec-type', 'ngram-mod') }
            foreach ($o in @(@('batch', '-b'), @('microBatch', '-ub'), @('threads', '-t'), @('draftKv', '-ctkd'), @('draftKv', '-ctvd'))) { if ($r.ContainsKey($o[0])) { $a += @($o[1], (& $x $r[$o[0]])) } }
            return $a
        }
        'strata' {
            # Everything stays on the card: no layer computed by the CPU, no selector table in RAM, no elastic memory.
            $a = @('--model', $Model.files.model, '--gpus', '1', '--ctx', "$($r.context)", '--kv', $r.kv, '--cpu-ffn', '0', '--host-selector', '0', '--elastic', '0')
            if ($r.speculation -eq 'draft') { $a += @('--draft', $Model.files.draft, '--draft-k', "$($r.draftTokens)") }
            foreach ($o in @(@('kvSwa', '--kv-swa'), @('suffix', '--suffix'), @('prefillChunk', '--prefill-chunk'))) { if ($r.ContainsKey($o[0])) { $a += @($o[1], "$($r[$o[0]])") } }
            if ($r.ContainsKey('fastExp') -and $r.fastExp) { $a += '--fast-exp2' }
            return $a
        }
        'strata-moe' {
            # Everything on the card: experts cached in VRAM, per-layer embedding rows read from the disk, no kept conversation.
            $d = Get-LlmProp $Model 'converted'; if (-not $d) { throw "$($Model.name) is not converted for Strata (machine.json, convertedModels)." }
            $a = @('--pack', "$d\pack", '--native', "$d\trunk40.gguf", '--native-dense-gguf', "$d\trunk40.gguf", '--ple-gguf', $Model.files.model, '--expert-profile', "$d\expert-profile.bin", '--expert-cache', 'auto',
                '--max-context', "$($r.context)", '--kv', $r.kv, '--prefill', "$($r.prefillChunk)", '--vram-reserve-mib', "$($r.vramReserveMiB)", '--mmap-experts', '--pool-workers', '1', '--ple-io', 'direct', '--prompt-cache', '0', '--conversation-cache-mib', '0')
            if ($r.speculation -eq 'mtp') { $a += @('--mtp', "$d\mtp", '--spec', "$($r.draftTokens)"); if ($r.ContainsKey('pMin')) { $a += @('--spec-min-p', (& $x $r.pMin)) } }
            return $a
        }
        'ollama' { return @('serve') }
    }
}

function Get-BenchConverted($Machine, $Model) {
    # Folder of the model converted for Strata, found by the fingerprint in the name of the Ollama file. $null: none.
    if ((Split-Path -Leaf $Model.files.model) -notmatch '^sha256-([0-9a-f]{64})$') { return $null }
    $d = Get-LlmProp (Get-LlmProp $Machine 'convertedModels') $Matches[1]; if (-not $d) { return $null }
    foreach ($f in 'trunk40.gguf', 'expert-profile.bin', 'pack', 'mtp') { if (-not (Test-Path -LiteralPath (Join-Path $d $f))) { throw "Converted model incomplete: $(Join-Path $d $f) is missing." } }
    $d
}

function Get-BenchEnvironment([hashtable]$Settings, $Fixed) {
    # Settings named env:NAME are switches that the engine reads from its environment. A level '' leaves it unset.
    # Fixed: switches of the engine for every trial (config\engines.json); a setting wins over them.
    $e = @{}; if ($Fixed) { foreach ($p in $Fixed.PSObject.Properties) { $e[$p.Name] = "$($p.Value)" } }
    foreach ($k in $Settings.Keys) { if ($k -like 'env:*') { $e.Remove($k.Substring(4)) } }
    foreach ($k in $Settings.Keys) { if ($k -like 'env:*' -and "$($Settings[$k])" -ne '') { $e[$k.Substring(4)] = "$($Settings[$k])" } }; $e
}

function New-BenchMeasure($Workload, [datetime]$Start, [datetime]$Finish, [int]$Read, [double]$ReadS, [int]$Tokens, [double]$GenS, $Accepted, $Proposed, [string]$Text, $Ids, $Stream) {
    [pscustomobject]@{ workload = $Workload.id; group = $Workload.group; start = $Start; finish = $Finish; readTokens = $Read; readS = $ReadS; tokens = $Tokens; genS = $GenS; limit = $Workload.outputTokens
        acceptance = $(if ($Proposed) { [math]::Round($Accepted / $Proposed, 4) } else { $null }); text = $Text; ids = $Ids; stream = $Stream; promptEnd = (Get-BenchPromptEnd (Get-LlmProp $Workload 'text' '')) }
}

function Get-BenchPromptEnd([string]$Text) { $Text.Substring([math]::Max(0, $Text.Length - 40)) }

function New-BenchStream([double[]]$Ms, [int[]]$Counts, [string[]]$Pieces) {
    # Arrival of each piece of the answer: milliseconds since the request, tokens in the piece, text. The numbers are
    # stored as one string: thousands of JSON lines otherwise.
    [pscustomobject]@{ ms = (@($Ms | ForEach-Object { $_.ToString('F2', $script:Inv) }) -join ' '); tokens = ($Counts -join ' '); pieces = $Pieces }
}

function Invoke-BenchStream($Machine, [string]$FilePath, $Body, [int]$TimeoutS) {
    # Streamed request: every line is stamped on arrival, then parsed afterwards so that parsing delays nothing.
    [LlmHttpStream]::Post("http://$($Machine.host):$($Machine.port)$FilePath", (ConvertTo-Json -InputObject $Body -Depth 10 -Compress), $TimeoutS)
}

function ConvertFrom-BenchSse {
    <# Purpose: read the streamed answer of llama.cpp or ik_llama.cpp. Inputs: stamped answer, workload. Output:
       measure with the arrival of every piece. Details: `predicted_n` is cumulative, so a token held back by the
       server (incomplete character) is counted with the next piece. Error: refusal, or answer without a last line. #>
    param([Parameter(Mandatory)]$Reply, [Parameter(Mandatory)]$Workload)
    $ms = New-Object Collections.Generic.List[double]; $n = New-Object Collections.Generic.List[int]; $p = New-Object Collections.Generic.List[string]; $seen = 0; $last = $null
    foreach ($l in $Reply.Lines) {
        if ($l.Text -notmatch '^(data|error): ?(.*)$') { continue }
        $body = $Matches[2]; if ($body -eq '[DONE]') { continue }
        $o = $body | ConvertFrom-Json
        if ($Matches[1] -eq 'error' -or (Get-LlmProp $o 'error')) { throw "The engine refused '$($Workload.id)': $($body.Substring(0, [math]::Min(300, $body.Length)))" }
        $t = Get-LlmProp $o 'timings'; if (-not $t) { continue }
        if ($t.predicted_n -gt $seen -or $o.content) { $ms.Add($l.Ms); $n.Add([math]::Max(0, $t.predicted_n - $seen)); $p.Add([string]$o.content); $seen = [math]::Max($seen, $t.predicted_n) }
        if (Get-LlmProp $o 'stop' $false) { $last = $o }
    }
    if (-not $last) { throw "The answer to '$($Workload.id)' is incomplete." }
    $t = $last.timings
    New-BenchMeasure $Workload $Reply.Start $Reply.Start.AddMilliseconds($Reply.TotalMs) $t.prompt_n ($t.prompt_ms / 1000) $t.predicted_n ($t.predicted_ms / 1000) (Get-LlmProp $t 'draft_n_accepted' 0) (Get-LlmProp $t 'draft_n' 0) ($p -join '') $null (New-BenchStream $ms $n $p)
}

function ConvertFrom-BenchNdjson {
    <# Purpose: read the streamed answer of Ollama. Inputs: stamped answer, workload. Output: measure. Details: one
       line is counted as one token, because Ollama does not give the count. Error: refusal or incomplete answer. #>
    param([Parameter(Mandatory)]$Reply, [Parameter(Mandatory)]$Workload)
    $ms = New-Object Collections.Generic.List[double]; $n = New-Object Collections.Generic.List[int]; $p = New-Object Collections.Generic.List[string]; $x = $null
    foreach ($l in $Reply.Lines) {
        $o = $l.Text | ConvertFrom-Json
        if (Get-LlmProp $o 'error') { throw "The engine refused '$($Workload.id)': $($o.error)" }
        if ($o.response) { $ms.Add($l.Ms); $n.Add(1); $p.Add([string]$o.response) }
        if ($o.done) { $x = $o }
    }
    if (-not $x) { throw "The answer to '$($Workload.id)' is incomplete." }
    $m = New-BenchMeasure $Workload $Reply.Start $Reply.Start.AddMilliseconds($Reply.TotalMs) (Get-LlmProp $x 'prompt_eval_count' 0) ((Get-LlmProp $x 'prompt_eval_duration' 0) / 1e9) $x.eval_count ($x.eval_duration / 1e9) 0 0 ($p -join '') $null (New-BenchStream $ms $n $p)
    $m | Add-Member -PassThru engineLoadS ((Get-LlmProp $x 'load_duration' 0) / 1e9)
}

function ConvertFrom-BenchStrata {
    <# Purpose: read the answer of Strata: `T <id>` lines, then `DONE produced prompt promptMs decodeMs finish accepted
       offered cached`. Inputs: stamped answer, workload. Output: measure; the text is added later from the ids.
       Error: no speed, or a number of tokens that does not match. #>
    param([Parameter(Mandatory)]$Reply, [Parameter(Mandatory)]$Workload)
    $ms = New-Object Collections.Generic.List[double]; $ids = New-Object Collections.Generic.List[int]; $f = $null
    foreach ($l in $Reply.Lines) {
        if ($l.Text.StartsWith('T ')) { $ms.Add($l.Ms); $ids.Add([int]$l.Text.Substring(2)) } elseif ($l.Text.StartsWith('DONE ')) { $f = $l.Text -split ' ' }
    }
    if (-not $f -or $f.Count -lt 9) { throw "Strata did not process '$($Workload.id)'." }
    $v = { param($i) [double]::Parse($f[$i], $script:Inv) }; $produced = [int]$f[1]; $read = [int]$f[2] - [int]$f[8]
    if ($produced -ne $ids.Count) { throw "Strata announces $produced tokens for '$($Workload.id)' and sent $($ids.Count)." }
    if ((& $v 3) -le 0 -or (& $v 4) -le 0) { throw "Strata gave no speed for '$($Workload.id)'." }
    New-BenchMeasure $Workload $Reply.Start $Reply.Start.AddMilliseconds($Reply.TotalMs) $read ((& $v 3) / 1000) $produced ((& $v 4) / 1000) ([int]$f[6]) ([int]$f[7]) '' @($ids) (New-BenchStream $ms @($ids | ForEach-Object { 1 }) $null)
}

function Invoke-BenchServer($Ctx, $Engine, $Trial, [object[]]$Workloads, $OnLaunch) {
    # llama.cpp and ik_llama.cpp: same API, the text is sent as token ids.
    $m = $Ctx.cfg.Machine; $b = $Ctx.cfg.Bench
    $s = Start-LlmServer -Exe $Engine.exe -Arguments (New-BenchArguments $Engine.type $Ctx.mod $Trial.settings $m) -Machine $m -TimeoutS $b.loadTimeoutS -Name $Trial.id -Environment (Get-BenchEnvironment $Trial.settings (Get-LlmProp $Engine 'environment')) -OnLaunch $OnLaunch
    $ready = Get-Date
    $l = foreach ($c in $Workloads) {
        ConvertFrom-BenchSse (Invoke-BenchStream $m '/completion' @{ prompt = $c.ids; n_predict = $c.outputTokens; temperature = 0; seed = $b.seed; cache_prompt = $false; stream = $true; timings_per_token = $true } $b.requestTimeoutS) $c
    }
    [pscustomobject]@{ ready = $ready; loadS = $s.loadS; measurements = @($l) }
}

function Invoke-BenchOllama($Ctx, $Engine, $Trial, [object[]]$Workloads, $OnLaunch) {
    # Separate Ollama instance, on our port. OLLAMA_NOPRUNE: it must not delete any model file.
    $m = $Ctx.cfg.Machine; $b = $Ctx.cfg.Bench; $r = $Trial.settings; [void](New-BenchArguments 'ollama' $Ctx.mod $r $m)
    if ($Ctx.mod.source -match '\.gguf$') { throw 'Ollama: only an Ollama tag can be measured.' }
    # Vulkan ignores CUDA_VISIBLE_DEVICES and would expose the second card of the laptop: it is disabled.
    $vars = @{ OLLAMA_VULKAN = '0'; GGML_VK_VISIBLE_DEVICES = '-1'; OLLAMA_HOST = "$($m.host):$($m.port)"; OLLAMA_NOPRUNE = '1'; OLLAMA_NUM_PARALLEL = '1'; OLLAMA_MAX_LOADED_MODELS = '1'; OLLAMA_KEEP_ALIVE = '-1'
        OLLAMA_KV_CACHE_TYPE = $r.kv; OLLAMA_FLASH_ATTENTION = $(if ($r.flash) { '1' } else { '0' }); OLLAMA_CONTEXT_LENGTH = "$($r.context)" }
    $s = Start-LlmServer -Exe $Engine.exe -Arguments @('serve') -Machine $m -TimeoutS $b.loadTimeoutS -Name $Trial.id -Environment $vars -Health '/api/version' -Deferred -OnLaunch $OnLaunch
    $opt = @{ num_ctx = $r.context; num_batch = $r.microBatch; num_gpu = 999; use_mmap = $false; temperature = 0; seed = $b.seed }
    if ($r.ContainsKey('threads')) { $opt.num_thread = $r.threads }
    $ready = $null; $loadS = 0
    $l = foreach ($c in $Workloads) {
        $o = $opt.Clone(); $o.num_predict = $c.outputTokens
        $x = ConvertFrom-BenchNdjson (Invoke-BenchStream $m '/api/generate' @{ model = $Ctx.mod.source; prompt = $c.text; raw = $true; stream = $true; keep_alive = -1; options = $o } $b.requestTimeoutS) $c
        if (-not $ready) { $ready = Get-Date; $loadS = [math]::Round($x.engineLoadS + $s.loadS, 1); Assert-LlmIsolation -ProcessId (Get-LlmProcessTree $s.processId) -Uuid $m.gpuUuid }
        $x
    }
    [pscustomobject]@{ ready = $ready; loadS = $loadS; measurements = @($l) }
}

function Invoke-BenchStrata($Ctx, $Engine, $Trial, [object[]]$Workloads, $OnLaunch) {
    # Strata has no HTTP API: it is driven by lines on its standard input, one request at a time.
    $m = $Ctx.cfg.Machine; $b = $Ctx.cfg.Bench; $d = Get-Date
    $s = Start-LlmServer -Exe $Engine.exe -Arguments (@(New-BenchArguments $Engine.type $Ctx.mod $Trial.settings $m) + '--serve') -Machine $m -TimeoutS $b.loadTimeoutS -Name $Trial.id -Environment (Get-BenchEnvironment $Trial.settings (Get-LlmProp $Engine 'environment')) -Health '' -Deferred -Interactive -RamCapMiB (Get-LlmProp $Engine 'ramCapMiB' 0) -OnLaunch $OnLaunch
    $talk = $s.talk
    try {
        [void]$talk.Ask($null, 'READY', $b.loadTimeoutS); $ready = Get-Date
        Assert-LlmIsolation -ProcessId $s.processId -Uuid $m.gpuUuid
        $l = foreach ($c in $Workloads) { ConvertFrom-BenchStrata ($talk.Ask("GEN $($c.outputTokens) temperature=0 cache_prompt=0 $($c.ids -join ',')", 'DONE', $b.requestTimeoutS)) $c }
    } catch {
        # The engine explains itself in its log, not in the line protocol.
        $t = ''; $log = Get-LlmPath 'state\server.log'
        if ($_.Exception.Message -match 'The engine stopped' -and (Test-Path -LiteralPath $log)) { $f = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite'); try { $t = (New-Object IO.StreamReader($f, $script:Utf8)).ReadToEnd().Trim() } finally { $f.Dispose() } }
        throw "Strata: $($_.Exception.Message) $($t.Substring([math]::Max(0, $t.Length - 400)))"
    } finally { [void](Stop-LlmServer $m); $talk.Dispose() }
    Assert-LlmTemperature
    [pscustomobject]@{ ready = $ready; loadS = [math]::Round(($ready - $d).TotalSeconds, 1); measurements = @($l) }
}

function Add-BenchText {
    <# Purpose: write the text of the answers that an engine gave as token ids. Inputs: trial (read from JSON), function
       that converts a list of ids to text, cache of single ids (completed here). Output: the trial, changed. Details:
       the whole text is converted at once; the pieces, one id at a time, are only used to find the phases. #>
    param([Parameter(Mandatory)]$Trial, [Parameter(Mandatory)][scriptblock]$ToText, [Parameter(Mandatory)][hashtable]$Cache)
    foreach ($c in $Trial.workloads) {
        if (-not $c.ids -or $c.text) { continue }
        $c.text = & $ToText @($c.ids); $s = Get-LlmProp $c 'stream'; if (-not $s) { continue }
        $s.pieces = @(foreach ($i in $c.ids) { if (-not $Cache.ContainsKey($i)) { $Cache[$i] = [string](& $ToText @($i)) }; $Cache[$i] })
    }
    $Trial
}

# ----------------------------------------------------------------------- Phases ---

function Get-BenchPieces([string[]]$Pieces, [string]$PromptEnd, $Marks) {
    <# Purpose: give the phase of every piece of an answer. Inputs: pieces, end of the prompt, marks (thinkingStarts,
       thinkingEnds: regular expressions, codeFence). Output: phases ('thinking', 'text' or 'code', one per piece),
       and whether the thinking and the code are closed. A piece belongs to the phase where it starts. #>
    $all = $Pieces -join ''; $end = 0; $thinkingDone = $true
    $starts = @($Marks.thinkingStarts | Where-Object { [regex]::IsMatch($PromptEnd, "(?:$_)\s*$") -or [regex]::IsMatch($all, "^\s*(?:$_)") })
    if ($starts.Count) {
        $x = @($Marks.thinkingEnds | ForEach-Object { [regex]::Match($all, $_) } | Where-Object { $_.Success } | Sort-Object Index)
        if ($x.Count) { $end = $x[0].Index + $x[0].Length } else { $end = $all.Length; $thinkingDone = $false }
    }
    # A fence opens the code and the next one closes it. The closing fence itself belongs to the code.
    $fences = @([regex]::Matches($all.Substring($end), "(?m)^[ \t]*$([regex]::Escape($Marks.codeFence))") | ForEach-Object { $_ })
    $code = New-Object Collections.Generic.List[object]
    for ($i = 0; $i -lt $fences.Count; $i += 2) { $code.Add(@(($end + $fences[$i].Index), $(if ($i + 1 -lt $fences.Count) { $end + $fences[$i + 1].Index + $fences[$i + 1].Length } else { [int]::MaxValue }))) }
    $at = 0; $k = 0
    $names = foreach ($p in $Pieces) {
        while ($k -lt $code.Count -and $at -ge $code[$k][1]) { $k++ }
        if ($at -lt $end) { 'thinking' } elseif ($k -lt $code.Count -and $at -ge $code[$k][0]) { 'code' } else { 'text' }
        $at += $p.Length
    }
    [pscustomobject]@{ names = @($names); thinkingDone = $thinkingDone; codeDone = $fences.Count % 2 -eq 0 }
}

function Get-BenchPhases {
    <# Purpose: time, speed, energy and sensors of each phase of one text. Inputs: workload of a trial, card readings of
       the trial, marks. Output: one row per phase present: prompt, firstToken, thinking, text, code, generation, total.
       Details: the time of a phase is the sum of the waits before each of its pieces, so interleaved text and code are
       separated. The first piece only counts the wait after the prompt. A trial recorded without stamps gives prompt,
       generation and total only. #>
    param([Parameter(Mandatory)]$Workload, [AllowEmptyCollection()][string[]]$Rows, $Marks)
    $w = $Workload; $start = [datetime]::Parse($w.start, $script:Inv, 'RoundtripKind'); $finish = [datetime]::Parse($w.finish, $script:Inv, 'RoundtripKind')
    $readings = @(foreach ($r in (Select-BenchReadings $Rows $start $finish)) { [pscustomobject]@{ ms = ([datetime]::ParseExact(("$r" -split ',')[0].Trim(), 'yyyy/MM/dd HH:mm:ss.fff', $script:Inv) - $start).TotalMilliseconds; row = $r } })
    $duration = ($finish - $start).TotalSeconds; $readS = if ($w.readTokS) { $w.readTokens / $w.readTokS } else { 0.0 }; $limit = Get-LlmProp $w 'limit'; $stopped = $limit -and $w.tokens -lt $limit
    $row = {
        param($Phase, $Complete, $Tokens, [double]$Seconds, $Gaps, $Kept, [double]$FromMs, [double]$ToMs)
        $k = ConvertFrom-LlmSensors @($Kept | ForEach-Object { $_.row }); $g = @($Gaps | Sort-Object)
        $speed = if ($Tokens -and $Seconds -gt 0) { $Tokens / $Seconds } else { $null }
        [pscustomobject][ordered]@{ phase = $Phase; complete = $Complete; tokens = $Tokens; durationS = [math]::Round($Seconds, 3); tokS = $(if ($speed) { [math]::Round($speed, 2) } else { $null }); sharePct = [math]::Round(100 * $Seconds / $duration, 1)
            medianGapMs = $(if ($g.Count) { [math]::Round((Get-LlmMedian $g), 2) } else { $null }); jitterMs = $(if ($g.Count -gt 1) { [math]::Round((Get-BenchStat $g).stdDev, 2) } else { $null }); p95GapMs = $(if ($g.Count) { [math]::Round($g[[math]::Ceiling(0.95 * $g.Count) - 1], 2) } else { $null }); maxGapMs = $(if ($g.Count) { [math]::Round($g[-1], 2) } else { $null })
            readings = @($Kept).Count; sensors = $k; from = $start.AddMilliseconds($FromMs); to = $start.AddMilliseconds($ToMs)
            joulesPerToken = $(if ($k -and $speed) { [math]::Round($k.powerW.mean / $speed, 3) } else { $null }) }
    }
    if ($readS -gt 0) { & $row 'prompt' $true $w.readTokens $readS @() @($readings | Where-Object { $_.ms -le 1000 * $readS }) 0 (1000 * $readS) }
    $s = Get-LlmProp $w 'stream'
    if ($s -and $s.ms) {
        $ms = @($s.ms -split ' ' | ForEach-Object { [double]::Parse($_, $script:Inv) }); $n = @($s.tokens -split ' ' | ForEach-Object { [int]$_ })
        & $row 'firstToken' $true $null ($ms[0] / 1000) @() @($readings | Where-Object { $_.ms -le $ms[0] }) 0 $ms[0]
        # Ollama counts lines, not tokens: the total of the engine corrects the scale (1 for the other engines).
        $sum = ($n | Measure-Object -Sum).Sum; $scale = if ($sum) { $w.tokens / $sum } else { 1.0 }
        $gap = New-Object double[] $ms.Count; $before = [math]::Min($ms[0], 1000 * $readS); for ($i = 0; $i -lt $ms.Count; $i++) { $gap[$i] = $ms[$i] - $before; $before = $ms[$i] }
        if (@($s.pieces).Count -eq $ms.Count) {
            $f = Get-BenchPieces @($s.pieces) (Get-LlmProp $w 'promptEnd' '') $Marks; $j = 0
            $at = foreach ($r in ($readings | Where-Object { $_.ms -gt 1000 * $readS -and $_.ms -le $ms[-1] })) { while ($ms[$j] -lt $r.ms) { $j++ }; [pscustomobject]@{ phase = $f.names[$j]; row = $r.row } }
            foreach ($name in 'thinking', 'text', 'code') {
                $i = @(0..($ms.Count - 1) | Where-Object { $f.names[$_] -eq $name }); if ($i.Count -eq 0) { continue }
                $done = switch ($name) { 'thinking' { $f.thinkingDone } 'code' { $f.codeDone } default { [bool]$stopped } }
                & $row $name $done ([int][math]::Round($scale * ($n[$i] | Measure-Object -Sum).Sum)) (($gap[$i] | Measure-Object -Sum).Sum / 1000) $gap[$i] @($at | Where-Object { $_.phase -eq $name }) ($ms[$i[0]] - $gap[$i[0]]) $ms[$i[-1]]
            }
        }
        & $row 'generation' ([bool]$stopped) $w.tokens (($gap | Measure-Object -Sum).Sum / 1000) $gap @($readings | Where-Object { $_.ms -gt 1000 * $readS -and $_.ms -le $ms[-1] }) (1000 * $readS) $ms[-1]
    } elseif ($w.genTokS) { & $row 'generation' ([bool]$stopped) $w.tokens ($w.tokens / $w.genTokS) @() @($readings | Where-Object { $_.ms -gt 1000 * $readS }) (1000 * $readS) (1000 * $duration) }
    & $row 'total' ([bool]$stopped) ($w.readTokens + $w.tokens) $duration @() $readings 0 (1000 * $duration)
}

function Get-BenchLines([string]$File) { if (Test-Path -LiteralPath $File) { [IO.File]::ReadAllLines($File) } }

function Get-BenchSensorColumns($Sensors, $Hardware) {
    <# Purpose: every quantity read on the card, as columns: minimum, mean and maximum, then the shares that show how
       close the card is to its limits. Inputs: summary of the readings (or nothing), hardware of the campaign.
       Output: ordered table, always with the same columns. #>
    $o = [ordered]@{}; $v = { param($n, $s) if ($Sensors) { $Sensors.$n.$s } else { $null } }
    foreach ($c in @(@('powerW', 'PowerW'), @('temperatureC', 'TemperatureC'), @('clockMHz', 'ClockMHz'), @('memoryMHz', 'MemoryClockMHz'), @('computeUsagePct', 'GpuPct'), @('memoryUsagePct', 'MemoryPct'), @('vramMiB', 'VramMiB'))) { foreach ($s in 'min', 'mean', 'max') { $o["$s$($c[1])"] = & $v $c[0] $s } }
    $share = { param($n, $limit) $x = & $v $n 'mean'; $m = Get-LlmProp $Hardware $limit; if ($x -and $m) { [math]::Round(100 * $x / $m, 1) } else { $null } }
    $o.powerSharePct = & $share 'powerW' 'powerLimitW'; $o.clockSharePct = & $share 'clockMHz' 'maxClockMHz'; $o.memoryClockSharePct = & $share 'memoryMHz' 'maxMemoryMHz'; $o.vramSharePct = & $share 'vramMiB' 'vramMiB'
    $o.powerThrottleShare = $(if ($Sensors) { $Sensors.powerThrottleShare } else { $null }); $o.thermalThrottleShare = $(if ($Sensors) { $Sensors.thermalThrottleShare } else { $null })
    $o
}

function Get-BenchMemoryColumns([AllowEmptyCollection()][string[]]$Rows, [datetime]$Start, [datetime]$Finish) {
    <# Purpose: RAM and shared GPU memory of the engine between two times. Inputs: rows of the memory file (time, RAM,
       shared, peak RAM), start, end. Output: ordered table: minimum, mean, maximum of both, number of readings. A phase
       shorter than the reading period has no reading: the columns are then empty, not zero. #>
    $x = @(Select-BenchReadings $Rows $Start $Finish | ForEach-Object { , @("$_" -split ',') }); $o = [ordered]@{}
    foreach ($c in @(@(1, 'RamMiB'), @(2, 'SharedMiB'))) {
        $m = if ($x.Count) { $x | ForEach-Object { [double]::Parse($_[$c[0]], $script:Inv) } | Measure-Object -Minimum -Maximum -Average } else { $null }
        $o["min$($c[1])"] = $(if ($m) { $m.Minimum }); $o["mean$($c[1])"] = $(if ($m) { [math]::Round($m.Average, 0) }); $o["max$($c[1])"] = $(if ($m) { $m.Maximum })
    }
    $o.memoryReadings = $x.Count; $o
}

function Get-BenchLoadPhase($Trial, [string]$Folder) {
    # Loading, from the launch of the engine until it is ready: same columns as the other phases, no token.
    $z = Get-LlmProp $Trial 'ready'; if (-not $z -or -not $Trial.loadS) { return }
    $finish = [datetime]::Parse($z, $script:Inv, 'RoundtripKind'); $rows = @([IO.File]::ReadAllLines((Join-Path $Folder "readings\$($Trial.id)-r$($Trial.repetition)-card.csv")) | Select-Object -Skip 1)
    $w = [pscustomobject]@{ start = $finish.AddSeconds(-$Trial.loadS).ToString('o'); finish = $z; readTokens = 0; readTokS = $null; tokens = 0; genTokS = $null }
    $x = @(Get-BenchPhases $w $rows $null)[-1]; $x.phase = 'load'; $x.complete = $true; $x.tokens = $null; $x | Add-Member -PassThru workload ''
}

# ------------------------------------------------------------------------ Trial ---

function Measure-BenchWorkload($Measure, [string[]]$Rows, [double]$LimitW) {
    # Speeds, energy and sensors of one text. Generation occupies the end of the measured interval.
    $g = $Measure; $duration = ($g.finish - $g.start).TotalSeconds; $announced = $g.readS + $g.genS
    $kg = ConvertFrom-LlmSensors (Select-BenchReadings $Rows $g.finish.AddSeconds(-$g.genS) $g.finish)
    $kt = ConvertFrom-LlmSensors (Select-BenchReadings $Rows $g.start $g.finish)
    $tokS = $g.tokens / $g.genS
    if ($kg) { $kg | Add-Member powerLimitSharePct ([math]::Round(100 * $kg.powerW.mean / $LimitW, 1)) }
    [pscustomobject][ordered]@{ workload = $g.workload; group = $g.group; start = $g.start.ToString('o'); finish = $g.finish.ToString('o'); readTokens = $g.readTokens; tokens = $g.tokens
        readTokS = $(if ($g.readS -gt 0) { [math]::Round($g.readTokens / $g.readS, 1) } else { $null }); genTokS = [math]::Round($tokS, 2); acceptance = $g.acceptance
        durationS = [math]::Round($duration, 2); timeGapPct = [math]::Round(100 * ($duration - $announced) / $duration, 1); generation = $kg; ensemble = $kt
        joulesPerToken = $(if ($kg) { [math]::Round($kg.powerW.mean / $tokS, 2) } else { $null }); energyJ = $(if ($kt) { [math]::Round($kt.powerW.mean * $duration, 0) } else { $null }); limit = $g.limit; promptEnd = $g.promptEnd; text = $g.text; ids = $g.ids; stream = $g.stream }
}

function Get-BenchStepTime($Workloads, $Budget, [string]$Id = 'plan-step') {
    <# Purpose: time of one complete step at the exact budget, in seconds: reading plus writing. This number stays
       comparable when an engine stops slightly before the token limit. #>
    $c = @($Workloads | Where-Object { $_.workload -eq $Id }); $b = @($Budget.workloads | Where-Object { $_.id -eq $Id })
    if ($c.Count -eq 0 -or $b.Count -eq 0 -or -not $c[0].readTokS) { return $null }
    [math]::Round($b[0].inputTokens / $c[0].readTokS + $b[0].outputTokens / $c[0].genTokS, 2)
}

function Invoke-BenchTrial {
    <# Purpose: run one complete trial with a fresh engine. Inputs: context (cfg, mod, budget, engines, folder),
       trial, workloads, repetition. Output: result, also written as JSON with the raw readings. An error is
       recorded in the result; it does not interrupt the campaign. #>
    param([Parameter(Mandatory)]$Ctx, [Parameter(Mandatory)]$Trial, [Parameter(Mandatory)][object[]]$Workloads, [Parameter(Mandatory)][int]$Repetition)
    $m = $Ctx.cfg.Machine; $engine = $Ctx.engines[$Trial.engine]; $name = "$($Trial.id)-r$Repetition"; $raw = Join-Path $Ctx.folder "readings\$name"
    [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent $raw))
    $e = [ordered]@{ id = $Trial.id; engine = $Trial.engine; version = $engine.version; role = $Trial.role; factor = $Trial.factor; level = $Trial.level; repetition = $Repetition
        settings = $Trial.settings; start = (Get-Date).ToString('o'); error = $null; thermal = $false }
    $sensor = $null; $script:Memory = $null; $ready = Get-Date
    try {
        Initialize-BenchMemory
        Wait-LlmCooling $m -BeforeTrial
        $card = Get-LlmGpu $m.gpuUuid; $e.startTemperatureC = $card.temperatureC; $e.limitW = $card.limitW
        $sensor = Start-LlmSampler $m $Ctx.cfg.Bench.sensorMs
        # A block bound to this module, called by LlmTools: it reads its parameters from the module variables.
        $script:MemoryFile = "$raw-memory.csv"; $script:MemoryPeriod = $Ctx.cfg.Comparison.memoryMs
        $script:MemoryLimits = if ($Ctx.cfg.Comparison.stopAboveMemoryLimits) { @($m.maxServerRamMiB, $m.maxSharedMemoryMiB) } else { @(0, 0) }
        $au = { param($Id) $script:Memory = Start-BenchMemory $Id $script:MemoryFile $script:MemoryPeriod $script:MemoryLimits[0] $script:MemoryLimits[1] }
        $x = switch ($engine.type) {
            { $_ -in 'strata', 'strata-moe' } { Invoke-BenchStrata $Ctx $engine $Trial $Workloads $au }
            'ollama' { Invoke-BenchOllama $Ctx $engine $Trial $Workloads $au }
            default  { Invoke-BenchServer $Ctx $engine $Trial $Workloads $au }
        }
        $ready = $x.ready; $e.loadS = $x.loadS; $e.ready = $ready.ToString('o')
    } catch {
        $e.error = $_.Exception.Message
        try { Assert-LlmTemperature } catch { $e.error = $_.Exception.Message; $e.thermal = $true }
        if (Test-Path -LiteralPath "$raw-memory.csv.stop") { $e.error = [IO.File]::ReadAllText("$raw-memory.csv.stop"); $e.memoryStop = $true }
    } finally {
        if ($sensor) { $e.sensors = Stop-LlmSampler $sensor "$raw-card.csv" }
        if ($script:Memory) { try { $e.memory = Stop-BenchMemory $script:Memory $ready } catch { if (-not $e.error) { $e.error = $_.Exception.Message } } }
        [void](Stop-LlmServer $m)
    }
    if (-not $e.error) {
        $rows = @(Get-Content -LiteralPath "$raw-card.csv" | Select-Object -Skip 1)
        $e.workloads = @($x.measurements | ForEach-Object { Measure-BenchWorkload $_ $rows $e.limitW })
        $short = @($e.workloads | Where-Object { $_.group -eq 'short' })
        if ($short.Count) { $e.genTokS = [math]::Round($short.Count / (($short | ForEach-Object { 1 / $_.genTokS } | Measure-Object -Sum).Sum), 2) }
        $e.stepTimeS = Get-BenchStepTime $e.workloads $Ctx.budget
        $e.tokenUsage = [pscustomobject]@{ read = ($e.workloads | Measure-Object readTokens -Sum).Sum; generated = ($e.workloads | Measure-Object tokens -Sum).Sum }
        $e.compliant = $e.memory.maxRamMiB -le $m.maxServerRamMiB -and $e.memory.maxSharedMiB -le $m.maxSharedMemoryMiB
        $e.admissible = $e.compliant -and $e.sensors.thermalThrottleShare -eq 0
    }
    $e.finish = (Get-Date).ToString('o')
    Write-LlmJson (Join-Path $Ctx.folder "trials\$name.json") $e
    [pscustomobject]$e
}

# ------------------------------------------------------------------- Statistics ---

# 0.975 quantiles of the Student distribution for 1 to 30 degrees of freedom (mathematical constants).
$script:Student = @(12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)

function Get-BenchStat {
    <# Purpose: summarise repetitions. Output: n, mean, standard deviation, half-width of the 95 % confidence
       interval (null when n < 2). #>
    param([Parameter(Mandatory)][AllowEmptyCollection()][double[]]$ValueList)
    $n = $ValueList.Count; if ($n -eq 0) { return [pscustomobject]@{ n = 0; mean = $null; stdDev = $null; ci95 = $null } }
    $mean = ($ValueList | Measure-Object -Average).Average
    if ($n -lt 2) { return [pscustomobject]@{ n = 1; mean = $mean; stdDev = $null; ci95 = $null } }
    $s = [math]::Sqrt((($ValueList | ForEach-Object { ($_ - $mean) * ($_ - $mean) } | Measure-Object -Sum).Sum) / ($n - 1))
    [pscustomobject]@{ n = $n; mean = $mean; stdDev = $s; ci95 = $script:Student[[math]::Min($n - 2, 29)] * $s / [math]::Sqrt($n) }
}

function Get-BenchChange {
    <# Purpose: change in % between a trial and its reference, paired by block. Inputs: results of both sides,
       field. Output: statistics, and significant = true when the 95 % interval excludes zero. #>
    param([object[]]$Trial, [object[]]$Reference, [Parameter(Mandatory)][string]$Field)
    $d = @(foreach ($a in $Trial) { $b = @($Reference | Where-Object { $_.repetition -eq $a.repetition }); if ($b.Count -and $a.$Field -and $b[0].$Field) { 100 * ($a.$Field - $b[0].$Field) / $b[0].$Field } })
    $s = Get-BenchStat $d
    $s | Add-Member -PassThru significant $(if ($null -eq $s.ci95) { $null } else { [math]::Abs($s.mean) -gt $s.ci95 })
}

function Get-BenchCommonText([string]$A, [string]$B) {
    <# Purpose: share of the text that is identical from the start, between two answers. Shows whether two engines
       compute the same thing. The model markers are removed. Output: 0 to 1. #>
    $x = $A -replace '<\|[^|]*\|>', ''; $y = $B -replace '<\|[^|]*\|>', ''; $n = [math]::Min($x.Length, $y.Length)
    if ($n -eq 0) { return 0.0 }
    $i = 0; while ($i -lt $n -and $x[$i] -ceq $y[$i]) { $i++ }
    [math]::Round($i / $n, 3)
}

function Get-BenchAnswer([string]$Text, [string[]]$Separators) {
    # Keeps the final answer: what follows the last separator found, without the model markers.
    foreach ($s in $Separators) { $x = [regex]::Matches($Text, $s); if ($x.Count) { $d = $x[$x.Count - 1]; $Text = $Text.Substring($d.Index + $d.Length); break } }
    ($Text -replace '<\|[^|]*\|>', '').Trim()
}

function Get-BenchSummary {
    <# Purpose: one row per setting: mean and interval, change against the reference of the same engine, worst
       values of power, temperature and memory. Input: raw results. #>
    param([Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Results)
    foreach ($g in ($Results | Where-Object { $_.role -ne 'quality' } | Group-Object id)) {
        $all = @($g.Group); $ok = @($all | Where-Object { -not $_.error }); $p = $all[0]
        $ref = @($Results | Where-Object { $_.engine -eq $p.engine -and $_.role -eq 'reference' -and -not $_.error })
        $l = [ordered]@{ id = $p.id; engine = $p.engine; role = $p.role; factor = $p.factor; level = $p.level; settings = $p.settings; successes = $ok.Count; failures = $all.Count - $ok.Count
            error = $(if ($ok.Count) { $null } else { $p.error }); genTokS = $null; stepTimeS = $null; tokSChange = $null; stepChange = $null }
        if ($ok.Count) {
            $l.genTokS = Get-BenchStat @($ok | ForEach-Object { $_.genTokS }); $l.stepTimeS = Get-BenchStat @($ok | Where-Object { $_.stepTimeS } | ForEach-Object { $_.stepTimeS })
            if ($p.role -ne 'reference') { $l.tokSChange = Get-BenchChange $ok $ref 'genTokS'; $l.stepChange = Get-BenchChange $ok $ref 'stepTimeS' }
            $ch = @($ok | ForEach-Object { $_.workloads } | Where-Object { $_.group -ne 'warmup' }); $gen = @($ch | Where-Object { $_.generation } | ForEach-Object { $_.generation })
            $average = { param($v) if (@($v).Count) { [math]::Round((@($v) | Measure-Object -Average).Average, 2) } else { $null } }; $maximum = { param($v) (@($v) | Measure-Object -Maximum).Maximum }
            $step = @($ch | Where-Object { $_.workload -eq 'plan-step' })
            $l.readTokS = & $average @($step | ForEach-Object { $_.readTokS }); $l.stepGenTokS = & $average @($step | ForEach-Object { $_.genTokS })
            $l.acceptance = & $average @($ch | Where-Object { $null -ne $_.acceptance } | ForEach-Object { $_.acceptance })
            $l.joulesPerToken = & $average @($ch | Where-Object { $_.joulesPerToken } | ForEach-Object { $_.joulesPerToken })
            $l.minPowerW = (@($gen | ForEach-Object { $_.powerW.min }) | Measure-Object -Minimum).Minimum; $l.meanPowerW = & $average @($gen | ForEach-Object { $_.powerW.mean }); $l.maxPowerW = & $maximum @($gen | ForEach-Object { $_.powerW.max })
            $lim = @($gen | Where-Object { $_.PSObject.Properties['powerLimitSharePct'] } | ForEach-Object { $_.powerLimitSharePct }); $l.powerLimitSharePct = & $average $lim
            $l.minTemperatureC = (@($gen | ForEach-Object { $_.temperatureC.min }) | Measure-Object -Minimum).Minimum; $l.meanTemperatureC = & $average @($gen | ForEach-Object { $_.temperatureC.mean }); $l.maxTemperatureC = & $maximum @($gen | ForEach-Object { $_.temperatureC.max })
            $l.maxVramMiB = & $maximum @($ok | ForEach-Object { $_.sensors.vramMiB.max }); $l.loadS = & $average @($ok | ForEach-Object { $_.loadS })
            $l.loadPeakRamMiB = & $maximum @($ok | ForEach-Object { $_.memory.loadPeakRamMiB }); $l.maxRamMiB = & $maximum @($ok | ForEach-Object { $_.memory.maxRamMiB }); $l.maxSharedMiB = & $maximum @($ok | ForEach-Object { $_.memory.maxSharedMiB })
            $l.maxTimeGapPct = & $maximum @($ch | ForEach-Object { [math]::Abs($_.timeGapPct) })
            # Tokens and seconds are added before dividing: a short phase does not weigh as much as a long one.
            $ph = @($ok | ForEach-Object { Get-LlmProp $_ 'phases' } | Where-Object { $_ -and $_.workload -ne 'warmup' })
            foreach ($n in 'thinking', 'text', 'code', 'generation') {
                $x = @($ph | Where-Object { $_.phase -eq $n }); $t = if ($x.Count) { ($x | Measure-Object durationS -Sum).Sum } else { 0 }  # an engine may have no successful trial
                $l["${n}TokS"] = if ($x.Count -and $t -gt 0) { [math]::Round(($x | Measure-Object tokens -Sum).Sum / $t, 2) } else { $null }
            }
            $x = @($ph | Where-Object { $_.phase -eq 'firstToken' -and $_.workload -eq 'plan-step' }); $l.firstTokenS = & $average @($x | ForEach-Object { $_.durationS })
            $x = @($ph | Where-Object { $_.phase -eq 'generation' }); $l.jitterMs = & $average @($x | Where-Object { $null -ne $_.jitterMs } | ForEach-Object { $_.jitterMs }); $l.p95GapMs = & $average @($x | Where-Object { $null -ne $_.p95GapMs } | ForEach-Object { $_.p95GapMs }); $l.maxGapMs = & $maximum @($x | ForEach-Object { $_.maxGapMs })
            $l.admissible = @($ok | Where-Object { -not $_.admissible }).Count -eq 0
        } else { $l.admissible = $false }
        [pscustomobject]$l
    }
}

function New-BenchCombination {
    <# Purpose: combine the best level of every setting of one engine. Inputs: summary, engine, minimum gain. A
       level is kept when it shortens the step time by at least MinGain with no uncertain difference. Output:
       trial to measure, or nothing when fewer than two settings win. #>
    param([Parameter(Mandatory)][object[]]$Summary, [Parameter(Mandatory)][string]$Engine, [Parameter(Mandatory)][double]$MinGain)
    $r = @($Summary | Where-Object { $_.engine -eq $Engine -and $_.admissible }); $ref = @($r | Where-Object { $_.role -eq 'reference' }); if ($ref.Count -eq 0) { return }
    $settings = if ($ref[0].settings -is [hashtable]) { $ref[0].settings.Clone() } else { ConvertTo-BenchTable $ref[0].settings }; $taken = @()
    foreach ($g in ($r | Where-Object { $_.role -eq 'factor' -and $_.stepChange -and $null -ne $_.stepChange.mean -and $_.stepChange.mean -le -100 * $MinGain -and $_.stepChange.significant -ne $false } | Group-Object factor)) {
        $b = $g.Group | Sort-Object { $_.stepChange.mean } | Select-Object -First 1; $v = $b.settings.($g.Name); $settings[$g.Name] = $v; $taken += "$($g.Name)=$v"
    }
    if ($taken.Count -lt 2) { return }
    [pscustomobject]@{ id = "${Engine}__combination"; engine = $Engine; role = 'combination'; factor = 'combination'; level = ($taken -join ' + '); settings = $settings }
}

function Select-BenchBest {
    <# Purpose: best setting of one engine: the shortest step time among the admissible trials. #>
    param([Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Summary, [Parameter(Mandatory)][string]$Engine)
    $Summary | Where-Object { $_.engine -eq $Engine -and $_.admissible -and $_.stepTimeS -and $_.stepTimeS.n } | Sort-Object { $_.stepTimeS.mean } | Select-Object -First 1
}

function Test-BenchSameSettings($A, $B) {
    <# Purpose: tell whether two trials have the same settings, whatever the order of the names. Inputs: hashtable or object read from JSON. Output: bool. #>
    $text = { param($S) $t = if ($S -is [Collections.IDictionary]) { $S } elseif ($S) { ConvertTo-BenchTable $S } else { @{} }; @($t.Keys | Sort-Object | ForEach-Object { "$_=$(ConvertTo-Json -Compress -Depth 5 $t[$_])" }) -join "`n" }
    (& $text $A) -ceq (& $text $B)
}

function Test-BenchDone([Parameter(Mandatory)][string]$File, [Parameter(Mandatory)]$Trial) {
    <# Purpose: tell whether a continued campaign can keep a trial: it passed, and with the settings asked now. The best settings, so the
       combination and the quality, may have changed under the same name. Inputs: result file, trial. Output: bool. #>
    if (-not (Test-Path -LiteralPath $File)) { return $false }
    $r = Read-LlmJson $File; -not $r.error -and (Test-BenchSameSettings $r.settings $Trial.settings)
}

function Select-BenchQuality([Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Results, [Parameter(Mandatory)][string]$Engine, $Best) {
    <# Purpose: quality results that belong to the best settings of an engine; older ones are not shown. Inputs: raw results, engine, best row or null. Output: results. #>
    $Results | Where-Object { $Best -and $_.engine -eq $Engine -and $_.role -eq 'quality' -and -not $_.error -and (Test-BenchSameSettings $_.settings $Best.settings) }
}

# ----------------------------------------------------------------------- Report ---

function Format-BenchNumber($V, [int]$Dec = 1) { if ($null -eq $V -or "$V" -eq '') { return '-' }; ([double]$V).ToString("F$Dec", $script:Inv) }
function Format-BenchStat($S, [int]$Dec = 1) { if ($null -eq $S -or $null -eq $S.mean) { return '-' }; $t = Format-BenchNumber $S.mean $Dec; if ($null -ne $S.ci95) { $t += " ± $(Format-BenchNumber $S.ci95 $Dec)" }; $t }

function Write-BenchCsv([string]$File, [object[]]$Rows) {
    # Numbers with a decimal point and comma-separated fields, whatever the Windows language.
    if (-not $Rows -or $Rows.Count -eq 0) { return }
    $names = @($Rows[0].PSObject.Properties.Name)
    $field = { param($v) if ($null -eq $v) { return '' }; $t = [Convert]::ToString($v, $script:Inv); if ($t -match '[",\r\n]') { '"' + $t.Replace('"', '""') + '"' } else { $t } }
    [IO.File]::WriteAllLines($File, [string[]](@($names -join ',') + @($Rows | ForEach-Object { $o = $_; ($names | ForEach-Object { & $field $o.$_ }) -join ',' })), (New-Object Text.UTF8Encoding($true)))
}

function ConvertTo-BenchLatex([string]$T) { $T -replace '([_%&#])', '\$1' -replace ' ± ', ' $\pm$ ' }

function Write-BenchTexTable([string]$Base, [string]$Title, [string]$Caption, [string]$Label, [string[]]$Headers, [object[]]$Rows) {
    # Writes the same table in Markdown and LaTeX (first row and first column in bold, 10 % grey header).
    $md = @("### $Title", '', "| $($Headers -join ' | ') |", "|$('---|' * $Headers.Count)") + @($Rows | ForEach-Object { "| $($_ -join ' | ') |" }) + ''
    [IO.File]::WriteAllLines("$Base.md", [string[]]$md, $script:Utf8)
    $bold = { param($c) "\textbf{$(ConvertTo-BenchLatex $c)}" }
    $tex = @('% Requires: booktabs, xcolor (option table), graphicx', '\begin{table}[htbp]', '\centering', "\caption{$(ConvertTo-BenchLatex $Caption)}", "\label{tab:$Label}", '\resizebox{\textwidth}{!}{%',
        "\begin{tabular}{l$('r' * ($Headers.Count - 1))}", '\toprule', '\rowcolor{gray!10}', ((@($Headers | ForEach-Object { & $bold $_ }) -join ' & ') + ' \\'), '\midrule') +
        @($Rows | ForEach-Object { $c = @($_); ((@(& $bold $c[0]) + @($c | Select-Object -Skip 1 | ForEach-Object { ConvertTo-BenchLatex $_ })) -join ' & ') + ' \\' }) + @('\bottomrule', '\end{tabular}}', '\end{table}')
    [IO.File]::WriteAllLines("$Base.tex", [string[]]$tex, $script:Utf8)
}

function Get-BenchHardware($Machine) {
    <# Purpose: describe the machine for publication, without user name or host name. #>
    $c = Get-LlmGpu $Machine.gpuUuid; $o = Get-CimInstance Win32_OperatingSystem; $p = @(Get-CimInstance Win32_Processor)[0]
    [pscustomobject][ordered]@{ card = $c.name; vramMiB = $c.totalMiB; ecc = $c.ecc; powerLimitW = $c.limitW; cardMaxPowerW = $c.maxLimitW; maxClockMHz = $c.maxClockMHz; maxMemoryMHz = $c.maxMemoryMHz; pcie = $c.pcie; driver = $c.driver; processor = $p.Name.Trim(); cores = $p.NumberOfCores; threads = $p.NumberOfLogicalProcessors
        ramGB = [math]::Round($o.TotalVisibleMemorySize / 1MB, 1); os = "$($o.Caption) $($o.Version)"; priority = $Machine.priority; temperatureLimitC = $Machine.maxTemperatureC }
}

function Write-BenchReport {
    <# Purpose: produce every file to publish from the recorded trials. Inputs: campaign folder, configuration.
       Output: result.json (also returned), measurements.csv, phases.csv, summary.csv, engines, phases and
       parameters (.md and .tex), METHOD.md. Can be rerun without the card. #>
    param([Parameter(Mandatory)][string]$Folder, [Parameter(Mandatory)]$Config)
    $campaignInfo = Read-LlmJson (Join-Path $Folder 'campaign.json')
    $res = @(Get-ChildItem -LiteralPath (Join-Path $Folder 'trials') -Filter '*.json' | ForEach-Object { Read-LlmJson $_.FullName })
    if ($res.Count -eq 0) { throw "No trial in $Folder." }
    foreach ($r in $res) { foreach ($n in 'genTokS', 'stepTimeS', 'workloads', 'admissible', 'compliant', 'memory', 'sensors', 'tokenUsage', 'loadS') { if (-not $r.PSObject.Properties[$n]) { $r | Add-Member $n $null } } }
    # Phases: computed here from the saved stamps and card readings, so that -ReportOnly can rebuild them.
    foreach ($r in $res) {
        $f = Join-Path $Folder "readings\$($r.id)-r$($r.repetition)-card.csv"; $r | Add-Member -Force phases @()
        if ($r.error -or -not (Test-Path -LiteralPath $f)) { continue }
        $card = @([IO.File]::ReadAllLines($f) | Select-Object -Skip 1)
        $r.phases = @(foreach ($c in @($r.workloads)) { Get-BenchPhases $c $card $Config.Comparison.phases | ForEach-Object { $_ | Add-Member -PassThru workload $c.workload } })
    }
    $summary = @(Get-BenchSummary $res); $engines = @($res | ForEach-Object { $_.engine } | Select-Object -Unique)

    # One row per trial and per text.
    $rows = @(foreach ($r in ($res | Sort-Object { $_.start })) {
        $memory = @(Get-BenchLines (Join-Path $Folder "readings\$($r.id)-r$($r.repetition)-memory.csv"))
        foreach ($c in @($r.workloads | Where-Object { $_ -and $_.group -ne 'warmup' })) {
            $g = $c.generation
            $k = @{}; foreach ($x in @($r.phases | Where-Object { $_.workload -eq $c.workload })) { $k[$x.phase] = $x }; $h = { param($n, $q) if ($k.ContainsKey($n)) { $k[$n].$q } else { $null } }
            $o = [ordered]@{ engine = $r.engine; version = $r.version; trial = $r.id; role = $r.role; factor = $r.factor; level = $r.level; repetition = $r.repetition; workload = $c.workload; readTokens = $c.readTokens; writtenTokens = $c.tokens
                loadS = $r.loadS; promptS = & $h 'prompt' 'durationS'; firstTokenS = & $h 'firstToken' 'durationS'; thinkingTokens = & $h 'thinking' 'tokens'; thinkingS = & $h 'thinking' 'durationS'; thinkingTokS = & $h 'thinking' 'tokS'
                textTokens = & $h 'text' 'tokens'; textS = & $h 'text' 'durationS'; textTokS = & $h 'text' 'tokS'; codeTokens = & $h 'code' 'tokens'; codeS = & $h 'code' 'durationS'; codeTokS = & $h 'code' 'tokS'
                medianGapMs = & $h 'generation' 'medianGapMs'; jitterMs = & $h 'generation' 'jitterMs'; p95GapMs = & $h 'generation' 'p95GapMs'; maxGapMs = & $h 'generation' 'maxGapMs'
                readTokS = $c.readTokS; genTokS = $c.genTokS; acceptance = $c.acceptance; durationS = $c.durationS; timeGapPct = $c.timeGapPct; joulesPerToken = $c.joulesPerToken; energyJ = $c.energyJ }
            foreach ($t in (Get-BenchSensorColumns $g $campaignInfo.hardware), (Get-BenchMemoryColumns $memory ([datetime]::Parse($c.start, $script:Inv, 'RoundtripKind')) ([datetime]::Parse($c.finish, $script:Inv, 'RoundtripKind')))) { foreach ($n in $t.Keys) { $o[$n] = $t[$n] } }
            foreach ($n in 'loadPeakRamMiB', 'maxRamMiB', 'maxSharedMiB') { $o["trial$($n.Substring(0, 1).ToUpper())$($n.Substring(1))"] = $r.memory.$n }
            $o.trialMaxVramMiB = $r.sensors.vramMiB.max; $o.compliant = $r.compliant; $o.startTemperatureC = $r.startTemperatureC; $o.start = $c.start; $o.settings = ConvertTo-Json -Compress $r.settings
            [pscustomobject]$o
        }
    })
    Write-BenchCsv (Join-Path $Folder 'measurements.csv') $rows
    # One row per phase. Loading belongs to the trial, not to a text.
    $phaseRows = @(foreach ($r in ($res | Where-Object { -not $_.error } | Sort-Object { $_.start })) {
        $memory = @(Get-BenchLines (Join-Path $Folder "readings\$($r.id)-r$($r.repetition)-memory.csv"))
        foreach ($x in @(@(Get-BenchLoadPhase $r $Folder) + @($r.phases | Where-Object { $_.workload -ne 'warmup' }))) {
            if (-not $x) { continue }
            $o = [ordered]@{ engine = $r.engine; version = $r.version; trial = $r.id; role = $r.role; factor = $r.factor; level = $r.level; repetition = $r.repetition; workload = $x.workload }
            foreach ($p in $x.PSObject.Properties) { if ($p.Name -notin 'workload', 'sensors', 'from', 'to') { $o[$p.Name] = $p.Value } }
            foreach ($t in (Get-BenchSensorColumns $x.sensors $campaignInfo.hardware), (Get-BenchMemoryColumns $memory $x.from $x.to)) { foreach ($n in $t.Keys) { $o[$n] = $t[$n] } }
            $o.peakRamSinceLaunchMiB = $r.memory.loadPeakRamMiB; $o.settings = ConvertTo-Json -Compress $r.settings; [pscustomobject]$o
        }
    })
    Write-BenchCsv (Join-Path $Folder 'phases.csv') $phaseRows
    Write-BenchCsv (Join-Path $Folder 'summary.csv') @($summary | ForEach-Object {
        $s = $_; $q = { param($n) if ($s.PSObject.Properties[$n]) { $s.$n } else { $null } }; $st = { param($n, $c) if ($s.$n) { if ($null -ne $s.$n.$c -and $s.$n.$c -isnot [bool]) { [math]::Round($s.$n.$c, 3) } else { $s.$n.$c } } else { $null } }
        $o = [ordered]@{ trial = $s.id; engine = $s.engine; role = $s.role; factor = $s.factor; level = $s.level; n = $s.successes; failures = $s.failures; genTokS = & $st 'genTokS' 'mean'; genTokSStdDev = & $st 'genTokS' 'stdDev'; genTokSCi95 = & $st 'genTokS' 'ci95'
            stepTimeS = & $st 'stepTimeS' 'mean'; stepTimeSCi95 = & $st 'stepTimeS' 'ci95'; stepChangePct = & $st 'stepChange' 'mean'; stepChangeCi95 = & $st 'stepChange' 'ci95'; stepSignificant = & $st 'stepChange' 'significant' }
        foreach ($n in 'readTokS', 'stepGenTokS', 'firstTokenS', 'thinkingTokS', 'textTokS', 'codeTokS', 'generationTokS', 'jitterMs', 'p95GapMs', 'maxGapMs', 'acceptance', 'joulesPerToken', 'minPowerW', 'meanPowerW', 'maxPowerW', 'powerLimitSharePct', 'minTemperatureC', 'meanTemperatureC', 'maxTemperatureC', 'maxVramMiB', 'loadS', 'loadPeakRamMiB', 'maxRamMiB', 'maxSharedMiB', 'maxTimeGapPct', 'admissible', 'error') { $o[$n] = & $q $n }
        [pscustomobject]$o })

    # Engine comparison: base, reference and best setting of each.
    $baseRef = @($res | Where-Object { $_.engine -eq $Config.Comparison.reference -and $_.role -eq 'base' -and -not $_.error } | Sort-Object repetition)[0]
    $bestSettings = [ordered]@{}; $columns = @(); $agreement = [ordered]@{}; $quality = [ordered]@{}; $coding = @()
    foreach ($mo in $engines) {
        $b = @($summary | Where-Object { $_.engine -eq $mo -and $_.role -eq 'base' -and $_.successes }); $f = @($summary | Where-Object { $_.engine -eq $mo -and $_.role -eq 'reference' -and $_.successes }); $x = Select-BenchBest $summary $mo
        if ($x) { $bestSettings[$mo] = [pscustomobject][ordered]@{ trial = $x.id; settings = $x.settings; stepTimeS = $x.stepTimeS; genTokS = $x.genTokS; joulesPerToken = $x.joulesPerToken; maxPowerW = $x.maxPowerW; maxTemperatureC = $x.maxTemperatureC } }
        if ($b.Count) { $columns += , @("$mo, no speculation", $b[0]) }; if ($f.Count) { $columns += , @("$mo, reference", $f[0]) }; if ($x -and $x.role -notin 'base', 'reference') { $columns += , @("$mo, best", $x) }
        $a = @($res | Where-Object { $_.engine -eq $mo -and $_.role -eq 'base' -and -not $_.error } | Sort-Object repetition)
        if ($a.Count -and $baseRef) { $agreement[$mo] = @($a[0].workloads | Where-Object { $_.group -eq 'short' } | ForEach-Object { $k = $_; $z = @($baseRef.workloads | Where-Object { $_.workload -eq $k.workload })[0]; Get-BenchCommonText $z.text $k.text }) }
        foreach ($w in @(Select-BenchQuality $res $mo $x)) {
            $quality[$w.id] = @($Config.Quality.tasks | ForEach-Object { $t = $_; $c = @($w.workloads | Where-Object { $_.workload -eq "q-$($t.id)" })[0]; [pscustomobject]@{ task = $t.id; passed = [bool]($c -and (Test-LlmAnswer $t (Get-BenchAnswer $c.text $Config.Quality.finalSeparators))) } })
            foreach ($c in @($w.workloads | Where-Object { $_.group -like 'coding-*' })) {
                $mode = $c.group.Substring(7); $t = @($Config.Coding.tasks | Where-Object { $c.workload -eq "c-$mode-$($_.id)" })[0]; $v = Test-LlmCode $Config.Coding $t (Get-BenchAnswer $c.text $Config.Quality.finalSeparators)
                $coding += [pscustomobject][ordered]@{ engine = $mo; mode = $mode; task = $t.id; passed = $v.passed; reason = $v.reason; tokens = $c.tokens; limitReached = $c.tokens -ge $c.limit; timeS = [math]::Round($c.readS + $c.genS, 1); tokS = $c.genTokS }
            }
        }
    }
    if ($coding.Count) { Write-BenchCsv (Join-Path $Folder 'coding.csv') $coding }
    $metrics = @(@('Generation, short prompts (tok/s)', { param($s) Format-BenchStat $s.genTokS }), @('Plan step, time (s)', { param($s) Format-BenchStat $s.stepTimeS }), @('Plan step, prompt processing (tok/s)', { param($s) Format-BenchNumber $s.readTokS 0 }), @('Plan step, generation (tok/s)', { param($s) Format-BenchNumber $s.stepGenTokS }),
        @('Draft token acceptance', { param($s) Format-BenchNumber $s.acceptance 2 }), @('Energy per token (J)', { param($s) Format-BenchNumber $s.joulesPerToken 2 }), @('Power min / mean / max (W)', { param($s) "$(Format-BenchNumber $s.minPowerW 0) / $(Format-BenchNumber $s.meanPowerW 0) / $(Format-BenchNumber $s.maxPowerW 0)" }),
        @('Mean power, share of the limit (%)', { param($s) Format-BenchNumber $s.powerLimitSharePct 0 }),
        @('Temperature min / mean / max (C)', { param($s) "$(Format-BenchNumber $s.minTemperatureC 0) / $(Format-BenchNumber $s.meanTemperatureC 0) / $(Format-BenchNumber $s.maxTemperatureC 0)" }), @('Peak VRAM (MiB)', { param($s) Format-BenchNumber $s.maxVramMiB 0 }), @('RAM, peak while loading (MiB)', { param($s) Format-BenchNumber $s.loadPeakRamMiB 0 }),
        @('RAM, maximum afterwards (MiB)', { param($s) Format-BenchNumber $s.maxRamMiB 0 }), @('Peak shared GPU memory (MiB)', { param($s) Format-BenchNumber $s.maxSharedMiB 0 }), @('Loading time (s)', { param($s) Format-BenchNumber $s.loadS }), @('Within the memory limits', { param($s) if ($s.admissible) { 'yes' } else { 'no' } }), @('Successful repetitions', { param($s) "$($s.successes)" }))
    if ($columns.Count) { Write-BenchTexTable (Join-Path $Folder 'engines') 'Comparison of the inference engines' 'Comparison of the inference engines (mean and 95 % confidence interval).' 'inference-engines-comparison' (@('Metric') + @($columns | ForEach-Object { $_[0] })) @($metrics | ForEach-Object { $rg = $_; , (@($rg[0]) + @($columns | ForEach-Object { & $rg[1] $_[1] })) }) }
    # Speed and regularity of every phase, same columns.
    $phaseMetrics = @(@('Loading (s)', { param($s) Format-BenchNumber $s.loadS }), @('Prompt, plan step (tok/s)', { param($s) Format-BenchNumber $s.readTokS 0 }), @('First token, plan step (s)', { param($s) Format-BenchNumber $s.firstTokenS 2 }), @('Thinking (tok/s)', { param($s) Format-BenchNumber $s.thinkingTokS }),
        @('Text of the answer (tok/s)', { param($s) Format-BenchNumber $s.textTokS }), @('Code of the answer (tok/s)', { param($s) Format-BenchNumber $s.codeTokS }), @('Whole generation (tok/s)', { param($s) Format-BenchNumber $s.generationTokS }),
        @('Wait between pieces, jitter (ms)', { param($s) Format-BenchNumber $s.jitterMs }), @('Wait between pieces, 95th percentile (ms)', { param($s) Format-BenchNumber $s.p95GapMs }), @('Wait between pieces, maximum (ms)', { param($s) Format-BenchNumber $s.maxGapMs }))
    if ($columns.Count) { Write-BenchTexTable (Join-Path $Folder 'phases') 'Speed of each phase' 'Speed and regularity of each phase, from loading to the last token.' 'speed-each-phase' (@('Phase') + @($columns | ForEach-Object { $_[0] })) @($phaseMetrics | ForEach-Object { $rg = $_; , (@($rg[0]) + @($columns | ForEach-Object { & $rg[1] $_[1] })) }) }
    # Effect of each setting, against the reference of the same engine.
    $effects = @($summary | Where-Object { $_.role -in 'base', 'factor', 'combination' } | Sort-Object engine, factor, level | ForEach-Object {
        $n = if ($_.role -eq 'base') { 'speculation = none' } elseif ($_.role -eq 'combination') { "combination: $($_.level)" } else { "$($_.factor) = $($_.level)" }
        if ($_.successes) { , @("$($_.engine), $n", (Format-BenchStat $_.genTokS), (Format-BenchStat $_.tokSChange), (Format-BenchStat $_.stepTimeS), (Format-BenchStat $_.stepChange), $(if ($null -eq $_.stepChange.significant) { 'not evaluated' } elseif ($_.stepChange.significant) { 'yes' } else { 'no' }), (Format-BenchNumber $_.joulesPerToken 2), (Format-BenchNumber $_.maxPowerW 0), (Format-BenchNumber $_.maxTemperatureC 0), $(if ($_.admissible) { 'yes' } else { 'no' })) }
        else { , @("$($_.engine), $n", 'failed', '-', '-', '-', '-', '-', '-', '-', 'no') } })
    if ($effects.Count) { Write-BenchTexTable (Join-Path $Folder 'parameters') 'Effect of each setting' 'Effect of each setting against the reference of the same engine.' 'configuration-parameters-effect' @('Setting', 'tok/s', 'Change in tok/s (%)', 'Step (s)', 'Change in step time (%)', 'Significant', 'J/token', 'W max', 'C max', 'Memory within limits') $effects }

    $usage = [ordered]@{ read = 0; generated = 0; total = 0; byEngine = [ordered]@{} }
    foreach ($mo in $engines) { $k = @($res | Where-Object { $_.engine -eq $mo -and $_.tokenUsage } | ForEach-Object { $_.tokenUsage }); $a = [long]0; $g = [long]0; foreach ($u in $k) { $a += $u.read; $g += $u.generated }; $usage.byEngine[$mo] = [ordered]@{ read = $a; generated = $g; total = $a + $g }; $usage.read += $a; $usage.generated += $g; $usage.total += $a + $g }
    $ranking = @($bestSettings.Keys | Sort-Object { $bestSettings[$_].stepTimeS.mean })
    $r = [ordered]@{ campaign = $campaignInfo.name; model = $campaignInfo.model; hardware = $campaignInfo.hardware; budget = $campaignInfo.budget; tokenUsage = $usage; engines = $campaignInfo.engines; excluded = $Config.Comparison.excluded; plannedRepetitions = $campaignInfo.repetitions; trials = $res.Count
        failures = @($res | Where-Object { $_.error } | ForEach-Object { [pscustomobject]@{ id = $_.id; repetition = $_.repetition; error = $_.error } }); ranking = $ranking; bestSettings = $bestSettings; textAgreement = $agreement; quality = $quality; coding = $coding }
    Write-LlmJson (Join-Path $Folder 'result.json') $r

    $b = $campaignInfo.budget; $h = $campaignInfo.hardware
    $t = @("# Method of campaign $($campaignInfo.name)", '', "File produced by ``Compare-Engines.ps1``. Raw data: ``measurements.csv``, ``phases.csv``, ``trials\`` and ``readings\``.", '', '## Hardware', '', "$($h.card), $($h.vramMiB) MiB, ECC $($h.ecc), power limit $($h.powerLimitW) W, PCIe link $($h.pcie), driver $($h.driver). Processor $($h.processor) ($($h.cores) cores), $($h.ramGB) GB of RAM, $($h.os). Engine priority: $($h.priority). Automatic stop at $($h.temperatureLimitC) C.", '',
        '## Model', '', "$($campaignInfo.model.name), architecture $($campaignInfo.model.architecture), file of $($campaignInfo.model.sizeGB) GB. SHA-256 of the model: ``$($campaignInfo.fingerprints.model)``. SHA-256 of the draft model: ``$($campaignInfo.fingerprints.draft)``.", '', '## Engines', '', '| Engine | Version | SHA-256 of the executable |', '|---|---|---|') +
        @($campaignInfo.engines.PSObject.Properties | ForEach-Object { "| $($_.Name) | $($_.Value.version) | ``$($_.Value.sha256)`` |" }) + @('', 'Excluded engines:', '') + @($Config.Comparison.excluded.PSObject.Properties | ForEach-Object { "- $($_.Name) : $($_.Value)" }) +
        @('', '## Token budget', '', "Source: ``context-budget.json`` of ResearchTools, SHA-256 ``$($b.sha256)``. It is read before the first trial.", '', '| Key | Tokens |', '|---|---|') + @($b.keyNames.PSObject.Properties | ForEach-Object { "| ``$($_.Name)`` | $($_.Value) |" }) + @('') + @($b.workloads | ForEach-Object { "- $($_.id): $($_.inputTokens) tokens read, $($_.outputTokens) tokens written." }) +
        @("- Required window: $($b.requiredWindow) tokens. Selected context: $($b.context).", '', "Tokens used by the campaign: $($usage.read) read and $($usage.generated) generated, $($usage.total) in total.", '', '| Engine | Read | Generated | Total |', '|---|---|---|---|') + @($usage.byEngine.Keys | ForEach-Object { $k = $usage.byEngine[$_]; "| $_ | $($k.read) | $($k.generated) | $($k.total) |" }) +
        @('', '## Protocol', '', "1. The texts are converted once into token ids, then frozen in ``texts.json``. llama.cpp, ik_llama.cpp and Strata receive the same ids. Ollama receives the same raw text, because its API does not accept ids.", '2. Every trial starts a fresh engine. A trial therefore cannot reuse the answers of the previous one.', "3. One setting changes at a time, from the reference of the engine. The combination of the best levels is then measured.",
            "4. Every repetition is a complete block, in a random order (seed $($Config.Bench.seed)). Differences are computed in pairs within the same block.", "5. Sampling temperature 0. Every trial starts from a card at $($Config.Machine.restartTemperatureC) C or less, and a short warm-up text precedes the measurements.", "6. The card is read every $($Config.Bench.sensorMs) ms, the RAM and shared memory about every $($Config.Comparison.memoryMs) ms from launch.",
            "7. The step time is the reading time plus the writing time at the exact budget. It is used for the ranking.", "8. A setting is rejected when it exceeds $($Config.Machine.maxServerRamMiB) MiB of RAM after loading, $($Config.Machine.maxSharedMemoryMiB) MiB of shared memory, or when heat throttles the card.",
            '9. Every answer is read as a stream and each piece is stamped on arrival by the measuring program. A piece belongs to the thinking, the text or the code by the marks of the model and the code fences. The time of a phase is the sum of the waits before its pieces. The jitter is the standard deviation of these waits; speculation delivers several tokens at once, which raises it.', '', '## Limitations', '',
            '- A phase marked `complete = False` in `phases.csv` was cut by the token limit. A phase shorter than about ten card readings has an uncertain power.',
            '- The speeds are those reported by each engine. The column `timeGapPct` gives the share of the measured time that the engine does not explain.', '- The 95 % confidence interval uses the Student distribution. It is not corrected for the number of settings compared.', '- One card, one model and one computer: the results do not generalise without new measurements.', '- Quality is checked on eight short tasks. It detects a faulty engine, not a fine difference in accuracy.', '')
    [IO.File]::WriteAllLines((Join-Path $Folder 'METHOD.md'), [string[]]$t, $script:Utf8)
    [pscustomobject]$r
}

Export-ModuleMember -Function *-Bench*
