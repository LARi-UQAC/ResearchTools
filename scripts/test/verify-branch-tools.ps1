#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-18

<#
.SYNOPSIS
    Offline check of scripts\test\run-all-checks.ps1 and .claude\skills\finish-branch\scripts\finish-branch.ps1.

.DESCRIPTION
    Both scripts spawn processes (git, gh, powershell), so what they decide lives in
    scripts\lib\rt-checks.ps1 and .claude\skills\finish-branch\scripts\rt-finish.ps1 and is checked here as pure
    functions. Then each script is RUN for real, in a child process, against a throwaway
    world under $env:TEMP: a bare origin, a main clone, real worktrees with real junctions
    (R37), and a stub gh.cmd placed first on PATH. There is no bypass flag in either script
    for the tests to use, so what is proven here is what a user gets.

    Every case that refuses is paired with a case that proceeds (R20), and the refusal cases
    assert that nothing was removed.

.SAFETY
    Everything is created under $env:TEMP with fictitious names (R34). GIT_CONFIG_GLOBAL and
    GIT_CONFIG_NOSYSTEM point git at a scratch config, so the operator's global hooks and
    identity are never used. The live repository and ~/.claude are never touched.

.EXAMPLE
    .\scripts\test\verify-branch-tools.ps1
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$Tmp      = Join-Path $env:TEMP "rt-branch-tools-$PID"
$failures = 0
. (Join-Path $RepoRoot "scripts\lib\rt-checks.ps1")
. (Join-Path $RepoRoot ".claude\skills\finish-branch\scripts\rt-finish.ps1")
. (Join-Path $RepoRoot "scripts\lib\rt-update.ps1")

function Check([string]$name, [bool]$ok) {
    if ($ok) { Write-Host "  PASS  $name" -ForegroundColor DarkGray }
    else     { Write-Host "  FAIL  $name" -ForegroundColor Red; $script:failures++ }
}

function Write-Text([string]$Path, [string]$Text) {
    $dir = Split-Path $Path -Parent
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

function Invoke-Child([string]$Script, [string[]]$ScriptArgs = @(), [string]$Cwd = $Tmp, [string]$PathPrefix = "") {
    $ErrorActionPreference = "Continue"   # a child's stderr is output here, its exit code is what is checked
    $oldPath = $env:PATH
    if ($PathPrefix) { $env:PATH = "$PathPrefix;$oldPath" }
    Push-Location $Cwd
    try {
        $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $Script @ScriptArgs *>&1 | Out-String
        return [PSCustomObject]@{ Code = $LASTEXITCODE; Text = $out }
    } finally { Pop-Location; $env:PATH = $oldPath }
}

Write-Host ""
Write-Host "=== branch tools: run-all-checks and finish-branch ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Path $Tmp -Force | Out-Null

# --- the decisions, as pure functions ------------------------------------------------
Write-Host ""
Write-Host "  -- decisions --" -ForegroundColor DarkCyan

$ok = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -PrHeadOid "aaaaaaa1" -LocalOid "aaaaaaa1" `
        -WorktreePath "W" -MainHead "main" -MainBranch "main")
Check "a merged, clean, pushed branch has no refusal" (@($ok).Count -eq 0)
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $false -PrReason "gh not found" -MainHead "main" -MainBranch "main")
Check "an unmerged branch is refused, with the reason" (@($r).Count -eq 1 -and $r[0] -like "*gh not found*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -PrHeadOid "aaaaaaa1" -LocalOid "bbbbbbb2" -MainHead "main" -MainBranch "main")
Check "a local tip that differs from the merged one is refused (unpushed commits)" (@($r).Count -eq 1 -and $r[0] -like "*never pushed*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -MainHead "other" -MainBranch "main")
Check "a main clone on another branch is refused, never switched (R32)" (@($r).Count -eq 1 -and $r[0] -like "*never switches*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -WorktreePath "W" -DirtyFiles @("?? a") -Links @("W\lnk") `
        -MainHead "main" -MainBranch "main" -RunFromWorktree $true)
Check "every reason is returned at once" (@($r).Count -eq 3)
Check "a link names the remedy that deletes the link and not its target" (($r -join " ") -like "*cmd /c rmdir*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -DirtyFiles @("?? a") -Links @("W\lnk") -MainHead "main" -MainBranch "main")
Check "(control) dirty files and links are ignored when there is no worktree" (@($r).Count -eq 0)

# Code-review findings of 2026-10-22: what could still be lost after the checks above.
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -PrHeadOid "aaaaaaa1" -LocalOid "aaaaaaa1" -RemoteOid "ddddddd4" `
        -MainHead "main" -MainBranch "main")
Check "an origin tip that is not the merged tip is refused (pushed after the merge)" (@($r).Count -eq 1 -and $r[0] -like "*pushed after the merge*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -PrHeadOid "aaaaaaa1" -LocalOid "aaaaaaa1" -RemoteOid "aaaaaaa1" `
        -MainHead "main" -MainBranch "main")
Check "(control) an origin tip equal to the merged tip is not refused" (@($r).Count -eq 0)
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -WorktreePath "W" -IgnoredFiles @("!! debug.log", "!! cache/") `
        -MainHead "main" -MainBranch "main")
Check "ignored files in the worktree are refused, named, with the way out" (@($r).Count -eq 1 -and $r[0] -like "*debug.log*" -and $r[0] -like "*-DiscardIgnored*")
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -WorktreePath "W" -IgnoredFiles @("!! debug.log") -DiscardIgnored $true `
        -MainHead "main" -MainBranch "main")
