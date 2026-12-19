#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

<#
.SYNOPSIS
    Identity primitives of the install attestation: identifier validators, the location
    and file of the attestation record, the licence id and the author profile files.

.DESCRIPTION
    Small functions with no prompt and no console output, so rt-attestation.ps1 composes
    them. Dot-source it; it defines functions and runs nothing.

    The record lives in the .claude folder of the MAIN clone and is found from a second
    checkout through `git rev-parse --git-common-dir`, as rt-venv.ps1 does (R37).
    Numbers (git timeout, slug length limits, record schema) come from rt-identity.json
    beside this file (R0, R4). A missing key throws naming the key and the file (R3, R8).
    Files are read and written through .NET as UTF-8 without a byte order mark.

.NOTES
    Pipeline stage: install and setup, before anything is changed. Tested by
    scripts\test\verify-rt-identity.ps1.
#>

Set-StrictMode -Version Latest

$script:RtIdentityConfigPath = Join-Path $PSScriptRoot "rt-identity.json"
$script:RtUtf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Get-RtIdentitySetting {
    <#
    .SYNOPSIS
        Reads one setting of rt-identity.json.
    .PARAMETER Key
        Name of the setting object (its `value` is returned).
    .OUTPUTS
        The value of the setting.
    .DESCRIPTION
        Throws naming the key and the file when the file or the key is missing.
    #>
    param([Parameter(Mandatory)][string]$Key)
    $file = $script:RtIdentityConfigPath
    if (-not (Test-Path -LiteralPath $file)) { throw "rt-identity: settings file missing: $file" }
    $cfg = [System.IO.File]::ReadAllText($file) | ConvertFrom-Json
    if (-not ($cfg.PSObject.Properties.Name -contains $Key)) {
        throw "rt-identity: key '$Key' missing in $file"
    }
    return $cfg.$Key.value
}

function Invoke-RtIdentityGit {
    <#
    .SYNOPSIS
        Runs git in a folder, bounded by the configured timeout.
    .PARAMETER WorkDir
        Folder to run in.
    .PARAMETER GitArgs
        Arguments of git, one string each.
    .OUTPUTS
        string. Trimmed standard output.
    .DESCRIPTION
        Throws naming the command when the timeout is exceeded or git exits non-zero (R10).
    #>
    param([Parameter(Mandatory)][string]$WorkDir, [Parameter(Mandatory)][string[]]$GitArgs)
    $timeoutMs = [int](Get-RtIdentitySetting -Key "git_timeout_s") * 1000
    $quoted = $GitArgs | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "git"
    $psi.Arguments = ($quoted -join " ")
    $psi.WorkingDirectory = $WorkDir
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $label = "git " + ($GitArgs -join " ")
    $proc = [System.Diagnostics.Process]::Start($psi)
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    if (-not $proc.WaitForExit($timeoutMs)) {
        try { $proc.Kill() } catch { }
        throw "rt-identity: '$label' exceeded $($timeoutMs / 1000) s in $WorkDir"
    }
    $proc.WaitForExit()
    $stdout = $outTask.Result
    if ($proc.ExitCode -ne 0) {
        throw "rt-identity: '$label' failed in ${WorkDir}: $($errTask.Result.Trim())"
    }
    return $stdout.Trim()
}

function Test-RtOrcid {
    <#
    .SYNOPSIS
        Whether a string is an ORCID iD with a correct ISO 7064 11,2 check digit.
    .PARAMETER Value
        Bare iD (0000-0000-0000-0000) or its https://orcid.org/ form.
    .OUTPUTS
        bool.
    #>
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return $false }
    $v = $Value.Trim()
    if ($v.StartsWith("https://orcid.org/", [System.StringComparison]::OrdinalIgnoreCase)) {
        $v = $v.Substring("https://orcid.org/".Length)
    }
    $v = $v.ToUpperInvariant()
    if ($v -notmatch '^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$') { return $false }
    $digits = $v.Replace("-", "")
    $total = 0
    for ($i = 0; $i -lt 15; $i++) {
        $total = ($total + [int][string]$digits[$i]) * 2
    }
    $check = (12 - ($total % 11)) % 11
    $expected = if ($check -eq 10) { "X" } else { [string]$check }
    return ([string]$digits[15] -eq $expected)
}

