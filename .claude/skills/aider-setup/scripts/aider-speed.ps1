# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  Speed options of the driver, read from the "speed" section of context-budget.json. Everything is off when absent.
.DESCRIPTION
  stable_prompt  files always in the same order in the prompt, so a local engine reuses what it has read
  plain_commit   commit message made of the changed file names, no model asked
  keep_ready     one Aider waits with everything imported; it takes the next order and another one gets ready behind it
  short_audit    the reviewer receives its report on the current plan only; the project keeps the whole audit.md
  short_tests    a failed test output is sent once, not twice, and one cause of failure is given in full only once
  local_prices   Aider does not download a list of model prices at each start
  short_ledger   progress.md is shown with the section of the current plan and the notes of the others; audit.md is not
                 added to the chat because a message names it. The files stay whole
  keep_edits     the edits of an answer are applied even when its text names a file outside the chat; Aider drops them
  no_browser     no web page is opened during the run; with --yes, Aider opens its help page when an answer reaches the token limit
  reuse_tests    the search of the best attempt uses the test results already known for a version, it does not run them again
  All but short_audit act through aider-fast\sitecustomize.py (reuse_tests: Enable-TestMemo). The installed Aider is not modified.
#>

$script:ReadyAider = $null   # the Aider process that waits for an order

function Test-SpeedOption($budget, [string]$key) {
    <# Purpose: read one option. Inputs: budget - parsed configuration; key - its name. Outputs: bool, false when absent. #>
    return ($budget.PSObject.Properties.Name -contains "speed") -and
           ($budget.speed.PSObject.Properties.Name -contains $key) -and ($budget.speed.$key -eq $true)
}

function Split-AuditReport([string]$text, [string]$planName) {
    <#
    Purpose: separate the report on one plan from the others.
    Inputs: text - the whole audit.md; planName - e.g. plan2.md.
    Outputs: object with Mine (heading included, empty when absent) and Others. No line is lost.
    #>
    $mine = @(); $others = @(); $inside = $false
    foreach ($line in ($text -split "`r?`n")) {
        if ($line -match '^\s*##\s+(plan\d+\.md)\s*$') { $inside = ($Matches[1] -eq $planName) }
        if ($inside) { $mine += $line } else { $others += $line }
    }
    return [pscustomobject]@{ Mine = ($mine -join "`n"); Others = ($others -join "`n") }
}

function Test-ReportWritten([string]$before, [string]$after) {
    <#
    Purpose: tell whether the reviewer wrote something. The size of the file cannot: line ends and empty lines change it
             without a review, and a shorter report can replace a longer one.
    Inputs: before, after - the text of the report around the pass, empty or null when there is none.
    Outputs: bool, true when the report has a text and this text is new.
    #>
    $plain = { param($text) "$text".Replace("`r`n", "`n").Trim() }
    $now = & $plain $after
    return ($now -ne "") -and ($now -cne (& $plain $before))
}

function Join-AuditReport([string]$others, [string]$mine) {
    <# Purpose: put the report on the current plan back, last. Inputs: the two texts. Outputs: string. #>
    return ((@($others, $mine) | Where-Object { "$_".Trim() } | ForEach-Object { $_.Trim("`r", "`n") }) -join "`n`n") + "`n"
}