Check "(control) -DiscardIgnored accepts them" (@($r).Count -eq 0)
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -RemoteError "fatal: unable to access" -MainHead "main" -MainBranch "main")
Check "an origin that cannot be queried is a refusal, never read as 'the branch is gone' (R8)" (@($r).Count -eq 1 -and $r[0] -like "*could not be queried*")
Check "a plain branch name is accepted" ((Test-RtBranchName "feat/setup-update-hooks") -and (Test-RtBranchName "fix_1.2/x"))
Check "a name starting with a dash is refused, git would read it as an option" (-not (Test-RtBranchName "-r") -and -not (Test-RtBranchName "--force") -and -not (Test-RtBranchName "-D"))
Check "a name with .. or a trailing slash or .lock or a space is refused" (-not (Test-RtBranchName "a..b") -and -not (Test-RtBranchName "a/") -and -not (Test-RtBranchName "a.lock") -and -not (Test-RtBranchName "a b"))
$r = @(Get-RtFinishRefusals -Branch "feat/x" -PrMerged $true -MainDirty @(" M README.md") -MainHead "main" -MainBranch "main")
Check "a modified main clone is refused: the pull would rewrite another session's files (R32)" (@($r).Count -eq 1 -and $r[0] -like "*main clone has*modified*")

$s = Resolve-RtFinishSteps -Branch "feat/x" -MainBranch "main" -WorktreePath "W" -PlansFolder "p1" -PlansPresent $true
Check "the steps run in the safe order" ((($s | ForEach-Object { $_.Id }) -join ",") -eq "pull,worktree,branch,remote,prune,fetch,plans")
Check "the worktree is removed without --force" (-not (($s | Where-Object Id -eq "worktree").Argv -contains "--force"))
Check "the local branch uses -D, since a squash merge is never an ancestor" ((($s | Where-Object Id -eq "branch").Argv) -contains "-D")
$s = Resolve-RtFinishSteps -Branch "feat/x" -MainBranch "main" -LocalExists $false -RemoteExists $false
Check "(control) nothing is deleted that is not there" ((($s | ForEach-Object { $_.Id }) -join ",") -eq "pull,prune,fetch")
$np = Resolve-RtFinishSteps -Branch "b" -MainBranch "main" -PlansFolder "p1" -PlansPresent $false
Check "a plans folder that is not there is not moved" (-not (@($np | Where-Object Id -eq "plans").Count))

Check "a plain folder name is accepted" (Test-RtPlansFolderName "2026-10-17-update")
Check "a name with a separator or .. is refused (R24)" (-not (Test-RtPlansFolderName "..\x") -and -not (Test-RtPlansFolderName "a/b") -and -not (Test-RtPlansFolderName "..") -and -not (Test-RtPlansFolderName "C:x"))
Check "an empty name is refused" (-not (Test-RtPlansFolderName ""))

# --- refresh helpers (Issue #102): profile, setup.ps1 arguments, reminders ---------------
Write-Host ""
Write-Host "  -- refresh helpers --" -ForegroundColor DarkCyan
$cmdWith = Join-Path $Tmp "helpers\with\CLAUDE.md"
$cmdWithout = Join-Path $Tmp "helpers\without\CLAUDE.md"
Write-Text $cmdWith "# x`n`n``````yaml`nactive_profile: engineering`n```````n"
Write-Text $cmdWithout "# x`n`nno selector here`n"
# The profile reader is rt-update.ps1's own (review round 1, #5): one definition, no duplicate.
Check "the active profile is read from its machine line" ((Get-RtActiveProfile -ClaudeMdPath $cmdWith) -eq "engineering")
Check "a CLAUDE.md without the line gives an empty profile" ((Get-RtActiveProfile -ClaudeMdPath $cmdWithout) -eq "")
Check "a missing CLAUDE.md gives an empty profile" ((Get-RtActiveProfile -ClaudeMdPath (Join-Path $Tmp "helpers\absent\CLAUDE.md")) -eq "")
$finishLib = [IO.File]::ReadAllText((Join-Path $RepoRoot ".claude\skills\finish-branch\scripts\rt-finish.ps1"))
Check "(review #5) rt-finish.ps1 defines no second Get-RtActiveProfile" ($finishLib -notmatch 'function\s+Get-RtActiveProfile')
$a = @(Get-RtRefreshArgs -ProfileName "engineering" -ChangedFiles @(".claude/skills/x/SKILL.md") -KeepHooks @())
Check "refresh args: -Update -Profile <p> -RunSuite -NonInteractive -Force, in that order" (($a -join " ") -eq "-Update -Profile engineering -RunSuite -NonInteractive -Force")
Check "refresh args: a skill-only change needs no -Personal" (-not ($a -contains "-Personal"))
$a = @(Get-RtRefreshArgs -ProfileName "engineering" -ChangedFiles @(".claude/rules/a.md") -KeepHooks @())
Check "(review #3) a changed rule adds -Personal (its instructions mirror lives in the VS Code profile)" ($a -contains "-Personal")
$a = @(Get-RtRefreshArgs -ProfileName "engineering" -ChangedFiles @() -KeepHooks @() -FilesUnknown)
Check "(review #4) an unknown or capped file list assumes -Personal" ($a -contains "-Personal")
Check "(review #4) an unknown file list still reminds gh-deploy" (@(Get-RtFinishReminders -ChangedFiles @() -FilesUnknown) -join " " -match "gh-deploy")
$a = @(Get-RtRefreshArgs -ProfileName "engineering" -ChangedFiles @(".claude/commands/x.md") -KeepHooks @())
Check "refresh args: a changed command adds -Personal" ($a -contains "-Personal")
$a = @(Get-RtRefreshArgs -ProfileName "engineering" -ChangedFiles @(".claude/agents/y.md") -KeepHooks @("AUTO-SYNC CHECK"))
Check "refresh args: a changed agent adds -Personal" ($a -contains "-Personal")
$k = [array]::IndexOf($a, "-KeepHooks")
Check "refresh args: -KeepHooks passes the name as ONE element" ($k -ge 0 -and $a[$k + 1] -eq "AUTO-SYNC CHECK" -and $a.Count -eq $k + 2)
Check "reminders: a rule change needs no gh-deploy" (@(Get-RtFinishReminders -ChangedFiles @(".claude/rules/a.md")).Count -eq 0)
Check "reminders: a docs page asks for gh-deploy" (@(Get-RtFinishReminders -ChangedFiles @("docs/manual/02-profiles.md")) -join " " -match "gh-deploy")
Check "reminders: mkdocs.yml asks for gh-deploy" (@(Get-RtFinishReminders -ChangedFiles @("mkdocs.yml")).Count -eq 1)

