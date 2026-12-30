# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Offline tests of Start-Gateway.ps1 and Stop-Gateway.ps1 with small fake programs, and of the refusals of Bench-Model.ps1 and Optimize-Gateway.ps1: no card, no model.
.NOTES
    Works in a temporary copy. Exit: 0 when all checks pass, 1 otherwise.
#>
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\.claude\skills\opt-local-vram-llm\scripts\engine'))
. (Join-Path $PSScriptRoot '..\lib\rt-venv.ps1')
$found = Resolve-RtVenvPython -RepoRoot (Split-Path (Split-Path $PSScriptRoot)); if (-not $found.Python) { Write-Host $found.Message; exit 1 }
$py = $found.Python
# A small repository of its own, with its own .venv-skills, and a wrong `python` first on the PATH: the scripts must find theirs, whatever is active in the window.
$base = Join-Path ([IO.Path]::GetTempPath()) ("gateway-test-" + [guid]::NewGuid().ToString('N')); $t = "$base\.claude\skills\opt-local-vram-llm\scripts\engine"
$null = New-Item -ItemType Directory -Path "$t\config", "$t\gateway", "$t\lib", "$base\scripts\lib", "$base\.venv-skills\Scripts", "$base\wrong"
Copy-Item (Join-Path $PSScriptRoot '..\lib\rt-venv.ps1') "$base\scripts\lib"; Copy-Item $py "$base\.venv-skills\Scripts"; Copy-Item (Join-Path (Split-Path (Split-Path $py)) 'pyvenv.cfg') "$base\.venv-skills"
Set-Content "$base\wrong\python.bat" '@echo wrong python& exit /b 9' -Encoding ascii; $path = $env:PATH; $env:PATH = "$base\wrong;$env:PATH"
Copy-Item "$root\Start-Gateway.ps1", "$root\Stop-Gateway.ps1" $t; Copy-Item "$root\lib\EngineHome.ps1" "$t\lib"
$own = $env:RT_ENGINE_HOME; $env:RT_ENGINE_HOME = $t; Copy-Item "$root\config\machine.example.json" "$t\config\machine.json"; Copy-Item "$root\config\tuned.example.json" "$t\config\tuned.json"   # the copy is its own data folder
$script:bad = 0; $script:n = 0
function Check([string]$Name, [bool]$Ok) { $script:n++; if (-not $Ok) { $script:bad++ }; Write-Host ("{0} {1}" -f $(if ($Ok) { 'PASS' } else { 'FAIL' }), $Name) }
function Run([string]$Script, [string[]]$More = @()) { $o = & powershell -NoProfile -ExecutionPolicy Bypass -File "$t\$Script" @More 2>&1 | Out-String; [pscustomobject]@{ code = $LASTEXITCODE; text = $o } }
$fake = @'
import http.server, json, os, sys, threading
if len(sys.argv) > 1 and sys.argv[1] == 'broken': print('start failed: test'); sys.exit(1)
port = int(sys.argv[sys.argv.index('--port') + 1])
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def out(self):
        b = json.dumps(dict(status='ok', load_s=1.0, vram_mib=int(os.environ.get('LLMSERVE_RAM_MIB', '0')), args=sys.argv[1:])).encode(); self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out()
    def do_POST(self): self.out(); threading.Thread(target=s.shutdown).start()