function Enable-AiderSpeed($budget) {
    <#
    Purpose: turn the options of the configuration into the variables read by sitecustomize.py.
    Inputs: budget - the parsed context-budget.json.
    Outputs: bool, true when keep_ready is on.
    #>
    $on = @{}
    foreach ($key in "stable_prompt", "plain_commit", "keep_ready", "short_tests", "short_ledger", "keep_edits", "no_browser") {
        $on[$key] = Test-SpeedOption $budget $key
    }
    # Read by litellm itself, so no file of ours is needed for this one.
    if (Test-SpeedOption $budget "local_prices") { $env:LITELLM_LOCAL_MODEL_COST_MAP = "True" }
    if ($on.Values -contains $true) {
        $folder = Join-Path $PSScriptRoot "aider-fast"
        if (-not (Test-Path -LiteralPath (Join-Path $folder "sitecustomize.py"))) { throw "speed options need $folder\sitecustomize.py, which is missing" }
        if (@("$env:PYTHONPATH" -split ";") -notcontains $folder) { $env:PYTHONPATH = (@($folder) + @("$env:PYTHONPATH" -split ";" | Where-Object { $_ })) -join ";" }
    }
    # Taken away when off: a run before this one, in the same window, may have had other settings.
    foreach ($key in "stable_prompt", "plain_commit", "short_tests", "short_ledger", "keep_edits", "no_browser") {
        $name = "AIDER_" + $key.ToUpper()
        if ($on[$key]) { Set-Item "env:$name" "1" } else { Remove-Item "env:$name" -ErrorAction SilentlyContinue }
    }
    return [bool]$on["keep_ready"]
}

function Enable-TestMemo($budget, [string]$path) {
    <#
    Purpose: ask Aider to note its test results in a file, when the option reuse_tests is on.
    Details: call it before the first Aider starts, and after Enable-AiderSpeed.
    Inputs: budget - the parsed context-budget.json; path - the file of this run.
    Outputs: bool, true when the option is on.
    #>
    if (-not (Test-SpeedOption $budget "reuse_tests")) { Remove-Item env:AIDER_TEST_MEMO -ErrorAction SilentlyContinue; return $false }
    $folder = Join-Path $PSScriptRoot "aider-fast"
    if (@("$env:PYTHONPATH" -split ";") -notcontains $folder) { $env:PYTHONPATH = (@($folder) + @("$env:PYTHONPATH" -split ";" | Where-Object { $_ })) -join ";" }
    $env:AIDER_TEST_MEMO = $path
    return $true
}

function Read-TestMemo([string]$path) {
    <#
    Purpose: read the noted test results. Inputs: path - the file, which may not exist yet.
    Outputs: hashtable, commit to output of the test command. The last result of a commit wins.
    Raises: a line is not JSON.
    #>
    $known = @{}
    if (Test-Path -LiteralPath $path) {
        foreach ($line in [System.IO.File]::ReadAllLines($path)) {
            if ($line.Trim()) { $one = $line | ConvertFrom-Json; $known[[string]$one.commit] = [string]$one.output }
        }
    }
    return $known
}

function Start-ReadyAider {
    <#
    Purpose: start one Aider that imports everything, then waits for its order on its standard input.
    Details: it is a child of the driver. When the driver ends, its input closes and it ends by itself.
    Inputs: none. Outputs: the process. Raises: aider is not in PATH.
    #>
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = (Get-Command aider -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $info.UseShellExecute = $false; $info.CreateNoWindow = $false
    $info.RedirectStandardInput = $true; $info.RedirectStandardOutput = $true
    $info.StandardOutputEncoding = [Console]::OutputEncoding
    $info.EnvironmentVariables["AIDER_READY"] = "1"
    return [System.Diagnostics.Process]::Start($info)
}

function Invoke-ReadyAider([string[]]$argv, [string]$workDir, [scriptblock]$onLine) {
    <#
    Purpose: give an order to the waiting Aider, prepare the next one, and follow the output until the end.
    Inputs: argv - arguments of aider; workDir - its folder; onLine - called with each line of output.
    Outputs: int, the exit code of aider.
    #>
    if ($null -eq $script:ReadyAider -or $script:ReadyAider.HasExited) { $script:ReadyAider = Start-ReadyAider }
    $p = $script:ReadyAider
    $order = @{ cwd = $workDir; argv = @($argv) } | ConvertTo-Json -Compress -Depth 3
    # Base64: only ASCII goes through the pipe, whatever the code page of the console.
    $p.StandardInput.WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($order))); $p.StandardInput.Close()
    $script:ReadyAider = Start-ReadyAider
    while ($null -ne ($line = $p.StandardOutput.ReadLine())) { & $onLine $line | Out-Null }
    $p.WaitForExit()
    return [int]$p.ExitCode
}
