#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

<#
.SYNOPSIS
    Install attestation: the declaration of noncommercial use, the basis of that use, the
    pull-request answer, the author profile and the machine-local record.

.DESCRIPTION
    One helper called first by setup.ps1 and install.ps1, silent when a valid record
    exists. Prompts and output are injected (-Ask, -Out) so a verifier drives the whole
    flow with no console. No clock is read here: the installer passes -Now (R19).
    Strings and max_attempts live in scripts\lib\rt-attestation.json of the repository
    root (R0, R6), English by default and French on request. Every refusal returns exit
    code 2 and writes neither a profile file nor a record (R12). Dot-source it; it
    defines functions and runs nothing.

.NOTES
    Pipeline stage: first step of the installers. Tested by
    scripts\test\verify-rt-attestation.ps1. Identity primitives: rt-identity.ps1.
#>

Set-StrictMode -Version Latest

. (Join-Path $PSScriptRoot "rt-identity.ps1")

function Get-RtAttestationText {
    <#
    .SYNOPSIS
        Loads the strings of one language and the retry limit.
    .PARAMETER RepoRoot
        Repository root that holds scripts\lib\rt-attestation.json.
    .PARAMETER Language
        Language code, a key of the `languages` object of the data file.
    .OUTPUTS
        hashtable. Every string of that language plus the integer key MaxAttempts.
    .DESCRIPTION
        Throws naming the key and the file when the file, the language, max_attempts or a
        string is absent or empty (R3, R8).
    #>
    param([Parameter(Mandatory)][string]$RepoRoot, [Parameter(Mandatory)][string]$Language)
    $file = Join-Path $RepoRoot "scripts\lib\rt-attestation.json"
    if (-not (Test-Path -LiteralPath $file)) { throw "rt-attestation: strings file missing: $file" }
    $cfg = [System.IO.File]::ReadAllText($file) | ConvertFrom-Json
    if (-not ($cfg.PSObject.Properties.Name -contains "max_attempts")) { throw "rt-attestation: key 'max_attempts' missing in $file" }
    if (-not ($cfg.PSObject.Properties.Name -contains "languages")) { throw "rt-attestation: key 'languages' missing in $file" }
    if (-not ($cfg.languages.PSObject.Properties.Name -contains $Language)) {
        throw "rt-attestation: language '$Language' missing in $file"
    }
    $lang = $cfg.languages.$Language
    $required = @("declaration", "declaration_question", "basis_prompt", "company_stop", "declined_stop", "pr_prompt",
        "profile_prompt", "is_this_you", "new_profile_intro", "base_prompt", "name_prompt", "email_prompt",
        "institution_prompt", "department_prompt", "slug_prompt", "identifier_prompt", "no_identifier_stop",
        "malformed_retry", "retry_exhausted", "notice", "contact_line", "done_line", "profile_author_line",
        "profile_incomplete", "profile_list_line", "preview_line")
    $text = @{}
    foreach ($key in $required) {
        if (-not ($lang.PSObject.Properties.Name -contains $key) -or [string]::IsNullOrWhiteSpace([string]$lang.$key)) {
            throw "rt-attestation: key '$key' missing or empty for language '$Language' in $file"
        }
        $text[$key] = [string]$lang.$key
    }
    $text["MaxAttempts"] = [int]$cfg.max_attempts.value
    return $text
}

function Get-RtContactAddress {
    <#
    .SYNOPSIS
        Reads the licensing contact from the README.
    .PARAMETER RepoRoot
        Repository root that holds README.md.
    .OUTPUTS
        string. The first e-mail address that follows the word Contact inside the section
        titled License.
    .DESCRIPTION
        Throws naming the file when the section or the address is absent (R8).
    #>
    param([Parameter(Mandatory)][string]$RepoRoot)
    $file = Join-Path $RepoRoot "README.md"
    if (-not (Test-Path -LiteralPath $file)) { throw "rt-attestation: README.md not found: $file" }
    $inSection = $false
    $section = New-Object System.Text.StringBuilder
    foreach ($line in ([System.IO.File]::ReadAllText($file) -split "\r?\n")) {
        if ($line -match '^#{1,6}\s+(.*?)\s*$') {
            if ($inSection) { break }
            if ($Matches[1] -eq "License") { $inSection = $true }
            continue
        }
        if ($inSection) { [void]$section.AppendLine($line) }
    }
    $pattern = 'Contact\b[^@]*?([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})'
    $m = [regex]::Match($section.ToString(), $pattern, [System.Text.RegularExpressions.RegexOptions]::Singleline)
    if (-not $m.Success) { throw "rt-attestation: no contact address after 'Contact' in the License section of $file" }
    return $m.Groups[1].Value
}

