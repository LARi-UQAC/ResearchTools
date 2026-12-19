#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

<#
.SYNOPSIS
    Offline check of scripts\lib\rt-identity.ps1 (identifier validators, attestation
    record location and file, licence id, profile author, new profile file).

.DESCRIPTION
    Every case builds throwaway folders under the temporary folder and removes them in
    a finally block. Repositories are real (`git init`, a linked checkout) so the record
    location is proven against the command the library calls. Fictitious identities only
    (R34): Jane Wick, student@example.org, ORCID 0000-0002-1825-0097. No prompt, no network.
    Both directions are asserted (R20): each validator rejects bad input, each writer
    refuses a bad slug and writes nothing.

    Prints one line `PASS <case>` or `FAIL <case>: <reason>` per case. Exit 0 when every
    case passed, 1 otherwise.

.EXAMPLE
    powershell -NoProfile -File scripts\test\verify-rt-identity.ps1
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
while ($RepoRoot -and -not (Test-Path -LiteralPath (Join-Path $RepoRoot "scripts\lib\rt-identity.ps1"))) {
    $parent = Split-Path $RepoRoot -Parent
    if ($parent -eq $RepoRoot) { $RepoRoot = $null; break }
    $RepoRoot = $parent
}
if (-not $RepoRoot) {
    # The library is absent: say so as a failing case, never as a crash (red state of TDD).
    Write-Host "FAIL library: scripts\lib\rt-identity.ps1 not found above $PSScriptRoot"
    exit 1
}
. (Join-Path $RepoRoot "scripts\lib\rt-identity.ps1")

$script:Failed = 0
$Scratch = Join-Path $env:TEMP "rt-identity-verify-$PID"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Invoke-Case {
    <#
    .SYNOPSIS
        Runs one named case and prints PASS or FAIL with the reason.
    .PARAMETER Name
        Case name printed on the line.
    .PARAMETER Body
        Script block that throws on failure.
    .OUTPUTS
        None. Increments the script failure counter on failure.
    #>
    param([string]$Name, [scriptblock]$Body)
    try {
        & $Body
        Write-Host "PASS $Name"
    } catch {
        $script:Failed++
        Write-Host ("FAIL {0}: {1}" -f $Name, $_.Exception.Message)
    }
}

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Assert-Throws {
    param([scriptblock]$Body, [string]$MustContain, [string]$Message)
    $threw = $false
    $text = ""
    try { & $Body } catch { $threw = $true; $text = $_.Exception.Message }
    if (-not $threw) { throw "$Message (no exception)" }
    if ($MustContain -and ($text -notlike "*$MustContain*")) {
        throw "$Message (message '$text' lacks '$MustContain')"
    }
}

function New-ScratchDir {
    param([string]$Leaf)
    $dir = Join-Path $Scratch $Leaf
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    return $dir
}

function Invoke-TestGit {
    param([string]$Dir, [string[]]$GitArgs)
    # A global git hook may print to stderr: under Stop that would turn into an exception,
    # so only the exit code decides.
    $ErrorActionPreference = "Continue"
    $out = & git -C $Dir -c user.name="Jane Wick" -c user.email="student@example.org" @GitArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') failed: $out" }
}