s = http.server.ThreadingHTTPServer(('127.0.0.1', port), H); s.serve_forever()
'@
Set-Content "$t\gateway\llmserve.py", "$t\gateway\llamaserve.py", "$t\gateway\ollamafront.py" $fake -Encoding ascii
$sets = @{ both = @{ description = 'two'; models = @(@{ name = 'a:x'; profile = 'pa'; port = 18091; ramMiB = 111; options = @('--vision') }, @{ name = 'b:x'; profile = 'pb'; port = 18090; ramMiB = 222; options = @() }) }
           half = @{ description = 'second fails'; models = @(@{ name = 'a:x'; profile = 'pa'; port = 18091; ramMiB = 1; options = @() }, @{ name = 'b:x'; profile = 'broken'; port = 18090; ramMiB = 1; options = @() }) }
           llama = @{ description = 'two engines'; models = @(@{ name = 'a:x'; profile = 'pa'; port = 18091; ramMiB = 111; options = @() }, @{ name = 'c:x'; engine = 'llama.cpp'; profile = 'pc'; port = 18090; ramMiB = 333; options = @('--drafts', '15') }) }
           odd = @{ description = 'unknown engine'; models = @(@{ name = 'a:x'; engine = 'nothing'; profile = 'pa'; port = 18091; ramMiB = 1; options = @() }) } }
