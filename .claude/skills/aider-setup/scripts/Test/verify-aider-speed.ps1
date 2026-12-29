# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  Checks of the speed options. No model, no network. The installed aider is started, with --version only.
.DESCRIPTION
  Exit 0 when every check passes, 1 otherwise.
#>
$ErrorActionPreference = "Stop"
$scripts = Split-Path $PSScriptRoot -Parent
. (Join-Path $scripts "aider-speed.ps1")
$script:bad = 0
function Check([string]$name, [bool]$ok) { if ($ok) { "  ok    $name" } else { $script:bad++; "  FAIL  $name" } }
$names = "AIDER_STABLE_PROMPT", "AIDER_PLAIN_COMMIT", "AIDER_SHORT_TESTS", "AIDER_SHORT_LEDGER", "AIDER_KEEP_EDITS", "AIDER_NO_BROWSER", "AIDER_TEST_MEMO", "LITELLM_LOCAL_MODEL_COST_MAP", "PYTHONPATH"
$saved = @{}; foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n); Set-Item "env:$n" "" }
$folder = Join-Path $env:TEMP ("aider speed " + [guid]::NewGuid().ToString("N"))   # with spaces on purpose
$null = New-Item -ItemType Directory $folder
try {
    Check "no section: nothing is switched on" (-not (Enable-AiderSpeed ([pscustomobject]@{ ollama = 1 })) -and -not $env:AIDER_STABLE_PROMPT -and -not $env:LITELLM_LOCAL_MODEL_COST_MAP -and -not $env:PYTHONPATH)
    $null = Enable-AiderSpeed ('{"speed":{"local_prices":true}}' | ConvertFrom-Json)
    Check "local_prices alone: its variable, nothing else" ($env:LITELLM_LOCAL_MODEL_COST_MAP -eq "True" -and -not $env:PYTHONPATH)
    Check "all false: nothing is switched on" (-not (Enable-AiderSpeed ('{"speed":{"stable_prompt":false,"plain_commit":false,"keep_ready":false}}' | ConvertFrom-Json)) -and -not $env:PYTHONPATH)
    $env:PYTHONPATH = "C:\other"
    $all = '{"speed":{"stable_prompt":true,"plain_commit":true,"keep_ready":true,"short_tests":true,"short_ledger":true,"keep_edits":true,"no_browser":true}}' | ConvertFrom-Json
    $ready = Enable-AiderSpeed $all; $null = Enable-AiderSpeed $all
    Check "all true: variables set, PYTHONPATH kept and not doubled" ($ready -and $env:AIDER_STABLE_PROMPT -eq "1" -and $env:AIDER_PLAIN_COMMIT -eq "1" -and $env:AIDER_SHORT_TESTS -eq "1" -and $env:AIDER_SHORT_LEDGER -eq "1" -and $env:AIDER_KEEP_EDITS -eq "1" -and $env:AIDER_NO_BROWSER -eq "1" -and $env:PYTHONPATH -eq "$(Join-Path $scripts 'aider-fast');C:\other")
    $null = Enable-AiderSpeed ([pscustomobject]@{ ollama = 1 })
    Check "the next run without the options does not keep them" (@("AIDER_STABLE_PROMPT", "AIDER_PLAIN_COMMIT", "AIDER_SHORT_TESTS", "AIDER_SHORT_LEDGER", "AIDER_KEEP_EDITS", "AIDER_NO_BROWSER" | Where-Object { [Environment]::GetEnvironmentVariable($_) }).Count -eq 0)

    $memo = Join-Path $folder "results.jsonl"
    Check "reuse_tests absent: no variable, no result" (-not (Enable-TestMemo $all $memo) -and -not $env:AIDER_TEST_MEMO -and (Read-TestMemo $memo).Count -eq 0)
    $on = Enable-TestMemo ('{"speed":{"reuse_tests":true}}' | ConvertFrom-Json) $memo
    [IO.File]::WriteAllText($memo, '{"commit": "aa", "output": "Ran 1 test\nOK \u00e9"}' + "`n" + '{"commit": "aa", "output": "Ran 2 tests"}' + "`n")
    $results = Read-TestMemo $memo
    Check "reuse_tests: variable set, the last result of a commit wins" ($on -and $env:AIDER_TEST_MEMO -eq $memo -and $results.Count -eq 1 -and $results["aa"] -eq "Ran 2 tests")
    [IO.File]::AppendAllText($memo, "not json`n"); $refused = $false; try { $null = Read-TestMemo $memo } catch { $refused = $true }
    Check "reuse_tests: a damaged file is an error, not a silence" $refused

    $whole = "# Audit`n`n## plan1.md`n- one`n## Notes`n- in plan 1`n`n## plan2.md`n- two`n"
    $parts = Split-AuditReport $whole "plan2.md"
    Check "short audit: only the report on this plan" ($parts.Mine -match "two" -and $parts.Mine -notmatch "one")
    $back = Join-AuditReport $parts.Others ($parts.Mine + "- three`n")
    Check "short audit: nothing is lost when it comes back" (@("# Audit", "- one", "## Notes", "- in plan 1", "- two", "- three") | ForEach-Object { $back.Contains($_) } | Where-Object { -not $_ } | Measure-Object | ForEach-Object { $_.Count -eq 0 })
    Check "short audit: a plan without report gives an empty text" ((Split-AuditReport $whole "plan3.md").Mine -eq "" -and (Join-AuditReport "" "## plan3.md`n- x") -eq "## plan3.md`n- x`n")

    Check "review written: a new line, whatever its size" ((Test-ReportWritten "" "## plan1.md`n- x") -and (Test-ReportWritten "## plan1.md`r`n- a long finding`r`n" "## plan1.md`n- x`n"))
    Check "review written: line ends and empty lines are not a review" (-not (Test-ReportWritten "" "`r`n") -and -not (Test-ReportWritten $null $null) -and -not (Test-ReportWritten "## plan1.md`n- x" "`r`n## plan1.md`r`n- x`r`n`r`n"))
    Check "review written: a report that was erased is not one" (-not (Test-ReportWritten "## plan1.md`n- x" ""))

    $script:lines = @(); $see = { param($text) $script:lines += $text }
    $code = Invoke-ReadyAider @("--version") $folder $see
    Check "an order is executed and its output comes back" ($code -eq 0 -and "$($script:lines)" -match "aider \d+\.\d+")
    $next = $script:ReadyAider
    Check "another aider gets ready behind it" ($null -ne $next -and -not $next.HasExited)
    $script:lines = @(); $code = Invoke-ReadyAider @("--no-such-option", 'quotes "kept" here') $folder $see
    Check "the next one takes the next order, its failure and its error text come back" ($code -ne 0 -and "$($script:lines)" -match "no-such-option")
    $last = $script:ReadyAider; $last.StandardInput.Close()
    Check "without an order it ends by itself, with no error" ($last.WaitForExit(60000) -and $last.ExitCode -eq 0)
} finally {
    if ($script:ReadyAider -and -not $script:ReadyAider.HasExited) { $script:ReadyAider.StandardInput.Close() }
    foreach ($n in $names) { Set-Item "env:$n" "$($saved[$n])" }
    Remove-Item -LiteralPath $folder -Recurse -Force -ErrorAction SilentlyContinue
}
"$($script:bad) failure(s)"; exit [int]($script:bad -gt 0)
