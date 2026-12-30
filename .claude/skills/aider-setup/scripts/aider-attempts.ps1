# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  Options for a plan that is not finished after Aider's own session. All are off when their keys are absent.
.DESCRIPTION
  tests.fix_sessions       number of extra fix sessions. Each is a new Aider: it sees the files as they are and the last
                           test output, not the history of the attempts that failed. The files of a failing test
                           (the test and its source) become editable in it, also when an earlier plan wrote them.
  tests.keep_best_attempt  when the suite is still red, the version of this plan with the most passing tests comes back,
                           instead of the last edit. Measured 2026-12-27: a last edit had taken a project from 15 to 5
                           acceptance checks out of 25.
  tests.open_step_sessions number of new sessions while steps of the plan are still open. Measured 2026-12-27: a writer
                           that puts one file in each reply stopped after the first one, because the tests of the
                           earlier plans were green, and four plans of seven were dropped unfinished.
  audit.accept_plain_report  when the reviewer wrote its report as plain text and not as an edit of audit.md, the driver puts
                           that text in audit.md itself. Measured 2026-12-27: two complete reviews in a row were thrown
                           away for that reason, and the plan was dropped as not audited.
  audit.reopen_severities  only a finding of these severities reopens the plan. The others stay in audit.md. Measured 2026-12-27:
                           136 lines in seven plans, more than half of them on details, and no plan could be closed.
  audit.later_rounds_check_only  from the second round, the reviewer checks the corrections and reports a new problem only when
                           a correction created it or the program is wrong.
  Read after dot-sourcing aider-plan-core.ps1 (Get-TestCounts).
#>

function Get-AttemptOptions($budget) {
    <#
    Purpose: read the two options and the size limit of the output given to a fix session.
    Inputs: budget - parsed context-budget.json.
    Outputs: object with FixSessions (int, 0 when absent), KeepBest (bool), OutputChars (int), OpenStepSessions (int, 0 when absent).
    Raises: fix_sessions or open_step_sessions is negative, or fix_output_chars is missing while fix_sessions is above 0.
    #>
    $names = $budget.tests.PSObject.Properties.Name
    $sessions = 0; $chars = 0
    if ($names -contains "fix_sessions") { $sessions = [int]$budget.tests.fix_sessions }
    if ($sessions -lt 0) { throw "tests.fix_sessions must be 0 or more" }
    if ($sessions -gt 0) {
        if ($names -notcontains "fix_output_chars") { throw "tests.fix_sessions needs tests.fix_output_chars in the same file" }
        $chars = [int]$budget.tests.fix_output_chars
    }
    $more = 0
    if ($names -contains "open_step_sessions") { $more = [int]$budget.tests.open_step_sessions }
    if ($more -lt 0) { throw "tests.open_step_sessions must be 0 or more" }
    return [pscustomobject]@{ FixSessions = $sessions; OutputChars = $chars; OpenStepSessions = $more
                              KeepBest = ($names -contains "keep_best_attempt") -and ($budget.tests.keep_best_attempt -eq $true) }
}

function Get-OpenSteps([string]$sectionText) {
    <# Purpose: the steps not done yet. Inputs: section of the plan in progress.md. Outputs: array of the lines "- [ ] ...". #>
    return ,@([regex]::Matches($sectionText, '(?m)^\s*-\s*\[\s\].*$') | ForEach-Object { $_.Value.Trim() })
}

function Get-OpenStepsNote([string[]]$steps, [string[]]$files) {
    <#
    Purpose: the lines added to the order of the plan for a session that continues it.
    Inputs: steps - the open lines; files - full paths of the editable files. Outputs: string.
    #>
    $names = ($files | ForEach-Object { Split-Path $_ -Leaf }) -join ", "
    return "`n`nA previous session stopped before the end. These steps are still open:`n" + ($steps -join "`n") + "`n" +
           "These files are already in this chat, open for editing, with their present contents: $names. Never ask for them. " +
           "One reply holds several files: write now the edit blocks of every open step, tests included, then the edit " +
           "block of progress.md that ticks them. A step whose work is already in the files is only ticked."
}