# --- the link scan: junctions are reported and never followed (R37) -------------------
Write-Host ""
Write-Host "  -- the link scan --" -ForegroundColor DarkCyan
$Scan = Join-Path $Tmp "scan"
$ScanTarget = Join-Path $Tmp "scan-target"
New-Item -ItemType Directory -Path (Join-Path $Scan "plain\deeper"), (Join-Path $Scan "sub"), $ScanTarget -Force | Out-Null
Write-Text (Join-Path $Scan "plain\deeper\file.txt") "x`n"
Write-Text (Join-Path $ScanTarget "inside.txt") "x`n"
& cmd /c mklink /J (Join-Path $Scan "lnk") $ScanTarget | Out-Null
& cmd /c mklink /J (Join-Path $Scan "sub\lnk2") $ScanTarget | Out-Null
& cmd /c mklink /J (Join-Path $ScanTarget "back") $Scan | Out-Null   # a cycle: target -> scan -> lnk -> target
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$found = @(Find-RtReparsePoints -Root $Scan)
$sw.Stop()
Check "both junctions are found, at the top and nested" (@($found).Count -eq 2 -and ($found -contains (Join-Path $Scan "lnk")) -and ($found -contains (Join-Path $Scan "sub\lnk2")))
Check "the target of a junction is not walked (the back link inside it is not listed)" (-not (@($found | Where-Object { $_ -like "*back*" }).Count))
Check "a cycle of junctions ends at once" ($sw.Elapsed.TotalSeconds -lt 20)
Check "(control) a tree with no link reports none" (@(Find-RtReparsePoints -Root (Join-Path $Scan "plain")).Count -eq 0)
& cmd /c rmdir (Join-Path $ScanTarget "back") | Out-Null
& cmd /c rmdir (Join-Path $Scan "lnk") | Out-Null
& cmd /c rmdir (Join-Path $Scan "sub\lnk2") | Out-Null
Check "the junction targets are intact after the scan and the cleanup" (Test-Path (Join-Path $ScanTarget "inside.txt"))

# --- the check list -------------------------------------------------------------------
Write-Host ""
Write-Host "  -- the check list --" -ForegroundColor DarkCyan
$Fx = Join-Path $Tmp "checks"
foreach ($n in @("run-offline-tests", "verify-b", "verify-a", "verify-graph-health")) {
    $code = if ($n -eq "verify-b") { 3 } else { 0 }
    Write-Text (Join-Path $Fx "$n.ps1") "Set-Content -LiteralPath (Join-Path `$PSScriptRoot '$n.ran') -Value 'x'`r`nexit $code`r`n"
}
$list = @(Get-RtCheckList -TestDir $Fx -Exclude @("verify-graph-health.ps1"))
Check "the suite comes first, then the verifiers in name order" ((($list | ForEach-Object { $_.Name }) -join ",") -eq "run-offline-tests.ps1,verify-a.ps1,verify-b.ps1")
Check "the excluded verifier is left out" (-not (@($list | Where-Object Name -eq "verify-graph-health.ps1").Count))
Check "(control) it is listed when nothing is excluded" (@(Get-RtCheckList -TestDir $Fx | Where-Object Name -eq "verify-graph-health.ps1").Count -eq 1)
Check "-SkipSuite drops the suite" ((@(Get-RtCheckList -TestDir $Fx -SkipSuite -Exclude @("verify-graph-health.ps1") | ForEach-Object { $_.Name }) -join ",") -eq "verify-a.ps1,verify-b.ps1")
Check "-Only keeps the run order whatever the order given" ((@(Get-RtCheckList -TestDir $Fx -Only @("verify-b", "verify-a.ps1") | ForEach-Object { $_.Name }) -join ",") -eq "verify-a.ps1,verify-b.ps1")
$threw = $false; try { Get-RtCheckList -TestDir $Fx -Only @("nosuch") | Out-Null } catch { $threw = $_.Exception.Message -like "*nosuch*verify-a.ps1*" }
Check "an unknown -Only name is refused and the known ones are named" $threw
$real = @(Get-RtCheckList -TestDir (Join-Path $RepoRoot "scripts\test") -Exclude @("verify-graph-health.ps1") | ForEach-Object { $_.Name })
Check "on the real folder: the suite, setup-writes and sync-writes are in" (($real -contains "run-offline-tests.ps1") -and ($real -contains "verify-setup-writes.ps1") -and ($real -contains "verify-sync-writes.ps1"))
Check "on the real folder: the graph verifier is out (local-writer only)" (-not ($real -contains "verify-graph-health.ps1"))
Check "on the real folder: this verifier is in" ($real -contains "verify-branch-tools.ps1")