function Test-RtAnswerYes {
    <#
    .SYNOPSIS
        Whether an answer means yes.
    .PARAMETER Answer
        Text typed by the person.
    .OUTPUTS
        bool. True for a whole answer y, yes, o or oui (any letter case, a trailing dot or bang),
        never for a sentence that merely starts with one of them.
    #>
    param([string]$Answer)
    return ($Answer -match '^\s*(y|yes|o|oui)\s*[.!]?\s*$')
}

function Test-RtAnswerNo {
    <#
    .SYNOPSIS
        Whether an answer means no.
    .PARAMETER Answer
        Text typed by the person.
    .OUTPUTS
        bool. True for a whole answer n, no or non, with the same tolerance as Test-RtAnswerYes.
    #>
    param([string]$Answer)
    return ($Answer -match '^\s*(n|no|non)\s*[.!]?\s*$')
}

function New-RtAttestationResult {
    <#
    .SYNOPSIS
        Builds the result object of Invoke-RtAttestation.
    .PARAMETER Accepted
        Whether the attestation is accepted.
    .PARAMETER ExitCode
        0 success, 2 refusal by design, 1 other failure (R12).
    .PARAMETER ProfileName
        Chosen profile name, empty when none.
    .PARAMETER Reason
        Text that names the cause of a refusal, empty on success.
    .OUTPUTS
        pscustomobject with Accepted, ExitCode, ProfileName, Reason.
    #>
    param([bool]$Accepted, [int]$ExitCode, [string]$ProfileName = "", [string]$Reason = "")
    return [pscustomobject]@{ Accepted = $Accepted; ExitCode = $ExitCode; ProfileName = $ProfileName; Reason = $Reason }
}

function Get-RtAttestationProfileNames {
    <#
    .SYNOPSIS
        Lists the profile names of the repository.
    .PARAMETER RepoRoot
        Repository root that holds the folder profiles.
    .OUTPUTS
        string[]. File names without extension, the template left out.
    #>
    param([Parameter(Mandatory)][string]$RepoRoot)
    $dir = Join-Path $RepoRoot "profiles"
    if (-not (Test-Path -LiteralPath $dir)) { return @() }
    return @(Get-ChildItem -LiteralPath $dir -Filter "*.yaml" -File |
        ForEach-Object { [System.IO.Path]::GetFileNameWithoutExtension($_.Name) } |
        Where-Object { $_ -ne "_template" } | Sort-Object)
}

function Get-RtProfileMissingKey {
    <#
    .SYNOPSIS
        Names what a profile lacks to be complete.
    .PARAMETER Author
        Result of Get-RtProfileAuthor.
    .OUTPUTS
        string. Empty when the profile is complete, else the missing key (author.name, or
        author.orcid or author.researchgate).
    #>
    param([Parameter(Mandatory)]$Author)
    if ([string]::IsNullOrWhiteSpace($Author.name)) { return "author.name" }
    if ([string]::IsNullOrWhiteSpace($Author.orcid) -and [string]::IsNullOrWhiteSpace($Author.researchgate)) {
        return "author.orcid or author.researchgate"
    }
    return ""
}

function ConvertTo-RtSlug {
    <#
    .SYNOPSIS
        Turns a person's name into a default profile name.
    .PARAMETER Name
        Full name.
    .OUTPUTS
        string. Lowercase ASCII letters and digits, words joined by one hyphen.
    #>
    param([string]$Name)
    $folded = $Name.Normalize([System.Text.NormalizationForm]::FormD)
    $sb = New-Object System.Text.StringBuilder
    foreach ($c in $folded.ToCharArray()) {
        if ([System.Globalization.CharUnicodeInfo]::GetUnicodeCategory($c) -ne [System.Globalization.UnicodeCategory]::NonSpacingMark) { [void]$sb.Append($c) }
    }
    return (($sb.ToString().ToLowerInvariant() -replace '[^a-z0-9]+', '-').Trim('-'))
}

