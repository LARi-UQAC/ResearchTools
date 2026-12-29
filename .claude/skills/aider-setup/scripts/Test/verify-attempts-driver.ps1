# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  The whole driver on one small plan, with a stub in place of Aider: open steps are continued and a plain-text review is kept.
.DESCRIPTION
  No model runs. The stub writes the source and ticks one step of two, as a writer that puts one file in each reply. The
  next session must finish the plan. The stub reviewer answers in plain text only: first with a serious finding (the plan
  must be reopened), then with a clean report. A second run with the options off must drop the plan, as before.
  Needs git, python and the registered window of the tag below. Exit 0 when every check passes, 1 otherwise.
#>
$ErrorActionPreference = "Stop"
$ownEngineHome = $env:RT_ENGINE_HOME
$env:RT_ENGINE_HOME = ""   # not the settings chosen on this computer (R21)
try {   # given back at the end: a variable of this window outlives the script
$kit = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$script:bad = 0
function Check([string]$name, [bool]$ok) { if ($ok) { "  ok    $name" } else { $script:bad++; "  FAIL  $name" } }
$root = Join-Path $env:TEMP ("attempts driver " + [guid]::NewGuid().ToString("N"))
$stub = Join-Path $root "stub"; $null = New-Item -ItemType Directory $stub -Force
$noMark = New-Object System.Text.UTF8Encoding $false
[IO.File]::WriteAllText((Join-Path $stub "aider.cmd"), "@echo off`r`npython -B `"%~dp0stub.py`" %*`r`n", $noMark)
[IO.File]::WriteAllText((Join-Path $stub "stub.py"), @'
import os, pathlib, re, subprocess, sys
a = sys.argv[1:]
if "--exit" in a: print("Main model: ollama_chat/qwen3.8-aider"); sys.exit(0)
if "--no-git" in a:                                        # a reviewer
    n = pathlib.Path(__file__).with_name("reviews.txt"); k = len(n.read_text()) if n.exists() else 0; n.write_text("x" * (k + 1))
    msg = pathlib.Path(a[a.index("--message-file") + 1]).read_text(encoding="utf-8")
    if os.environ.get("STUB_SILENT"): print("Tokens: 1k sent, 1 received."); sys.exit(0)
    if os.environ.get("STUB_CLEAN"): k = 1
    if "## quality" in msg or "plan1.md" not in msg: print("Tokens: 1k sent, 1 received."); sys.exit(0)
    print("Git working dir: x\n\n## plan1.md\n\n" + ("- **Serious - widget.py**: the value is never checked by a test that can fail." if k == 0 else "Reviewed again. No problem was found in this plan.") + "\n\nTokens: 1k sent, 1 received."); sys.exit(0)
led = next(pathlib.Path(x) for x in a if x.endswith("progress.md")); s = led.read_text(encoding="utf-8")
if os.environ.get("STUB_LOST"):                             # session 2 ticks its step and breaks the suite, session 3 is asked to write it again
    n = pathlib.Path(__file__).with_name("sessions.txt"); k = len(n.read_text()) if n.exists() else 0; n.write_text("x" * (k + 1))
    test = pathlib.Path("Test/test_widget.py")
    pathlib.Path("widget.py").write_text("VALUE = %r\n" % ["FIRST", "BROKEN", "GOOD"][min(k, 2)])
    if k == 1: test.write_text(test.read_text().replace("(1, 1)", "(1, 2)"))
    if k == 2:
        pathlib.Path(__file__).with_name("order.txt").write_text(pathlib.Path(a[a.index("--message-file") + 1]).read_text(encoding="utf-8"), encoding="utf-8")
    led.write_text(re.sub(r"- \[ \]", "- [x]", s, count=1), encoding="utf-8")
    subprocess.run(["git", "add", "-A"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "commit", "-qm", "stub"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); sys.exit(0)
src = pathlib.Path("widget.py"); src.write_text((src.read_text() if src.exists() else "") + "VALUE = 1\n")
led.write_text(re.sub(r"- \[ \]", "- [x]", s, count=1), encoding="utf-8")       # one step in each session
subprocess.run(["git", "commit", "-qam", "stub"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
'@, $noMark)
function Start-Kit([string]$name, [hashtable]$options) {
    <# Purpose: run the driver on a new project. Inputs: project name, values of tests.* and audit.*. Outputs: object with Text, Ledger, Audit. #>
    $proj = Join-Path $root $name; $plans = Join-Path $proj "docs\superpowers\plans"
    $null = New-Item -ItemType Directory $plans, (Join-Path $proj "Test") -Force
    $files = @{ "widget.py" = "VALUE = 0`n"; "Test\test_widget.py" = "import unittest`nclass T(unittest.TestCase):`n    def test_one(self): self.assertEqual(1, 1)`n"
                "docs\superpowers\plans\spec.md" = "# Spec`n"; "docs\superpowers\plans\plan1.md" = "Edit widget.py`n"; "docs\superpowers\plans\audit.md" = "$($options.audit)"
                "docs\superpowers\plans\progress.md" = "# Progress`n`n## plan1.md`n- [ ] widget.py`n- [ ] Test/test_widget.py`n" }
    foreach ($f in $files.Keys) { [IO.File]::WriteAllText((Join-Path $proj $f), $files[$f], $noMark) }
    $b = Get-Content (Join-Path $kit "config\context-budget.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $b.ollama | Add-Member keep_models_loaded $false -Force
    if ($b.PSObject.Properties.Name -contains "speed") { $b.speed | Add-Member keep_ready $false -Force }   # the ready Aider does not go through the stub
    if ($options.short) { $b.speed | Add-Member short_audit $true -Force }
    $b.tests | Add-Member open_step_sessions $options.open -Force; $b.audit | Add-Member accept_plain_report $options.plain -Force
    if ($options.best) { $b.tests | Add-Member keep_best_attempt $true -Force; $b.tests | Add-Member fix_sessions 1 -Force; $b.tests | Add-Member fix_output_chars 2000 -Force }
    $budget = Join-Path $kit ("config\budget-" + [guid]::NewGuid().ToString("N") + ".tmp.json")   # beside the files it names
    [IO.File]::WriteAllText($budget, ($b | ConvertTo-Json -Depth 12), $noMark)
    $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try {
        Push-Location $proj
        & git init -q 2>&1 | Out-Null; & git config user.email "wick@example.org"; & git config user.name "John Wick"; & git checkout -q -b work 2>&1 | Out-Null
        & git add -A 2>&1 | Out-Null; & git commit -q -m seed 2>&1 | Out-Null
        Pop-Location
        $text = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $kit "scripts\aider-plan.ps1") -Path $proj -Model "ollama_chat/qwen3.8-aider" -BudgetFile $budget -TestCommand "python -m unittest discover -s Test -p test_*.py" 2>&1 | Out-String
    } finally { $ErrorActionPreference = $prev; Remove-Item -LiteralPath $budget -ErrorAction SilentlyContinue }
    $read = { param($n) $p = Join-Path $plans $n; if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p) } else { "" } }
    return [pscustomobject]@{ Text = $text; Ledger = (& $read "progress.md"); Audit = (& $read "audit.md") }
}
$path = $env:PATH
try {
    $env:PATH = "$stub;$path"
    $on = Start-Kit "with options" @{ open = 3; plain = $true }
    Check "the open step gets a new session" ($on.Text -match "1 step\(s\) still open: session 1 of 3")
    Check "the plain review is put in audit.md" ($on.Text -match "answered in plain text" -and $on.Audit -match "never checked by a test")
    Check "its serious finding reopens the plan" ($on.Text -match "plan1\.md \(round 2\)" -and $on.Ledger -match "- \[x\] audit: correct the findings")
    Check "the driver goes on to its end, without an error" ($on.Text -match "== Done" -and $on.Text -notmatch "FullyQualifiedErrorId")
    Remove-Item (Join-Path $stub "reviews.txt") -ErrorAction SilentlyContinue
    $off = Start-Kit "without options" @{ open = 0; plain = $false }
    Check "options off: the plan is dropped with its open step, as before" ($off.Text -match "steps remain unticked" -and $off.Text -notmatch "still open")
    Remove-Item (Join-Path $stub "reviews.txt") -ErrorAction SilentlyContinue
    $env:STUB_SILENT = "1"
    $silent = Start-Kit "a silent reviewer" @{ open = 3; plain = $true; short = $true }
    Check "a reviewer that says nothing is not taken for a review" ($silent.Text -match "the audit wrote nothing to audit\.md" -and $silent.Text -notmatch "audit report written" -and $silent.Ledger -match "NOT audited")
    $env:STUB_SILENT = $null; $env:STUB_CLEAN = "1"
    $old = "# Audit`r`n`r`n## plan9.md`r`n`r`n" + ("- an older finding`r`n" * 200)
    $kept = Start-Kit "old reports" @{ open = 3; plain = $true; short = $true; audit = $old }
    Check "a short report after long Windows reports is seen" ($kept.Text -match "audit report written" -and $kept.Text -notmatch "the audit wrote nothing" -and $kept.Audit -match "Reviewed again" -and ([regex]::Matches($kept.Audit, "an older finding")).Count -eq 200)
    $env:STUB_CLEAN = $null
    $env:STUB_LOST = "1"
    $on = Start-Kit "a step lost" @{ open = 3; plain = $true; best = $true }
    $order = if (Test-Path (Join-Path $stub "order.txt")) { [IO.File]::ReadAllText((Join-Path $stub "order.txt")) } else { "" }
    Check "the step whose code was taken away is open again" ($on.Text -match "restored: True" -and $on.Text -match "1 step\(s\) open again")
    Check "its session is told which step to write, not that the suite fails" ($order -match "- \[ \] Test/test_widget\.py" -and $order -match "was removed" -and $order -match "1 != 2")
    Check "the step is written before the plan ends" ((Get-Content (Join-Path $root "a step lost\widget.py") -Raw -ErrorAction SilentlyContinue) -match "GOOD" -and $on.Text -match "== Done" -and $on.Text -notmatch "FullyQualifiedErrorId")
} finally { $env:STUB_LOST = $null; $env:STUB_SILENT = $null; $env:STUB_CLEAN = $null; $env:PATH = $path; if ($script:bad) { "kept for reading: $root"; $on.Text | Out-File (Join-Path $root "on.txt") } else { Remove-Item -LiteralPath $root -Recurse -Force } }
if ($script:bad) { "$($script:bad) check(s) failed"; exit 1 }
"all checks pass"; exit 0
} finally { $env:RT_ENGINE_HOME = $ownEngineHome }
