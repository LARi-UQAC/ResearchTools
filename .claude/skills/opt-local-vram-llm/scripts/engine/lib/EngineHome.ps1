# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

# Data folder of the engines, named by the variable RT_ENGINE_HOME: what belongs to one computer and never enters the repository.
# Dot-sourced by the scripts and by LlmTools.psm1. Same rules as gateway\home.py.
$script:LlmRoot = Split-Path -Parent $PSScriptRoot

function Get-LlmHome {
    <# Purpose: the data folder. Inputs: none (variable RT_ENGINE_HOME). Output: full path. Error: 'REFUSED: ...' when the variable is not set, is not a full path or names no folder. #>
    $h = "$env:RT_ENGINE_HOME".Trim()
    if (-not $h) { throw 'REFUSED: RT_ENGINE_HOME is not set. It names the data folder of the engines (engines, models, settings of this computer, results), for example D:\engines' }
    if ($h -notmatch '^([A-Za-z]:[\\/]|\\\\)') { throw "REFUSED: RT_ENGINE_HOME must be a full path, it is: $h" }
    if (-not (Test-Path -LiteralPath $h -PathType Container)) { throw "REFUSED: RT_ENGINE_HOME names a folder that does not exist: $h" }
    $h.TrimEnd('\', '/')
}

function Get-LlmPath([string]$Relative) {
    <# Purpose: full path of a file of this project. Input: path from the main folder. Output: path in the data folder for results, state and the settings of
       this computer (gateway.json only when an optimizer wrote one there), in the project otherwise. Error: see Get-LlmHome. #>
    $r = $Relative -replace '/', '\'
    if ($r -match '^(results|state|config\\models)(\\|$)' -or $r -in 'config\machine.json', 'config\tuned.json', 'config\converted.json') { return Join-Path (Get-LlmHome) $r }
    if ($r -eq 'config\gateway.json') { $own = Join-Path (Get-LlmHome) $r; if (Test-Path -LiteralPath $own) { return $own } }
    Join-Path $script:LlmRoot $r
}

function Read-LlmJson {
    <# Purpose: read a JSON file and put the data folder where it is named. Input: path. Output: object. Error: missing file, missing data folder. #>
    param([Parameter(Mandatory)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        $more = if ((Split-Path -Leaf $Path) -eq 'machine.json') { '. Copy config\machine.example.json there and write your cards in it (nvidia-smi -L)' } else { '' }
        throw "Missing configuration file: $Path$more"
    }
    $text = [IO.File]::ReadAllText($Path, (New-Object System.Text.UTF8Encoding($false)))
    if ($text.Contains('%RT_ENGINE_HOME%')) { $text = $text.Replace('%RT_ENGINE_HOME%', (Get-LlmHome).Replace('\', '\\')) }
    $text | ConvertFrom-Json
}