function Get-PlainReport([string]$log, [string]$planName) {
    <#
    Purpose: find a review written as plain text in the output of one Aider session.
    Details: the reply stands between the last line about the working folder and the line "Tokens:". It counts only with
             the heading of the plan, so an error message or a question is never taken for a report.
    Inputs: log - output of the session; planName - for example plan2.md.
    Outputs: string: the report from its heading to its end, "" when there is none.
    #>
    $all = [regex]::Matches($log, '(?ms)^## ' + [regex]::Escape($planName) + '\b[^\n]*\n(.*?)(?=^Tokens: )')
    if ($all.Count -eq 0) { return "" }
    $text = $all[$all.Count - 1].Value.Replace([string][char]0xFFFD, "-").Trim()
    if ($text -match '(?m)^(<{5,}|>{5,}) ?(SEARCH|REPLACE)' -or $text.Length -lt 40) { return "" }
    return $text
}

function Get-PlainReportTasks([string]$report) {
    <#
    Purpose: the ledger lines of a plain report. Inputs: the report.
    Outputs: array of lines: those the reviewer wrote itself ("- [ ] audit: ..."), else one general line when a finding
             is marked Critical, High, Serious or Important, else nothing.
    #>
    $own = @([regex]::Matches($report, '(?m)^\s*-\s*\[\s\]\s*(audit: .+)$') | ForEach-Object { "- [ ] " + $_.Groups[1].Value.Trim() } | Select-Object -Unique)
    if ($own.Count -gt 0) { return ,$own }
    if ($report -match '(?im)^[\s\-*#\d.]*(critical|serious|high|important)\b') {
        return ,@("- [ ] audit: correct the findings marked Critical, High or Serious in the last report of audit.md on this plan")
    }
    return ,@()
}

function Add-PlainReport([string]$path, [string]$report) {
    <#
    Purpose: append a plain report to audit.md, without the part the reviewer wrote for progress.md.
    Inputs: path - the audit file, which may be empty; report. Outputs: None, the file is written (UTF-8, no mark).
    #>
    $text = [regex]::Split($report, '(?m)^#* *progress\.md\s*$')[0].TrimEnd()
    if (([regex]::Matches($text, '(?m)^`{3,}')).Count % 2 -eq 1) { $text = [regex]::Replace($text, '\s*`{3,}\s*$', '') }
    $old = [System.IO.File]::ReadAllText($path).Trim()
    if ($old -ne "") { $old += "`n`n" }
    [System.IO.File]::WriteAllText($path, $old + $text + "`n", (New-Object System.Text.UTF8Encoding $false))
}

function Get-AuditScope($budget) {
    <#
    Purpose: read the options that say which findings reopen a plan.
    Inputs: budget - parsed context-budget.json.
    Outputs: object with Severities (array of names, empty when absent) and LaterRoundsCheckOnly (bool).
    Raises: a severity is not a plain word.
    #>
    $names = $budget.audit.PSObject.Properties.Name
    $severities = @()
    if ($names -contains "reopen_severities") { $severities = @($budget.audit.reopen_severities | ForEach-Object { "$_".Trim() } | Where-Object { $_ }) }
    foreach ($s in $severities) { if ($s -notmatch '^[A-Za-z]+$') { throw "audit.reopen_severities: '$s' is not one word" } }
    return [pscustomobject]@{ Severities = $severities
                              LaterRoundsCheckOnly = ($names -contains "later_rounds_check_only") -and ($budget.audit.later_rounds_check_only -eq $true) }
}