@{ frontPort = 18444; loadTimeoutS = 30; engines = @{ 'llama.cpp' = 'llama' }; sets = $sets } | ConvertTo-Json -Depth 6 | Set-Content "$t\config\gateway.json" -Encoding ascii
try {
    # the real programs of gateway\ with the real settings: every model of every set must give a complete command line (a missing constant went unseen until 2026-12-27)
    $code = "import json, sys; sys.path.insert(0, sys.argv[1]); import profiles, llmserve; c = json.load(open(sys.argv[2], encoding='utf-8-sig')); n = [m['profile'] for s in c['sets'].values() for m in s['models']]; l = [profiles.PROFILES[x]()['args'](65536) for x in n]; assert l and all(isinstance(v, str) for a in l for v in a); print(len(l), 'complete')"
    $ErrorActionPreference = 'Continue'; $o = & $py -B -c $code "$root\gateway" "$root\config\gateway.json" 2>&1 | Out-String; $ErrorActionPreference = 'Stop'
    Check 'real settings: every model has its complete command line' ($o -match '^\d+ complete'); if ($o -notmatch '^\d+ complete') { Write-Host $o }
    # the measuring scripts on the real settings: everything refused here is refused before the card is touched
    function Real([string]$Script, [string[]]$More) { $o = & powershell -NoProfile -ExecutionPolicy Bypass -File "$root\$Script" @More 2>&1 | Out-String; [pscustomobject]@{ code = $LASTEXITCODE; text = $o } }
    $r = Real 'Bench-Model.ps1' @('-Model', 'muse-glimmer-1.5', '-Engine', 'ollama', '-DryRun'); Check 'bench: Ollama is an engine like the others' ($r.code -eq 0 -and $r.text -match '--tag muse-glimmer')
    $r = Real 'Bench-Model.ps1' @('-Model', 'a&b'); Check 'bench: a name that could become a command is refused' ($r.code -eq 2 -and $r.text -match 'not a name')
    $r = Real 'Bench-Model.ps1' @('-Model', 'qwen4', '-Level', 'zz'); Check 'bench: unknown level refused, levels listed' ($r.code -eq 2 -and $r.text -match 'quick, hard, full')
    $r = Real 'Optimize-Gateway.ps1' @('-Model', 'qwen4', '-Bench'); Check 'optimizer: -Bench without -Apply refused' ($r.code -eq 2 -and $r.text -match 'needs -Apply')
    # detached start: success only once the program has written its progress
    Import-Module "$root\lib\LlmTools.psm1" -Force
    @'
import pathlib, sys, time
if sys.argv[1] == 'refuse': print('REFUSED: card busy'); sys.exit(2)
if sys.argv[1] == 'crash': print('no such engine'); sys.exit(1)
time.sleep(1); pathlib.Path(sys.argv[2]).write_text('{}'); time.sleep(3)
'@ | Set-Content "$t\begin.py" -Encoding ascii
    function Begin([string]$How) { try { $null = Start-LlmDetached -Line "`"$py`" `"$t\begin.py`" $How `"$t\p.json`"" -Log "$t\$How.txt" -StateFile "$t\p.json" -Folder $t -WaitS 20; 'begun' } catch { $_.Exception.Message } }
    $w = [Diagnostics.Stopwatch]::StartNew(); $x = Begin 'go'; Check 'detached: returns once the program has begun, not at its end' ($x -eq 'begun' -and (Test-Path "$t\p.json") -and $w.Elapsed.TotalSeconds -lt 3.8)
    $x = Begin 'refuse'; Check 'detached: a refusal after the start is reported' ($x -eq 'REFUSED: card busy')
    $x = Begin 'crash'; Check 'detached: a program that ends at once is a failure, with its message' ($x -match 'code 1.*no such engine')
    # one measurement at a time, and a clean stop
    $null = New-Item -ItemType Directory -Force "$t\state"
    $job = Start-Process $py -ArgumentList '-c "import subprocess, sys, time; subprocess.Popen([sys.executable, chr(45)+chr(99), chr(105)+\"mport time; time.sleep(77)\"]); time.sleep(77)"' -WindowStyle Hidden -PassThru; Start-Sleep 1
    $note = { param($State, $Id, $When) @{ state = $State; pid = $Id; model = 'm'; started = 'x'; updated = $When.ToString('s') } | ConvertTo-Json | Set-Content "$t\state\bench.json" -Encoding ascii }
    & $note 'done' $job.Id (Get-Date); Check 'finished measurement: the card is free' (-not (Get-LlmMeasurement "$t\state"))
    & $note 'running' $job.Id (Get-Date).AddHours(-1); Check 'a reused process number is not a measurement' (-not (Get-LlmMeasurement "$t\state"))
    & $note 'running' $job.Id (Get-Date).AddSeconds(1); Check 'running measurement is seen' ((Get-LlmMeasurement "$t\state").pid -eq $job.Id)
    $kids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($job.Id)").ProcessId
    $r = Real 'Stop-Measurement.ps1' @('-StateFolder', "$t\state"); Check 'stop: the measurement and the programs it started end' ($r.code -eq 0 -and $job.HasExited -and $kids.Count -ge 1 -and -not (Get-Process -Id $kids -ErrorAction SilentlyContinue) -and (Get-Content -Raw "$t\state\bench.json") -match 'stopped')
    $r = Real 'Stop-Measurement.ps1' @('-StateFolder', "$t\state"); Check 'stop: nothing to stop is not an error' ($r.code -eq 0 -and $r.text -match 'No measurement')
    Remove-Item "$t\state\bench.json"
    # the Python: always the one of ResearchTools, also through the link of ~/.claude/skills; a full path in gateway.json wins; none is a refusal, never the PATH
    . "$t\lib\EngineHome.ps1"; $skills = "$base\.venv-skills\Scripts\python.exe"
    function Which([string]$Lib = "$t\lib") { $o = & powershell -NoProfile -ExecutionPolicy Bypass -Command ". '$Lib\EngineHome.ps1'; try { Get-LlmPython } catch { `$_.Exception.Message }" | Out-String; $o.Trim() }
    Check 'python: .venv-skills, not the first one of the PATH' ((Which) -eq $skills)
    $null = cmd /c mklink /J "$base\link" "$base\.claude\skills"; Check 'python: found through a link to the skills' ((Which "$base\link\opt-local-vram-llm\scripts\engine\lib") -eq $skills)
    $g = Get-Content -Raw "$t\config\gateway.json"; $q = $g | ConvertFrom-Json; $q | Add-Member python $py; $q | ConvertTo-Json -Depth 6 | Set-Content "$t\config\gateway.json" -Encoding ascii; Check 'python: a full path in gateway.json wins' ((Which) -eq $py)
    $q.python = "$base\none.exe"; $q | ConvertTo-Json -Depth 6 | Set-Content "$t\config\gateway.json" -Encoding ascii; Check 'python: a full path that does not exist is refused' ((Which) -match '^REFUSED: .*none\.exe')
    Set-Content "$t\config\gateway.json" $g -Encoding ascii; Rename-Item "$base\.venv-skills" 'away'
    $r = Run 'Start-Gateway.ps1' @('-Set', 'both'); Check 'python: no environment, exit 2 with the command that builds it' ($r.code -eq 2 -and $r.text -match 'REFUSED' -and $r.text -match 'InstallPython' -and -not (Test-Path "$t\state\gateway.json"))
    Rename-Item "$base\away" '.venv-skills'
    $r = Run 'Start-Gateway.ps1' @('-Set', 'unknown'); Check 'unknown set refused, sets listed' ($r.code -eq 2 -and $r.text -match 'both')
    $r = Run 'Stop-Gateway.ps1'; Check 'nothing to stop: exit 0' ($r.code -eq 0)
    $r = Run 'Start-Gateway.ps1' @('-Set', 'odd'); Check 'unknown engine refused before anything starts' ($r.code -eq 2 -and $r.text -match "unknown engine 'nothing'" -and -not (Test-Path "$t\state\gateway.json"))
    $r = Run 'Start-Gateway.ps1' @('-Set', 'llama'); $a = "$((Invoke-RestMethod http://127.0.0.1:18090/health).args)"; $b = "$((Invoke-RestMethod http://127.0.0.1:18091/health).args)"
    Check 'llama.cpp beside Strata, each with its own arguments' ($r.code -eq 0 -and $a -eq 'pc c-x --engine llama --ram 333 --back 19090 --port 18090 --drafts 15' -and $b -eq 'pa --label a-x --port 18091')
    $r = Run 'Stop-Gateway.ps1'; Check 'both engines stopped' ($r.code -eq 0 -and -not (Get-NetTCPConnection -LocalPort 18091, 18090 -State Listen -ErrorAction SilentlyContinue))
    $r = Run 'Start-Gateway.ps1' @('-Set', 'half'); Check 'second model fails: exit 1 with its message' ($r.code -eq 1 -and $r.text -match 'start failed: test')
    Check 'second model fails: the first one is stopped' (-not (Get-NetTCPConnection -LocalPort 18091 -State Listen -ErrorAction SilentlyContinue) -and -not (Test-Path "$t\state\gateway.json"))
    $r = Run 'Start-Gateway.ps1' @('-Set', 'both'); Check 'two models ready' ($r.code -eq 0 -and $r.text -match '18444')
    $h = Invoke-RestMethod http://127.0.0.1:18091/health; Check 'RAM cap and options reach the engine' ($h.vram_mib -eq 111 -and "$($h.args)" -match '^pa .*--vision')
    $r = Run 'Start-Gateway.ps1' @('-Set', 'both'); Check 'second start refused' ($r.code -eq 2)
    # a recorded number that now belongs to another program must not be stopped
    $s = @(Get-Content -Raw "$t\state\gateway.json" | ConvertFrom-Json | ForEach-Object { $_ }); $other = Start-Process $py -ArgumentList '-c "import time; time.sleep(60)"' -WindowStyle Hidden -PassThru
    $s += [pscustomobject]@{ name = 'front'; pid = $other.Id; port = 1; startedAt = (Get-Date).AddHours(-1).ToString('o') }; ConvertTo-Json -InputObject $s | Set-Content "$t\state\gateway.json"
    $r = Run 'Stop-Gateway.ps1'; Check 'all stopped, state removed' ($r.code -eq 0 -and -not (Test-Path "$t\state\gateway.json") -and -not (Get-NetTCPConnection -LocalPort 18091, 18090, 18444 -State Listen -ErrorAction SilentlyContinue))
    Check 'a program that is not ours is left alone' (-not $other.HasExited); $other.Kill()
} finally { if (Test-Path "$t\state\gateway.json") { $null = Run 'Stop-Gateway.ps1' }; if (Test-Path "$base\link") { cmd /c rmdir "$base\link" }; Remove-Item -Recurse -Force -LiteralPath $base; $env:RT_ENGINE_HOME = $own; $env:PATH = $path }
Write-Host "$($script:n - $script:bad) of $script:n checks pass"; exit [int]($script:bad -gt 0)
