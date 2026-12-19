#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

<#
.SYNOPSIS
    Offline check of scripts\lib\rt-attestation.ps1 (strings, contact, declaration, basis,
    pull-request answer, profile choice, identifier loop, record and silent path).

.DESCRIPTION
    Every case builds a throwaway repository under the temporary folder (a real `git init`
    so the record location is the library's own) and removes it in a finally block.
    Prompts and output are injected (-Ask, -Out), so no console is touched, nothing is
    fetched and no real identity appears (R34): Jane Wick, student@example.org, ORCID
    0000-0002-1825-0097. Both directions are asserted (R20): each refusal path returns 2
    and writes nothing.

    Prints `PASS <case>` or `FAIL <case>: <reason>`. Exit 0 when all passed, 1 otherwise.

.EXAMPLE
    powershell -NoProfile -File scripts\test\verify-rt-attestation.ps1
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
while ($RepoRoot -and -not (Test-Path -LiteralPath (Join-Path $RepoRoot "scripts\lib\rt-attestation.ps1"))) {
    $parent = Split-Path $RepoRoot -Parent
    if ($parent -eq $RepoRoot) { $RepoRoot = $null; break }
    $RepoRoot = $parent
}
if (-not $RepoRoot) {
    # Library absent: a failing case, never a crash (red state of TDD).
    Write-Host "FAIL library: scripts\lib\rt-attestation.ps1 not found above $PSScriptRoot"
    exit 1
}
$RealRoot = $RepoRoot
. (Join-Path $RealRoot "scripts\lib\rt-attestation.ps1")

$script:Failed = 0
$Scratch = Join-Path $env:TEMP "rt-attestation-verify-$PID"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Invoke-Case {
    <#
    .SYNOPSIS
        Runs one named case and prints PASS or FAIL with the reason.
    .PARAMETER Name
        Case name.
    .PARAMETER Body
        Script block that throws on failure.
    .OUTPUTS
        None. Increments the failure counter on failure.
    #>
    param([string]$Name, [scriptblock]$Body)
    try { & $Body; Write-Host "PASS $Name" }
    catch { $script:Failed++; Write-Host ("FAIL {0}: {1}" -f $Name, $_.Exception.Message) }
}

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Assert-Throws {
    param([scriptblock]$Body, [string]$MustContain, [string]$Message)
    $threw = $false; $text = ""
    try { & $Body } catch { $threw = $true; $text = $_.Exception.Message }
    if (-not $threw) { throw "$Message (no exception)" }
    if ($MustContain -and ($text -notlike "*$MustContain*")) { throw "$Message (message '$text' lacks '$MustContain')" }
}

function Invoke-TestGit {
    param([string]$Dir, [string[]]$GitArgs)
    # A global git hook may print to stderr: only the exit code decides.
    $ErrorActionPreference = "Continue"
    $out = & git -C $Dir -c user.name="Jane Wick" -c user.email="student@example.org" @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') failed: $out" }
}

function Write-TestFile {
    param([string]$Path, [string]$Text)
    $dir = Split-Path $Path -Parent
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [IO.File]::WriteAllText($Path, $Text, $utf8)
}

function New-Fixture {
    <#
    .SYNOPSIS
        Builds a throwaway repository with LICENSE, README, strings and three profiles.
    .PARAMETER Leaf
        Folder name under the scratch folder.
    .OUTPUTS
        string. The repository root.
    #>
    param([string]$Leaf)
    $root = Join-Path $Scratch $Leaf
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    Invoke-TestGit $root @("init", "-q")
    Write-TestFile (Join-Path $root "LICENSE") "SPDX-License-Identifier: Example-1.0`n`nExample licence text.`n"
    $readme = "# Tool`n`n## Features`n`nContact nobody@example.com about features.`n`n## License`n`n" +
              "Source available. Contact student@example.org to discuss terms.`n`n## Next`n`nContact other@example.org`n"
    Write-TestFile (Join-Path $root "README.md") $readme
    New-Item -ItemType Directory -Path (Join-Path $root "scripts\lib") -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $RealRoot "scripts\lib\rt-attestation.json") -Destination (Join-Path $root "scripts\lib\rt-attestation.json") -Force
    $complete = "name: wick`ndescription: Fictitious.`nauthor:`n  name: Jane Wick`n  email: student@example.org`n  institution: Example University`n  department: Applied sciences`n  orcid: `"0000-0002-1825-0097`"`n  researchgate: `"`"`nscopus:`n  subject_areas: [ENGI]`n"
    $bare = "name: bare`ndescription: Fictitious.`nauthor:`n  name: Sam Doe`n  email: student@example.org`n  institution: Example University`n  department: Applied sciences`n  orcid: `"`"`n  researchgate: `"`"`n"
    Write-TestFile (Join-Path $root "profiles\wick.yaml") $complete
    Write-TestFile (Join-Path $root "profiles\bare.yaml") $bare
    Write-TestFile (Join-Path $root "profiles\_template.yaml") $bare
    return $root
}