function Get-AuditScopeNote($scope, [int]$auditRound) {
    <#
    Purpose: the lines added to the order of the reviewer. Empty when the options are absent.
    Inputs: scope - from Get-AuditScope; auditRound - 1 for the first review of the plan. Outputs: string.
    #>
    $note = ""
    if ($scope.Severities.Count -gt 0) {
        $list = $scope.Severities -join ", "
        $note += "Begin each finding with its severity in square brackets, for example [$($scope.Severities[0])], [Moderate] or [Minor]. " +
                 "One of these: $list, means that the program gives a wrong result, does not follow the specification or the " +
                 "plan, stops with an error, or hides a failure. Style, wording, naming, a value repeated in a test and a " +
                 "wish for one more test are at most [Moderate]. Only a finding marked $list gets a line in progress.md. The " +
                 "others stay in audit.md, where a person reads them.`n`n"
    }
    if ($scope.LaterRoundsCheckOnly -and $auditRound -gt 1) {
        $note += "This is review round $auditRound of this plan. First take the findings of the earlier rounds one by one and check in the " +
                 "code below whether each is corrected. Report again only those that are still present. Then report a new problem " +
                 "only if a correction created it, or if the program gives a wrong result. Do not report now a detail that an " +
                 "earlier round could have reported.`n`n"
    }
    return $note
}

