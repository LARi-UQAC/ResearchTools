#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

<#
.SYNOPSIS
    Offline check that install.ps1 runs the install attestation before it changes anything and no
    longer falls back silently to a default profile.

.DESCRIPTION
    install.ps1 regenerates every mirror, so the static
    cases read it through the PowerShell parser and never run it. Two behavioural cases run a
    COPY of it inside a throwaway repository whose USERPROFILE points at a throwaway folder,
    so a refusal is proven to happen before any step and nothing outside the scratch is
    touched. Fictitious identities only (R34). Both directions are asserted (R20): the call
    is wired, and a run with no declaration is refused with exit 2 and changes no file.

    Prints PASS or FAIL per case. Exit 0 when all passed, 1 otherwise.

.EXAMPLE
    powershell -NoProfile -File scripts\test\verify-install-attestation.ps1
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$InstallPath = Join-Path $RepoRoot "install.ps1"
$script:Failed = 0
$Scratch = Join-Path $env:TEMP "rt-install-attestation-$PID"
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

function Get-ScriptAst {
    <#
    .SYNOPSIS
        Parses a script file.
    .PARAMETER Path
        Script to parse.
    .OUTPUTS
        ScriptBlockAst. Throws when the file does not parse.
    #>
    param([string]$Path)
    $tokens = $null; $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)
    if ($errors -and $errors.Count -gt 0) { throw "parse error in ${Path}: $($errors[0].Message)" }
    return $ast
}

function Get-LineOf {
    <#
    .SYNOPSIS
        First line number of a text that contains a fragment.
    .PARAMETER Lines
        All lines of the file.
    .PARAMETER Fragment
        Literal text to find.
    .OUTPUTS
        int. 1-based line number, 0 when absent.
    #>
    param([string[]]$Lines, [string]$Fragment)
    for ($i = 0; $i -lt $Lines.Count; $i++) { if ($Lines[$i].Contains($Fragment)) { return ($i + 1) } }
    return 0
}


function New-SandboxRepo {
    <#
    .SYNOPSIS
        Builds a throwaway git repository holding a copy of install.ps1 and the libraries.
    .PARAMETER Leaf
        Folder name under the scratch folder.
    .OUTPUTS
        string. The repository root. Its sibling folder home is the sandbox USERPROFILE.
    #>
    param([string]$Leaf)
    $base = Join-Path $Scratch $Leaf
    $root = Join-Path $base "repo"
    New-Item -ItemType Directory -Path $root, (Join-Path $base "home") -Force | Out-Null
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & git -C $root init -q 2>&1 | Out-Null
    $ErrorActionPreference = $prev
    Copy-Item -LiteralPath $InstallPath -Destination $root
    New-Item -ItemType Directory -Path (Join-Path $root "scripts") -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $RepoRoot "scripts\lib") -Destination (Join-Path $root "scripts\lib") -Recurse
    New-Item -ItemType Directory -Path (Join-Path $root "profiles") -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $root "LICENSE"), "SPDX-License-Identifier: Example-1.0`n", $utf8)
    [IO.File]::WriteAllText((Join-Path $root "README.md"), "# Tool`n`n## License`n`nContact student@example.org to discuss terms.`n", $utf8)
    [IO.File]::WriteAllText((Join-Path $root "profiles\wick.yaml"), "name: wick`nauthor:`n  name: Jane Wick`n  orcid: `"0000-0002-1825-0097`"`n", $utf8)
    return $root
}

function Invoke-SandboxInstall {
    <#
    .SYNOPSIS
        Runs the copied install.ps1 in a child process whose home folders are the sandbox.
    .PARAMETER Root
        Sandbox repository root.
    .PARAMETER ScriptArgs
        Arguments of install.ps1.
    .OUTPUTS
        hashtable with ExitCode and Output.
    #>
    param([string]$Root, [string[]]$ScriptArgs)
    $home2 = Join-Path (Split-Path $Root -Parent) "home"
    $saved = @{}
    foreach ($v in @("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA")) { $saved[$v] = [Environment]::GetEnvironmentVariable($v) }
    try {
        $env:USERPROFILE = $home2; $env:HOME = $home2; $env:APPDATA = Join-Path $home2 "AppData"; $env:LOCALAPPDATA = Join-Path $home2 "Local"
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root "install.ps1") @ScriptArgs 2>&1 | Out-String
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
    } finally {
        foreach ($v in $saved.Keys) { [Environment]::SetEnvironmentVariable($v, $saved[$v]) }
    }
    return @{ ExitCode = $code; Output = $out }
}

