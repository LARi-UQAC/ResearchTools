#Requires -Version 5.1
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-05

<#
.SYNOPSIS
    Switches the Claude Code of VS Code (and every other Claude Code on this machine) between
    AugureAI, local Ollama and the Anthropic cloud, by editing ONLY the routing keys of the
    "env" block of ~/.claude/settings.json. No claude process is started.

.DESCRIPTION
    Run it as a normal script (not dot-sourced):

        .\claude-vscode-switch.ps1 augure         # dry run: shows what would change
        .\claude-vscode-switch.ps1 augure -Yes    # writes ~/.claude/settings.json

    Then open a NEW conversation in the extension, or run Ctrl+Shift+P, Developer: Reload Window
    (no new VS Code window needed). A conversation already open keeps the provider it started with.

    augure: the routing keys are copied verbatim from ~/.claude/settings.json.augure (the owner's
            own working copy, written 2026-11-29), never regenerated here.
    local:  Ollama direct, the model of the adopted "session" role (or -Model), with the window
            of that role when it is recorded.
    cloud:  the routing keys are removed, so Claude Code is back on the Anthropic account.

    Every other key of the file, hooks and permissions included, stays byte for byte. The change
    is a text edit of the env block, checked to parse, with a stamped backup and a read-back (R9).
    The routing keys are data (the $RoutingKeys list), not code.

    Exit codes: 0 done or dry run, 1 failure, 2 refusal (R12).

Inputs:
    Target (string): augure, local or cloud. Omitted in an interactive shell: a numbered list is shown
        and the chosen number is applied (the pick is the confirmation, a backup is made first).
        Omitted in a shell that cannot answer: refused with the usage, exit 2.
    SettingsPath (string): the settings file to edit. Default ~/.claude/settings.json.
    AugureFile (string): the file holding the Augure routing keys. Default ~/.claude/settings.json.augure.
    Model (string): local only, an Ollama tag overriding the session role.
    Yes (switch): without it nothing is written (R16).

Outputs:
    The planned or applied change on the host, JSON report with -Json (R17), exit code above.
