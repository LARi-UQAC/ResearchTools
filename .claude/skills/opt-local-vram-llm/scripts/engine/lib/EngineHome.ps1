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

function Get-LlmPython {
    <# Purpose: the Python of every script of this folder: the .venv-skills environment of ResearchTools, never the one that is active in the window or first on the PATH.
       Inputs: none. A full path in the key 'python' of gateway.json wins. Output: full path of the program. Error: 'REFUSED: ...' with the command that builds the environment. #>
    $key = (Read-LlmJson (Get-LlmPath 'config\gateway.json')).PSObject.Properties['python']; $asked = if ($key) { "$($key.Value)" } else { '' }
    if ($asked -match '[\\/]') {
        if (Test-Path -LiteralPath $asked -PathType Leaf) { return $asked }
        throw "REFUSED: the Python named in config\gateway.json does not exist: $asked"
    }
    # engine, scripts, opt-local-vram-llm, skills, .claude, then the repository. ~/.claude/skills may be a link to it, at any of these levels.
    $folder = $script:LlmRoot; $rest = ''
    while ($folder) {
        $link = Get-Item -LiteralPath $folder -Force
        if ($link.LinkType) { $folder = Join-Path "$(@($link.Target)[0])" $rest; break }
        $rest = Join-Path $link.Name $rest; $folder = Split-Path -Parent $folder
    }
    if (-not $folder) { $folder = $script:LlmRoot }
    $repo = [IO.Path]::GetFullPath((Join-Path $folder '..\..\..\..\..')).TrimEnd('\'); $owner = Join-Path $repo 'scripts\lib\rt-venv.ps1'
    if (-not (Test-Path -LiteralPath $owner)) { throw "REFUSED: $owner is missing. These scripts run inside a clone of ResearchTools, which holds their Python" }
    . $owner
    $found = Resolve-RtVenvPython -RepoRoot $repo
    if (-not $found.Python) { throw "REFUSED: $($found.Message)" }
    $found.Python
}
