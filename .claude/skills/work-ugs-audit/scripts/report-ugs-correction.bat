REM SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
REM SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
REM SPDX-FileContributor: Martin J.-D. Otis
REM Created: 2026-11-28

@echo off
rem report-ugs-correction - grade a folder of student reports with one command (owner, 2026-11-28).
rem Help: report-ugs-correction ?   (also /?, -h, --help)
rem No logic here: it finds the interpreter and calls "ugs_driver.py auto", or the driver subcommand named first (sections, annex...).
rem Exit codes are those of the driver.
setlocal
if "%~1"=="" goto usage
if "%~1"=="?" goto help
if "%~1"=="/?" goto help
if "%~1"=="-h" goto help
if "%~1"=="--help" goto help
set "SCRIPTS=%~dp0"
set "PYTHONIOENCODING=utf-8"
rem The interpreter of this clone, else of the main clone of a worktree (R37: never the first python on PATH).
set "PY=%SCRIPTS%..\..\..\..\.venv-skills\Scripts\python.exe"
if exist "%PY%" goto run
set "COMMON="
for /f "delims=" %%i in ('git -C "%SCRIPTS%." rev-parse --path-format^=absolute --git-common-dir 2^>nul') do set "COMMON=%%i"
if not defined COMMON goto nopython
set "PY=%COMMON%\..\.venv-skills\Scripts\python.exe"
if exist "%PY%" goto run
:nopython
echo No interpreter found: looked for .venv-skills in this clone and in its main clone.
echo Build it with: setup.ps1 -InstallPython
exit /b 2
:run
for %%c in (sections annex equations status preflight batch run prepare) do if /i "%~1"=="%%c" goto direct
"%PY%" "%SCRIPTS%ugs_driver.py" auto --reports %*
exit /b %ERRORLEVEL%
:direct
"%PY%" "%SCRIPTS%ugs_driver.py" %*
exit /b %ERRORLEVEL%
:usage
echo Usage: report-ugs-correction "<reports folder>" [options]
echo Help:  report-ugs-correction ?
exit /b 2
:help
echo.
echo report-ugs-correction - grade every student report (PDF) of a folder with the local models
echo.
echo Usage:
echo   report-ugs-correction "<reports folder>" [--work "<work folder>"] [--type ^<type^>] [--rubric "<file>"]
echo                         [--ignore-gpu] [--dry-run] [--json]
echo.
echo   "<reports folder>"   the folder holding the PDF reports and the rubric grille_correction.md
echo   --work "<folder>"     the work folder, directly inside the reports folder (default: _correction).
echo                         Always give it: it holds the grades, the annotated PDFs and the ledger.
echo   --type ^<type^>        needed only for a new work folder, for example project_report
echo   --rubric "<file>"     another rubric than grille_correction.md of the reports folder
echo   --ignore-gpu          go on even when another program uses the graphics card
echo   --dry-run             say what would be done, write nothing
echo   --json                print JSON lines instead of the progress messages
echo.
echo What it does, in order: checks the graphics card, prepares a new work folder, grades every report
echo (grade, language, figures, audit, annex), calibrates the batch, prints a summary per report.
echo.
echo After a crash or a reboot, run the same line again: it resumes where it stopped.
echo.
echo When the run stops on "sections-review" (items or pages no section holds), write your choices in
echo   ^<work folder^>\loop-1\sections_owner.txt   one line each, for example  R03:I05=7-12   (the pages of item I05 of R03)
echo   or R03:I05=S12 (a heading of loop-1\sections_map.md) or R03:I05=none, and a line  confirm  to accept the rest.
echo Then run the same line again. The same choices can be given on the command line:
echo   report-ugs-correction sections --work "^<work folder^>" --assign R03:I05=7-12
echo   report-ugs-correction sections --work "^<work folder^>" --confirm
echo Other driver commands are passed through the same way: sections, annex, equations, status, preflight, batch, run, prepare.
echo   report-ugs-correction annex --work "^<work folder^>" --report R01   (puts an edited annex.html back in the corrected PDF)
echo.
echo Example:
echo   report-ugs-correction "C:\Courses\Reports2026" --work "C:\Courses\Reports2026\_correction3"
echo.
echo Exit codes: 0 done, 1 stopped (run it again), 2 refused, 3 calibration out of band (run it again for the next loop).
exit /b 0