# --- run-all-checks.ps1, run for real -------------------------------------------------
Write-Host ""
Write-Host "  -- run-all-checks.ps1 --" -ForegroundColor DarkCyan
$runAll = Join-Path $RepoRoot "scripts\test\run-all-checks.ps1"
$report = Join-Path $Tmp "report.json"
$res = Invoke-Child $runAll @("-TestDir", $Fx, "-ReportPath", $report)
Check "run-all-checks.ps1 exists" (Test-Path -LiteralPath $runAll)
Check "one failing check makes the exit code 1" ($res.Code -eq 1)
Check "every check ran even though one failed" ((Test-Path (Join-Path $Fx "run-offline-tests.ran")) -and (Test-Path (Join-Path $Fx "verify-a.ran")) -and (Test-Path (Join-Path $Fx "verify-b.ran")))
Check "the graph verifier did not run" (-not (Test-Path (Join-Path $Fx "verify-graph-health.ran")))
$rep = $null; try { $rep = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json } catch { $rep = $null }
Check "the JSON report names each check with its exit code" ($null -ne $rep -and @($rep.checks).Count -eq 3 -and (@($rep.checks | Where-Object { $_.name -eq "verify-b.ps1" })[0].exit_code -eq 3))
Check "the JSON report counts passed and failed" ($null -ne $rep -and $rep.failed -eq 1 -and $rep.passed -eq 2)
Check "the summary names the failing check" ($res.Text -match "FAIL.*verify-b\.ps1")

Get-ChildItem -LiteralPath $Fx -Filter "*.ran" | Remove-Item -Force
$res = Invoke-Child $runAll @("-TestDir", $Fx, "-Only", "verify-a")
Check "(control) only the named check runs, and all-green exits 0" ($res.Code -eq 0 -and (Test-Path (Join-Path $Fx "verify-a.ran")) -and -not (Test-Path (Join-Path $Fx "verify-b.ran")) -and -not (Test-Path (Join-Path $Fx "run-offline-tests.ran")))
Get-ChildItem -LiteralPath $Fx -Filter "*.ran" | Remove-Item -Force
$res = Invoke-Child $runAll @("-TestDir", $Fx, "-SkipSuite", "-Only", "verify-a,verify-b")
Check "-SkipSuite with -Only runs the verifiers and not the suite" ($res.Code -eq 1 -and (Test-Path (Join-Path $Fx "verify-b.ran")) -and -not (Test-Path (Join-Path $Fx "run-offline-tests.ran")))
Get-ChildItem -LiteralPath $Fx -Filter "*.ran" | Remove-Item -Force
$res = Invoke-Child $runAll @("-TestDir", $Fx, "-DryRun")
Check "-DryRun lists the checks and runs none of them (R16)" ($res.Code -eq 0 -and $res.Text -match "verify-a\.ps1" -and @(Get-ChildItem -LiteralPath $Fx -Filter "*.ran").Count -eq 0)
$res = Invoke-Child $runAll @("-TestDir", $Fx, "-Only", "nosuch")
Check "an unknown -Only name is a refusal, exit 2" ($res.Code -eq 2 -and $res.Text -match "nosuch")
$res = Invoke-Child $runAll @("-SkipSuite", "-DryRun")
Check "on the real folder: run-all-checks lists verify-python-libs.ps1 in its dry run" ($res.Code -eq 0 -and $res.Text -match "verify-python-libs\.ps1")

# --- finish-branch.ps1, run for real --------------------------------------------------
Write-Host ""
Write-Host "  -- finish-branch.ps1 --" -ForegroundColor DarkCyan

$gitCfg = Join-Path $Tmp "gitconfig"
Write-Text $gitCfg "[user]`n`tname = Test Person`n`temail = test@example.org`n[init]`n`tdefaultBranch = main`n[core]`n`thooksPath = $($Tmp.Replace('\','/'))/nohooks`n[protocol `"file`"]`n`tallow = always`n"
New-Item -ItemType Directory -Path (Join-Path $Tmp "nohooks") -Force | Out-Null
$saved = @{ GC = $env:GIT_CONFIG_GLOBAL; NS = $env:GIT_CONFIG_NOSYSTEM; GS = $env:GH_STUB_FILE }
$env:GIT_CONFIG_GLOBAL = $gitCfg; $env:GIT_CONFIG_NOSYSTEM = "1"