function Invoke-RtAttestation {
    <#
    .SYNOPSIS
        Runs the install attestation.
    .PARAMETER RepoRoot
        Repository root (or a linked checkout of it).
    .PARAMETER Interactive
        True when a person can answer. False never asks and never creates a profile.
    .PARAMETER AcceptNoncommercialUse
        Switch: the declaration is made without being asked.
    .PARAMETER Basis
        personal, institution or company. Company is refused.
    .PARAMETER SubmitsPullRequests
        yes or no.
    .PARAMETER Profile
        Name of an existing profile.
    .PARAMETER Language
        en (default) or fr.
    .PARAMETER Ask
        Script block that receives a prompt text and returns the answer.
    .PARAMETER Out
        Script block that receives one output line.
    .PARAMETER Now
        Acceptance time text, injected by the caller (R19).
    .PARAMETER Preview
        Report only, ask nothing and write nothing.
    .PARAMETER RecordPath
        Record file to read and write. Empty means the record of the main clone, found
        through git. A caller that runs in a copy with no git folder passes the real one.
    .OUTPUTS
        pscustomobject with Accepted (bool), ExitCode (int), ProfileName (string) and
        Reason (string). 0 accepted, 2 refusal by design, 1 any other failure. A refusal
        never writes a profile file or a record.
    .DESCRIPTION
        Throws naming -Now when it is empty and the run is neither a preview nor covered by
        a valid record.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][bool]$Interactive,
        [switch]$AcceptNoncommercialUse,
        [string]$Basis = "",
        [string]$SubmitsPullRequests = "",
        [string]$Profile = "",
        [string]$Language = "en",
        [scriptblock]$Ask = { param($prompt) Read-Host $prompt },
        [scriptblock]$Out = { param($line) Write-Host $line },
        [string]$Now = "",
        [switch]$Preview,
        [string]$RecordPath = ""
    )
    try {
        $text = Get-RtAttestationText -RepoRoot $RepoRoot -Language $Language
        $contact = Get-RtContactAddress -RepoRoot $RepoRoot
        $licenceId = Get-RtLicenceId -RepoRoot $RepoRoot
        $recordPath = if ($RecordPath -ne "") { $RecordPath } else { Get-RtAttestationRecordPath -RepoRoot $RepoRoot }
        $record = Read-RtAttestationRecord -Path $recordPath
        if ($null -ne $record -and $record.licence_id -eq $licenceId) {
            $recorded = [string]$record.profile
            $recordedFile = Join-Path (Join-Path $RepoRoot "profiles") ($recorded + ".yaml")
            if ($recorded -match '^[A-Za-z0-9_-]+$' -and (Test-Path -LiteralPath $recordedFile)) {
                if ((Get-RtProfileMissingKey -Author (Get-RtProfileAuthor -ProfilePath $recordedFile)) -eq "") {
                    return (New-RtAttestationResult -Accepted $true -ExitCode 0 -ProfileName $recorded)
                }
            }
        }
    } catch {
        return (New-RtAttestationResult -Accepted $false -ExitCode 1 -Reason $_.Exception.Message)
    }
    if ($Preview) {
        & $Out $text["preview_line"]
        return (New-RtAttestationResult -Accepted $false -ExitCode 0 -Reason "preview")
    }
    if ([string]::IsNullOrWhiteSpace($Now)) { throw "rt-attestation: -Now is required (the acceptance time is injected, R19)" }

    try {
        return (Invoke-RtAttestationFlow -RepoRoot $RepoRoot -Interactive $Interactive -Text $text -Contact $contact `
            -LicenceId $licenceId -RecordPath $recordPath -AcceptNoncommercialUse:$AcceptNoncommercialUse `
            -Basis $Basis -SubmitsPullRequests $SubmitsPullRequests -Profile $Profile -Ask $Ask -Out $Out -Now $Now)
    } catch {
        & $Out $_.Exception.Message
        return (New-RtAttestationResult -Accepted $false -ExitCode 1 -Reason $_.Exception.Message)
    }
}