function Test-RtResearchGateUrl {
    <#
    .SYNOPSIS
        Whether a string is an https ResearchGate profile URL.
    .PARAMETER Value
        The URL to check.
    .OUTPUTS
        bool. Offline format check only, nothing is fetched.
    #>
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) { return $false }
    try { $uri = [Uri]$Value.Trim() } catch { return $false }
    if (-not $uri.IsAbsoluteUri) { return $false }
    if ($uri.Scheme -ne "https") { return $false }
    if ($uri.Host -ne "researchgate.net" -and $uri.Host -ne "www.researchgate.net") { return $false }
    return ($uri.AbsolutePath -match '^/profile/[A-Za-z0-9_-]+/?$')
}

function Get-RtMainCloneRoot {
    <#
    .SYNOPSIS
        Absolute path of the main checkout of the repository that holds a folder.
    .PARAMETER RepoRoot
        Any folder of the repository or of one of its linked checkouts.
    .OUTPUTS
        string. The parent of the common git folder.
    #>
    param([Parameter(Mandatory)][string]$RepoRoot)
    $common = Invoke-RtIdentityGit -WorkDir $RepoRoot -GitArgs @("rev-parse", "--git-common-dir")
    $common = $common -replace '/', '\'
    if (-not [System.IO.Path]::IsPathRooted($common)) { $common = Join-Path $RepoRoot $common }
    $full = [System.IO.Path]::GetFullPath($common).TrimEnd('\')
    return (Split-Path $full -Parent)
}

function Get-RtAttestationRecordPath {
    <#
    .SYNOPSIS
        Path of the attestation record, the same file from every checkout.
    .PARAMETER RepoRoot
        Any folder of the repository or of one of its linked checkouts.
    .OUTPUTS
        string. <main clone>\.claude\local-attestation.json.
    #>
    param([Parameter(Mandatory)][string]$RepoRoot)
    return (Join-Path (Join-Path (Get-RtMainCloneRoot -RepoRoot $RepoRoot) ".claude") "local-attestation.json")
}

function Read-RtAttestationRecord {
    <#
    .SYNOPSIS
        Reads the attestation record.
    .PARAMETER Path
        Record file.
    .OUTPUTS
        pscustomobject, or $null when the file is absent.
    .DESCRIPTION
        Throws naming the path when the content is not JSON (R8).
    #>
    param([Parameter(Mandatory)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $text = [System.IO.File]::ReadAllText($Path)
    try {
        $rec = $text | ConvertFrom-Json
    } catch {
        throw "rt-identity: attestation record is not valid JSON: $Path"
    }
    if ($null -eq $rec) { throw "rt-identity: attestation record is empty: $Path" }
    return $rec
}

function Write-RtAttestationRecord {
    <#
    .SYNOPSIS
        Writes the attestation record.
    .PARAMETER Path
        Record file. Its folder is created when absent.
    .PARAMETER Fields
        Hashtable of the fields to keep (licence_id, basis, submits_pull_requests, profile).
    .PARAMETER Now
        Acceptance time text, injected by the caller (R19). No clock is read here.
    .OUTPUTS
        None. Writes the file.
    #>
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][hashtable]$Fields,
        [Parameter(Mandatory)][string]$Now
    )
    $dir = Split-Path $Path -Parent
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $rec = [ordered]@{
        schema      = [int](Get-RtIdentitySetting -Key "record_schema")
        accepted_at = $Now
    }
    foreach ($k in ($Fields.Keys | Sort-Object)) { $rec[$k] = $Fields[$k] }
    $json = ($rec | ConvertTo-Json -Depth 5) + "`n"
    [System.IO.File]::WriteAllText($Path, $json, $script:RtUtf8NoBom)
}

function Get-RtLicenceId {
    <#
    .SYNOPSIS
        Reads the SPDX identifier of the repository licence.
    .PARAMETER RepoRoot
        Repository root that holds the file LICENSE.
    .OUTPUTS
        string. The identifier of the first SPDX-License-Identifier line.
    .DESCRIPTION
        Throws naming the file when it is absent or has no such line (R8).
    #>
    param([Parameter(Mandatory)][string]$RepoRoot)
    $file = Join-Path $RepoRoot "LICENSE"
    if (-not (Test-Path -LiteralPath $file)) { throw "rt-identity: LICENSE not found: $file" }
    foreach ($line in ([System.IO.File]::ReadAllText($file) -split "\r?\n")) {
        if ($line -match '^\s*SPDX-License-Identifier:\s*(\S+)\s*$') { return $Matches[1] }
    }
    throw "rt-identity: no SPDX-License-Identifier line in $file"
}

function ConvertFrom-RtYamlScalar {
    <#
    .SYNOPSIS
        Reads the scalar text that follows `key:` on one profile line.
    .PARAMETER Text
        Text after the colon.
    .OUTPUTS
        string. Quotes removed, trailing comment of an unquoted value dropped.
    #>
    param([string]$Text)
    $t = $Text.Trim()
    if ($t.Length -eq 0) { return "" }
    if ($t[0] -eq '"') {
        $sb = New-Object System.Text.StringBuilder
        $i = 1
        while ($i -lt $t.Length) {
            $c = $t[$i]
            if ($c -eq '\' -and ($i + 1) -lt $t.Length) { [void]$sb.Append($t[$i + 1]); $i += 2; continue }
            if ($c -eq '"') { break }
            [void]$sb.Append($c); $i++
        }
        return $sb.ToString()
    }
    if ($t[0] -eq "'") {
        $sb = New-Object System.Text.StringBuilder
        $i = 1
        while ($i -lt $t.Length) {
            $c = $t[$i]
            if ($c -eq "'") {
                if (($i + 1) -lt $t.Length -and $t[$i + 1] -eq "'") { [void]$sb.Append("'"); $i += 2; continue }
                break
            }
            [void]$sb.Append($c); $i++
        }
        return $sb.ToString()
    }
    return (($t -replace '\s+#.*$', '')).Trim()
}

function Get-RtIndent {
    <#
    .SYNOPSIS
        Number of leading spaces of a line.
    .PARAMETER Line
        The line.
    .OUTPUTS
        int.
    #>
    param([string]$Line)
    return ($Line.Length - $Line.TrimStart(" ").Length)
}

function Get-RtProfileAuthor {
    <#
    .SYNOPSIS
        Reads the author block of a profile file.
    .PARAMETER ProfilePath
        Profile YAML file.
    .OUTPUTS
        pscustomobject with name, email, institution, department, orcid, researchgate.
        An absent or empty key gives an empty string.
    .DESCRIPTION
        Line parsing only, no YAML module. Keys of nested blocks (letter) are ignored.
        Throws when the file is absent.
    #>
    param([Parameter(Mandatory)][string]$ProfilePath)
    if (-not (Test-Path -LiteralPath $ProfilePath)) { throw "rt-identity: profile not found: $ProfilePath" }
    $keys = @("name", "email", "institution", "department", "orcid", "researchgate")
    $values = [ordered]@{}
    foreach ($k in $keys) { $values[$k] = "" }
    $lines = [System.IO.File]::ReadAllText($ProfilePath) -split "\r?\n"
    $inBlock = $false
    $childIndent = -1
    foreach ($line in $lines) {
        if (-not $inBlock) {
            if ($line -match '^author:\s*(#.*)?$') { $inBlock = $true }
            continue
        }
        if ($line.Trim().Length -eq 0 -or $line.TrimStart().StartsWith("#")) { continue }
        $indent = Get-RtIndent $line
        if ($indent -eq 0) { break }
        if ($childIndent -lt 0) { $childIndent = $indent }
        if ($indent -ne $childIndent) { continue }
        if ($line.Trim() -match '^([A-Za-z_][A-Za-z0-9_]*):(.*)$') {
            $key = $Matches[1]
            if ($keys -contains $key) { $values[$key] = ConvertFrom-RtYamlScalar $Matches[2] }
        }
    }
    return [pscustomobject]$values
}

function ConvertTo-RtYamlQuoted {
    <#
    .SYNOPSIS
        Writes a string as a double-quoted YAML scalar.
    .PARAMETER Value
        The text.
    .OUTPUTS
        string. Backslash and double quote are escaped.
    #>
    param([string]$Value)
    return '"' + (($Value -replace '\\', '\\') -replace '"', '\"') + '"'
}

function Remove-RtYamlBlock {
    <#
    .SYNOPSIS
        Drops one key block, with the comment lines directly above it, from profile lines.
    .PARAMETER Lines
        All lines of the profile.
    .PARAMETER KeyPattern
        Regex that matches the key line (for example '^\s*letter:').
    .OUTPUTS
        string[]. The lines without the block. Lines are unchanged when the key is absent.
    .DESCRIPTION
        The block is the key line and every following line that is blank-then-deeper,
        or indented deeper than the key. A comment at the key's own indent ends it.
    #>
    param([string[]]$Lines, [string]$KeyPattern)
    $start = -1
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -match $KeyPattern) { $start = $i; break }
    }
    if ($start -lt 0) { return $Lines }
    $keyIndent = Get-RtIndent $Lines[$start]
    $end = $start
    for ($j = $start + 1; $j -lt $Lines.Count; $j++) {
        $l = $Lines[$j]
        if ($l.Trim().Length -eq 0) { continue }
        if ((Get-RtIndent $l) -gt $keyIndent) { $end = $j; continue }
        break
    }
    $from = $start
    while ($from -gt 0 -and $Lines[$from - 1].TrimStart().StartsWith("#")) { $from-- }
    $kept = New-Object System.Collections.Generic.List[string]
    for ($k = 0; $k -lt $Lines.Count; $k++) {
        if ($k -ge $from -and $k -le $end) { continue }
        $kept.Add($Lines[$k])
    }
    return $kept.ToArray()
}

