# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  Checks of the options for a plan whose tests stay red. No model, no network: a small git project in a temporary folder.
.DESCRIPTION
  Exit 0 when every check passes, 1 otherwise. Needs git and python in PATH.
#>
$ErrorActionPreference = "Stop"
$scripts = Split-Path $PSScriptRoot -Parent
. (Join-Path $scripts "aider-plan-core.ps1")
. (Join-Path $scripts "aider-attempts.ps1")
$script:bad = 0
function Check([string]$name, [bool]$ok) { if ($ok) { "  ok    $name" } else { $script:bad++; "  FAIL  $name" } }
function Fails([scriptblock]$what) { try { $null = & $what; return $false } catch { return $true } }
$root = Join-Path $env:TEMP ("aider attempts " + [guid]::NewGuid().ToString("N"))   # with spaces on purpose
$null = New-Item -ItemType Directory (Join-Path $root "Test") -Force
function Save([string]$name, [string]$text) { [IO.File]::WriteAllText((Join-Path $root $name), $text) }
function Commit([string]$why) { $null = Invoke-ProjectGit $root @("add", "-A"); $null = Invoke-ProjectGit $root @("commit", "-q", "-m", $why) }
$run = {
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { (& cmd /c "cd /d `"$root`" && python -B -m unittest discover -s Test -t . 2>&1") -join "`n" } finally { $ErrorActionPreference = $prev }
}
try {
    $off = Get-AttemptOptions ('{"tests":{"command":""}}' | ConvertFrom-Json)
    Check "keys absent: both options are off" ($off.FixSessions -eq 0 -and -not $off.KeepBest)
    $on = Get-AttemptOptions ('{"tests":{"fix_sessions":2,"fix_output_chars":50,"keep_best_attempt":true}}' | ConvertFrom-Json)
    Check "keys present: both options are read" ($on.FixSessions -eq 2 -and $on.OutputChars -eq 50 -and $on.KeepBest)
    Check "sessions without an output limit are refused" (Fails { Get-AttemptOptions ('{"tests":{"fix_sessions":1}}' | ConvertFrom-Json) })
    Check "a negative number of sessions is refused" (Fails { Get-AttemptOptions ('{"tests":{"fix_sessions":-1}}' | ConvertFrom-Json) })
    Check "sessions for open steps: absent is 0, present is read, negative is refused" ($off.OpenStepSessions -eq 0 -and (Get-AttemptOptions ('{"tests":{"open_step_sessions":3}}' | ConvertFrom-Json)).OpenStepSessions -eq 3 -and (Fails { Get-AttemptOptions ('{"tests":{"open_step_sessions":-1}}' | ConvertFrom-Json) }))
    $steps = Get-OpenSteps "## plan3.md`n- [x] one`n- [ ] two`n- [!] three`n  - [ ] audit: four"
    Check "only the open steps are found" ($steps.Count -eq 2 -and $steps[0] -eq "- [ ] two" -and $steps[1] -eq "- [ ] audit: four")
    Check "a finished section has none" ((Get-OpenSteps "- [x] one`n- [~] two").Count -eq 0)
    $note = Get-OpenStepsNote $steps @("C:\p\world.py", "C:\p\Test\test_world.py")
    Check "the note names the steps and the open files" ($note -match "world\.py, test_world\.py" -and $note -match "audit: four")
    $said = "Git working dir: C:\p`n`n## plan2.md`n`n- **Serious - planner.py**: the ends are never tested, so a blocked cell passes.`n`nTokens: 11k sent, 1.2k received.`n"
    $report = Get-PlainReport $said "plan2.md"
    Check "a plain report is found, with its heading and without the token line" ($report.StartsWith("## plan2.md") -and $report.EndsWith("passes.") )
    Check "a serious finding reopens the plan, a clean report does not" ((Get-PlainReportTasks $report)[0] -match "^- \[ \] audit:" -and (Get-PlainReportTasks "## plan2.md`nReviewed, no serious problem was found.").Count -eq 0)
    $both = $report + "`n`n## progress.md`n- [x] old step`n- [ ] audit: test the ends`n- [ ] audit: add a type"
    $tasks = Get-PlainReportTasks $both
    Check "the ledger lines the reviewer wrote are kept" ($tasks.Count -eq 2 -and $tasks[0] -eq "- [ ] audit: test the ends")
    $file = Join-Path $root "audit-report.txt"
    foreach ($start in "", "earlier report`n") {
        [IO.File]::WriteAllText($file, $start); Add-PlainReport $file $both; $now = [IO.File]::ReadAllText($file)
        Check "the report is added to a file of $($start.Length) characters, without the ledger part" ($now.Contains("the ends are never tested") -and -not $now.Contains("old step") -and $now.StartsWith($(if ($start) { "earlier" } else { "## plan2.md" })))
    }
    Remove-Item -LiteralPath $file
    $scope = Get-AuditScope ('{"audit":{"reopen_severities":["Critical","Serious"],"later_rounds_check_only":true}}' | ConvertFrom-Json)
    $first = Get-AuditScopeNote $scope 1; $second = Get-AuditScopeNote $scope 2
    Check "severities: only the listed ones get a line in progress.md" ($first -match "Only a finding marked Critical, Serious gets a line" -and $first -notmatch "review round")
    Check "later rounds check the corrections" ($second -match "review round 2" -and $second -match "whether each is corrected")
    Check "without the keys nothing is added" ((Get-AuditScopeNote (Get-AuditScope ('{"audit":{}}' | ConvertFrom-Json)) 3) -eq "")
    $refused = $false; try { $null = Get-AuditScope ('{"audit":{"reopen_severities":["Se rious"]}}' | ConvertFrom-Json) } catch { $refused = $true }
    Check "a severity of two words is refused" $refused
    Check "a question, another plan or an edit block is not a report" ((Get-PlainReport "Shall I fix it?`nTokens: 1k sent" "plan2.md") -eq "" -and (Get-PlainReport $said "plan3.md") -eq "" -and (Get-PlainReport ($said -replace "- \*\*", "<<<<<<< SEARCH`n- **") "plan2.md") -eq "")
    $m = Get-FixMessage "plan2.md" (("a" * 100) + "END") 50
    Check "the message keeps the end of a long output" ($m.EndsWith("END") -and $m -notmatch "a{60}" -and $m -match "plan2.md")

    $null = Invoke-ProjectGit $root @("init", "-q")
    $null = Invoke-ProjectGit $root @("config", "user.name", "John Wick"); $null = Invoke-ProjectGit $root @("config", "user.email", "wick@example.org")
    Save "progress.md" "start"; Commit "start"
    $before = @(Invoke-ProjectGit $root @("rev-parse", "HEAD"))[0]
    Save "Test\__init__.py" ""
    Save "Test\test_calc.py" "import unittest`nfrom calc import add, sub`nclass T(unittest.TestCase):`n    def test_add(self): self.assertEqual(add(1, 2), 3)`n    def test_sub(self): self.assertEqual(sub(3, 2), 1)`n"
    Save "calc.py" "def add(a, b): return a + b`ndef sub(a, b): return a + b`n"; Commit "one of two passes"
    Check "one commit only: nothing to compare" ($null -eq (Restore-BestAttempt $root $before @("progress.md") $run))
    $files = Get-FailingFiles (& $run) $root
    Check "a failing test gives its file and its source" ($files.Count -eq 2 -and (Split-Path $files[0] -Leaf) -eq "test_calc.py" -and (Split-Path $files[1] -Leaf) -eq "calc.py")
    Save "calc.py" "def add(a, b) return a + b`n"; Save "extra.py" "x = 1`n"; Save "progress.md" "second"; Commit "syntax error"
    $files = Get-FailingFiles (& $run) $root
    Check "a module that does not import is found too" ($files.Count -eq 2)
    Check "a green output gives no file" ((Get-FailingFiles "Ran 3 tests in 0.1s`n`nOK" $root).Count -eq 0)

    Save "calc.py" "an edit nobody committed"
    Check "an uncommitted change: nothing is touched" ($null -eq (Restore-BestAttempt $root $before @("progress.md") $run) -and (Get-Content (Join-Path $root "calc.py") -Raw) -match "nobody")
    $null = Invoke-ProjectGit $root @("checkout", "HEAD", "--", "calc.py")
    $r = Restore-BestAttempt $root $before @("progress.md") $run
    Check "the better earlier version comes back" ($r.Restored -and $r.Passed -eq 1 -and $r.LastPassed -eq 0 -and (Get-Content (Join-Path $root "calc.py") -Raw) -match "def sub")
    Check "a file born in the bad version is gone, the ledger is kept" (-not (Test-Path (Join-Path $root "extra.py")) -and (Get-Content (Join-Path $root "progress.md") -Raw) -eq "second")
    Check "the bad version stays in the history" ((Invoke-ProjectGit $root @("log", "--format=%s")) -contains "syntax error")
    Save "calc.py" "def add(a, b): return a + b`ndef sub(a, b): return a - b`n"; Commit "both pass"
    $r = Restore-BestAttempt $root $before @("progress.md") $run
    Check "the last version is the best: nothing changes" (-not $r.Restored -and $r.Passed -eq 2)
    $script:runs = 0; $counted = { $script:runs++; & $run }
    $known = @{ HEAD = "Ran 2 tests in 0.1s`n`nOK" }
    $r = Restore-BestAttempt $root $before @("progress.md") $counted $known
    $versions = $r.Tried
    Check "reuse: the present files are not tested again, the other versions are" ($r.Ran -eq ($versions - 1) -and $script:runs -eq $r.Ran -and $r.Passed -eq 2 -and -not $r.Restored -and -not $known.ContainsKey("HEAD"))
    $script:runs = 0; $r = Restore-BestAttempt $root $before @("progress.md") $counted $known
    Check "reuse: a second search runs no test and gives the same answer" ($script:runs -eq 0 -and $r.Ran -eq 0 -and $r.Passed -eq 2 -and $r.Tried -eq $versions)
    Save "calc.py" "def add(a, b) return`n"; Commit "broken again"
    $known["HEAD"] = "Ran 1 test in 0.1s`n`nFAILED (errors=1)"; $script:runs = 0
    $r = Restore-BestAttempt $root $before @("progress.md") $counted $known
    Check "reuse: a better known version comes back without a test" ($script:runs -eq 0 -and $r.Restored -and $r.Passed -eq 2 -and $r.LastPassed -eq 0 -and (Get-Content (Join-Path $root "calc.py") -Raw) -match "return a - b")
    Save "calc.py" "an edit nobody committed"; $known["HEAD"] = "Ran 9 tests in 0.1s`n`nOK"
    Check "reuse: a result for uncommitted files is never given to a commit" ($null -eq (Restore-BestAttempt $root $before @("progress.md") $counted $known) -and -not ($known.GetEnumerator() | Where-Object { $_.Key -ne "HEAD" -and $_.Value -match "Ran 9" }))
    $null = Invoke-ProjectGit $root @("checkout", "HEAD", "--", "calc.py")
    # 2026-12-29 (Issue #154): the ledger of the driver is in a sub-folder, and a restore must not leave a step ticked without its code.
    $null = New-Item -ItemType Directory (Join-Path $root "docs\plans") -Force
    $ledger = Join-Path $root "docs\plans\progress.md"; $e = [string][char]0xE9
    function Ledger([string]$one, [string]$two, [string]$three) { [IO.File]::WriteAllText($ledger, "# P`r`n`r`n## plan1.md`r`n- [$one] first $e`r`n- [$two] second`r`n- [$three] third`r`n`r`n## plan2.md`r`n- [x] other`r`n") }
    Ledger " " " " " "; Commit "ledger"; $before = @(Invoke-ProjectGit $root @("rev-parse", "HEAD"))[0]; $start = "- [ ] first $e`n- [ ] second`n- [ ] third"
    Save "calc.py" "def add(a, b): return a + b`ndef sub(a, b): return a - b`ndef one(): return 1`n"; Ledger "x" " " " "; Commit "step 1"
    Ledger "x" "x" " "; Commit "tick only"
    Save "calc.py" "def add(a, b) return`n"; Save "late.py" "x = 1`n"; Ledger "x" "x" "x"; Commit "step 3 breaks the suite"
    $r = Restore-BestAttempt $root $before @("docs/plans/progress.md") $run
    Check "the ledger of a sub-folder is kept too" ($r.Restored -and (Get-Content -LiteralPath $ledger -Raw) -match "\[x\] third")
    $lost = Reset-LostSteps $root $ledger "plan1.md" $r.Best $start
    $now = [IO.File]::ReadAllText($ledger)
    Check "the step whose code is gone is open again, and only this one" ("$lost" -eq "- [ ] third" -and $now.Contains("- [x] first $e`r`n- [x] second`r`n- [ ] third`r`n") -and $now.Contains("## plan2.md`r`n- [x] other"))
    Ledger "x" "x" "x"; $null = Invoke-ProjectGit $root @("rm", "-q", "--cached", "docs/plans/progress.md"); $null = Invoke-ProjectGit $root @("commit", "-q", "-m", "not in git")
    $head = @(Invoke-ProjectGit $root @("rev-parse", "HEAD"))[0]
    $lost = Reset-LostSteps $root $ledger "plan1.md" $head ($start -replace "\[ \] first", "[x] first")
    Check "a ledger that is not in git: every step ticked since the start of the round is open again" ($lost.Count -eq 2 -and $lost[0] -eq "- [ ] second")
    Check "nothing lost: the file is not written" ((Reset-LostSteps $root $ledger "plan1.md" $head "- [x] first $e").Count -eq 0)
    $m = Get-LostStepsMessage "plan1.md" $lost (("a" * 100) + "RED END") 50
    Check "the order names the lost steps and gives the red output as what to avoid" ($m -match "- \[ \] third" -and $m.EndsWith("RED END") -and $m -notmatch "a{60}" -and $m -match "removed" -and $m -notmatch "still fails after several attempts")
    Check "a wrong git order is an error, not a silence" (Fails { Invoke-ProjectGit $root @("checkout", "0000000", "--", "calc.py") })
} finally { Remove-Item -LiteralPath $root -Recurse -Force }
if ($script:bad) { "$($script:bad) check(s) failed"; exit 1 }
"all checks pass"; exit 0