function New-Answerer {
    <#
    .SYNOPSIS
        Builds an -Ask block that serves queued answers and records every prompt.
    .PARAMETER Answers
        Answers served in order.
    .PARAMETER Prompts
        ArrayList that receives each prompt text.
    .OUTPUTS
        scriptblock. Throws when asked more than the queue holds.
    #>
    param([string[]]$Answers, [System.Collections.ArrayList]$Prompts)
    $queue = New-Object System.Collections.Queue
    foreach ($a in $Answers) { $queue.Enqueue($a) }
    return { param($prompt)
        [void]$Prompts.Add($prompt)
        if ($queue.Count -eq 0) { throw "unexpected extra prompt: $prompt" }
        return $queue.Dequeue()
    }.GetNewClosure()
}

function New-Collector {
    param([System.Collections.ArrayList]$Lines)
    return { param($line) [void]$Lines.Add([string]$line) }.GetNewClosure()
}

function Get-TreeSnapshot {
    param([string]$Root)
    $gitDir = Join-Path $Root ".git"
    return @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force | Where-Object { -not $_.FullName.StartsWith($gitDir) } |
        ForEach-Object { $_.FullName.Substring($Root.Length) + "|" + $_.Length } | Sort-Object)
}

$RequiredKeys = @("declaration", "declaration_question", "basis_prompt", "company_stop", "declined_stop", "pr_prompt",
    "profile_prompt", "is_this_you", "new_profile_intro", "base_prompt", "name_prompt", "email_prompt",
    "institution_prompt", "department_prompt", "slug_prompt", "identifier_prompt", "no_identifier_stop",
    "malformed_retry", "retry_exhausted", "notice", "contact_line", "done_line", "profile_author_line",
    "profile_incomplete", "profile_list_line", "preview_line")