try {
    New-Item -ItemType Directory -Path $Scratch -Force | Out-Null

    Invoke-Case "orcid valid forms" {
        foreach ($v in @("0000-0002-1825-0097", "0000-0002-1694-233X", "0000-0002-1694-233x",
                         "https://orcid.org/0000-0002-1825-0097")) {
            Assert-True (Test-RtOrcid $v) "expected valid: $v"
        }
    }

    Invoke-Case "orcid invalid forms" {
        foreach ($v in @("0000-0002-1825-0098", "0000-0002-1825-009", "")) {
            Assert-True (-not (Test-RtOrcid $v)) "expected invalid: '$v'"
        }
    }

    Invoke-Case "researchgate valid" {
        Assert-True (Test-RtResearchGateUrl "https://www.researchgate.net/profile/Jane-Wick-2") "profile url refused"
    }

    Invoke-Case "researchgate invalid forms" {
        foreach ($v in @("", "http://www.researchgate.net/profile/Jane-Wick",
                         "https://evilresearchgate.net/profile/Jane",
                         "https://www.researchgate.net/publication/1")) {
            Assert-True (-not (Test-RtResearchGateUrl $v)) "expected invalid: '$v'"
        }
    }

    Invoke-Case "record path is the same from main and linked checkout, folder with a space" {
        $main = Join-Path (New-ScratchDir "path case") "main repo"
        New-Item -ItemType Directory -Path $main -Force | Out-Null
        Invoke-TestGit $main @("init", "-q")
        Invoke-TestGit $main @("commit", "-q", "--allow-empty", "-m", "init")
        $linked = Join-Path (Split-Path $main -Parent) "second checkout"
        Invoke-TestGit $main @("worktree", "add", "-q", $linked, "-b", "side")
        $a = Get-RtAttestationRecordPath $main
        $b = Get-RtAttestationRecordPath $linked
        Assert-True ($a -ieq $b) "paths differ: '$a' vs '$b'"
        Assert-True ($a -like "*\.claude\local-attestation.json") "unexpected record path: $a"
        $root = Get-RtMainCloneRoot $linked
        Assert-True ($root -ieq [IO.Path]::GetFullPath($main)) "main root '$root' is not '$main'"
    }

    Invoke-Case "record round trip keeps fields and injected time" {
        $dir = New-ScratchDir "record"
        $path = Join-Path $dir ".claude\local-attestation.json"
        $fields = @{ licence_id = "Example-1.0"; basis = "institution"; submits_pull_requests = $true; profile = "jane-wick" }
        Write-RtAttestationRecord -Path $path -Fields $fields -Now "2026-01-02T03:04:05Z"
        $rec = Read-RtAttestationRecord -Path $path
        Assert-True ($rec.accepted_at -eq "2026-01-02T03:04:05Z") "accepted_at not the injected text"
        Assert-True ($rec.licence_id -eq "Example-1.0") "licence_id lost"
        Assert-True ($rec.basis -eq "institution") "basis lost"
        Assert-True ($rec.submits_pull_requests -eq $true) "submits_pull_requests lost"
        Assert-True ($rec.profile -eq "jane-wick") "profile lost"
        Assert-True ($rec.schema -eq 1) "schema lost"
        $bytes = [IO.File]::ReadAllBytes($path)
        Assert-True (-not ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB)) "record has a byte order mark"
    }

    Invoke-Case "record read of a missing file is null" {
        $dir = New-ScratchDir "record-missing"
        $r = Read-RtAttestationRecord -Path (Join-Path $dir "nothing.json")
        Assert-True ($null -eq $r) "expected null"
    }

    Invoke-Case "record read of bad json throws naming the path" {
        $dir = New-ScratchDir "record-bad"
        $path = Join-Path $dir "bad.json"
        [IO.File]::WriteAllText($path, "not json", $utf8)
        Assert-Throws { Read-RtAttestationRecord -Path $path } $path "bad json accepted"
    }

    Invoke-Case "licence id read from the first SPDX line" {
        $dir = New-ScratchDir "licence-ok"
        [IO.File]::WriteAllText((Join-Path $dir "LICENSE"), "SPDX-License-Identifier: Example-1.0`n`nText`n", $utf8)
        Assert-True ((Get-RtLicenceId $dir) -eq "Example-1.0") "wrong licence id"
    }

    Invoke-Case "licence id throws naming the file when no SPDX line" {
        $dir = New-ScratchDir "licence-bad"
        [IO.File]::WriteAllText((Join-Path $dir "LICENSE"), "Just some text`n", $utf8)
        Assert-Throws { Get-RtLicenceId $dir } "LICENSE" "missing SPDX line accepted"
    }

    $baseProfile = @(
        "# Header comment of the base profile",
        "name: base",
        "description: Fictitious domain.",
        "",
        "# --- Author ---",
        "author:",
        "  name: `"Wick, J.`"",
        "  email: student@example.org",
        "  # a comment line inside the block",
        "  institution: Example University # trailing comment",
        "  department: 'Applied sciences'",
        "  orcid: `"`"",
        "  researchgate: `"`"",
        "",
        "  # --- Letter identity ---",
        "  # second comment of the letter",
        "  letter:",
        "    signature: Jane Wick",
        "    lines:",
        "      - one",
        "      - two",
        "",
        "# --- Domain ---",
        "scopus:",
        "  subject_areas: [ENGI, COMP]",
        "",
        "# --- CV ---",
        "cv:",
        "  title: Fictitious",
        "  sections:",
        "    - a",
        "",
        "tail_key: kept"
    )

    Invoke-Case "profile author reads quoted, unquoted, commented and absent values" {
        $dir = New-ScratchDir "author"
        $p = Join-Path $dir "base.yaml"
        [IO.File]::WriteAllText($p, (($baseProfile -join "`n") + "`n"), $utf8)
        $a = Get-RtProfileAuthor $p
        Assert-True ($a.name -eq "Wick, J.") "double-quoted value: '$($a.name)'"
        Assert-True ($a.email -eq "student@example.org") "unquoted value: '$($a.email)'"
        Assert-True ($a.institution -eq "Example University") "comment not stripped: '$($a.institution)'"
        Assert-True ($a.department -eq "Applied sciences") "single-quoted value: '$($a.department)'"
        Assert-True ($a.orcid -eq "") "empty orcid: '$($a.orcid)'"
        Assert-True ($a.researchgate -eq "") "empty researchgate: '$($a.researchgate)'"
        Assert-True ($a.PSObject.Properties.Name.Count -eq 6) "expected six properties"
    }

    Invoke-Case "profile author ignores keys of the nested letter block and absent keys" {
        $dir = New-ScratchDir "author-nested"
        $p = Join-Path $dir "p.yaml"
        $text = "name: p`nauthor:`n  name: Jane Wick`n  letter:`n    email: nested@example.org`n"
        [IO.File]::WriteAllText($p, $text, $utf8)
        $a = Get-RtProfileAuthor $p
        Assert-True ($a.name -eq "Jane Wick") "name"
        Assert-True ($a.email -eq "") "nested key leaked: '$($a.email)'"
    }

    Invoke-Case "new profile file derives from a CRLF base" {
        $dir = New-ScratchDir "newprofile"
        New-Item -ItemType Directory -Path (Join-Path $dir "profiles") -Force | Out-Null
        $crlf = (($baseProfile -join "`r`n") + "`r`n")
        [IO.File]::WriteAllText((Join-Path $dir "profiles\base.yaml"), $crlf, $utf8)
        $author = @{ name = "Jane Wick"; email = "student@example.org"; institution = "Example University";
                     department = "Applied sciences"; orcid = "0000-0002-1825-0097"; researchgate = "" }
        $out = New-RtProfileFile -RepoRoot $dir -BaseProfile "base" -Slug "jane-wick" -Author $author `
            -CommentLines @("Notification line one.", "Line two.")
        Assert-True ((Split-Path $out -Leaf) -eq "jane-wick.yaml") "file name: $out"
        $bytes = [IO.File]::ReadAllBytes($out)
        Assert-True (-not ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB)) "byte order mark written"
        $raw = [IO.File]::ReadAllText($out)
        Assert-True ($raw.Contains("`r`n")) "CRLF lost"
        Assert-True (-not ($raw -match "(?<!`r)`n")) "bare LF found in a CRLF file"
        $lines = $raw -split "`r`n"
        Assert-True ($lines[0] -eq "# Notification line one.") "first comment line: '$($lines[0])'"
        Assert-True ($lines[1] -eq "# Line two.") "second comment line: '$($lines[1])'"
        Assert-True ($raw -match "(?m)^name: jane-wick\r?$") "top-level name not replaced"
        Assert-True ($raw -notmatch "letter:") "letter block kept"
        Assert-True ($raw -notmatch "Letter identity") "comment above letter kept"
        Assert-True ($raw -notmatch "second comment of the letter") "comment above letter kept"
        Assert-True ($raw -notmatch "(?m)^cv:") "cv block kept"
        Assert-True ($raw -notmatch "CV ---") "comment above cv kept"
        Assert-True ($raw -match "(?m)^scopus:\r?$") "domain key dropped"
        Assert-True ($raw.Contains("subject_areas: [ENGI, COMP]")) "domain value changed"
        Assert-True ($raw.Contains("tail_key: kept")) "tail key dropped"
        Assert-True ($raw.Contains("description: Fictitious domain.")) "description changed"
        Assert-True ($raw.Contains("# a comment line inside the block")) "author comment dropped"
        $a = Get-RtProfileAuthor $out
        Assert-True ($a.name -eq "Jane Wick") "author name: '$($a.name)'"
        Assert-True ($a.orcid -eq "0000-0002-1825-0097") "author orcid: '$($a.orcid)'"
        Assert-True ($a.institution -eq "Example University") "author institution"
        Assert-True ($a.researchgate -eq "") "author researchgate"
    }

    Invoke-Case "new profile file does not inherit the licence header of the base profile" {
        $dir = New-ScratchDir "newprofile-header"
        New-Item -ItemType Directory -Path (Join-Path $dir "profiles") -Force | Out-Null
        $header = @("# SPDX-License-Identifier: Example-1.0", "# SPDX-FileCopyrightText: 2026 Example Holder",
                    "# SPDX-FileContributor: Sam Doe", "# Created: 2026-01-02", "")
        [IO.File]::WriteAllText((Join-Path $dir "profiles\base.yaml"), ((($header + $baseProfile) -join "`n") + "`n"), $utf8)
        $author = @{ name = "Jane Wick"; email = ""; institution = ""; department = ""; orcid = "0000-0002-1825-0097"; researchgate = "" }
        $out = New-RtProfileFile -RepoRoot $dir -BaseProfile "base" -Slug "jane-wick" -Author $author -CommentLines @("Notice.")
        $raw = [IO.File]::ReadAllText($out)
        Assert-True ($raw -notmatch "SPDX-") "the base author's header was copied"
        Assert-True ($raw -notmatch "Created: 2026-01-02") "the base creation date was copied"
        Assert-True ($raw.StartsWith("# Notice.")) "the notice is not first: '$($raw.Substring(0, 30))'"
        Assert-True ($raw.Contains("# Header comment of the base profile")) "the other comments of the base were dropped"
    }

    Invoke-Case "new profile file refuses bad slugs and writes nothing" {
        $dir = New-ScratchDir "newprofile-bad"
        $pd = Join-Path $dir "profiles"
        New-Item -ItemType Directory -Path $pd -Force | Out-Null
        [IO.File]::WriteAllText((Join-Path $pd "base.yaml"), (($baseProfile -join "`n") + "`n"), $utf8)
        [IO.File]::WriteAllText((Join-Path $pd "taken.yaml"), "name: taken`n", $utf8)
        $author = @{ name = "Jane Wick"; email = ""; institution = ""; department = ""; orcid = "0000-0002-1825-0097"; researchgate = "" }
        $before = @(Get-ChildItem -LiteralPath $pd -Recurse -File).Count
        foreach ($slug in @("Bad Slug", "..\x", "_template", "taken", "a", ("x" * 41))) {
            Assert-Throws { New-RtProfileFile -RepoRoot $dir -BaseProfile "base" -Slug $slug -Author $author -CommentLines @() } "" "slug '$slug' accepted"
        }
        $after = @(Get-ChildItem -LiteralPath (Split-Path $pd -Parent) -Recurse -File).Count
        Assert-True ($after -eq $before + 0 + 0) "a file was written ($before -> $after)"
        $taken = [IO.File]::ReadAllText((Join-Path $pd "taken.yaml"))
        Assert-True ($taken -eq "name: taken`n") "existing profile overwritten"
    }

    Invoke-Case "new profile file throws naming a missing base profile" {
        $dir = New-ScratchDir "newprofile-nobase"
        New-Item -ItemType Directory -Path (Join-Path $dir "profiles") -Force | Out-Null
        $author = @{ name = "Jane Wick"; email = ""; institution = ""; department = ""; orcid = "0000-0002-1825-0097"; researchgate = "" }
        Assert-Throws { New-RtProfileFile -RepoRoot $dir -BaseProfile "ghost" -Slug "jane-wick" -Author $author -CommentLines @() } "ghost" "missing base accepted"
        Assert-True (-not (Test-Path (Join-Path $dir "profiles\jane-wick.yaml"))) "file written without a base"
    }

    Invoke-Case "profile slug check accepts a free valid name and refuses the others" {
        $dir = New-ScratchDir "slug-check"
        $pd = Join-Path $dir "profiles"
        New-Item -ItemType Directory -Path $pd -Force | Out-Null
        [IO.File]::WriteAllText((Join-Path $pd "taken.yaml"), "name: taken`n", $utf8)
        Assert-True (Test-RtProfileSlug -RepoRoot $dir -Slug "jane-wick") "valid free slug refused"
        foreach ($bad in @("Bad Slug", "..\x", "_template", "taken", "a", ("x" * 41), "")) {
            Assert-True (-not (Test-RtProfileSlug -RepoRoot $dir -Slug $bad)) "slug '$bad' accepted"
        }
    }

    Invoke-Case "missing setting key throws naming key and file" {
        Assert-Throws { Get-RtIdentitySetting -Key "no_such_key" } "no_such_key" "missing key accepted"
    }
}
finally {
    if (Test-Path -LiteralPath $Scratch) {
        # A linked checkout holds a file lock on .git metadata: remove its registration first.
        Get-ChildItem -LiteralPath $Scratch -Recurse -Directory -Filter "main repo" -ErrorAction SilentlyContinue | ForEach-Object {
            & git -C $_.FullName worktree prune 2>$null | Out-Null
        }
        Remove-Item -LiteralPath $Scratch -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if ($script:Failed -gt 0) { Write-Host "$($script:Failed) case(s) failed"; exit 1 }
exit 0