#>
param(
    [Parameter(Position = 0)][ValidateSet('augure', 'local', 'cloud')][string]$Target,
    [string]$SettingsPath = (Join-Path $env:USERPROFILE '.claude\settings.json'),
    [string]$AugureFile = (Join-Path $env:USERPROFILE '.claude\settings.json.augure'),
    [string]$Model,
    [switch]$Yes,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'

# Routing keys: the only env entries this script ever adds, replaces or removes.
$RoutingKeys = @(
    'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_MODEL',
    'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL', 'ANTHROPIC_DEFAULT_HAIKU_MODEL',
    'ANTHROPIC_SMALL_FAST_MODEL', 'CLAUDE_CODE_SUBAGENT_MODEL', 'CLAUDE_CODE_MAX_CONTEXT_TOKENS'
)
$EnvPattern = '"env"\s*:\s*\{[^{}]*\}'

function Get-EnvPair {
    <#
    .SYNOPSIS
        Reads the "env" block of a settings text as ordered name/value pairs.
    Inputs:
        Text (string): the whole settings file text.
    Outputs:
        result (object[]): @{ Name; Value } in file order.
    Raises:
        Exception: the file has no single, flat "env" block.
    #>
    param([Parameter(Mandatory)][string]$Text)
    $found = [regex]::Matches($Text, $EnvPattern)
    if ($found.Count -ne 1) { throw "expected exactly one flat `"env`" block, found $($found.Count)" }
    $obj = ('{' + $found[0].Value + '}') | ConvertFrom-Json
    return @($obj.env.PSObject.Properties | ForEach-Object { [pscustomobject]@{ Name = $_.Name; Value = [string]$_.Value } })
}

function Format-EnvBlock {
    <#
    .SYNOPSIS
        Renders pairs back as the text of an "env" block, 2-space file style.
    Inputs:
        Pairs (object[]): @{ Name; Value }.
    Outputs:
        result (string): the block text, valid JSON.
    #>
    param([Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Pairs)
    $lines = foreach ($p in $Pairs) { '    ' + ($p.Name | ConvertTo-Json -Compress) + ': ' + ($p.Value | ConvertTo-Json -Compress) }
    if (-not $lines) { return '"env": {}' }
    return '"env": {' + "`n" + (@($lines) -join ",`n") + "`n  }"
}

function Get-TargetPair {
    <#
    .SYNOPSIS
        The routing pairs for one target.
    Inputs:
        Name (string): augure, local or cloud.
    Outputs:
        result (object[]): routing pairs, empty for cloud.
    Raises:
        Exception: a source is missing (Augure file, session role, tag).
    #>
    param([Parameter(Mandatory)][string]$Name)
    if ($Name -eq 'cloud') { return @() }
    if ($Name -eq 'augure') {
        if (-not (Test-Path $AugureFile)) { throw "$AugureFile does not exist; it holds the Augure routing keys." }
        $src = Get-EnvPair -Text ([IO.File]::ReadAllText($AugureFile, [Text.Encoding]::UTF8))
        $pairs = @($src | Where-Object { $RoutingKeys -contains $_.Name })
        if (-not ($pairs | Where-Object Name -eq 'ANTHROPIC_BASE_URL')) { throw "$AugureFile has no ANTHROPIC_BASE_URL." }
        return $pairs
    }
    # local: reuse the resolver helpers of claude-switch.ps1, loaded silently.
    . (Join-Path $PSScriptRoot 'claude-switch.ps1') *> $null
    $tag = if ($Model) { $Model } else { Resolve-SessionModelTag }
    if (-not $tag) { throw "no tag: the resolver has no adopted 'session' role. Pass -Model <tag>." }
    $pairs = @(
        [pscustomobject]@{ Name = 'ANTHROPIC_BASE_URL'; Value = "http://$($script:OllamaHost):$($script:OllamaPort)" },
        [pscustomobject]@{ Name = 'ANTHROPIC_AUTH_TOKEN'; Value = 'ollama' },
        [pscustomobject]@{ Name = 'ANTHROPIC_MODEL'; Value = $tag },
        [pscustomobject]@{ Name = 'ANTHROPIC_SMALL_FAST_MODEL'; Value = $tag }
    )
    $window = Resolve-SessionWindow -ForTag $tag
    if ($window) { $pairs += [pscustomobject]@{ Name = 'CLAUDE_CODE_MAX_CONTEXT_TOKENS'; Value = [string]$window } }
    else { Write-Host "Window of '$tag' is not recorded: Claude Code will assume 200K tokens." -ForegroundColor Yellow }
    return $pairs
}

function Show-Pair {
    param([object[]]$Pairs)
    foreach ($p in $Pairs) {
        $v = if ($p.Name -match 'TOKEN|KEY|SECRET') { "<$($p.Value.Length) chars>" } else { $p.Value }
        Write-Host ("  {0} = {1}" -f $p.Name, $v)
    }
}

function Read-TargetChoice {
    <#
    .SYNOPSIS
        Lists the targets, reads one answer and returns the chosen target.
    Inputs:
        None. Reads one answer from the host.
    Outputs:
        result (string | $null): augure, local or cloud, or $null when the answer is not a whole
        number from 1 to the count (nothing is repeated and no default is taken, R8).
    #>
    $choices = @(
        @{ Target = 'local';  Label = 'Local Ollama' },
        @{ Target = 'cloud';  Label = 'Anthropic cloud' },
        @{ Target = 'augure'; Label = 'AugureAI dev (through the LiteLLM proxy)' }
    )
    Write-Host "Claude Code of VS Code: which provider?" -ForegroundColor Magenta
    for ($i = 0; $i -lt $choices.Count; $i++) { Write-Host ("  {0}. {1}  ({2})" -f ($i + 1), $choices[$i].Label, $choices[$i].Target) }
    $answer = Read-Host -Prompt "Number"
    $number = 0
    if (-not [int]::TryParse(([string]$answer).Trim(), [ref]$number) -or $number -lt 1 -or $number -gt $choices.Count) { return $null }
    return $choices[$number - 1].Target
}

if (-not $Target) {
    # No target on the command line: show the options instead of a bare prompt.
    # A shell that cannot answer (redirected input) gets the usage and a refusal (R8, R12).
    if (-not [Environment]::UserInteractive -or [Console]::IsInputRedirected) {
        Write-Host "No target given. Usage: claude-vscode-switch.ps1 augure|local|cloud [-Yes]. Nothing was changed." -ForegroundColor Red
        exit 2
    }
    $Target = Read-TargetChoice
    if (-not $Target) {
        Write-Host "Not a number from 1 to 3. Nothing was changed." -ForegroundColor Red
        exit 2
    }
    # The operator picked from the list: that is the confirmation, a stamped backup is made first.
    $Yes = [switch]$true
}

try {
    if (-not (Test-Path $SettingsPath)) { Write-Host "$SettingsPath does not exist. Nothing was changed." -ForegroundColor Red; exit 2 }
    $text = [IO.File]::ReadAllText($SettingsPath, [Text.Encoding]::UTF8)
    $current = Get-EnvPair -Text $text
    $routing = @(Get-TargetPair -Name $Target)
    $kept = @($current | Where-Object { $RoutingKeys -notcontains $_.Name })
    $newPairs = @($kept) + @($routing)
    $block = Format-EnvBlock -Pairs $newPairs
    $newText = [regex]::Replace($text, $EnvPattern, { param($m) $block }, 1)
    $null = $newText | ConvertFrom-Json   # the whole file must still parse before it is written

    Write-Host "Target: $Target. Routing keys after the change:" -ForegroundColor Cyan
    if ($routing.Count) { Show-Pair -Pairs $routing } else { Write-Host "  (none: Anthropic account)" }
    Write-Host "Other env keys kept: $((@($kept) | ForEach-Object Name) -join ', ')"
    if ($newText -eq $text) { Write-Host "Already in that state. Nothing to write." -ForegroundColor Green; exit 0 }
    if (-not $Yes) { Write-Host "Dry run: nothing written. Add -Yes to apply." -ForegroundColor Yellow; exit 0 }

    $backup = "$SettingsPath.bak-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
    Copy-Item -LiteralPath $SettingsPath -Destination $backup
    [IO.File]::WriteAllText($SettingsPath, $newText, (New-Object Text.UTF8Encoding $false))
    $after = Get-EnvPair -Text ([IO.File]::ReadAllText($SettingsPath, [Text.Encoding]::UTF8))
    $got = @($after | Where-Object { $RoutingKeys -contains $_.Name } | ForEach-Object Name | Sort-Object)
    $want = @($routing | ForEach-Object Name | Sort-Object)
    if (($got -join ',') -ne ($want -join ',')) {
        Copy-Item -LiteralPath $backup -Destination $SettingsPath -Force
        throw "read-back mismatch, the backup was restored."
    }
    Write-Host "Written. Backup: $backup" -ForegroundColor Green
    Write-Host "Open a NEW conversation in the extension, or Ctrl+Shift+P then Developer: Reload Window: an open conversation keeps its provider." -ForegroundColor Green
    if ($Json) { @{ target = $Target; written = $true; backup = $backup; routing_keys = $want } | ConvertTo-Json -Compress }
    exit 0
} catch {
    Write-Host "Failed, nothing was written unless stated above: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