try {
    New-Item -ItemType Directory -Path $Scratch -Force | Out-Null

    Invoke-Case "strings load for en and fr with every key non-empty" {
        $root = New-Fixture "strings"
        foreach ($lang in @("en", "fr")) {
            $t = Get-RtAttestationText -RepoRoot $root -Language $lang
            foreach ($k in $RequiredKeys) {
                Assert-True ($t.ContainsKey($k) -and -not [string]::IsNullOrWhiteSpace([string]$t[$k])) "$lang lacks $k"
            }
        }
        $fr = Get-RtAttestationText -RepoRoot $root -Language "fr"
        foreach ($k in $RequiredKeys) { Assert-True ($fr[$k] -cmatch '^[\x00-\x7F]*$') "fr key $k has a non-ASCII letter" }
        $en = Get-RtAttestationText -RepoRoot $root -Language "en"
        Assert-True ($en["notice"] -eq "If the status of your use changes, a notification is mandatory to comply with the licence.") "en notice differs from the spec"
        Assert-True ($fr["notice"] -eq "Si l'etat de l'utilisation change, une notification est obligatoire pour le respect de la licence.") "fr notice differs from the spec"
    }

    Invoke-Case "unknown language throws naming it" {
        $root = New-Fixture "strings-lang"
        Assert-Throws { Get-RtAttestationText -RepoRoot $root -Language "xx" } "xx" "unknown language accepted"
    }

    Invoke-Case "missing notice throws naming the key and the file" {
        $root = New-Fixture "strings-key"
        $file = Join-Path $root "scripts\lib\rt-attestation.json"
        $cfg = [IO.File]::ReadAllText($file) | ConvertFrom-Json
        $cfg.languages.en.PSObject.Properties.Remove("notice")
        [IO.File]::WriteAllText($file, ($cfg | ConvertTo-Json -Depth 6), $utf8)
        Assert-Throws { Get-RtAttestationText -RepoRoot $root -Language "en" } "notice" "missing key accepted"
        Assert-Throws { Get-RtAttestationText -RepoRoot $root -Language "en" } "rt-attestation.json" "file not named"
    }

    Invoke-Case "MaxAttempts equals the data file value" {
        $root = New-Fixture "strings-max"
        $expected = [int](([IO.File]::ReadAllText((Join-Path $root "scripts\lib\rt-attestation.json")) | ConvertFrom-Json).max_attempts.value)
        Assert-True ((Get-RtAttestationText -RepoRoot $root -Language "en").MaxAttempts -eq $expected) "MaxAttempts differs"
    }

    Invoke-Case "contact is the address after Contact inside the License section" {
        $root = New-Fixture "contact"
        Assert-True ((Get-RtContactAddress -RepoRoot $root) -eq "student@example.org") "wrong address"
    }

    Invoke-Case "contact throws naming README when there is no address" {
        $root = New-Fixture "contact-none"
        Write-TestFile (Join-Path $root "README.md") "# Tool`n`n## License`n`nNo address here.`n"
        Assert-Throws { Get-RtContactAddress -RepoRoot $root } "README.md" "missing address accepted"
        Write-TestFile (Join-Path $root "README.md") "# Tool`n`nContact student@example.org`n"
        Assert-Throws { Get-RtContactAddress -RepoRoot $root } "README.md" "address outside the License section accepted"
    }

    Invoke-Case "declaration answered no gives 2 and prints the contact" {
        $root = New-Fixture "decl-no"
        $prompts = New-Object System.Collections.ArrayList; $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Ask (New-Answerer @("no") $prompts) -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and -not $r.Accepted) "expected refusal 2, got $($r.ExitCode)"
        Assert-True (($lines -join "`n") -like "*student@example.org*") "contact not printed"
    }

    Invoke-Case "only a whole yes is a yes: a sentence that starts with o or y is a refusal" {
        $root = New-Fixture "decl-sentence"
        foreach ($answer in @("only for my company", "yesterday maybe", "ok", "o'clock")) {
            $prompts = New-Object System.Collections.ArrayList; $lines = New-Object System.Collections.ArrayList
            $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Ask (New-Answerer @($answer) $prompts) -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
            Assert-True ($r.ExitCode -eq 2 -and -not $r.Accepted) "'$answer' was taken as a yes (exit $($r.ExitCode))"
        }
        foreach ($answer in @("y", "Yes", " YES ", "oui", "O", "yes.")) {
            $prompts = New-Object System.Collections.ArrayList; $lines = New-Object System.Collections.ArrayList
            $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Ask (New-Answerer @($answer, "company") $prompts) -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
            Assert-True ($prompts.Count -ge 2) "'$answer' was not taken as a yes"
        }
    }

    Invoke-Case "a pull-request switch that is not a whole yes or no is refused naming the switch" {
        $root = New-Fixture "pr-sentence"
        $ask = { param($p) throw "must not ask" }
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis personal -SubmitsPullRequests "only on Mondays" -Profile wick -Ask $ask -Out { param($l) } -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-SubmitsPullRequests*") "got $($r.ExitCode) '$($r.Reason)'"
    }

    Invoke-Case "basis company gives 2 and prints the company stop text" {
        $root = New-Fixture "basis-company"
        $en = Get-RtAttestationText -RepoRoot $root -Language "en"
        $prompts = New-Object System.Collections.ArrayList; $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Ask (New-Answerer @("yes", "company") $prompts) -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and -not $r.Accepted) "expected 2, got $($r.ExitCode)"
        Assert-True (($lines -join "`n").Contains($en["company_stop"])) "company_stop not printed"
        Assert-True (($lines -join "`n") -like "*student@example.org*") "contact not printed"
    }

    Invoke-Case "non-interactive run names the first missing switch" {
        $root = New-Fixture "noninter"
        $lines = New-Object System.Collections.ArrayList; $out = New-Collector $lines
        $ask = { param($p) throw "must not ask in a non-interactive run" }
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Ask $ask -Out $out -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-AcceptNoncommercialUse*") "first: $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Ask $ask -Out $out -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-Basis*") "second: $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis personal -Ask $ask -Out $out -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-SubmitsPullRequests*") "third: $($r.ExitCode) '$($r.Reason)'"
    }

    Invoke-Case "a -Basis value other than personal or institution is refused naming -Basis" {
        $root = New-Fixture "basis-bad"
        $ask = { param($p) throw "must not ask" }
        $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis "hobbyist" -SubmitsPullRequests "no" -Ask $ask -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-Basis*") "got $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis "company" -SubmitsPullRequests "no" -Ask $ask -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 2) "company switch not refused"
    }

    Invoke-Case "questions are asked only for the switches that were not given" {
        $root = New-Fixture "ask-only"
        $prompts = New-Object System.Collections.ArrayList; $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -AcceptNoncommercialUse -Basis "personal" -Ask (New-Answerer @("no", "yes") $prompts) -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z" -Profile "wick"
        Assert-True ($r.ExitCode -eq 0 -and $r.Accepted) "got $($r.ExitCode) '$($r.Reason)'"
        Assert-True ($prompts.Count -eq 2) "expected the pull-request and is-this-you prompts only, got $($prompts.Count)"
    }

    Invoke-Case "preview writes no file in the repository" {
        $root = New-Fixture "preview"
        $before = Get-TreeSnapshot $root
        $lines = New-Object System.Collections.ArrayList
        $ask = { param($p) throw "preview must not ask" }
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Preview -Ask $ask -Out (New-Collector $lines) -Now "2026-01-01T00:00:00Z"
        Assert-True ($r.ExitCode -eq 0) "preview exit $($r.ExitCode) '$($r.Reason)'"
        $after = Get-TreeSnapshot $root
        Assert-True (($before -join "`n") -eq ($after -join "`n")) "preview changed the tree"
        Assert-True ($lines.Count -ge 1) "preview reported nothing"
    }

    $NowText = "2026-01-02T03:04:05Z"
    # Answers that lead to the profile creation prompts: declaration, basis, pull requests, then
    # an empty profile name (create), the base profile, name, e-mail, institution, department, slug.
    $CreateHead = @("yes", "institution", "no", "", "wick", "Jane Wick", "student@example.org", "Example University", "Applied sciences", "")

    function Invoke-Attest {
        <#
        .SYNOPSIS
            Runs Invoke-RtAttestation with queued answers and collected output.
        .PARAMETER Root
            Fixture repository.
        .PARAMETER Answers
            Answers served to -Ask in order.
        .PARAMETER Extra
            Hashtable splatted onto the call (switches and values).
        .PARAMETER Interactive
            Value of -Interactive.
        .OUTPUTS
            hashtable with Result, Prompts and Lines.
        #>
        param([string]$Root, [string[]]$Answers = @(), [hashtable]$Extra = @{}, [bool]$Interactive = $true)
        $prompts = New-Object System.Collections.ArrayList
        $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $Root -Interactive $Interactive -Ask (New-Answerer $Answers $prompts) -Out (New-Collector $lines) -Now $NowText @Extra
        return @{ Result = $r; Prompts = $prompts; Lines = $lines }
    }

    function Get-ProfileFiles {
        param([string]$Root)
        return @(Get-ChildItem -LiteralPath (Join-Path $Root "profiles") -Filter "*.yaml" | ForEach-Object { $_.Name } | Sort-Object)
    }

    Invoke-Case "new profile with a valid ORCID is created, notified and recorded" {
        $root = New-Fixture "new-orcid"
        $run = Invoke-Attest $root ($CreateHead + @("0000-0002-1825-0097"))
        $r = $run.Result
        Assert-True ($r.Accepted -and $r.ExitCode -eq 0 -and $r.ProfileName -eq "jane-wick") "got $($r.ExitCode) '$($r.ProfileName)' '$($r.Reason)'"
        $file = Join-Path $root "profiles\jane-wick.yaml"
        Assert-True (Test-Path -LiteralPath $file) "profile file not created"
        $first = ([IO.File]::ReadAllText($file) -split "\r?\n")[0]
        $en = Get-RtAttestationText -RepoRoot $root -Language "en"
        Assert-True ($first -eq ("# " + $en["notice"])) "first line is '$first'"
        $a = Get-RtProfileAuthor $file
        Assert-True ($a.name -eq "Jane Wick" -and $a.orcid -eq "0000-0002-1825-0097") "author not written"
        $all = $run.Lines -join "`n"
        Assert-True ($all.Contains($en["notice"])) "notice not printed"
        Assert-True ($all -like "*student@example.org*") "contact not printed"
        Assert-True (Test-Path -LiteralPath (Get-RtAttestationRecordPath $root)) "record not written"
    }

    Invoke-Case "existing complete profile answered yes is reused without a new file" {
        $root = New-Fixture "reuse"
        $before = Get-ProfileFiles $root
        $run = Invoke-Attest $root @("yes", "personal", "yes", "wick", "yes")
        Assert-True ($run.Result.Accepted -and $run.Result.ProfileName -eq "wick") "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
        Assert-True (($before -join ",") -eq ((Get-ProfileFiles $root) -join ",")) "a profile file was created"
        Assert-True (($run.Lines -join "`n") -like "*Jane Wick*") "author name not shown"
    }

    Invoke-Case "existing profile answered no falls through to creation" {
        $root = New-Fixture "reuse-no"
        $run = Invoke-Attest $root @("yes", "personal", "yes", "wick", "no", "wick", "Jane Wick", "student@example.org", "Example University", "Applied sciences", "", "0000-0002-1825-0097")
        Assert-True ($run.Result.Accepted -and $run.Result.ProfileName -eq "jane-wick") "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
        Assert-True (Test-Path -LiteralPath (Join-Path $root "profiles\jane-wick.yaml")) "new profile not created"
    }

    Invoke-Case "empty identifier stops at once and writes nothing" {
        $root = New-Fixture "no-id"
        $before = Get-ProfileFiles $root
        $run = Invoke-Attest $root ($CreateHead + @(""))
        Assert-True ($run.Result.ExitCode -eq 2 -and -not $run.Result.Accepted) "got $($run.Result.ExitCode)"
        Assert-True (($before -join ",") -eq ((Get-ProfileFiles $root) -join ",")) "a profile file was written"
        Assert-True (-not (Test-Path -LiteralPath (Get-RtAttestationRecordPath $root))) "a record was written"
        $en = Get-RtAttestationText -RepoRoot $root -Language "en"
        Assert-True (($run.Lines -join "`n").Contains($en["no_identifier_stop"])) "stop text not printed"
        Assert-True ($run.Prompts.Count -eq $CreateHead.Count + 1) "asked again after an empty identifier"
    }

    Invoke-Case "a malformed ORCID MaxAttempts times stops and writes nothing" {
        $root = New-Fixture "bad-id"
        $max = (Get-RtAttestationText -RepoRoot $root -Language "en").MaxAttempts
        $bad = @(1..$max | ForEach-Object { "0000-0002-1825-0098" })
        $run = Invoke-Attest $root ($CreateHead + $bad)
        Assert-True ($run.Result.ExitCode -eq 2) "got $($run.Result.ExitCode)"
        Assert-True (-not (Test-Path -LiteralPath (Join-Path $root "profiles\jane-wick.yaml"))) "profile written"
        Assert-True (-not (Test-Path -LiteralPath (Get-RtAttestationRecordPath $root))) "record written"
    }

    Invoke-Case "a malformed ORCID followed by a valid one is accepted" {
        $root = New-Fixture "bad-then-good"
        $run = Invoke-Attest $root ($CreateHead + @("0000-0002-1825-0098", "0000-0002-1825-0097"))
        Assert-True ($run.Result.Accepted) "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
    }

    Invoke-Case "a ResearchGate link alone is accepted and stored" {
        $root = New-Fixture "rg-only"
        $run = Invoke-Attest $root ($CreateHead + @("https://www.researchgate.net/profile/Jane-Wick-2"))
        Assert-True ($run.Result.Accepted) "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
        $a = Get-RtProfileAuthor (Join-Path $root "profiles\jane-wick.yaml")
        Assert-True ($a.researchgate -eq "https://www.researchgate.net/profile/Jane-Wick-2" -and $a.orcid -eq "") "identifiers not stored: '$($a.researchgate)' '$($a.orcid)'"
    }

    Invoke-Case "a taken or invalid profile name is asked again" {
        $root = New-Fixture "slug-retry"
        $head = @("yes", "institution", "no", "", "wick", "Jane Wick", "student@example.org", "Example University", "Applied sciences", "wick", "Bad Name", "jane-wick")
        $run = Invoke-Attest $root ($head + @("0000-0002-1825-0097"))
        Assert-True ($run.Result.Accepted -and $run.Result.ProfileName -eq "jane-wick") "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
    }

    Invoke-Case "non-interactive run refuses a profile without an identifier and a missing or unknown profile" {
        $root = New-Fixture "noninter-profile"
        $ask = { param($p) throw "must not ask" }
        $base = @{ AcceptNoncommercialUse = $true; Basis = "personal"; SubmitsPullRequests = "no" }
        $lines = New-Object System.Collections.ArrayList
        $before = Get-ProfileFiles $root
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Profile "bare" -Ask $ask -Out (New-Collector $lines) -Now $NowText @base
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*orcid*") "bare: $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Profile "ghost" -Ask $ask -Out (New-Collector $lines) -Now $NowText @base
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*ghost*") "ghost: $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Ask $ask -Out (New-Collector $lines) -Now $NowText @base
        Assert-True ($r.ExitCode -eq 2 -and $r.Reason -like "*-Profile*") "none: $($r.ExitCode) '$($r.Reason)'"
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Profile "..\x" -Ask $ask -Out (New-Collector $lines) -Now $NowText @base
        Assert-True ($r.ExitCode -eq 2) "traversal name not refused"
        Assert-True (($before -join ",") -eq ((Get-ProfileFiles $root) -join ",")) "a profile file was created"
        Assert-True (-not (Test-Path -LiteralPath (Get-RtAttestationRecordPath $root))) "a record was written"
    }

    Invoke-Case "non-interactive run with a complete profile succeeds and records" {
        $root = New-Fixture "noninter-ok"
        $ask = { param($p) throw "must not ask" }
        $lines = New-Object System.Collections.ArrayList
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis "institution" -SubmitsPullRequests "yes" -Profile "wick" -Ask $ask -Out (New-Collector $lines) -Now $NowText
        Assert-True ($r.Accepted -and $r.ExitCode -eq 0 -and $r.ProfileName -eq "wick") "got $($r.ExitCode) '$($r.Reason)'"
    }

    Invoke-Case "the record holds licence id, basis, flag, profile and the injected time" {
        $root = New-Fixture "record"
        $run = Invoke-Attest $root @("yes", "institution", "yes", "wick", "yes")
        Assert-True $run.Result.Accepted "not accepted: '$($run.Result.Reason)'"
        $rec = Read-RtAttestationRecord (Get-RtAttestationRecordPath $root)
        Assert-True ($rec.licence_id -eq "Example-1.0") "licence_id '$($rec.licence_id)'"
        Assert-True ($rec.basis -eq "institution") "basis"
        Assert-True ($rec.submits_pull_requests -eq $true) "flag"
        Assert-True ($rec.profile -eq "wick") "profile"
        Assert-True ($rec.accepted_at -eq $NowText) "accepted_at"
    }

    Invoke-Case "a valid record with the same licence id asks and prints nothing" {
        $root = New-Fixture "silent"
        [void](Invoke-Attest $root @("yes", "personal", "no", "wick", "yes"))
        $ask = { param($p) throw "must not ask: $p" }
        $out = { param($l) throw "must not print: $l" }
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $true -Ask $ask -Out $out -Now $NowText
        Assert-True ($r.Accepted -and $r.ExitCode -eq 0 -and $r.ProfileName -eq "wick") "got $($r.ExitCode) '$($r.ProfileName)' '$($r.Reason)'"
    }

    Invoke-Case "a changed licence id asks again" {
        $root = New-Fixture "relicence"
        [void](Invoke-Attest $root @("yes", "personal", "no", "wick", "yes"))
        Write-TestFile (Join-Path $root "LICENSE") "SPDX-License-Identifier: Example-2.0`n`nText.`n"
        $run = Invoke-Attest $root @("yes", "personal", "no", "wick", "yes")
        Assert-True ($run.Prompts.Count -ge 1) "nothing was asked"
        $rec = Read-RtAttestationRecord (Get-RtAttestationRecordPath $root)
        Assert-True ($rec.licence_id -eq "Example-2.0") "record not refreshed"
    }

    Invoke-Case "a record whose profile file is gone asks again" {
        $root = New-Fixture "gone-profile"
        [void](Invoke-Attest $root @("yes", "personal", "no", "wick", "yes"))
        Remove-Item -LiteralPath (Join-Path $root "profiles\wick.yaml")
        $run = Invoke-Attest $root @("yes", "personal", "no", "")
        Assert-True ($run.Prompts.Count -ge 1) "nothing was asked"
    }

    Invoke-Case "preview with every switch creates no profile file and no record" {
        $root = New-Fixture "preview-all"
        $before = Get-TreeSnapshot $root
        $r = Invoke-RtAttestation -RepoRoot $root -Interactive $false -Preview -AcceptNoncommercialUse -Basis "personal" -SubmitsPullRequests "no" -Profile "wick" -Ask { param($p) throw "no" } -Out { param($l) } -Now $NowText
        Assert-True ($r.ExitCode -eq 0) "preview exit $($r.ExitCode)"
        Assert-True (($before -join "`n") -eq ((Get-TreeSnapshot $root) -join "`n")) "preview changed the tree"
    }

    Invoke-Case "an injected -RecordPath is the file read and written, even without a git repository" {
        $root = New-Fixture "record-path"
        $elsewhere = Join-Path $Scratch "record-path-elsewhere\rec.json"
        $run = Invoke-Attest $root @("yes", "personal", "no", "wick", "yes") @{ RecordPath = $elsewhere }
        Assert-True ($run.Result.Accepted) "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
        Assert-True (Test-Path -LiteralPath $elsewhere) "record not written at the injected path"
        Assert-True (-not (Test-Path -LiteralPath (Get-RtAttestationRecordPath $root))) "record written at the default path"
        $copy = Join-Path $Scratch "record-path-copy"
        Copy-Item -LiteralPath $root -Destination $copy -Recurse
        Remove-Item -LiteralPath (Join-Path $copy ".git") -Recurse -Force
        $r = Invoke-RtAttestation -RepoRoot $copy -Interactive $false -RecordPath $elsewhere -Ask { param($p) throw "must not ask" } -Out { param($l) throw "must not print" } -Now $NowText
        Assert-True ($r.Accepted -and $r.ProfileName -eq "wick") "silent path from a copy without git: $($r.ExitCode) '$($r.Reason)'"
    }

    Invoke-Case "an empty -Now outside a preview throws naming -Now" {
        $root = New-Fixture "now-empty"
        Assert-Throws { Invoke-RtAttestation -RepoRoot $root -Interactive $false -AcceptNoncommercialUse -Basis personal -SubmitsPullRequests no -Profile wick -Ask { param($p) } -Out { param($l) } -Now "" } "-Now" "empty -Now accepted"
    }

    Invoke-Case "French strings drive the flow with -Language fr" {
        $root = New-Fixture "french"
        $fr = Get-RtAttestationText -RepoRoot $root -Language "fr"
        $run = Invoke-Attest $root @("oui", "personal", "non", "wick", "oui") @{ Language = "fr" }
        Assert-True ($run.Result.Accepted) "got $($run.Result.ExitCode) '$($run.Result.Reason)'"
        Assert-True ($run.Prompts[0] -eq $fr["declaration_question"]) "first prompt is not the French question"
        Assert-True (($run.Lines -join "`n").Contains($fr["notice"])) "French notice not printed"
    }
}
finally {
    if (Test-Path -LiteralPath $Scratch) { Remove-Item -LiteralPath $Scratch -Recurse -Force -ErrorAction SilentlyContinue }
}

if ($script:Failed -gt 0) { Write-Host "$($script:Failed) case(s) failed"; exit 1 }
exit 0