function Test-RtSlugFormat {
    <#
    .SYNOPSIS
        Whether a string has the shape of a profile name.
    .PARAMETER Slug
        Candidate name.
    .OUTPUTS
        bool. Lowercase letters, digits and hyphens, with a length inside the configured bounds.
    #>
    param([string]$Slug)
    $min = [int](Get-RtIdentitySetting -Key "slug_min_length")
    $max = [int](Get-RtIdentitySetting -Key "slug_max_length")
    return ($Slug -match '^[a-z0-9-]+$' -and $Slug.Length -ge $min -and $Slug.Length -le $max)
}

function Test-RtProfileSlug {
    <#
    .SYNOPSIS
        Whether a name can be given to a new profile.
    .PARAMETER RepoRoot
        Repository root that holds the folder profiles.
    .PARAMETER Slug
        Candidate name.
    .OUTPUTS
        bool. True when the shape is valid and no profile file of that name exists.
    #>
    param([Parameter(Mandatory)][string]$RepoRoot, [string]$Slug)
    if (-not (Test-RtSlugFormat -Slug $Slug)) { return $false }
    return (-not (Test-Path -LiteralPath (Join-Path (Join-Path $RepoRoot "profiles") ($Slug + ".yaml"))))
}

function New-RtProfileFile {
    <#
    .SYNOPSIS
        Creates a new profile from an existing one, with its own author.
    .PARAMETER RepoRoot
        Repository root that holds the folder profiles.
    .PARAMETER BaseProfile
        Name of the profile whose domain content is copied.
    .PARAMETER Slug
        Name of the new profile: lowercase letters, digits and hyphens, bounded length.
    .PARAMETER Author
        Hashtable with name, email, institution, department, orcid, researchgate.
    .PARAMETER CommentLines
        Lines written as comments at the top of the new file.
    .OUTPUTS
        string. Path of the created file.
    .DESCRIPTION
        Replaces the top-level name and the six author values, drops the letter block, the
        top-level cv block and the licence header of the base profile, keeps every other line
        and the newline style.
        Throws, writing nothing, on a bad slug, an existing file or a missing base.
    #>
    param(
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][string]$BaseProfile,
        [Parameter(Mandatory)][string]$Slug,
        [Parameter(Mandatory)][hashtable]$Author,
        [string[]]$CommentLines = @()
    )
    $min = [int](Get-RtIdentitySetting -Key "slug_min_length")
    $max = [int](Get-RtIdentitySetting -Key "slug_max_length")
    if (-not (Test-RtSlugFormat -Slug $Slug)) {
        throw "rt-identity: profile name '$Slug' refused: lowercase letters, digits and hyphens, $min to $max characters"
    }
    $dir = Join-Path $RepoRoot "profiles"
    $basePath = Join-Path $dir ($BaseProfile + ".yaml")
    if ($BaseProfile -notmatch '^[A-Za-z0-9_-]+$' -or -not (Test-Path -LiteralPath $basePath)) {
        throw "rt-identity: base profile not found: $basePath"
    }
    $target = Join-Path $dir ($Slug + ".yaml")
    if (Test-Path -LiteralPath $target) { throw "rt-identity: profile already exists: $target" }

    $text = [System.IO.File]::ReadAllText($basePath)
    $nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    [string[]]$lines = $text -split "\r?\n"
    # The base profile carries the licence header of ITS author and creation date (R40): a new profile
    # must not inherit it, the header tool writes the new one (license_header.py --apply --path).
    $skip = 0
    while ($skip -lt $lines.Count -and $lines[$skip] -match '^#\s*(SPDX-[A-Za-z-]+:|Created:)') { $skip++ }
    if ($skip -gt 0) {
        if ($skip -lt $lines.Count -and $lines[$skip].Trim().Length -eq 0) { $skip++ }
        $lines = @($lines | Select-Object -Skip $skip)
    }
    $lines = Remove-RtYamlBlock -Lines $lines -KeyPattern '^\s+letter:\s*(#.*)?$'
    $lines = Remove-RtYamlBlock -Lines $lines -KeyPattern '^cv:\s*(#.*)?$'

    $out = New-Object System.Collections.Generic.List[string]
    $inAuthor = $false
    $childIndent = -1
    $seen = @{}
    foreach ($line in $lines) {
        if ($line -match '^name:') { $out.Add("name: $Slug"); continue }
        if ($line -match '^author:\s*(#.*)?$') { $inAuthor = $true; $out.Add($line); continue }
        if ($inAuthor -and $line.Trim().Length -gt 0 -and -not $line.TrimStart().StartsWith("#")) {
            $indent = Get-RtIndent $line
            if ($indent -eq 0) {
                $inAuthor = $false
            } else {
                if ($childIndent -lt 0) { $childIndent = $indent }
                if ($indent -eq $childIndent -and $line.Trim() -match '^([A-Za-z_][A-Za-z0-9_]*):') {
                    $key = $Matches[1]
                    if ($Author.ContainsKey($key)) {
                        $out.Add((" " * $indent) + "${key}: " + (ConvertTo-RtYamlQuoted ([string]$Author[$key])))
                        $seen[$key] = $true
                        continue
                    }
                }
            }
        }
        $out.Add($line)
    }
    # Any author key the base did not carry is added right after the author line.
    $missing = @($Author.Keys | Where-Object { -not $seen.ContainsKey($_) } | Sort-Object)
    if ($missing.Count -gt 0) {
        $idx = $out.IndexOf(($out | Where-Object { $_ -match '^author:\s*(#.*)?$' } | Select-Object -First 1))
        if ($idx -ge 0) {
            $ins = New-Object System.Collections.Generic.List[string]
            foreach ($key in $missing) { $ins.Add("  ${key}: " + (ConvertTo-RtYamlQuoted ([string]$Author[$key]))) }
            $out.InsertRange($idx + 1, $ins)
        }
    }
    $head = New-Object System.Collections.Generic.List[string]
    foreach ($c in $CommentLines) { $head.Add("# $c") }
    $out.InsertRange(0, $head)
    [System.IO.File]::WriteAllText($target, ($out.ToArray() -join $nl), $script:RtUtf8NoBom)
    return $target
}