try {
    function Invoke-Git([string]$Dir, [string[]]$GitArgs) {
        $ErrorActionPreference = "Continue"
        $out = & git -C $Dir @GitArgs 2>&1
        if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') failed in ${Dir}: $out" }
        return ($out | Out-String).Trim()
    }

    $ErrorActionPreference = "Continue"   # git writes progress and warnings to stderr
    $origin = Join-Path $Tmp "origin.git"
    $main   = Join-Path $Tmp "main"
    & git init --bare -q $origin 2>&1 | Out-Null
    & git clone -q $origin $main 2>&1 | Out-Null
    Write-Text (Join-Path $main "README.md") "fixture`n"
    Write-Text (Join-Path $main ".gitignore") "*.log`n.worktrees/`n"
    $finishSrc = Join-Path $RepoRoot ".claude\skills\finish-branch\scripts\finish-branch.ps1"
    New-Item -ItemType Directory -Path (Join-Path $main ".claude\skills\finish-branch\scripts") -Force | Out-Null
    if (Test-Path -LiteralPath $finishSrc) { Copy-Item $finishSrc (Join-Path $main ".claude\skills\finish-branch\scripts\finish-branch.ps1") -Force }
    Copy-Item (Join-Path $RepoRoot ".claude\skills\finish-branch\scripts\rt-finish.ps1") (Join-Path $main ".claude\skills\finish-branch\scripts\rt-finish.ps1") -Force
    New-Item -ItemType Directory -Path (Join-Path $main "scripts\lib") -Force | Out-Null
    Copy-Item (Join-Path $RepoRoot "scripts\lib\rt-update.ps1") (Join-Path $main "scripts\lib\rt-update.ps1") -Force
    Invoke-Git $main @("add", "-A") | Out-Null
    Invoke-Git $main @("commit", "-q", "-m", "fixture") | Out-Null
    Invoke-Git $main @("push", "-q", "origin", "main") | Out-Null

    $bin = Join-Path $Tmp "bin"
    # The stub also writes a warning on stderr, as the real gh does when an update is available.
    # `gh pr view` (the merged PR's file list, asked only by -Refresh) reads its own file.
    Write-Text (Join-Path $bin "gh.cmd") "@echo off`r`necho warning: a new release of gh is available 1>&2`r`nif `"%1 %2`"==`"pr view`" (type `"%GH_FILES_FILE%`" & exit /b 0)`r`ntype `"%GH_STUB_FILE%`"`r`n"
    $env:GH_FILES_FILE = Join-Path $Tmp "gh-files.json"
    Write-Text $env:GH_FILES_FILE "{`"files`":[{`"path`":`".claude/commands/x.md`"},{`"path`":`"docs/manual/a.md`"}]}"
    $ghFile = Join-Path $Tmp "gh.json"
    $env:GH_STUB_FILE = $ghFile

    function New-Case([string]$Name) {
        $branch = "feat/$Name"
        $wt = Join-Path $main ".worktrees\$Name"
        Invoke-Git $main @("worktree", "add", "-q", "-b", $branch, $wt, "main") | Out-Null
        Write-Text (Join-Path $wt "$Name.txt") "work`n"
        Invoke-Git $wt @("add", "$Name.txt") | Out-Null
        Invoke-Git $wt @("commit", "-q", "-m", "work $Name") | Out-Null
        Invoke-Git $wt @("push", "-q", "origin", $branch) | Out-Null
        return [PSCustomObject]@{ Branch = $branch; Worktree = $wt; Oid = (Invoke-Git $wt @("rev-parse", "HEAD")) }
    }
    function Set-Merged($Case, [bool]$Merged = $true, [string]$Oid = "") {
        $o = if ($Oid) { $Oid } else { $Case.Oid }
        $json = if ($Merged) { "[{`"number`":88,`"headRefOid`":`"$o`"}]" } else { "[]" }
        Write-Text $ghFile $json
    }
    function Invoke-Finish($Case, [string[]]$More = @(), [string]$Script = "") {
        $s = if ($Script) { $Script } else { Join-Path $main ".claude\skills\finish-branch\scripts\finish-branch.ps1" }
        return (Invoke-Child $s (@("-Branch", $Case.Branch) + $More) $main $bin)
    }
    function Alive($Case) {
        return ((Test-Path -LiteralPath $Case.Worktree) -and
                [bool](Invoke-Git $main @("branch", "--list", $Case.Branch)) -and
                [bool](Invoke-Git $main @("ls-remote", "--heads", "origin", $Case.Branch)))
    }

    Check "finish-branch.ps1 exists" (Test-Path -LiteralPath $finishSrc)

    $c1 = New-Case "c1"; Set-Merged $c1
    $res = Invoke-Finish $c1
    Check "no -Yes: a dry run, exit 0, and it says so" ($res.Code -eq 0 -and $res.Text -match "dry run")
    Check "no -Yes: the worktree, the branch and the remote branch are all still there (R16)" (Alive $c1)

    Set-Merged $c1 $false
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) a branch with no merged pull request exits 2 and names it" ($res.Code -eq 2 -and $res.Text -match "not merged")
    Check "(refusal) nothing was removed" (Alive $c1)

    Set-Merged $c1
    Write-Text (Join-Path $c1.Worktree "stray.txt") "x`n"
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) an untracked file in the worktree exits 2" ($res.Code -eq 2 -and $res.Text -match "uncommitted")
    Check "(refusal) nothing was removed" (Alive $c1)
    Remove-Item (Join-Path $c1.Worktree "stray.txt") -Force

    $target = Join-Path $Tmp "link-target"
    Write-Text (Join-Path $target "keep.txt") "precious`n"
    $link = Join-Path $c1.Worktree "lnk"
    & cmd /c mklink /J "$link" "$target" | Out-Null
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) a junction in the worktree exits 2 and names it (R37)" ($res.Code -eq 2 -and $res.Text -match "junction")
    Check "(refusal) the junction target is intact and the worktree still there" ((Test-Path (Join-Path $target "keep.txt")) -and (Alive $c1))
    & cmd /c rmdir "$link" | Out-Null
    Check "the remedy it names removes the link and not its target" ((Test-Path (Join-Path $target "keep.txt")) -and -not (Test-Path $link))

    Set-Merged $c1 $true "0000000000000000000000000000000000000000"
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) a local tip that is not the merged tip exits 2" ($res.Code -eq 2 -and $res.Text -match "never pushed")
    Check "(refusal) nothing was removed" (Alive $c1)

    Set-Merged $c1
    Invoke-Git $main @("checkout", "-q", "-b", "other") | Out-Null
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) a main clone on another branch exits 2 and is not switched" ($res.Code -eq 2 -and $res.Text -match "never switches" -and (Invoke-Git $main @("symbolic-ref", "--short", "HEAD")) -eq "other")
    Invoke-Git $main @("checkout", "-q", "main") | Out-Null
    Invoke-Git $main @("branch", "-q", "-D", "other") | Out-Null

    $res = Invoke-Finish $c1 @("-Yes") (Join-Path $c1.Worktree ".claude\skills\finish-branch\scripts\finish-branch.ps1")
    Check "(refusal) started from inside the worktree it would remove, exit 2" ($res.Code -eq 2 -and $res.Text -match "inside the worktree")
    Check "(refusal) nothing was removed" (Alive $c1)

    $res = Invoke-Finish $c1 @("-Yes", "-PlansFolder", "..\x")
    Check "(refusal) a -PlansFolder that walks out is refused (R24)" ($res.Code -eq 2 -and $res.Text -match "PlansFolder")

    # a modified main clone: the pull would rewrite files another session may be editing (R32)
    Add-Content -LiteralPath (Join-Path $main "README.md") -Value "local edit"
    $res = Invoke-Finish $c1 @("-Yes")
    Check "(refusal) a modified tracked file in the main clone exits 2" ($res.Code -eq 2 -and $res.Text -match "main clone has")
    Check "(refusal) nothing was removed" (Alive $c1)
    Invoke-Git $main @("checkout", "--", "README.md") | Out-Null

    # an ignored file in the worktree: git worktree remove would delete it without a word
    $c3 = New-Case "c3"; Set-Merged $c3
    Write-Text (Join-Path $c3.Worktree "debug.log") "valuable`n"
    $res = Invoke-Finish $c3 @("-Yes")
    Check "(refusal) an ignored file in the worktree exits 2 and names it" ($res.Code -eq 2 -and $res.Text -match "debug\.log" -and $res.Text -match "DiscardIgnored")
    Check "(refusal) the ignored file and the worktree are still there" ((Test-Path (Join-Path $c3.Worktree "debug.log")) -and (Alive $c3))
    $res = Invoke-Finish $c3 @("-Yes", "-DiscardIgnored")
    Check "(control) -DiscardIgnored lets the same case proceed and the worktree goes" ($res.Code -eq 0 -and -not (Test-Path -LiteralPath $c3.Worktree))

    # origin moved after the merge: deleting the remote branch would lose the new commit
    $c4 = New-Case "c4"; Set-Merged $c4
    $other = Join-Path $Tmp "other-clone"
    & git clone -q $origin $other 2>&1 | Out-Null
    Invoke-Git $other @("checkout", "-q", $c4.Branch) | Out-Null
    Write-Text (Join-Path $other "late.txt") "pushed after the merge`n"
    Invoke-Git $other @("add", "late.txt") | Out-Null
    Invoke-Git $other @("commit", "-q", "-m", "late") | Out-Null
    Invoke-Git $other @("push", "-q", "origin", $c4.Branch) | Out-Null
    $res = Invoke-Finish $c4 @("-Yes")
    Check "(refusal) an origin tip that moved after the merge exits 2" ($res.Code -eq 2 -and $res.Text -match "pushed after the merge")
    Check "(refusal) the remote branch and the worktree are still there" (Alive $c4)

    # the caller's shell must stay where it was, after a dry run and after a refusal
    $finishPath = Join-Path $main ".claude\skills\finish-branch\scripts\finish-branch.ps1"
    $oldPathEnv = $env:PATH; $env:PATH = "$bin;$oldPathEnv"
    $keep = @((& powershell -NoProfile -Command "Set-Location -LiteralPath '$Tmp'; & '$finishPath' -Branch '$($c1.Branch)'; (Get-Location).Path" 2>&1 | Out-String).Trim() -split "`r?`n")[-1]
    Check "after a dry run the caller is still in its own folder" ($keep -eq $Tmp)
    Set-Merged $c1 $false
    $keep = @((& powershell -NoProfile -Command "Set-Location -LiteralPath '$Tmp'; & '$finishPath' -Branch '$($c1.Branch)' -Yes; (Get-Location).Path" 2>&1 | Out-String).Trim() -split "`r?`n")[-1]
    $env:PATH = $oldPathEnv
    Set-Merged $c1
    Check "after a refusal the caller is still in its own folder" ($keep -eq $Tmp)

    # a branch name git would read as an option
    $res = Invoke-Child (Join-Path $main ".claude\skills\finish-branch\scripts\finish-branch.ps1") @("-Branch:-r") $main $bin
    Check "(refusal) a branch name starting with a dash exits 2" ($res.Code -eq 2 -and $res.Text -match "not a branch this script will clean")

    # origin cannot be queried: that is not the same as "the branch is gone"
    $okUrl = Invoke-Git $main @("remote", "get-url", "origin")
    Invoke-Git $main @("remote", "set-url", "origin", (Join-Path $Tmp "missing.git")) | Out-Null
    $res = Invoke-Finish $c1 @("-Yes")
    Invoke-Git $main @("remote", "set-url", "origin", $okUrl) | Out-Null
    Check "(refusal) an unreachable origin exits 2 and says it could not be queried" ($res.Code -eq 2 -and $res.Text -match "could not be queried")
    Check "(refusal) nothing was removed" (Alive $c1)

    # another branch whose name ENDS with ours must not be taken for it
    $c5 = New-Case "c5"; Set-Merged $c5
    Invoke-Git $c5.Worktree @("push", "-q", "origin", "HEAD:refs/heads/aaa/$($c5.Branch)") | Out-Null
    Write-Text (Join-Path $other "decoy.txt") "x`n"
    Invoke-Git $other @("fetch", "-q", "origin") | Out-Null
    Invoke-Git $other @("checkout", "-q", "-B", "decoy", "origin/aaa/$($c5.Branch)") | Out-Null
    Invoke-Git $other @("commit", "-q", "--allow-empty", "-m", "decoy tip") | Out-Null
    Invoke-Git $other @("push", "-q", "origin", "HEAD:refs/heads/aaa/$($c5.Branch)") | Out-Null
    $res = Invoke-Finish $c5 @("-Yes")
    Check "a branch whose name only ENDS with ours does not confuse the tip check: exit 0" ($res.Code -eq 0)
    Check "the exact branch is deleted on origin" (-not [bool](Invoke-Git $main @("ls-remote", "--heads", "origin", "refs/heads/$($c5.Branch)")))
    Check "the look-alike branch is left alone on origin" ([bool](Invoke-Git $main @("ls-remote", "--heads", "origin", "refs/heads/aaa/$($c5.Branch)")))

    # the proceeding case
    $c2 = New-Case "c2"; Set-Merged $c2
    $plans = Join-Path $main "docs\superpowers\todo\plan-c2"
    Write-Text (Join-Path $plans "spec.md") "spec`n"
    $rp = Join-Path $Tmp "finish-report.json"
    $res = Invoke-Finish $c2 @("-Yes", "-PlansFolder", "plan-c2", "-ReportPath", $rp)
    Check "-Yes on a merged, clean, pushed branch exits 0" ($res.Code -eq 0)
    Check "the worktree is gone" (-not (Test-Path -LiteralPath $c2.Worktree))
    Check "the local branch is gone" (-not [bool](Invoke-Git $main @("branch", "--list", $c2.Branch)))
    Check "the branch on origin is gone" (-not [bool](Invoke-Git $main @("ls-remote", "--heads", "origin", $c2.Branch)))
    Check "the plans moved from todo to done" ((-not (Test-Path $plans)) -and (Test-Path (Join-Path $main "docs\superpowers\done\plan-c2\spec.md")))
    Check "the other case is untouched by this one" (Alive $c1)
    $frep = $null; try { $frep = Get-Content -LiteralPath $rp -Raw | ConvertFrom-Json } catch { $frep = $null }
    Check "the JSON report lists the steps with their outcome" ($null -ne $frep -and @($frep.steps).Count -ge 5 -and $frep.ok -eq $true)
    $res = Invoke-Finish $c2 @("-Yes")
    Check "(idempotent) a second run finds nothing to clean and exits 0" ($res.Code -eq 0 -and $res.Text -match "nothing to clean")

    # -Refresh (Issue #102): a stub setup.ps1 in the main clone records its arguments.
    # CLAUDE.md and setup.ps1 stay untracked, so the main clone is not "dirty" (R32 check).
    $argsFile = Join-Path $Tmp "setup-args.txt"
    $claudeMd = Join-Path $main ".claude\CLAUDE.md"
    Write-Text $claudeMd "# fixture`n`nactive_profile: engineering`n"
    Write-Text (Join-Path $main "setup.ps1") "Add-Content -LiteralPath '$argsFile' -Value (`$args -join ' ')`r`nif (`$env:SETUP_STUB_CODE) { exit [int]`$env:SETUP_STUB_CODE }`r`nexit 0`r`n"
    $c6 = New-Case "c6"; Set-Merged $c6
    $res = Invoke-Finish $c6 @("-Refresh")
    Check "-Refresh dry run: names setup.ps1 -Update and runs nothing" ($res.Code -eq 0 -and $res.Text -match "setup\.ps1 -Update" -and -not (Test-Path -LiteralPath $argsFile))
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh", "-KeepHooks", "AUTO-SYNC CHECK")
    $got = if (Test-Path -LiteralPath $argsFile) { [IO.File]::ReadAllText($argsFile) } else { "" }
    Check "-Yes -Refresh: cleaned, then setup.ps1 ran with the active profile" ($res.Code -eq 0 -and -not (Alive $c6) -and $got -match "-Update -Profile engineering -RunSuite -NonInteractive -Force")
    Check "-Refresh: a changed command adds -Personal, -KeepHooks reaches setup.ps1" ($got -match "-Personal" -and $got -match "-KeepHooks AUTO-SYNC CHECK")
    Check "-Refresh: a changed docs page prints the gh-deploy reminder" ($res.Text -match "gh-deploy")
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh")
    Check "-Refresh with nothing to clean still refreshes" ($res.Code -eq 0 -and @([IO.File]::ReadAllLines($argsFile)).Count -eq 2)
    $env:SETUP_STUB_CODE = "1"
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh")
    Remove-Item Env:SETUP_STUB_CODE -ErrorAction SilentlyContinue
    Check "(failure) a refresh that fails exits 1 and names setup.ps1" ($res.Code -eq 1 -and $res.Text -match "setup\.ps1")

    # review round 1 (#6): the report records the refresh, also on the nothing-to-clean path
    $rp2 = Join-Path $Tmp "refresh-report.json"
    $env:SETUP_STUB_CODE = "1"
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh", "-ReportPath", $rp2)
    Remove-Item Env:SETUP_STUB_CODE -ErrorAction SilentlyContinue
    $rep2 = $null; try { $rep2 = Get-Content -LiteralPath $rp2 -Raw | ConvertFrom-Json } catch { $rep2 = $null }
    Check "(review #6) a failed refresh is in the report: ok false, refresh code 1" ($null -ne $rep2 -and $rep2.ok -eq $false -and $rep2.refresh.code -eq 1)

    # review round 1 (#1, #2): nothing to clean still means a clean main on main, pulled first
    $linesBefore = @([IO.File]::ReadAllLines($argsFile)).Count
    Write-Text (Join-Path $main "README.md") "edited by a peer`n"
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh")
    Check "(review #1) nothing to clean + -Refresh with modified tracked files in main: exit 2" ($res.Code -eq 2)
    Check "(review #1) and setup.ps1 did not run" (@([IO.File]::ReadAllLines($argsFile)).Count -eq $linesBefore)
    Invoke-Git $main @("checkout", "--", "README.md") | Out-Null
    Write-Text (Join-Path $other "late.txt") "merged later`n"
    Invoke-Git $other @("checkout", "-q", "-B", "main", "origin/main") | Out-Null
    Invoke-Git $other @("add", "late.txt") | Out-Null
    Invoke-Git $other @("commit", "-q", "-m", "a later merge on main") | Out-Null
    Invoke-Git $other @("push", "-q", "origin", "main") | Out-Null
    $originMain = (Invoke-Git $other @("rev-parse", "HEAD"))
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh")
    Check "(review #2) nothing to clean + -Refresh pulls main before refreshing" ($res.Code -eq 0 -and (Invoke-Git $main @("rev-parse", "HEAD")) -eq $originMain)

    # review round 2 (#2): a branch name that matches no merged pull request refreshes nothing
    Set-Merged $c6 $false
    $linesBefore = @([IO.File]::ReadAllLines($argsFile)).Count
    $res = Invoke-Finish $c6 @("-Yes", "-Refresh")
    Check "(review round 2) nothing to clean + -Refresh with no merged pull request: exit 2" ($res.Code -eq 2 -and $res.Text -match "merged")
    Check "(review round 2) and setup.ps1 did not run" (@([IO.File]::ReadAllLines($argsFile)).Count -eq $linesBefore)
    Set-Merged $c6

    # review round 2 (#6): a dry run writes its report too
    $c8 = New-Case "c8"; Set-Merged $c8
    $rp3 = Join-Path $Tmp "dry-report.json"
    $res = Invoke-Finish $c8 @("-ReportPath", $rp3)
    Check "(review round 2) a dry run with -ReportPath writes the report" ($res.Code -eq 0 -and (Test-Path -LiteralPath $rp3) -and (Alive $c8))

    # review round 2 (#1): started through a junction (as under ~/.claude/skills), even when the
    # folder four levels up is itself a git repository, it refuses instead of acting there
    $fakeHome = Join-Path $Tmp "home"
    New-Item -ItemType Directory -Path (Join-Path $fakeHome ".claude\skills") -Force | Out-Null
    & git init -q $fakeHome 2>&1 | Out-Null
    $jlink = Join-Path $fakeHome ".claude\skills\finish-branch"
    & cmd /c mklink /J "$jlink" "$(Join-Path $main '.claude\skills\finish-branch')" | Out-Null
    $res = Invoke-Child (Join-Path $jlink "scripts\finish-branch.ps1") @("-Branch", $c8.Branch, "-Yes") $Tmp $bin
    & cmd /c rmdir "$jlink" | Out-Null
    Check "(review round 2) a run through a junction is refused (exit 2) and names it" ($res.Code -eq 2 -and $res.Text -match "junction")
    Check "(review round 2) nothing was removed" (Alive $c8)
    Write-Text $claudeMd "# fixture without the selector`n"
    $c7 = New-Case "c7"; Set-Merged $c7
    $res = Invoke-Finish $c7 @("-Yes", "-Refresh")
    Check "(refusal) -Refresh with no active_profile line exits 2 and names it" ($res.Code -eq 2 -and $res.Text -match "active_profile")
    Check "(refusal) nothing was removed" (Alive $c7)
    $res = Invoke-Finish $c7 @("-Yes")
    Check "without -Refresh the missing profile does not matter" ($res.Code -eq 0 -and -not (Alive $c7))

    # started from a copy outside any git repository (for example a ~/.claude junction path)
    $outside = Join-Path $Tmp "outside\.claude\skills\finish-branch\scripts"
    New-Item -ItemType Directory -Path $outside -Force | Out-Null
    Copy-Item (Join-Path $RepoRoot ".claude\skills\finish-branch\scripts\*.ps1") $outside -Force
    $res = Invoke-Child (Join-Path $outside "finish-branch.ps1") @("-Branch", "feat/x") $Tmp $bin
    Check "(refusal) a copy outside git exits 2 and names the ResearchTools clone" ($res.Code -eq 2 -and $res.Text -match "ResearchTools clone")
    $script:finishSectionCompleted = $true
}
finally {
    $env:GIT_CONFIG_GLOBAL = $saved.GC; $env:GIT_CONFIG_NOSYSTEM = $saved.NS; $env:GH_STUB_FILE = $saved.GS
    if (-not $saved.GC) { Remove-Item Env:GIT_CONFIG_GLOBAL -ErrorAction SilentlyContinue }
    if (-not $saved.NS) { Remove-Item Env:GIT_CONFIG_NOSYSTEM -ErrorAction SilentlyContinue }
    if (-not $saved.GS) { Remove-Item Env:GH_STUB_FILE -ErrorAction SilentlyContinue }
    Remove-Item Env:GH_FILES_FILE, Env:SETUP_STUB_CODE -ErrorAction SilentlyContinue
    # Junctions were removed with rmdir above; list again before any recursive delete (R37).
    $left = @(Get-ChildItem -LiteralPath $Tmp -Force -Recurse -Attributes ReparsePoint -ErrorAction SilentlyContinue)
    foreach ($l in $left) { & cmd /c rmdir "$($l.FullName)" | Out-Null }
    Get-ChildItem -LiteralPath $Tmp -Force -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object { $_.Attributes = 'Normal' }
    Remove-Item -LiteralPath $Tmp -Recurse -Force -ErrorAction SilentlyContinue
}

Check "the finish-branch section ran to its end (an abort is a failure, not a pass)" ((Get-Variable finishSectionCompleted -Scope Script -ValueOnly -ErrorAction SilentlyContinue) -eq $true)
Write-Host ""
if ($failures -eq 0) { Write-Host "  All checks passed." -ForegroundColor Green; Write-Host ""; exit 0 }
Write-Host "  $failures check(s) failed." -ForegroundColor Red
Write-Host ""
exit 1
