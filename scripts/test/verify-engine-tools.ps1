# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Offline tests of the LlmTools module: no card, no network and no model required.
.NOTES
    Exit codes: 0 everything passes, 1 at least one failure.
#>
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$engine = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\.claude\skills\opt-local-vram-llm\scripts\engine'))
$own = $env:RT_ENGINE_HOME; $env:RT_ENGINE_HOME = Join-Path ([IO.Path]::GetTempPath()) ('engine-home-' + [guid]::NewGuid().ToString('N'))   # data folder of the tests, with the example machine file
$null = New-Item -ItemType Directory -Path "$env:RT_ENGINE_HOME\config"; Copy-Item "$engine\config\machine.example.json" "$env:RT_ENGINE_HOME\config\machine.json"
Import-Module (Join-Path $engine 'lib\LlmTools.psm1') -Force
$script:failures = 0; $script:total = 0

function Test-Case([string]$Name, [scriptblock]$Block) {
    $script:total++
    try { $ok = [bool](& $Block) } catch { $ok = $false; $Name += " ($($_.Exception.Message))" }
    if (-not $ok) { $script:failures++ }
    Write-Host ('{0} {1}' -f $(if ($ok) { 'OK   ' } else { 'FAIL ' }), $Name)
}
function Test-Throw([string]$Name, [scriptblock]$Block, [string]$Reason) {
    $script:total++; $msg = $null
    try { [void](& $Block) } catch { $msg = $_.Exception.Message }
    $ok = $msg -and $msg -match $Reason
    if (-not $ok) { $script:failures++ }
    Write-Host ('{0} {1}{2}' -f $(if ($ok) { 'OK   ' } else { 'FAIL ' }), $Name, $(if (-not $ok) { " (message : $msg)" }))
}
function New-FakeGguf([string]$FilePath, [Collections.IDictionary]$KeyNames) {
    # Minimal GGUF v3: header and metadata (strings and uint32), no tensor.
    $f = [IO.File]::Create($FilePath); $w = New-Object IO.BinaryWriter($f)
    $w.Write([Text.Encoding]::ASCII.GetBytes('GGUF')); $w.Write([uint32]3); $w.Write([uint64]0); $w.Write([uint64]$KeyNames.Count)
    foreach ($k in $KeyNames.Keys) {
        $o = [Text.Encoding]::UTF8.GetBytes($k); $w.Write([uint64]$o.Length); $w.Write($o)
        if ($KeyNames[$k] -is [string]) { $v = [Text.Encoding]::UTF8.GetBytes($KeyNames[$k]); $w.Write([uint32]8); $w.Write([uint64]$v.Length); $w.Write($v) }
        else { $w.Write([uint32]4); $w.Write([uint32]$KeyNames[$k]) }
    }
    $w.Close()
}

