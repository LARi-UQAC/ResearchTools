# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude Opus 5.6
# Created: 2026-12-27

<#
.SYNOPSIS
  Checks of the TypeScript support, with the real test runner of Node. No model, no network, a project in a temporary folder.
.DESCRIPTION
  Exit 0 when every check passes, 1 otherwise, 2 when node is missing. Needs node 22.18 or later in PATH.
#>
$ErrorActionPreference = "Stop"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { "REFUSED: node is not in PATH"; exit 2 }
$scripts = Split-Path $PSScriptRoot -Parent
. (Join-Path $scripts "aider-plan-core.ps1")
. (Join-Path $scripts "aider-attempts.ps1")
$script:bad = 0
function Check([string]$name, [bool]$ok) { if ($ok) { "  ok    $name" } else { $script:bad++; "  FAIL  $name" } }
$proj = Join-Path ([IO.Path]::GetFullPath($env:TEMP)) ("aider ts " + [guid]::NewGuid().ToString("N"))   # with spaces on purpose
function Save([string]$name, [string]$text) { $f = Join-Path $proj $name; $null = New-Item -ItemType Directory (Split-Path $f -Parent) -Force; [IO.File]::WriteAllText($f, $text) }
function Run([string]$options) {
    <# Purpose: output of node --test in the project, read as the driver reads it. Input: options. Output: text, exit code in $script:code. #>
    $out = Join-Path $proj "out.log"
    & cmd /c "cd /d `"$proj`" && node --test $options > `"$out`" 2>&1"; $script:code = $LASTEXITCODE
    return [IO.File]::ReadAllText($out, [Text.Encoding]::UTF8)
}
$budget = Get-Content -LiteralPath (Join-Path $scripts "..\config\context-budget.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$testPatterns = @($budget.tests.file_patterns); $testExempt = @($budget.tests.exempt_name_patterns); $testExemptFiles = @($budget.tests.exempt_file_patterns)
try {
    Save "web\calc.ts" "export const twice = (x: number): number => x * 2`n"
    Save "web\lonely.ts" "export const one: number = 1`n"
    Save "web\types.ts" "export type Point = { x: number }`n"
    Save "src\shape.ts" "export const side: number = 3`n"
    $head = "import test from 'node:test'`nimport assert from 'node:assert'`n"
    Save "web\test\calc.test.ts" ($head + "import { twice } from '../calc.ts'`ntest('doubles', () => assert.equal(twice(2), 4))`ntest('is wrong', () => assert.equal(twice(2), 5))`n")
    Save "test\shape.test.ts" ($head + "import { side } from '../src/shape.ts'`ntest('side', () => assert.equal(side, 3))`n")

    Check "web/calc.ts has its test in web/test" ((Find-TestFile "web/calc.ts") -like "*web\test\calc.test.ts")
    Check "src/shape.ts has its test in test" ((Find-TestFile "src/shape.ts") -like "*test\shape.test.ts")
    Check "a source without a test is found" ($null -eq (Find-TestFile "web/lonely.ts"))
    Check "types.ts and *.d.ts need no test" ((Test-IsExempt "types" "types.ts") -and (Test-IsExempt "page.d" "page.d.ts"))
    Check "types.py and calc.ts need one" (-not (Test-IsExempt "types" "types.py") -and -not (Test-IsExempt "calc" "calc.ts"))
    $testExemptFiles = @()
    Check "key absent: types.ts needs one too" (-not (Test-IsExempt "types" "types.ts"))

    foreach ($reporter in "spec", "tap") {
        $red = Run "--test-reporter=$reporter `"web/test/*.test.ts`""; $c = Get-TestCounts $red
        Check "${reporter}: one of two tests passes" ($script:code -ne 0 -and $c.total -eq 2 -and $c.passed -eq 1)
        $files = Get-FailingFiles $red $proj
        Check "${reporter}: a failing test gives its file and its source" ($files.Count -eq 2 -and $files[0] -like "*\web\test\calc.test.ts" -and $files[1] -like "*\web\calc.ts")
        $logs = Join-Path $proj "logs-$reporter"; $null = New-Item -ItemType Directory $logs
        [IO.File]::WriteAllText((Join-Path $logs "20260101-000000-plan1-tests.log"), $red)
        $r = Get-BlockReport "# Progress`n`n## plan1.md`n- [!] tests - suite still failing (exit 1)`n" $logs
        Check "${reporter}: the report names the failing test and not the good one" ($r -match "Failing tests: is wrong\." )
        Check "${reporter}: zero tests is not reported" (-not (Test-RanNothing $red))
        $green = Run "--test-reporter=$reporter `"test/*.test.ts`""; $c = Get-TestCounts $green
        Check "${reporter}: a green run counts one of one and gives no file" ($script:code -eq 0 -and $c.total -eq 1 -and $c.passed -eq 1 -and (Get-FailingFiles $green $proj).Count -eq 0)
        $none = Run "--test-reporter=$reporter `"nothing/*.test.ts`""
        Check "${reporter}: no test at all, exit code 0, is seen" ($script:code -eq 0 -and (Test-RanNothing $none))
    }
    Check "a file outside the project is never opened" ((Get-FailingFiles "test at ..\..\evil.test.ts:1:1`ntest at C:\Windows\win.ini:1:1" $proj).Count -eq 0)

    Check "node is known as interpreter, npm is not" ((Get-TestInterpreter 'node --test "web/test/*.test.ts"') -eq "node" -and (Get-TestInterpreter '"C:\Program Files\nodejs\node.exe" --test') -eq "C:\Program Files\nodejs\node.exe" -and $null -eq (Get-TestInterpreter "npm test"))
    $c = Measure-TestFile "node" (Join-Path $proj "web\test\calc.test.ts") $proj 60
    Check "one file alone: one of two" ($c.total -eq 2 -and $c.passed -eq 1)
    Save "web\test\lost.test.ts" "import { x } from '../absent.ts'`n"
    $c = Measure-TestFile "node" (Join-Path $proj "web\test\lost.test.ts") $proj 60
    Check "a file that cannot be loaded is one failed test" ($c.total -eq 1 -and $c.passed -eq 0)
} finally { Remove-Item -LiteralPath $proj -Recurse -Force -ErrorAction SilentlyContinue }
if ($script:bad) { "$($script:bad) check(s) failed"; exit 1 }
"All checks pass"; exit 0