function Get-FailingFiles([string]$output, [string]$root) {
    <#
    Purpose: find the files behind the failing tests of a unittest run, or of a Node run (TypeScript, JavaScript).
    Inputs: output - the text of the run; root - the project folder.
    Outputs: array of full paths, each test file followed by the source of the same name when it exists.
    #>
    $found = @()
    $places = @([regex]::Matches($output, '(?m)^test at (.+?):\d+:\d+\s*$|^\s*location: ''(.+?):\d+:\d+''') | ForEach-Object { ($_.Groups[1].Value + $_.Groups[2].Value).Replace('\\', '\') } | Select-Object -Unique)
    foreach ($p in $places) {   # Node gives the path of the test file: from the project folder, or whole
        $full = [System.IO.Path]::GetFullPath($(if ([System.IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $root $p }))
        if (-not $full.StartsWith($root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath $full -PathType Leaf)) { continue }
        $found += $full
        $name = [System.IO.Path]::GetFileName($full) -replace '\.(test|spec)(\.\w+)$', '$2'
        if ($name -eq [System.IO.Path]::GetFileName($full)) { continue }
        $folder = Split-Path $full -Parent
        foreach ($d in $folder, (Split-Path $folder -Parent), (Join-Path (Split-Path $folder -Parent) "src")) {   # beside the test, above its folder, in src
            $source = Join-Path $d $name
            if ($source.StartsWith($root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $source -PathType Leaf)) { $found += $source }
        }
    }
    if ($found.Count -gt 0) { return ,@($found | Select-Object -Unique) }
    $modules = @([regex]::Matches($output, '(?m)^(?:FAIL|ERROR): \S+ \(([\w.]+)\)') | ForEach-Object { $_.Groups[1].Value }) +
               @([regex]::Matches($output, '(?m)^ImportError: Failed to import test module: ([\w.]+)') | ForEach-Object { $_.Groups[1].Value })
    $stems = @($modules | ForEach-Object { $_ -split '\.' } | Where-Object { $_ -match '^test_\w+$' } | Select-Object -Unique)
    if ($stems.Count -eq 0) { return ,@() }
    $files = @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter *.py | Where-Object { $_.FullName -notmatch '\\(\.git|\.venv[^\\]*|__pycache__|node_modules)\\' })
    foreach ($s in $stems) {
        foreach ($name in "$s.py", ($s.Substring(5) + ".py")) {
            $found += @($files | Where-Object { $_.Name -eq $name } | ForEach-Object { $_.FullName })
        }
    }
    return ,@($found | Select-Object -Unique)
}

function Get-FixMessage([string]$planName, [string]$output, [int]$maxChars) {
    <#
    Purpose: the order given to a fix session. Inputs: plan name, output of the red run, largest number of characters
    of it to send (the end is kept, where unittest writes its summary). Outputs: string.
    #>
    $text = $output.Trim()
    if ($text.Length -gt $maxChars) { $text = "(start of the output removed)`n" + $text.Substring($text.Length - $maxChars) }
    return "The code of $planName is written, but the test suite still fails after several attempts. You start from the " +
           "files as they are now. First compare each failing test with spec.md and the plan, and decide whether the code " +
           "or the test is wrong: the specification decides. Then correct the cause, once, with the smallest edit that " +
           "is right. Never weaken or delete a correct test to make it pass, and keep every other test green. Keep each " +
           "method whole when you insert code beside it. Tick in the '## $planName' section of progress.md the steps that " +
           "are done. Do not read or act on any other plan, and do not move or rename any file.`n`n" +
           "Output of the test command:`n$text"
}

function Get-LostStepsMessage([string]$planName, [string[]]$steps, [string]$output, [int]$maxChars) {
    <#
    Purpose: the order given to a session after Restore-BestAttempt took away the code of some steps.
    Details: the suite is often green at that moment, so the session is never told that it fails: measured 2026-12-28, a
             model given a green output ticked five steps again and wrote no code.
    Inputs: plan name; steps - from Reset-LostSteps; output - the red output of the version that was taken away; largest
            number of its characters to send (the end is kept). Outputs: string.
    #>
    $text = $output.Trim()
    if ($text.Length -gt $maxChars) { $text = "(start of the output removed)`n" + $text.Substring($text.Length - $maxChars) }
    return "A previous session wrote the steps below for $planName and broke the test suite. Its code was removed and the " +
           "earlier files, with more passing tests, are back. These steps are open again:`n" + ($steps -join "`n") + "`n`n" +
           "For each one, compare the plan with the files as they are now, and write the code and the tests that are missing. " +
           "Tick a step in the '## $planName' section of progress.md only in the reply that writes its code, or when you " +
           "found its code in the files. Keep every passing test green. Do not read or act on any other plan, and do not " +
           "move or rename any file.`n`nThe removed version failed like this. Do not repeat its error:`n$text"
}

function Reset-LostSteps([string]$root, [string]$ledger, [string]$planName, [string]$commit, [string]$sectionBefore) {
    <#
    Purpose: after a restore, open again the steps that were ticked after the version that came back.
    Details: a step stays ticked when it was ticked in that commit, or before the round. When the ledger is not in git,
             only the second is known, so every step ticked in the round is open again.
    Inputs: root - project; ledger - full path of progress.md; planName; commit - the version that is back;
            sectionBefore - the section of the plan when the round started.
    Outputs: array of the lines open again, empty when there is none. The file is written only when there is one.
    #>
    $ticked = '^\s*-\s*\[[xX~]\]\s*(.+?)\s*$'
    $info = New-Object System.Diagnostics.ProcessStartInfo "git", ('-C "{0}" show "{1}:./{2}"' -f $root.TrimEnd('\'), $commit, $ledger.Substring($root.TrimEnd('\').Length + 1).Replace('\', '/'))
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true; $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = New-Object System.Text.UTF8Encoding $false   # the console code page would change the accents
    $git = [System.Diagnostics.Process]::Start($info); $then = $git.StandardOutput.ReadToEnd(); $null = $git.StandardError.ReadToEnd(); $git.WaitForExit()
    $kept = @($sectionBefore -split "`r?`n")
    if ($git.ExitCode -eq 0) { $kept += (Get-PlanSection $then $planName) }   # no @( ): it would add one item, the whole list
    $kept = @($kept | Where-Object { $_ -match $ticked } | ForEach-Object { $Matches[1] })
    $lines = [System.IO.File]::ReadAllText($ledger) -split "`n"
    $inside = $false; $lost = @()
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^\s*##\s+(\S+)\s*$') { $inside = $Matches[1] -eq $planName; continue }
        if ($inside -and $lines[$i] -match $ticked -and $kept -notcontains $Matches[1]) {
            $lines[$i] = $lines[$i] -replace '^(\s*-\s*)\[[xX~]\]', '$1[ ]'
            $lost += $lines[$i].Trim()
        }
    }
    if ($lost.Count -gt 0) { [System.IO.File]::WriteAllText($ledger, ($lines -join "`n"), (New-Object System.Text.UTF8Encoding $false)) }
    return ,$lost
}

function Invoke-ProjectGit([string]$root, [string[]]$arguments) {
    <# Purpose: run git in the project. Inputs: folder, arguments. Outputs: the lines, to wrap in @(). Raises: git fails. #>
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { $out = @(& git -C $root @arguments 2>$null); $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev }
    if ($code -ne 0) { throw "git $($arguments -join ' ') failed with exit $code in $root" }
    return $out
}

function Set-AttemptFiles([string]$root, [string]$commit, [string[]]$files) {
    <#
    Purpose: put the given files in their state of one commit; a file that did not exist there is removed.
    Inputs: root - project; commit - its hash; files - paths relative to the project. Outputs: None.
    #>
    $there = @(Invoke-ProjectGit $root (@("ls-tree", "-r", "--name-only", $commit, "--") + $files))
    foreach ($f in $files) {
        if ($there -contains $f) { $null = Invoke-ProjectGit $root @("checkout", $commit, "--", $f) }
        else { $null = Invoke-ProjectGit $root @("rm", "-q", "-f", "--ignore-unmatch", "--", $f) }
    }
}

function Restore-BestAttempt([string]$root, [string]$before, [string[]]$exclude, [scriptblock]$runTests, [hashtable]$known = $null) {
    <#
    Purpose: keep, among the commits of one plan, the version with the most passing tests. The latest wins a draw.
    Details: every commit since $before is tried in place, so the test command sees the real folder. When the last
             commit is the best one, nothing changes. Otherwise the best version is committed on top: no history is lost.
    Inputs: root - project; before - commit at the start of the plan; exclude - files never touched (the ledger);
            runTests - runs the suite and returns its output text; known - test outputs already obtained, by commit
            (option reuse_tests). A version found there is not tried again, and each new result is added to it. Its key
            "HEAD", when present, is the output for the files as they are now.
    Outputs: object with Tried, Ran (versions whose tests were run here), Best (hash), Passed, LastPassed, Restored (bool); $null when there is nothing to compare
             or when a tracked file holds an uncommitted change.
    #>
    $commits = @(Invoke-ProjectGit $root @("rev-list", "$before..HEAD"))   # newest first
    if ($commits.Count -lt 2) { return $null }
    $files = @(Invoke-ProjectGit $root @("log", "--format=", "--name-only", "--no-renames", "$before..HEAD") | Where-Object { $_ -and $exclude -notcontains $_ } | Select-Object -Unique)
    if ($files.Count -eq 0) { return $null }
    $dirty = @(Invoke-ProjectGit $root (@("status", "--porcelain", "--untracked-files=no", "--") + $files) | Where-Object { $_ })
    if ($dirty.Count -gt 0) { return $null }
    $best = $null; $most = -1; $last = -1; $seen = @{}; $results = @{}; $states = @{}; $ran = 0
    if ($null -ne $known -and $known.ContainsKey("HEAD")) { $known[$commits[0]] = $known["HEAD"]; $known.Remove("HEAD") }
    foreach ($c in $commits) {
        $states[$c] = (Invoke-ProjectGit $root (@("ls-tree", "-r", $c, "--") + $files)) -join "`n"
        if ($null -ne $known -and $known.ContainsKey($c) -and -not $results.ContainsKey($states[$c])) { $results[$states[$c]] = $known[$c] }
    }
    try {
        foreach ($c in $commits) {
            $state = $states[$c]
            if ($seen.ContainsKey($state)) { continue }   # a commit that only changed the ledger
            $seen[$state] = $true
            if (-not $results.ContainsKey($state)) {
                Set-AttemptFiles $root $c $files
                $results[$state] = [string](& $runTests); $ran++
            }
            if ($null -ne $known) { $known[$c] = $results[$state] }
            $n = (Get-TestCounts $results[$state]).passed
            if ($last -lt 0) { $last = $n }
            if ($n -gt $most) { $most = $n; $best = $c }
        }
    } catch {
        Set-AttemptFiles $root "HEAD" $files
        throw
    }
    Set-AttemptFiles $root $best $files
    $changed = @(Invoke-ProjectGit $root (@("diff", "--cached", "--name-only", "--") + $files) | Where-Object { $_ })
    if ($changed.Count -gt 0) {
        $null = Invoke-ProjectGit $root (@("commit", "-q", "-m", "kit: keep the best attempt ($most tests pass, the last one had $last)", "--") + $changed)
    }
    return [pscustomobject]@{ Tried = $seen.Count; Ran = $ran; Best = $best; Passed = $most; LastPassed = $last; Restored = ($changed.Count -gt 0) }
}