$tmp = Join-Path ([IO.Path]::GetTempPath()) ('llmtools-' + [guid]::NewGuid()); [void](New-Item -ItemType Directory $tmp)
try {
    $dense = Join-Path $tmp 'dense.gguf'; New-FakeGguf $dense ([ordered]@{ 'general.architecture' = 'test'; 'test.context_length' = 4096 })
    $d2 = Join-Path $tmp 'd2.gguf'; New-FakeGguf $d2 ([ordered]@{ 'general.architecture' = 'dflash'; 'dflash.selector_rank' = 256 })
    $d1 = Join-Path $tmp 'd1.gguf'; New-FakeGguf $d1 ([ordered]@{ 'general.architecture' = 'dflash'; 'dflash.block_size' = 16 })
    $broken = Join-Path $tmp 'broken.gguf'; [IO.File]::WriteAllText($broken, 'not a model')

    Test-Case 'dense model read from a file' { $m = Resolve-LlmModel -Model $dense -OllamaFolder $tmp; $m.architecture -eq 'test' -and $m.nativeContext -eq 4096 -and $m.speculation -eq 'none' }
    Test-Case 'draft model given: speculation enabled' { (Resolve-LlmModel -Model $dense -Draft $d2 -OllamaFolder $tmp).speculation -eq 'draft' }
    Test-Case 'type draft-dflash2 recognised' { (Get-LlmDraftType $d2) -eq 'draft-dflash2' }
    Test-Case 'type draft-dflash recognised' { (Get-LlmDraftType $d1) -eq 'draft-dflash' }
    Test-Case 'type draft-simple by default' { (Get-LlmDraftType $dense) -eq 'draft-simple' }
    Test-Throw 'non-GGUF file refused' { Resolve-LlmModel -Model $broken -OllamaFolder $tmp } '.'
    Test-Throw 'unknown model refused' { Resolve-LlmModel -Model 'model-absent' -OllamaFolder $tmp } '.'
    Test-Throw 'missing draft model refused' { Resolve-LlmModel -Model $dense -Draft (Join-Path $tmp 'non.gguf') -OllamaFolder $tmp } '.'

    # Fake Ollama store: a model and its draft.
    $man = Join-Path $tmp 'manifests\registry.ollama.ai\library\fake'; [void](New-Item -ItemType Directory $man, (Join-Path $tmp 'blobs'))
    Copy-Item $dense (Join-Path $tmp 'blobs\sha256-aa'); Copy-Item $d2 (Join-Path $tmp 'blobs\sha256-bb')
    [IO.File]::WriteAllText((Join-Path $man 'latest'), '{"layers":[{"mediaType":"application/vnd.ollama.image.model","digest":"sha256:aa","size":1},{"mediaType":"application/vnd.ollama.image.draft","digest":"sha256:bb","size":1}]}')
    $man2 = Join-Path $tmp 'manifests-v2\ollama.com\library\recent'; [void](New-Item -ItemType Directory $man2)
    Copy-Item (Join-Path $man 'latest') (Join-Path $man2 'latest')
    Test-Case 'Ollama tag of the folder of today (manifests-v2)' { (Resolve-LlmModel -Model 'recent' -OllamaFolder $tmp).speculation -eq 'draft' }
    $parts = 1..3 | ForEach-Object { Join-Path $tmp "large-0000$_-of-00003.gguf" }; $parts | ForEach-Object { Copy-Item $dense $_ }
    foreach ($f in $parts[1..2]) { $w = [IO.File]::OpenWrite($f); $w.SetLength(20000000); $w.Close() }
    Test-Case 'model in several files: all of them are counted' { $m = Resolve-LlmModel -Model $parts[0] -OllamaFolder $tmp; $m.sizeGB -eq 0.04 -and $m.name -eq 'large' -and @(Get-LlmModelFiles $parts[0]).Count -eq 3 -and @(Get-LlmModelFiles $dense).Count -eq 1 }
    Remove-Item $parts[2]; Test-Throw 'model in several files: a missing file is named' { Resolve-LlmModel -Model $parts[0] -OllamaFolder $tmp } 'large-00003-of-00003'
    foreach ($s in 'Bench-Model', 'Optimize-Gateway', 'Optimize-Model', 'Start-Model', 'Compare-Engines') {
        Test-Case "-Gpu does not stay in the window after $s" {
            $env:LLM_GPU = 'before'
            try { try { $null = & (Join-Path $engine "$s.ps1") -Model x -Gpu wick 6>&1 } catch { if ($_.Exception.Message -notmatch 'wick') { throw } }; $env:LLM_GPU -eq 'before' } finally { $env:LLM_GPU = $null } }
    }
    $script:fake = $null
    Test-Case 'Ollama tag with a draft model' { $script:fake = Resolve-LlmModel -Model 'fake' -OllamaFolder $tmp; $script:fake.speculation -eq 'draft' }

    $mach = [pscustomobject]@{ host = '127.0.0.1'; port = 8090; gpuUuid = 'GPU-a'; cacheRamMiB = 0; checkpoints = 4; maxServerRamMiB = 1536; maxSharedMemoryMiB = 400 }
    $r = @{ context = 32768; kv = 'f16'; speculation = 'draft'; draftTokens = 7; gpuSampler = $false; ngram = $false; table = 'vram' }
    Test-Case 'arguments: draft, context, and CPU fallback forbidden' { $a = (New-LlmArguments $script:fake $r $mach) -join ' '; $a -match '--spec-draft-n-max 7' -and $a -match '-c 32768' -and $a -match '--fit off' -and $a -match 'draft-dflash2' }
    Test-Case 'arguments: no speculation in the base' { $b = $r.Clone(); $b.speculation = 'none'; $b.draftTokens = 0; ((New-LlmArguments $script:fake $b $mach) -join ' ') -notmatch '--spec|-md' }
    Test-Case 'arguments: no copy of the model in RAM' { $a = (New-LlmArguments $script:fake $r $mach) -join ' '; $a -match '--load-mode dio' -and $a -match '-ot token_embd=CUDA0' -and $a -match '-otd token_embd=CUDA0' -and $a -match '--cache-ram 0' }
    Test-Throw 'arguments: unknown table location refused' { $b = $r.Clone(); $b.table = 'x'; New-LlmArguments $script:fake $b $mach } 'unknown'
    Test-Throw 'memory: model copied to RAM refused' { Assert-LlmHostMemory ([pscustomobject]@{ ramMiB = 14940; sharedMiB = 180 }) $mach } 'Server RAM'
    Test-Throw 'memory: shared memory refused' { Assert-LlmHostMemory ([pscustomobject]@{ ramMiB = 600; sharedMiB = 902 }) $mach } 'Shared'
    Test-Case 'memory: measured case accepted' { Assert-LlmHostMemory ([pscustomobject]@{ ramMiB = 635; sharedMiB = 142 }) $mach; $true }
    Test-Case 'path with a space gets quotes' { (Join-LlmArguments @('-m', 'C:\My Folder\a.gguf')) -eq '-m "C:\My Folder\a.gguf"' }

    Test-Case 'isolation: reads the card of the right PID' { $x = @(ConvertFrom-LlmComputeApps -Rows @('GPU-a, 12', 'GPU-b, 34') -ProcessId 12); $x.Count -eq 1 -and "$($x[0])" -match 'GPU-a' }
    Test-Case 'isolation: a PID on two cards is seen' { @(ConvertFrom-LlmComputeApps -Rows @('GPU-a, 12', 'GPU-b, 12') -ProcessId 12).Count -eq 2 }
    Test-Case 'median, odd and even' { (Get-LlmMedian @(3, 1, 2)) -eq 2 -and (Get-LlmMedian @(1, 2, 3, 4)) -eq 2.5 }
    Test-Throw 'empty median refused' { Get-LlmMedian @() } 'no value'
    $rows = @('2026/12/26 16:00:00.000, 90, 30, 20.0, 300, 405, 0, 0, 0x0000000000000001', '2026/12/26 16:00:00.500, 100, 50, 200.5, 1400, 6500, 90, 80, 0x0000000000000004',
        '[N/A]', '2026/12/26 16:00:01.000, 120, 60, 180.0, 1500, 6501, 95, 85, 0x0000000000000000', '2026/12/26 16:00:01.500, 90, 40, 25.0, 300, 405, 0, 0, 0x0000000000000001')
    Test-Case 'sensors: min, mean and max, idle excluded at both ends' { $c = ConvertFrom-LlmSensors $rows; $c.loadReadings -eq 2 -and $c.powerW.min -eq 180 -and $c.powerW.max -eq 200.5 -and $c.powerW.mean -eq 190.2 -and $c.temperatureC.min -eq 50 -and $c.temperatureC.mean -eq 55 -and $c.temperatureC.max -eq 60 }
    Test-Case 'sensors: share of throttled time' { $c = ConvertFrom-LlmSensors $rows; $c.powerThrottleShare -eq 0.5 -and $c.thermalThrottleShare -eq 0 }
    Test-Case 'sensors: unreadable readings give no summary' { $null -eq (ConvertFrom-LlmSensors @('error', '[N/A], 1')) }
    Test-Case 'sensors: every raw reading is kept' {
        $raw = Join-Path $tmp 'raw.csv'; $rows | Set-Content $raw; $output = Join-Path $tmp 'sous\trial.csv'
        [void](Stop-LlmSampler ([pscustomobject]@{ process = [pscustomobject]@{ HasExited = $true }; file = $raw }) $output)
        $g = @(Get-Content $output); $g.Count -eq 6 -and $g[0] -match '^timestamp,vramMiB,temperatureC,powerW' }
    Test-Case 'sensors: no data' { $null -eq (ConvertFrom-LlmSensors @()) }

    function New-Trial($name, $tokS, $watts, $temp, $heat = 0) {
        $e = [pscustomobject]@{ name = $name; genTokS = $tokS; error = $null; overview = $null; details = @([pscustomobject]@{ trials = @($tokS, ($tokS + 2)) })
            sensors = [pscustomobject]@{ powerW = [pscustomobject]@{ mean = $watts; max = $watts + 20 }; temperatureC = [pscustomobject]@{ mean = $temp; max = $temp }; powerThrottleShare = 1; thermalThrottleShare = $heat } }
        $e.overview = Get-LlmOverview $e ([pscustomobject]@{ maxTemperatureC = 82 }); $e }
    $ref = New-Trial 'base' 25 240 50
    Test-Case 'overview: maximum speed, energy per token and limit' { $b = (New-Trial 'a' 40 200 60).overview; $b.maxTokS -eq 42 -and $b.joulesPerToken -eq 5 -and $b.maxPowerW -eq 220 -and $b.limit -eq 'power' }
    Test-Case 'choice: the fastest wins' { (Select-LlmBest $ref @((New-Trial 'a' 30 240 50), (New-Trial 'b' 44 240 50)) 0.05).name -eq 'b' }
    Test-Case 'choice: at similar speed, the lowest energy wins' { (Select-LlmBest $ref @((New-Trial 'a' 44 240 50), (New-Trial 'b' 43 200 50)) 0.05).name -eq 'b' }
    Test-Case 'choice: a trial that ran too hot is rejected' { (Select-LlmBest $ref @((New-Trial 'a' 50 240 85), (New-Trial 'b' 40 240 50)) 0.05).name -eq 'b' }
    Test-Case 'choice: a trial throttled by heat is rejected' { (Select-LlmBest $ref @(New-Trial 'a' 50 240 60 0.1) 0.05).name -eq 'base' }
    Test-Case 'choice: a gain that is too small changes nothing' { (Select-LlmBest $ref @(New-Trial 'a' 25.5 240 50) 0.05).name -eq 'base' }
    Test-Throw 'overview: missing sensors refused' { Get-LlmOverview ([pscustomobject]@{ name = 'x'; sensors = $null }) $mach } 'No sensor reading'

    $tj = [pscustomobject]@{ type = 'json'; expected = [pscustomobject]@{ a = 1 } }; $tr = [pscustomobject]@{ type = 'regex'; expected = '\b42\b' }
    Test-Case 'quality: a whole measure on invented answers' {
        $cfg = [pscustomobject]@{ Machine = $null; Bench = [pscustomobject]@{ requestTimeoutS = 1; seed = 1 }; Quality = [pscustomobject]@{ maxTokens = 1; reasoningEffort = 'off'
                tasks = @(@($tj, $tr) | ForEach-Object { $x = $_ | Select-Object *; $x | Add-Member id 'q' -Force; $x | Add-Member prompt 'p' -Force; $x }) } }
        $q = & (Get-Module LlmTools) { param($c)
            function Invoke-LlmChat { [pscustomobject]@{ text = '{"a":1}'; finish = 'stop'; durationS = 2; tokens = 7 } }
            Measure-LlmQuality $c } $cfg
        $q.passedCount -eq 1 -and $q.total -eq 2 -and $q.secondsPerPass -eq 4 -and $q.tasks[0].tokens -eq 7
    }
    Test-Case 'quality: correct JSON accepted' { Test-LlmAnswer $tj '{"a":1}' }
    Test-Case 'quality: wrong or invalid JSON refused' { -not (Test-LlmAnswer $tj '{"a":2}') -and -not (Test-LlmAnswer $tj 'hello') }
    Test-Case 'quality: correct regex accepted, empty answer refused' { (Test-LlmAnswer $tr 'Total : **42**') -and -not (Test-LlmAnswer $tr '') }
    $cc = (Get-LlmConfig).Coding; $code = { param($Id, $Body) Test-LlmCode $cc (@($cc.tasks | Where-Object { $_.id -eq $Id })[0]) $Body }; $f = '```'
    foreach ($t in $cc.tasks) { $ref = [IO.File]::ReadAllText((Join-Path $engine "Test\coding\$($t.id).py")); Test-Case "coding: the reference solution passes the hidden tests of '$($t.id)'" { $v = & $code $t.id "Here it is.`n${f}python`n$ref$f`nDone."; if (-not $v.passed) { throw $v.reason }; $true } }
    Test-Case 'coding: wrong code, no code and truncated code refused' { (& $code 'calc' "${f}python`ndef evaluate(t): return 1.0`n$f").reason -match 'WRONG' -and (& $code 'calc' 'I cannot').reason -match 'NO CODE' -and (& $code 'calc' "${f}python`ndef evaluate(t):").reason -match 'TRUNCATED' }
    Test-Case 'coding: access to the computer refused' { foreach ($x in 'import os', 'import collections; collections._sys', 'open("x")', '().__class__') { if ((& $code 'calc' "${f}python`n$x`n$f").reason -notmatch 'REFUSED') { throw $x } }; $true }
    Test-Case 'coding: endless program stopped' { $q = $cc | ConvertTo-Json -Depth 6 | ConvertFrom-Json; $q.timeoutS = 2; (Test-LlmCode $q $q.tasks[0] "${f}python`nwhile True: pass`n$f").reason -match 'TIMEOUT' }
    Test-Throw 'coding: missing Python refused' { Test-LlmCode ([pscustomobject]@{ program = 'no-such-python'; timeoutS = 1 }) $cc.tasks[0] "${f}python`nx=1`n$f" } 'not found'
    Test-Throw 'unknown check type refused' { Test-LlmAnswer ([pscustomobject]@{ type = 'x' }) 'a' } 'unknown'
    Test-Case 'project configuration readable' { $c = Get-LlmConfig; $c.Machine.gpuUuid -match '^GPU-' -and $c.Bench.repetitions -ge 1 }
    $two = Join-Path $tmp 'two-cards.json'; '{ "gpuUuid": "GPU-a", "gpuName": "Big", "vramMiB": 48000, "vramMarginMiB": 2048, "host": "h", "otherGpus": { "small": { "gpuUuid": "GPU-b", "gpuName": "Small", "vramMiB": 6000, "vramMarginMiB": 300 } } }' | Set-Content -LiteralPath $two
    Test-Case 'card: the first one without a name' { $c = Get-LlmMachine -Gpu '' -File $two; $c.gpuUuid -eq 'GPU-a' -and $c.vramMiB -eq 48000 }
    Test-Case 'card: another one keeps the common settings' { $c = Get-LlmMachine -Gpu 'small' -File $two; $c.gpuUuid -eq 'GPU-b' -and $c.vramMiB -eq 6000 -and $c.host -eq 'h' -and $c.gpu -eq 'small' }
    Test-Throw 'card: unknown name refused, never replaced by the first card' { Get-LlmMachine -Gpu 'none' -File $two } 'REFUSED: unknown card'
    Test-Throw 'card: a model that is too large is refused' { Assert-LlmFits (5800MB) (Get-LlmMachine -Gpu 'small' -File $two) 'x' } 'REFUSED: x needs 5800 MiB'
    Test-Case 'card: the same model fits on the first card' { Assert-LlmFits (5800MB) (Get-LlmMachine -Gpu '' -File $two) 'x'; $true }
    '{ "models": { "w": { "kept": 16384 } } }' | Set-Content -LiteralPath (Join-Path $tmp 'window.json')
    '{ "source": "SRC", "rungs": [8192, 16384], "workloads": { "plan-step": { "inputTokens": ["models/w/kept"], "inputShare": 0.25, "outputTokens": "models/w/kept", "outputShare": 0.25 } }, "window": { "keyNames": ["models/w/kept"] } }'.Replace('SRC', (Join-Path $tmp 'window.json').Replace('\', '\\')) | Set-Content -LiteralPath (Join-Path $tmp 'budget-w.json')
    Test-Case 'budget: a part of the window, with its own rungs' { $b = Get-LlmBudget (Join-Path $tmp 'budget-w.json'); $b.workloads[0].inputTokens -eq 4096 -and $b.workloads[0].outputTokens -eq 4096 -and $b.context -eq 16384 }
} finally { Remove-Item -LiteralPath $tmp, $env:RT_ENGINE_HOME -Recurse -Force; $env:RT_ENGINE_HOME = $own }
Write-Host "`n$($script:total - $script:failures) passed out of $($script:total)"
exit [int]($script:failures -gt 0)
