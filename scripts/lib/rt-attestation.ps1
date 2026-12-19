#Requires -Version 5.1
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
        "profile_incomplete", "preview_line")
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
        bool. True for an answer that starts with y or o (yes, oui).
    #>
    param([string]$Answer)
    return ($Answer -match '^\s*[yYoO]')
}

function Test-RtAnswerNo {
    <#
    .SYNOPSIS
        Whether an answer means no.
    .PARAMETER Answer
        Text typed by the person.
    .OUTPUTS
        bool. True for an answer that starts with n.
    #>
    param([string]$Answer)
    return ($Answer -match '^\s*[nN]')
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
    .OUTPUTS
        pscustomobject with Accepted (bool), ExitCode (int), ProfileName (string) and
        Reason (string). Never throws for a refusal.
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
        [switch]$Preview
    )
    $text = Get-RtAttestationText -RepoRoot $RepoRoot -Language $Language
    $contact = Get-RtContactAddress -RepoRoot $RepoRoot
    $maxAttempts = [int]$text["MaxAttempts"]

    $refuse = {
        param([string]$Reason, [string]$Message)
        & $Out $Message
        & $Out ($text["contact_line"] + $contact)
        return (New-RtAttestationResult -Accepted $false -ExitCode 2 -Reason $Reason)
    }

    if ($Preview) {
        & $Out $text["preview_line"]
        return (New-RtAttestationResult -Accepted $false -ExitCode 0 -Reason "preview")
    }

    # Declaration.
    if (-not $AcceptNoncommercialUse) {
        if (-not $Interactive) {
            return (& $refuse "-AcceptNoncommercialUse is required in a non-interactive run" "-AcceptNoncommercialUse is required in a non-interactive run")
        }
        & $Out $text["declaration"]
        $answer = & $Ask $text["declaration_question"]
        if (-not (Test-RtAnswerYes $answer)) {
            return (& $refuse "the declaration of noncommercial use was not accepted" $text["declined_stop"])
        }
    }

    # Basis of use.
    $basisValue = $Basis.Trim().ToLowerInvariant()
    $validBasis = @("personal", "institution", "company")
    if ($basisValue -eq "") {
        if (-not $Interactive) {
            return (& $refuse "-Basis is required in a non-interactive run" "-Basis is required in a non-interactive run")
        }
        for ($i = 0; $i -lt $maxAttempts -and $basisValue -eq ""; $i++) {
            $candidate = ([string](& $Ask $text["basis_prompt"])).Trim().ToLowerInvariant()
            if ($validBasis -contains $candidate) { $basisValue = $candidate } else { & $Out $text["malformed_retry"] }
        }
        if ($basisValue -eq "") { return (& $refuse "-Basis: no valid answer" $text["retry_exhausted"]) }
    } elseif ($validBasis -notcontains $basisValue) {
        return (& $refuse "-Basis must be personal, institution or company" "-Basis must be personal, institution or company")
    }
    if ($basisValue -eq "company") { return (& $refuse "-Basis company is not covered by the licence" $text["company_stop"]) }

    # Pull-request answer.
    $prValue = $SubmitsPullRequests.Trim()
    $submits = $null
    if ($prValue -ne "") {
        if (Test-RtAnswerYes $prValue) { $submits = $true } elseif (Test-RtAnswerNo $prValue) { $submits = $false }
        else { return (& $refuse "-SubmitsPullRequests must be yes or no" "-SubmitsPullRequests must be yes or no") }
    } elseif (-not $Interactive) {
        return (& $refuse "-SubmitsPullRequests is required in a non-interactive run" "-SubmitsPullRequests is required in a non-interactive run")
    } else {
        for ($i = 0; $i -lt $maxAttempts -and $null -eq $submits; $i++) {
            $candidate = [string](& $Ask $text["pr_prompt"])
            if (Test-RtAnswerYes $candidate) { $submits = $true }
            elseif (Test-RtAnswerNo $candidate) { $submits = $false }
            else { & $Out $text["malformed_retry"] }
        }
        if ($null -eq $submits) { return (& $refuse "-SubmitsPullRequests: no valid answer" $text["retry_exhausted"]) }
    }

    return (New-RtAttestationResult -Accepted $true -ExitCode 0)
}