$ast = Get-ScriptAst $InstallPath
$lines = [System.IO.File]::ReadAllText($InstallPath) -split "\r?\n"

try {
    Invoke-Case "install.ps1 dot-sources the identity then the attestation library" {
        $id = Get-LineOf $lines 'rt-identity.ps1")'
        $at = Get-LineOf $lines 'rt-attestation.ps1")'
        $root = Get-LineOf $lines '$repoRoot   = $PSScriptRoot'
        Assert-True ($root -gt 0 -and $id -gt $root -and $at -gt $id) "order is repoRoot $root, identity $id, attestation $at"
    }

    Invoke-Case "install.ps1 declares the attestation parameters and keeps -Profile" {
        $params = @{}
        foreach ($p in $ast.ParamBlock.Parameters) { $params[$p.Name.VariablePath.UserPath] = $p }
        foreach ($n in @("AcceptNoncommercialUse", "NonInteractive")) {
            Assert-True ($params.ContainsKey($n) -and $params[$n].StaticType -eq [switch]) "$n is not a switch"
        }
        foreach ($n in @("Basis", "SubmitsPullRequests", "AttestationRecord")) {
            Assert-True ($params.ContainsKey($n) -and $params[$n].StaticType -eq [string] -and $params[$n].DefaultValue.Value -eq "") "$n is not a string defaulting to empty"
        }
        Assert-True ($params.ContainsKey("Language") -and $params["Language"].DefaultValue.Value -eq "en") "Language does not default to en"
        Assert-True ($params.ContainsKey("DomainProfile")) "DomainProfile lost"
        $alias = @($params["DomainProfile"].Attributes | Where-Object { $_.TypeName.Name -eq "Alias" })
        Assert-True ($alias.Count -eq 1 -and $alias[0].PositionalArguments[0].Value -eq "Profile") "alias Profile lost"
    }

    $call = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] -and $n.GetCommandName() -eq "Invoke-RtAttestation" }, $true))

    Invoke-Case "install.ps1 calls Invoke-RtAttestation once, before the policy read and the profile record" {
        Assert-True ($call.Count -eq 1) "expected one call, found $($call.Count)"
        $at = $call[0].Extent.StartLineNumber
        foreach ($anchor in @('$policyPath = Join-Path', '$claudeMdPath = Join-Path')) {
            $line = Get-LineOf $lines $anchor
            Assert-True ($line -gt $at) "the call (line $at) is not before '$anchor' (line $line)"
        }
        $names = @($call[0].CommandElements | Where-Object { $_ -is [System.Management.Automation.Language.CommandParameterAst] } | ForEach-Object { $_.ParameterName })
        foreach ($n in @("RepoRoot", "Interactive", "AcceptNoncommercialUse", "Basis", "SubmitsPullRequests", "Profile", "Language", "Now", "RecordPath")) {
            Assert-True ($names -contains $n) "the call lacks -$n"
        }
        Assert-True ($call[0].Extent.Text -match '\$repoRoot') "the call does not pass repoRoot"
    }

    Invoke-Case "install.ps1 is interactive only when neither -NonInteractive nor redirected input" {
        $joined = $lines -join "`n"
        Assert-True ($joined -match 'Get-Date\)\.ToUniversalTime\(\)') "no UTC time built from Get-Date"
        Assert-True ($joined -match '\$NonInteractive[^\n]*IsInputRedirected|IsInputRedirected[^\n]*\$NonInteractive') "interactive is not derived from -NonInteractive and redirected input"
    }

    Invoke-Case "install.ps1 exits with the result code and adopts the returned profile name" {
        $at = $call[0].Extent.StartLineNumber
        $anchor = Get-LineOf $lines '$policyPath = Join-Path'
        $between = ($lines[($at - 1)..($anchor - 1)]) -join "`n"
        Assert-True ($between -match 'exit\s+\$\w+\.ExitCode') "no exit with the ExitCode of the result"
        Assert-True ($between -match '\$DomainProfile\s*=\s*\$\w+\.ProfileName') "the profile name is not adopted"
        Assert-True ($between -match '-not\s+\$DomainProfile') "adoption is not limited to an empty DomainProfile"
    }

    Invoke-Case "install.ps1 no longer asks or defaults the active profile silently" {
        $from = Get-LineOf $lines "Active domain profile"
        $to = Get-LineOf $lines '$claudeMdPath = Join-Path'
        Assert-True ($from -gt 0 -and $to -gt $from) "section anchors not found ($from, $to)"
        $start = $ast.Extent.StartOffset
        $sectionAst = $ast.FindAll({ param($n) $n.Extent.StartLineNumber -ge $from -and $n.Extent.EndLineNumber -lt $to }, $true)
        $reads = @($sectionAst | Where-Object { $_ -is [System.Management.Automation.Language.CommandAst] -and $_.GetCommandName() -eq "Read-Host" })
        Assert-True ($reads.Count -eq 0) "Read-Host is still called"
        $fallback = @($sectionAst | Where-Object { $_ -is [System.Management.Automation.Language.StringConstantExpressionAst] -and $_.Value -eq "engineering" })
        Assert-True ($fallback.Count -eq 0) "the literal engineering is still there"
        $section = ($lines[($from - 1)..($to - 1)]) -join "`n"
        Assert-True ($section -match 'throw[^\n]*-Profile') "an empty profile does not throw naming -Profile"
    }

    Invoke-Case "a copy of install.ps1 with no declaration is refused with 2 before any step and writes nothing" {
        $root = New-SandboxRepo "refuse"
        $before = @(Get-ChildItem -LiteralPath $root -Recurse -File -Force | Where-Object { $_.FullName -notlike "*\.git\*" } | ForEach-Object { $_.FullName })
        $run = Invoke-SandboxInstall $root @("-NonInteractive")
        Assert-True ($run.ExitCode -eq 2) "exit $($run.ExitCode): $($run.Output)"
        Assert-True ($run.Output -like "*-AcceptNoncommercialUse*") "the missing switch is not named: $($run.Output)"
        Assert-True ($run.Output -notlike "*mirror-policy*") "the run went on to the policy read"
        $after = @(Get-ChildItem -LiteralPath $root -Recurse -File -Force | Where-Object { $_.FullName -notlike "*\.git\*" } | ForEach-Object { $_.FullName })
        Assert-True (($before -join "|") -eq ($after -join "|")) "files changed"
    }

    Invoke-Case "a copy of install.ps1 with every answer records the attestation, then goes on" {
        $root = New-SandboxRepo "accept"
        $run = Invoke-SandboxInstall $root @("-NonInteractive", "-AcceptNoncommercialUse", "-Basis", "institution", "-SubmitsPullRequests", "yes", "-Profile", "wick")
        $rec = Join-Path $root ".claude\local-attestation.json"
        Assert-True (Test-Path -LiteralPath $rec) "record not written: $($run.Output)"
        $json = [IO.File]::ReadAllText($rec) | ConvertFrom-Json
        Assert-True ($json.profile -eq "wick" -and $json.basis -eq "institution" -and $json.submits_pull_requests -eq $true) "record content wrong"
        Assert-True ($run.Output -like "*mirror-policy*") "the run did not go on after the attestation: $($run.Output)"
    }

    Invoke-Case "-AttestationRecord points a copy without git at the real record" {
        $root = New-SandboxRepo "recpath"
        $recordFile = Join-Path (Split-Path $root -Parent) "elsewhere\rec.json"
        $first = Invoke-SandboxInstall $root @("-NonInteractive", "-AcceptNoncommercialUse", "-Basis", "personal", "-SubmitsPullRequests", "no", "-Profile", "wick", "-AttestationRecord", $recordFile)
        Assert-True (Test-Path -LiteralPath $recordFile) "record not written at the given path: $($first.Output)"
        Remove-Item -LiteralPath (Join-Path $root ".git") -Recurse -Force
        $second = Invoke-SandboxInstall $root @("-NonInteractive", "-Profile", "wick", "-AttestationRecord", $recordFile)
        Assert-True ($second.Output -like "*mirror-policy*") "the second run did not pass the attestation silently: $($second.Output)"
    }
}
finally {
    if (Test-Path -LiteralPath $Scratch) { Remove-Item -LiteralPath $Scratch -Recurse -Force -ErrorAction SilentlyContinue }
}

if ($script:Failed -gt 0) { Write-Host "$($script:Failed) case(s) failed"; exit 1 }
exit 0
