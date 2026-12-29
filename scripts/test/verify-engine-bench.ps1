# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Offline tests of the engine comparison: no card, no network and no model required.
.NOTES
    Exit codes: 0 everything passes, 1 at least one failure.
#>
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$engine = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\.claude\skills\opt-local-vram-llm\scripts\engine'))
$own = $env:RT_ENGINE_HOME; $env:RT_ENGINE_HOME = Join-Path ([IO.Path]::GetTempPath()) ('engine-home-' + [guid]::NewGuid().ToString('N'))   # data folder of the tests, with the example machine file
$null = New-Item -ItemType Directory -Path "$env:RT_ENGINE_HOME\config"; Copy-Item "$engine\config\machine.example.json" "$env:RT_ENGINE_HOME\config\machine.json"
Import-Module (Join-Path $engine 'lib\LlmTools.psm1') -Force
Import-Module (Join-Path $engine 'lib\LlmBench.psm1') -Force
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
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('llmbench-' + [guid]::NewGuid()); [void](New-Item -ItemType Directory $tmp)
try {
    # --- Token budget
    $src = Join-Path $tmp 'budget-source.json'; $cfgB = Join-Path $tmp 'budget.json'
    $write = { param($Plan, $Rungs) Write-LlmJson $src @{ reserve = @{ reply_tokens = 1000 }; ceilings = @{ 'plan.md' = $Plan; code = 500 }; ollama = @{ window_rungs = $Rungs } } }
    Write-LlmJson $cfgB @{ source = $src; workloads = @{ step = @{ inputTokens = @('ceilings/plan.md', 'ceilings/code'); outputTokens = 'reserve/reply_tokens' } }; window = @{ keyNames = @('ceilings/plan.md', 'ceilings/code', 'reserve/reply_tokens') } }
    & $write 700 @(4096, 2048, 8192)
    Test-Case 'budget: sum of the keys, names containing a dot' { $b = Get-LlmBudget $cfgB; $b.workloads[0].inputTokens -eq 1200 -and $b.workloads[0].outputTokens -eq 1000 -and $b.requiredWindow -eq 2200 }
    Test-Case 'budget: first sufficient rung, unsorted list' { (Get-LlmBudget $cfgB).context -eq 4096 }
    Test-Case 'budget: source fingerprint kept' { (Get-LlmBudget $cfgB).sha256 -match '^[0-9A-F]{64}$' }
    & $write 0 @(4096); Test-Throw 'budget: non-positive key refused' { Get-LlmBudget $cfgB } "ceilings/plan.md"
    & $write 700 @(1024); Test-Throw 'budget: no sufficient rung' { Get-LlmBudget $cfgB } 'No window rung'
    Remove-Item $src; Test-Throw 'budget: missing source refused' { Get-LlmBudget $cfgB } 'not found'

    # --- Trial plan
    $comp = [pscustomobject]@{ speculationFactors = @('draftTokens'); engines = [pscustomobject]@{ m = [pscustomobject]@{ reference = [pscustomobject]@{ context = 'budget'; speculation = 'model'; draftTokens = 2; kv = 'f16' }; factors = [pscustomobject]@{ draftTokens = @(1, 2, 3); kv = @('q8_0') } } } }
    $with = [pscustomobject]@{ speculation = 'draft' }; $without = [pscustomobject]@{ speculation = 'none' }
    $e = @(New-BenchTrials $comp $with 65536 @('m'))
    Test-Case 'plan: base, reference, factors; reference level not repeated' { ($e.id -join ' ') -eq 'm__base m__reference m__draftTokens-1 m__draftTokens-3 m__kv-q8_0' }
    Test-Case 'plan: one setting changes per trial' { @($e | Where-Object { $_.role -eq 'factor' } | Where-Object { $a = $_; @($a.settings.Keys | Where-Object { "$($a.settings[$_])" -ne "$($e[1].settings[$_])" }).Count -ne 1 }).Count -eq 0 }
    Test-Case 'plan: context taken from the budget' { $e[1].settings.context -eq 65536 }
    Test-Case 'plan: without a draft model, no speculation trial' { ((New-BenchTrials $comp $without 65536 @('m')).id -join ' ') -eq 'm__reference m__kv-q8_0' }
    $two = $comp | ConvertTo-Json -Depth 9 | ConvertFrom-Json; $two.engines.m | Add-Member byKind ([pscustomobject]@{ moe = [pscustomobject]@{ reference = [pscustomobject]@{ draftTokens = 4 }; factors = [pscustomobject]@{ kv = @(); 'env:FUSE' = @(1) } } })
    Test-Case 'plan: own settings and factors of a mixture-of-experts model' { $x = @(New-BenchTrials $two ([pscustomobject]@{ speculation = 'draft'; kind = 'moe' }) 1 @('m')); ($x.id -join ' ') -eq 'm__base m__reference m__draftTokens-1 m__draftTokens-2 m__draftTokens-3 m__env.FUSE-1' -and $x[1].settings.draftTokens -eq 4 }
    Test-Case 'plan: a dense model keeps the common list' { (@(New-BenchTrials $two ([pscustomobject]@{ speculation = 'draft'; kind = 'dense' }) 65536 @('m')).id -join ' ') -eq ($e.id -join ' ') }
    Test-Case 'switches: passed to the engine, an empty level leaves it unset' { $x = Get-BenchEnvironment @{ kv = 'f16'; 'env:A' = 1; 'env:B' = '' }; $x.Count -eq 1 -and $x.A -eq '1' }
    Test-Case 'switches: those of the engine are kept, a setting wins, an empty level removes one' { $x = Get-BenchEnvironment @{ 'env:A' = 2; 'env:B' = '' } ([pscustomobject]@{ A = 1; B = 1; C = 1 }); $x.Count -eq 2 -and $x.A -eq '2' -and $x.C -eq '1' }
    Test-Throw 'plan: unknown engine refused' { New-BenchTrials $comp $with 1 @('missing') } "missing"
    Test-Case 'order: reproducible, complete, different between blocks' { $o1 = (Get-BenchOrder $e 42 1).id -join ' '; $o1 -eq ((Get-BenchOrder $e 42 1).id -join ' ') -and @(Get-BenchOrder $e 42 2).Count -eq 5 -and @(1..5 | ForEach-Object { (Get-BenchOrder $e 42 $_).id -join ' ' } | Select-Object -Unique).Count -gt 1 }

    # --- Engine options
    $mach = [pscustomobject]@{ host = '127.0.0.1'; port = 1; cacheRamMiB = 0; checkpoints = 4 }
    $mod = [pscustomobject]@{ name = 'x'; files = [pscustomobject]@{ model = 'm.gguf'; draft = 'd.gguf'; projector = $null }; sampling = [pscustomobject]@{} }
    $r = @{ context = 8192; speculation = 'none'; kv = 'f16'; table = 'vram'; ngram = $false; gpuSampler = $false; flash = $true }
    $l = { param($Type, $Plus) $q = $r.Clone(); foreach ($k in $Plus.Keys) { $q[$k] = $Plus[$k] }; (New-BenchArguments $Type $mod $q $mach) -join ' ' }
    Test-Case 'llama.cpp: micro-batch, threads, pMin with a decimal point' { $t = & $l 'llama' @{ microBatch = 1024; threads = 4; pMin = 0.5 }; $t -match '-ub 1024' -and $t -match '-t 4' -and $t -match 'p-min 0\.5' }
    Test-Case 'llama.cpp: flash attention disabled' { (& $l 'llama' @{ flash = $false }) -match '-fa off' }
    Test-Case 'ik: no weights in RAM' { $t = & $l 'ik' @{}; $t -match '--no-mmap' -and $t -match 'token_embd=CUDA0' }
    Test-Throw "ik: sampling on the card refused" { & $l 'ik' @{ gpuSampler = $true } } 'sampling'
    Test-Case 'strata: reading options' { ((New-BenchArguments 'strata' $mod @{ context = 1; speculation = 'draft'; kv = 'fp16'; draftTokens = 7; suffix = '0'; prefillChunk = 1024 } $mach) -join ' ') -match '--draft d.gguf --draft-k 7 --suffix 0 --prefill-chunk 1024' }
    Test-Case 'strata: everything on the card, no CPU, no RAM table' { ((New-BenchArguments 'strata' $mod @{ context = 1; speculation = 'none'; kv = 'fp16' } $mach) -join ' ') -match '--cpu-ffn 0 --host-selector 0 --elastic 0' }
    $hash = 'a' * 64; $conv = Join-Path $tmp 'converted'; $moe = [pscustomobject]@{ name = 'q'; files = [pscustomobject]@{ model = "C:\blobs\sha256-$hash" }; converted = 'C:\c' }
    $rm = @{ context = 8; speculation = 'mtp'; kv = 'fp16'; draftTokens = 4; pMin = 0.5; prefillChunk = 2048; vramReserveMiB = 512 }
    Test-Case 'strata-moe: converted files, drafts, decimal point' { $t = (New-BenchArguments 'strata-moe' $moe $rm $mach) -join ' '; $t -match '--native C:\\c\\trunk40.gguf' -and $t -match '--mtp C:\\c\\mtp --spec 4 --spec-min-p 0\.5' -and $t -match '--max-context 8 ' }
    Test-Throw 'strata-moe: model that is not converted refused' { New-BenchArguments 'strata-moe' ([pscustomobject]@{ name = 'q'; files = $moe.files; converted = $null }) $rm $mach } 'not converted'
    $mc = [pscustomobject]@{ convertedModels = [pscustomobject]@{ $hash = $conv } }
    Test-Throw 'strata-moe: incomplete conversion refused' { Get-BenchConverted $mc $moe } 'incomplete'
    foreach ($f in 'pack', 'mtp') { [void](New-Item -ItemType Directory -Force (Join-Path $conv $f)) }; foreach ($f in 'trunk40.gguf', 'expert-profile.bin') { [IO.File]::WriteAllText((Join-Path $conv $f), 'x') }
    Test-Case 'strata-moe: conversion found by the fingerprint, none for another model' { (Get-BenchConverted $mc $moe) -eq $conv -and $null -eq (Get-BenchConverted $mc ([pscustomobject]@{ files = [pscustomobject]@{ model = 'C:\x.gguf' } })) }
    Test-Case 'RAM cap: Windows keeps the program under the limit' {
        $p = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList '-NoProfile', '-Command', '$a = New-Object byte[] 200MB; for ($i = 0; $i -lt $a.Length; $i += 4096) { $a[$i] = 1 }; Start-Sleep 20'; [void]$p.Handle
        try { [LlmRam]::Cap($p, 16, 60); Start-Sleep 4; $p.Refresh(); -not $p.HasExited -and $p.WorkingSet64 -le 61MB } finally { if (-not $p.HasExited) { $p.Kill() } }
    }
    Test-Throw 'RAM cap: a minimum above the maximum refused' { [LlmRam]::Cap([Diagnostics.Process]::GetCurrentProcess(), 64, 32) } '.'
    Test-Throw 'setting unknown to the engine refused' { New-BenchArguments 'strata' $mod @{ context = 1; speculation = 'none'; kv = 'fp16'; pMin = 0.5 } $mach } "pMin"
    Test-Throw 'unknown engine type refused' { New-BenchArguments 'other' $mod $r $mach } 'unknown'

    # --- Memory: a peak reached between two readings must still be reported
    $mem = Join-Path $tmp 'memory.csv'; $t0 = [datetime]'2026-01-01T10:00:10'
    $reading = { param([string[]]$Rows) [IO.File]::WriteAllLines($mem, $Rows); [pscustomobject]@{ ps = [powershell]::Create(); file = $mem } }
    Test-Case 'memory: loading peak seen by Windows, not by the readings' { $x = Stop-BenchMemory (& $reading @('2026/01/01 10:00:12.000,700,180,14000', '2026/01/01 10:00:14.000,720,182,14000')) $t0; $x.loadPeakRamMiB -eq 14000 -and $x.maxRamMiB -eq 720 -and $x.maxSharedMiB -eq 182 }
    Test-Throw 'memory: no reading after loading refused' { Stop-BenchMemory (& $reading @('2026/01/01 10:00:08.000,700,180,900')) $t0 } 'after loading'

    # A real process stands for the engine: its RAM (tens of MiB) is above a 1 MiB limit, then below a huge one.
    Test-Case 'memory: engine stopped above the limit' {
        $p = Start-Process powershell.exe -ArgumentList '-NoProfile', '-Command', 'Start-Sleep 60' -PassThru -WindowStyle Hidden; $m = Start-BenchMemory $p.Id $mem 200 1 0
        try { $p.WaitForExit(45000) -and [IO.File]::ReadAllText("$mem.stop") -match '^MEMORY STOP: RAM \d+ MiB \(limit 1\)' } finally { $m.ps.Stop(); if (-not $p.HasExited) { $p.Kill() } }
    }
    Test-Case 'memory: engine kept below the limit' {
        $p = Start-Process powershell.exe -ArgumentList '-NoProfile', '-Command', 'Start-Sleep 60' -PassThru -WindowStyle Hidden; $m = Start-BenchMemory $p.Id $mem 200 100000 100000
        try { -not $p.WaitForExit(6000) -and (Test-Path -LiteralPath $mem) -and -not (Test-Path -LiteralPath "$mem.stop") } finally { $m.ps.Stop(); if (-not $p.HasExited) { $p.Kill() } }
    }

    # --- Streamed answers: every engine format, then the refusals
    $ch = [pscustomobject]@{ id = 'c'; group = 'short'; ids = @(1, 2, 3, 4); outputTokens = 8; text = 'hello<think>' }
    $reply = { param([object[]]$Lines) $r = New-Object LlmReply; $r.Start = [datetime]'2026-01-01T10:00:00'; foreach ($l in $Lines) { $r.Lines.Add((New-Object LlmLine($l[0], $l[1]))); $r.TotalMs = $l[0] }; $r }
    $sse = { param($N, $Text, $Stop) 'data: {"content":"' + $Text + '","stop":' + $Stop + ',"timings":{"prompt_n":4,"prompt_ms":40,"predicted_n":' + $N + ',"predicted_ms":60,"draft_n":4,"draft_n_accepted":1}}' }
    Test-Case 'llama.cpp stream: token held back counted with the next piece' { $x = ConvertFrom-BenchSse (& $reply @(@(50, (& $sse 1 'a' 'false')), @(90, (& $sse 3 'b' 'false')), @(100, (& $sse 3 '' 'true')))) $ch; $x.stream.tokens -eq '1 2' -and $x.stream.ms -eq '50.00 90.00' -and $x.text -eq 'ab' -and $x.tokens -eq 3 -and $x.acceptance -eq 0.25 -and $x.promptEnd -eq 'hello<think>' }
    Test-Throw 'llama.cpp stream: cut answer refused' { ConvertFrom-BenchSse (& $reply @(, @(50, (& $sse 1 'a' 'false')))) $ch } 'incomplete'
    Test-Throw 'llama.cpp stream: error line refused' { ConvertFrom-BenchSse (& $reply @(, @(5, 'error: {"code":500,"message":"out of memory"}'))) $ch } 'out of memory'
    Test-Case 'Ollama stream: loading time and counts' { $x = ConvertFrom-BenchNdjson (& $reply @(@(50, '{"response":"a","done":false}'), @(60, '{"response":"","done":true,"prompt_eval_count":4,"prompt_eval_duration":1000000,"eval_count":2,"eval_duration":2000000,"load_duration":3000000000}'))) $ch; $x.engineLoadS -eq 3 -and $x.tokens -eq 2 }
    Test-Throw 'Ollama stream: cut answer refused' { ConvertFrom-BenchNdjson (& $reply @(, @(50, '{"response":"a","done":false}'))) $ch } 'incomplete'
    Test-Case 'strata: speed, acceptance, cached tokens removed' { $x = ConvertFrom-BenchStrata (& $reply @(@(1, 'PP 4 4 40.0 100.0'), @(50, 'T 5'), @(150, 'T 6'), @(151, 'DONE 2 4 40.0 200.0 length 1 4 1'))) $ch; $x.tokens -eq 2 -and [math]::Abs($x.genS - 0.2) -lt 1e-9 -and $x.acceptance -eq 0.25 -and $x.readTokens -eq 3 -and ($x.ids -join ' ') -eq '5 6' }
    Test-Throw 'strata: lost token refused' { ConvertFrom-BenchStrata (& $reply @(@(50, 'T 5'), @(151, 'DONE 2 4 40.0 200.0 length 0 0 0'))) $ch } 'announces 2'
    Test-Throw 'strata: missing speed refused' { ConvertFrom-BenchStrata (& $reply @(@(50, 'T 5'), @(151, 'DONE 1 4 40.0 0.0 length 0 0 0'))) $ch } 'no speed'

    # A small script stands for the engine: it answers one request, refuses the second, then stops.
    $fake = Join-Path $tmp 'fake.ps1'; [IO.File]::WriteAllText($fake, "[Console]::Out.WriteLine('READY 10'); while (`$l = [Console]::In.ReadLine()) { if (`$l -eq 'GEN 1') { 'T 7'; Start-Sleep -Milliseconds 300; 'T 8'; 'DONE' } elseif (`$l -eq 'WAIT') { Start-Sleep 5 } elseif (`$l -eq 'BAD') { 'ERR no' } else { exit } }")
    $talk = New-Object LlmTalk((Get-Command powershell.exe).Source, "-NoProfile -ExecutionPolicy Bypass -File `"$fake`"", (Join-Path $tmp 'fake.log'))
    try {
        Test-Case 'dialogue: lines stamped at their own time' { [void]$talk.Ask($null, 'READY', 30); $x = $talk.Ask('GEN 1', 'DONE', 10); $x.Lines.Count -eq 3 -and ($x.Lines[1].Ms - $x.Lines[0].Ms) -gt 200 }
        Test-Throw 'dialogue: refusal of the engine reported' { $talk.Ask('BAD', 'DONE', 10) } 'ERR no'
        Test-Throw 'dialogue: deadline respected' { $talk.Ask('WAIT', 'DONE', 1) } 'after 1 s'
        Test-Throw 'dialogue: stopped engine reported' { $talk.Ask('END', 'DONE', 20) } 'stopped'
    } finally { if (-not $talk.Process.HasExited) { $talk.Process.Kill() }; $talk.Dispose() }

    # A small local server stands for the API: two pieces 300 ms apart, then an HTTP error, then silence.
    $listen = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0); $listen.Start(); $url = "http://127.0.0.1:$($listen.LocalEndpoint.Port)/"
    $ps = [powershell]::Create(); [void]$ps.AddScript({ param($L) foreach ($case in 'ok', 'error', 'silent') {
            $c = $L.AcceptTcpClient(); $s = $c.GetStream(); $b = New-Object byte[] 4096; [void]$s.Read($b, 0, 4096); $w = { param($t) $x = [Text.Encoding]::UTF8.GetBytes($t); $s.Write($x, 0, $x.Length); $s.Flush() }
            if ($case -eq 'ok') { & $w "HTTP/1.1 200 OK`r`nConnection: close`r`n`r`ndata: 1`n`n"; Start-Sleep -Milliseconds 300; & $w "data: 2`n`n" } elseif ($case -eq 'error') { & $w "HTTP/1.1 400 Bad Request`r`nContent-Length: 7`r`nConnection: close`r`n`r`ntoo big" } else { Start-Sleep 4 }
            $c.Close() } }).AddArgument($listen); $task = $ps.BeginInvoke()
    try {
        Test-Case 'HTTP stream: pieces stamped at their own time' { $x = [LlmHttpStream]::Post($url, '{}', 10); $x.Lines.Count -eq 2 -and ($x.Lines[1].Ms - $x.Lines[0].Ms) -gt 200 }
        Test-Throw 'HTTP stream: error text reported' { [LlmHttpStream]::Post($url, '{}', 10) } 'HTTP 400: too big'
        Test-Throw 'HTTP stream: deadline respected' { [LlmHttpStream]::Post($url, '{}', 1) } 'after 1 s'
    } finally { $listen.Stop(); $ps.Stop() }

    # --- Phases
    $marks = (Read-LlmJson (Join-Path $engine 'config\comparison.json')).phases
    Test-Case 'phases: Glimmer marks, code between fences, text around' { $x = Get-BenchPieces @(' to=self<|message|>', 'hm ```', '<|start|>assistant to=user<|message|>', "See:`n", '```rust', "`nfn main`n", '```', "`nDone") 'assistant' $marks; ($x.names -join ' ') -eq 'thinking thinking thinking text code code code text' -and $x.thinkingDone -and $x.codeDone }
    Test-Case 'phases: thinking opened by the prompt, never closed' { $x = Get-BenchPieces @('hm', 'hm') "assistant`n<think>`n" $marks; ($x.names -join ' ') -eq 'thinking thinking' -and -not $x.thinkingDone }
    Test-Case 'phases: no thinking, code cut before its end' { $x = Get-BenchPieces @("Hi`n", '```', 'x = 1') 'assistant' $marks; ($x.names -join ' ') -eq 'text code code' -and -not $x.codeDone }
    $card = @(0..7 | ForEach-Object { "2026/01/01 10:00:00.$('{0:d3}' -f (50 + 100 * $_)), 100, 40, $(100 + 10 * $_), 1600, 6500, 90, 50, 0x0" })
    $wl = [pscustomobject]@{ start = '2026-01-01T10:00:00.0000000'; finish = '2026-01-01T10:00:00.8000000'; readTokens = 100; readTokS = 1000; tokens = 6; genTokS = 10; limit = 10; promptEnd = '<think>'
        stream = [pscustomobject]@{ ms = '200.00 300.00 500.00 800.00'; tokens = '1 2 1 2'; pieces = @('a', '</think>', "`n```````n", 'x') } }
    $f = @{}; foreach ($x in (Get-BenchPhases $wl $card $marks)) { $f[$x.phase] = $x }
    # Prompt 0-100 ms; thinking = 100 + 100 ms for 3 tokens; code starts after a line break, hence one text piece then code.
    Test-Case 'phases: prompt and first token' { $f.prompt.tokS -eq 1000 -and $f.prompt.sensors.powerW.mean -eq 100 -and $f.firstToken.durationS -eq 0.2 }
    Test-Case 'phases: time is the sum of the waits' { $f.thinking.tokens -eq 3 -and $f.thinking.durationS -eq 0.2 -and $f.thinking.tokS -eq 15 -and $f.thinking.complete -and $f.code.durationS -eq 0.3 }
    Test-Case 'phases: readings of each phase only' { $f.thinking.readings -eq 2 -and $f.thinking.sensors.powerW.min -eq 110 -and $f.code.readings -eq 3 -and $f.code.sensors.powerW.max -eq 170 }
    Test-Case 'phases: durations add up, jitter given' { [math]::Abs($f.thinking.durationS + $f.text.durationS + $f.code.durationS - $f.generation.durationS) -lt 1e-9 -and $f.generation.jitterMs -gt 0 -and $f.generation.maxGapMs -eq 300 }
    $hw = [pscustomobject]@{ powerLimitW = 250; maxClockMHz = 1620; maxMemoryMHz = 6500; vramMiB = 1000 }
    Test-Case 'columns: every sensor with its minimum, mean and maximum, shares of the limits' { $x = Get-BenchSensorColumns $f.code.sensors $hw; $x.Count -eq 27 -and $x.maxPowerW -eq 170 -and $x.powerSharePct -eq 64 -and $x.memoryClockSharePct -eq 100 -and $x.vramSharePct -eq 10 }
    Test-Case 'columns: same columns, empty, without a reading' { $x = Get-BenchSensorColumns $null $hw; $x.Count -eq 27 -and $null -eq $x.meanPowerW -and $null -eq $x.powerSharePct }
    $rows = @('2026/01/01 10:00:00.100,700,100,900', '2026/01/01 10:00:00.300,800,120,900', '2026/01/01 10:00:05.000,9,9,9')
    Test-Case 'columns: RAM and shared memory of one phase' { $x = Get-BenchMemoryColumns $rows ([datetime]'2026-01-01T10:00:00') ([datetime]'2026-01-01T10:00:01'); $x.meanRamMiB -eq 750 -and $x.maxSharedMiB -eq 120 -and $x.memoryReadings -eq 2 }
    Test-Case 'columns: no memory reading gives empty cells, not zero' { $x = Get-BenchMemoryColumns $rows ([datetime]'2026-01-01T11:00:00') ([datetime]'2026-01-01T11:00:01'); $null -eq $x.maxRamMiB -and $x.memoryReadings -eq 0 }
    $wl.stream = $null
    Test-Case 'phases: trial without stamps, no invented phase' { ((Get-BenchPhases $wl $card $marks | ForEach-Object { $_.phase }) -join ' ') -eq 'prompt generation total' }
    Test-Case 'phases: ids converted once each' { $script:calls = 0; $e = [pscustomobject]@{ workloads = @([pscustomobject]@{ ids = @(5, 6, 5); text = ''; stream = [pscustomobject]@{ pieces = $null } }) }; $r = Add-BenchText $e { param([int[]]$Ids) $script:calls++; ($Ids | ForEach-Object { "<$_>" }) -join '' } @{}; $r.workloads[0].text -eq '<5><6><5>' -and ($r.workloads[0].stream.pieces -join '|') -eq '<5>|<6>|<5>' -and $script:calls -eq 3 }

    # --- Statistics, text
    # Reference: mean 10, standard deviation 1, n = 3, t(0.975; 2) = 4.303, hence 4.303 / sqrt(3) = 2.4843.
    Test-Case 'statistics: Student interval' { $s = Get-BenchStat @(9, 10, 11); [math]::Abs($s.stdDev - 1) -lt 1e-9 -and [math]::Abs($s.ci95 - 2.4843) -lt 1e-3 }
    Test-Case 'statistics: a single measurement, no interval' { $null -eq (Get-BenchStat @(5)).ci95 }
    $mk = { param($Rep, $V) [pscustomobject]@{ repetition = $Rep; v = $V } }
    Test-Case 'paired change: significant when regular' { $s = Get-BenchChange @((& $mk 1 110), (& $mk 2 221), (& $mk 3 330)) @((& $mk 1 100), (& $mk 2 200), (& $mk 3 300)) 'v'; [math]::Abs($s.mean - 10.1667) -lt 1e-3 -and $s.significant }
    Test-Case 'paired change: not significant when noisy' { -not (Get-BenchChange @((& $mk 1 130), (& $mk 2 80), (& $mk 3 105)) @((& $mk 1 100), (& $mk 2 100), (& $mk 3 100)) 'v').significant }
    Test-Case 'common text: markers ignored' { (Get-BenchCommonText 'abc<|eom|>def' 'abcdeX') -eq 0.833 }
    Test-Case 'final answer: after the last separator' { (Get-BenchAnswer ' to=self<|message|>draft REPONSE: 1<|start|>assistant to=user<|message|>REPONSE: 2<|eot|>' @('to=user<\|message\|>')) -eq 'REPONSE: 2' }
    Test-Case 'step time: scaled to the exact budget' { (Get-BenchStepTime @([pscustomobject]@{ workload = 'plan-step'; readTokS = 1000; genTokS = 50 }) ([pscustomobject]@{ workloads = @([pscustomobject]@{ id = 'plan-step'; inputTokens = 20000; outputTokens = 4000 }) })) -eq 100 }
    Test-Case 'readings: only the requested window is kept' { @(Select-BenchReadings @('2026/01/01 10:00:00.000, 1', '2026/01/01 10:00:05.000, 2', 'unreadable', '2026/01/01 10:00:09.000, 3') ([datetime]'2026-01-01T10:00:04') ([datetime]'2026-01-01T10:00:06')).Count -eq 1 }

    # --- Combination
    $st = { param($Mean, $Significant) [pscustomobject]@{ n = 3; mean = $Mean; significant = $Significant } }
    $li = { param($Role, $F, $Lev, $T, $Ec, $Significant, $Adm) [pscustomobject]@{ id = "m__$F-$Lev"; engine = 'm'; role = $Role; factor = $F; level = $Lev; settings = [pscustomobject]@{ a = $(if ($F -eq 'a') { $Lev } else { 0 }); b = $(if ($F -eq 'b') { $Lev } else { 0 }) }; admissible = $Adm; stepTimeS = (& $st $T $null); stepChange = (& $st $Ec $Significant) } }
    $res = @((& $li 'reference' '' '' 100 $null $null $true), (& $li 'factor' 'a' 1 90 (-10) $true $true), (& $li 'factor' 'a' 2 80 (-20) $true $false), (& $li 'factor' 'b' 5 92 (-8) $true $true))
    Test-Case 'combination: best levels, out-of-limit level rejected' { $c = New-BenchCombination $res 'm' 0.05; $c.settings.a -eq 1 -and $c.settings.b -eq 5 }
    Test-Case 'combination: none when only one setting wins' { $null -eq (New-BenchCombination $res[0..1] 'm' 0.05) }
    Test-Case 'best: an out-of-limit trial is never chosen' { (Select-BenchBest $res 'm').stepTimeS.mean -eq 90 }

    # --- Continued campaign: a trial is kept only when it was measured with the settings of today
    $old = Join-Path $tmp 'trial.json'; $today = [pscustomobject]@{ id = 'm__quality'; settings = @{ b = 5; a = 1; kv = 'f16'; ngram = $true } }
    Write-LlmJson $old ([ordered]@{ error = $null; settings = [ordered]@{ a = 1; b = 5; ngram = $true; kv = 'f16' } })
    Test-Case 'campaign: same settings, whatever their order: kept' { Test-BenchDone $old $today }
    Write-LlmJson $old ([ordered]@{ error = $null; settings = [ordered]@{ a = 1; b = 4; ngram = $true; kv = 'f16' } })
    Test-Case 'campaign: other settings under the same name: measured again' { -not (Test-BenchDone $old $today) }
    Write-LlmJson $old ([ordered]@{ error = 'x'; settings = $today.settings }); Test-Case 'campaign: a failed or absent trial is measured' { -not (Test-BenchDone $old $today) -and -not (Test-BenchDone "$old.no" $today) }
    $two = @([pscustomobject]@{ id = 'm__quality'; engine = 'm'; role = 'quality'; error = $null; settings = [pscustomobject]@{ a = 1 } })
    Test-Case 'report: the quality of the best settings only' { @(Select-BenchQuality $two 'm' ([pscustomobject]@{ settings = @{ a = 1 } })).Count -eq 1 -and @(Select-BenchQuality $two 'm' ([pscustomobject]@{ settings = @{ a = 2 } })).Count -eq 0 -and @(Select-BenchQuality $two 'm' $null).Count -eq 0 }

    # --- Thermal guard: a fake sensor replaces nvidia-smi, a ping stands for the engine
    $guard = Join-Path $engine 'lib\Thermal-Guard.ps1'
    $attempt = {
        param($Reading, $Silent, $Life)
        $v = Start-Process ping.exe -ArgumentList "-n $Life 127.0.0.1" -WindowStyle Hidden -PassThru; [void]$v.Handle; $f = Join-Path $tmp "$([guid]::NewGuid()).json"
        $cmd = Join-Path $tmp "$([guid]::NewGuid()).cmd"; [IO.File]::WriteAllText($cmd, "@echo off`r`n$($Reading -replace '& ', "`r`n")`r`n")
        $g = Start-Process powershell.exe -WindowStyle Hidden -PassThru -ArgumentList (Join-LlmArguments @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $guard, '-Root', "$($v.Id)", '-MaxC', '65', '-SensorSilentS', "$Silent", '-Output', $f, '-Reader', 'cmd.exe', '-ReaderArguments', "/c $cmd"))
        [void]$g.Handle; [void]$g.WaitForExit(40000)
        $c = $g.ExitCode; [void]$v.WaitForExit(3000); [pscustomobject]@{ code = $c; stopped = $v.HasExited; report = $(if (Test-Path $f) { Read-LlmJson $f } else { $null }) }
        if (-not $v.HasExited) { Stop-Process -Id $v.Id -Force }
    }
    Test-Case 'guard: engine stopped after two readings above 65 C' { $x = & $attempt 'echo 50& echo 70& echo 71& ping -n 20 127.0.0.1 >nul' 10 30; $x.code -eq 3 -and $x.stopped -and $x.report.temperatureC -eq 71 }
    Test-Case 'guard: an isolated value does not stop the engine' { $x = & $attempt 'echo 70& echo 50& echo 70& echo 50& ping -n 8 127.0.0.1 >nul' 30 3; $x.code -eq 0 -and $null -eq $x.report }
    Test-Case 'guard: silent sensor, engine stopped' { $x = & $attempt 'echo 50& ping -n 20 127.0.0.1 >nul' 1 30; $x.code -eq 3 -and $x.report.reason -match 'silent' }
    Test-Throw 'guard: limit above the vendor limit refused' { Start-LlmGuard -ProcessId 1 -Machine ([pscustomobject]@{ maxTemperatureC = 90; vendorMaxTemperatureC = 82 }) } 'vendor'
} finally { Remove-Item -LiteralPath $tmp, $env:RT_ENGINE_HOME -Recurse -Force; $env:RT_ENGINE_HOME = $own }
Write-Host "`n$($script:total - $script:failures) passed out of $($script:total)"
exit $(if ($script:failures) { 1 } else { 0 })