function Invoke-RtAttestationFlow {
    <#
    .SYNOPSIS
        The questions and the writes of the attestation, once no valid record covers the run.
    .PARAMETER RepoRoot
        Repository root.
    .PARAMETER Interactive
        True when a person can answer.
    .PARAMETER Text
        Strings from Get-RtAttestationText.
    .PARAMETER Contact
        Licensing contact address.
    .PARAMETER LicenceId
        Identifier read from LICENSE.
    .PARAMETER RecordPath
        Where the record is written.
    .PARAMETER AcceptNoncommercialUse
        Declaration given as a switch.
    .PARAMETER Basis
        Basis given as a switch, or empty.
    .PARAMETER SubmitsPullRequests
        yes or no given as a switch, or empty.
    .PARAMETER Profile
        Profile name given as a switch, or empty.
    .PARAMETER Ask
        Prompt block.
    .PARAMETER Out
        Output block.
    .PARAMETER Now
        Acceptance time text.
    .OUTPUTS
        pscustomobject, as Invoke-RtAttestation.
    #>
    param(
        [string]$RepoRoot, [bool]$Interactive, [hashtable]$Text, [string]$Contact, [string]$LicenceId, [string]$RecordPath,
        [switch]$AcceptNoncommercialUse, [string]$Basis, [string]$SubmitsPullRequests, [string]$Profile,
        [scriptblock]$Ask, [scriptblock]$Out, [string]$Now
    )
    $maxAttempts = [int]$Text["MaxAttempts"]
    $refuse = {
        param([string]$Reason, [string]$Message)
        & $Out $Message
        & $Out ($Text["contact_line"] + $Contact)
        return (New-RtAttestationResult -Accepted $false -ExitCode 2 -Reason $Reason)
    }

    # Declaration.
    if (-not $AcceptNoncommercialUse) {
        if (-not $Interactive) {
            return (& $refuse "-AcceptNoncommercialUse is required in a non-interactive run" "-AcceptNoncommercialUse is required in a non-interactive run")
        }
        & $Out $Text["declaration"]
        if (-not (Test-RtAnswerYes (& $Ask $Text["declaration_question"]))) {
            return (& $refuse "the declaration of noncommercial use was not accepted" $Text["declined_stop"])
        }
    }

    # Basis of use.
    $basisValue = $Basis.Trim().ToLowerInvariant()
    $validBasis = @("personal", "institution", "company")
    if ($basisValue -eq "") {
        if (-not $Interactive) { return (& $refuse "-Basis is required in a non-interactive run" "-Basis is required in a non-interactive run") }
        for ($i = 0; $i -lt $maxAttempts -and $basisValue -eq ""; $i++) {
            $candidate = ([string](& $Ask $Text["basis_prompt"])).Trim().ToLowerInvariant()
            if ($validBasis -contains $candidate) { $basisValue = $candidate } else { & $Out $Text["malformed_retry"] }
        }
        if ($basisValue -eq "") { return (& $refuse "-Basis: no valid answer" $Text["retry_exhausted"]) }
    } elseif ($validBasis -notcontains $basisValue) {
        return (& $refuse "-Basis must be personal, institution or company" "-Basis must be personal, institution or company")
    }
    if ($basisValue -eq "company") { return (& $refuse "-Basis company is not covered by the licence" $Text["company_stop"]) }

    # Pull-request answer.
    $submits = $null
    $prValue = $SubmitsPullRequests.Trim()
    if ($prValue -ne "") {
        if (Test-RtAnswerYes $prValue) { $submits = $true } elseif (Test-RtAnswerNo $prValue) { $submits = $false }
        else { return (& $refuse "-SubmitsPullRequests must be yes or no" "-SubmitsPullRequests must be yes or no") }
    } elseif (-not $Interactive) {
        return (& $refuse "-SubmitsPullRequests is required in a non-interactive run" "-SubmitsPullRequests is required in a non-interactive run")
    } else {
        for ($i = 0; $i -lt $maxAttempts -and $null -eq $submits; $i++) {
            $candidate = [string](& $Ask $Text["pr_prompt"])
            if (Test-RtAnswerYes $candidate) { $submits = $true }
            elseif (Test-RtAnswerNo $candidate) { $submits = $false }
            else { & $Out $Text["malformed_retry"] }
        }
        if ($null -eq $submits) { return (& $refuse "-SubmitsPullRequests: no valid answer" $Text["retry_exhausted"]) }
    }

    # Profile choice.
    $profileName = ""
    $chosen = $Profile.Trim()
    if ($chosen -eq "" -and -not $Interactive) {
        return (& $refuse "-Profile is required in a non-interactive run" "-Profile is required in a non-interactive run")
    }
    if ($chosen -eq "") {
        & $Out ($Text["profile_list_line"] -f ((Get-RtAttestationProfileNames -RepoRoot $RepoRoot) -join ", "))
        $chosen = ([string](& $Ask $Text["profile_prompt"])).Trim()
    }
    $names = Get-RtAttestationProfileNames -RepoRoot $RepoRoot
    $attempt = 1
    while ($chosen -ne "" -and ($names -notcontains $chosen)) {
        if (-not $Interactive -or $Profile.Trim() -ne "" -or $attempt -ge $maxAttempts) {
            $why = "-Profile '$chosen' is not a profile of this repository"
            return (& $refuse $why $why)
        }
        & $Out $Text["malformed_retry"]
        $chosen = ([string](& $Ask $Text["profile_prompt"])).Trim()
        $attempt++
    }
    if ($chosen -ne "") {
        $author = Get-RtProfileAuthor -ProfilePath (Join-Path (Join-Path $RepoRoot "profiles") ($chosen + ".yaml"))
        $missing = Get-RtProfileMissingKey -Author $author
        if ($missing -ne "") {
            if (-not $Interactive) {
                $why = "profile '$chosen' lacks $missing"
                return (& $refuse $why $why)
            }
            & $Out $Text["profile_incomplete"]
        } elseif (-not $Interactive) {
            $profileName = $chosen
        } else {
            & $Out ($Text["profile_author_line"] -f $chosen, $author.name, $author.email)
            if (Test-RtAnswerYes (& $Ask $Text["is_this_you"])) { $profileName = $chosen }
        }
    }

    # Profile creation (interactive only).
    if ($profileName -eq "") {
        & $Out $Text["new_profile_intro"]
        $base = ""
        for ($i = 0; $i -lt $maxAttempts -and $base -eq ""; $i++) {
            $candidate = ([string](& $Ask $Text["base_prompt"])).Trim()
            if ($names -contains $candidate) { $base = $candidate } else { & $Out $Text["malformed_retry"] }
        }
        if ($base -eq "") { return (& $refuse "no base profile chosen" $Text["retry_exhausted"]) }
        $fullName = ""
        for ($i = 0; $i -lt $maxAttempts -and $fullName -eq ""; $i++) {
            $fullName = ([string](& $Ask $Text["name_prompt"])).Trim()
            if ($fullName -eq "") { & $Out $Text["malformed_retry"] }
        }
        if ($fullName -eq "") { return (& $refuse "no name given" $Text["retry_exhausted"]) }
        $email = ([string](& $Ask $Text["email_prompt"])).Trim()
        $institution = ([string](& $Ask $Text["institution_prompt"])).Trim()
        $department = ([string](& $Ask $Text["department_prompt"])).Trim()
        $default = ConvertTo-RtSlug -Name $fullName
        $slug = ""
        for ($i = 0; $i -lt $maxAttempts -and $slug -eq ""; $i++) {
            $candidate = ([string](& $Ask ($Text["slug_prompt"] -f $default))).Trim()
            if ($candidate -eq "") { $candidate = $default }
            if (Test-RtProfileSlug -RepoRoot $RepoRoot -Slug $candidate) { $slug = $candidate } else { & $Out $Text["malformed_retry"] }
        }
        if ($slug -eq "") { return (& $refuse "no valid profile name" $Text["retry_exhausted"]) }
        $orcid = ""
        $researchgate = ""
        $found = $false
        for ($i = 0; $i -lt $maxAttempts -and -not $found; $i++) {
            $value = ([string](& $Ask $Text["identifier_prompt"])).Trim()
            if ($value -eq "") { return (& $refuse "no ORCID iD and no ResearchGate link" $Text["no_identifier_stop"]) }
            if (Test-RtOrcid $value) {
                $orcid = ($value -replace '^https://orcid.org/', '').ToUpperInvariant()
                $found = $true
            } elseif (Test-RtResearchGateUrl $value) {
                $researchgate = $value
                $found = $true
            } else { & $Out $Text["malformed_retry"] }
        }
        if (-not $found) { return (& $refuse "no valid ORCID iD or ResearchGate link" $Text["retry_exhausted"]) }
        $newAuthor = @{ name = $fullName; email = $email; institution = $institution; department = $department; orcid = $orcid; researchgate = $researchgate }
        [void](New-RtProfileFile -RepoRoot $RepoRoot -BaseProfile $base -Slug $slug -Author $newAuthor -CommentLines @($Text["notice"]))
        $profileName = $slug
    }

    & $Out $Text["notice"]
    & $Out ($Text["contact_line"] + $Contact)
    Write-RtAttestationRecord -Path $RecordPath -Now $Now -Fields @{
        licence_id = $LicenceId; basis = $basisValue; submits_pull_requests = [bool]$submits; profile = $profileName
    }
    & $Out $Text["done_line"]
    return (New-RtAttestationResult -Accepted $true -ExitCode 0 -ProfileName $profileName)
}
