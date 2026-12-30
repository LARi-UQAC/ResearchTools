# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

# ==============================================================================
# LlmTools.psm1 - Common functions: card, engine, model, server, measurements.
# Works with Windows PowerShell 5.1. No dependency on an AI assistant.
# Rule: a missing value or an effect that is not observed stops the script (throw).
# ==============================================================================
Set-StrictMode -Version 2.0
. (Join-Path $PSScriptRoot 'EngineHome.ps1')   # Get-LlmHome, Get-LlmPath, Read-LlmJson
$script:Utf8 = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Net.Http

# GGUF header reader: scalar keys only, without loading the weights.
if (-not ('LlmGguf' -as [type])) {
    Add-Type -TypeDefinition @'
using System; using System.Collections.Generic; using System.IO; using System.Text;
public static class LlmGguf {
  static string Str(BinaryReader r) { return Encoding.UTF8.GetString(r.ReadBytes(checked((int)r.ReadUInt64()))); }
  static object Val(BinaryReader r, uint t) {
    switch (t) {
      case 0: return r.ReadByte();   case 1: return r.ReadSByte();  case 2: return r.ReadUInt16();
      case 3: return r.ReadInt16();  case 4: return r.ReadUInt32(); case 5: return r.ReadInt32();
      case 6: return r.ReadSingle(); case 7: return r.ReadByte() != 0; case 8: return Str(r);
      case 10: return r.ReadUInt64(); case 11: return r.ReadInt64(); case 12: return r.ReadDouble();
      case 9: { uint et = r.ReadUInt32(); ulong n = r.ReadUInt64(); for (ulong i = 0; i < n; i++) Val(r, et); return null; }
      default: throw new InvalidDataException("unknown GGUF type: " + t);
    }
  }
  public static Dictionary<string, object> Read(string path) {
    using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1 << 20))
    using (var r = new BinaryReader(fs)) {
      if (r.ReadUInt32() != 0x46554747) throw new InvalidDataException("not a GGUF file: " + path);
      r.ReadUInt32(); r.ReadUInt64(); ulong n = r.ReadUInt64();
      var d = new Dictionary<string, object>();
      for (ulong i = 0; i < n; i++) { string k = Str(r); object v = Val(r, r.ReadUInt32()); if (v != null) d[k] = v; }
      return d;
    }
  }
}
'@
}

if (-not ('LlmTalk' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'LlmStream.cs') }

# ------------------------------------------------------------------------ Files ---

function Write-LlmJson {
    <# Purpose: write an object as UTF-8 JSON. Inputs: path, object. Output: file written. #>
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)]$Item)
    $folder = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $folder)) { [void](New-Item -ItemType Directory -Path $folder) }
    [IO.File]::WriteAllText($Path, (ConvertTo-Json -InputObject $Item -Depth 12), $script:Utf8)
}

function Get-LlmMachine {
    <# Purpose: settings of the card to use. Inputs: name of a card in 'otherGpus' of config\machine.json, empty for the first card (default: the
       variable LLM_GPU, so the programs started by a script use the same card); file. Output: the settings, with 'gpu' = its name.
       Error: 'REFUSED: ...' for an unknown card. A model is never moved to another card. #>
    param([string]$Gpu = $env:LLM_GPU, [string]$File = (Get-LlmPath 'config\machine.json'))
    $m = Read-LlmJson $File; $others = Get-LlmProp $m 'otherGpus'
    if ($Gpu) {
        $c = Get-LlmProp $others $Gpu
        if (-not $c) { throw "REFUSED: unknown card '$Gpu'. Known: $(@($others.PSObject.Properties.Name) -join ', '). Without -Gpu: $($m.gpuName)." }
        foreach ($p in $c.PSObject.Properties) { $m | Add-Member -NotePropertyName $p.Name -NotePropertyValue $p.Value -Force }
    }
    $m | Add-Member -NotePropertyName gpu -NotePropertyValue $Gpu -Force -PassThru
}

function Assert-LlmFits {
    <# Purpose: refuse a model that is larger than the card, before anything is loaded. Inputs: size of its files in bytes, settings of the card, name. Error: 'REFUSED: ...'. #>
    param([Parameter(Mandatory)][double]$Bytes, [Parameter(Mandatory)]$Machine, [string]$Name = 'the model')
    $need = [int]($Bytes / 1MB)
    if ($need + $Machine.vramMarginMiB -gt $Machine.vramMiB) { throw "REFUSED: $Name needs $need MiB for its weights alone, $($Machine.gpuName) has $($Machine.vramMiB) MiB and $($Machine.vramMarginMiB) MiB stay free. Choose a smaller model or another card." }
}

function Get-LlmConfig {
    <# Purpose: load machine, engines, bench, quality and coding. Output: table with five keys. #>
    @{
        Machine = Get-LlmMachine
        Engines = Read-LlmJson (Get-LlmPath 'config\engines.json')
        Bench    = Read-LlmJson (Get-LlmPath 'config\bench.json')
        Quality = Read-LlmJson (Get-LlmPath 'config\quality.json')
        Coding = Read-LlmJson (Get-LlmPath 'config\coding.json')
    }
}

function Get-LlmBudget {
    <# Purpose: read the ResearchTools token budget, never write it. Input: config\budget.json, which names the
       source and the keys to add up. Output: keys read, workloads (input, output), required window, selected
       context (first sufficient rung), fingerprint of the source. Errors: missing source, missing or
       non-positive key, no sufficient rung. #>
    param([string]$File = (Get-LlmPath 'config\budget.json'))
    $c = Read-LlmJson $File
    $source = [Environment]::ExpandEnvironmentVariables($c.source)
    if (-not [IO.Path]::IsPathRooted($source)) { $source = [IO.Path]::GetFullPath((Get-LlmPath $source)) }
    if (-not (Test-Path -LiteralPath $source)) { throw "Token budget not found: $source (key 'source' of $File)." }
    $b = Read-LlmJson $source; $readKeys = [ordered]@{}
    $readAll = {
        param([string]$Key)
        $v = $b; foreach ($n in $Key -split '/') { $v = Get-LlmProp $v $n }
        if ($null -eq $v -or $v -is [string] -or [int]$v -le 0) { throw "Key '$Key' is missing or not positive in $source." }
        if ($share -ne 1) { $v = [math]::Floor($v * $share) }
        $readKeys[$Key] = [int]$v; [int]$v
    }
    $share = 1.0   # part of a key: a workload of the writing task is a part of the window kept by ResearchTools
    $sum = { param($KeyNames) $t = 0; foreach ($k in $KeyNames) { $t += & $readAll $k }; $t }
    $workloads = @(foreach ($p in $c.workloads.PSObject.Properties) {
        $share = [double](Get-LlmProp $p.Value 'inputShare' 1); $in = & $sum $p.Value.inputTokens
        $share = [double](Get-LlmProp $p.Value 'outputShare' 1); $out = & $readAll $p.Value.outputTokens
        [pscustomobject]@{ id = $p.Name; inputTokens = $in; outputTokens = $out }
    })
    $share = 1.0
    $required = & $sum $c.window.keyNames
    $rungs = @($(if (Get-LlmProp $c 'rungs') { $c.rungs } else { $b.ollama.window_rungs }) | Sort-Object)
    $context = $rungs | Where-Object { $_ -ge $required } | Select-Object -First 1
    if (-not $context) { throw "No window rung covers $required tokens (rungs: $($rungs -join ', '))." }
    [pscustomobject][ordered]@{ source = $source; sha256 = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash; keyNames = [pscustomobject]$readKeys
        workloads = $workloads; requiredWindow = $required; rungs = $rungs; context = [int]$context }
}

function Format-LlmBudget($Budget) {
    # Text shown at the start and at the end of every optimisation.
    "  Source : $($Budget.source)"
    foreach ($c in $Budget.workloads) { "  $($c.id): $($c.inputTokens) tokens read, $($c.outputTokens) tokens written" }
    "  Required window: $($Budget.requiredWindow) tokens, selected context: $($Budget.context)"
}

function Get-LlmProp($Item, [string]$Name, $Default = $null) {
    if ($null -ne $Item -and $Item.PSObject.Properties[$Name]) { return $Item.$Name }
    $Default
}

# ------------------------------------------------------------------------- Card ---

function Get-LlmGpu {
    <# Purpose: read the state of the target card. Input: UUID. Error: missing card. #>
    param([Parameter(Mandatory)][string]$Uuid)
    $fields = 'uuid,name,memory.total,memory.used,temperature.gpu,power.limit,ecc.mode.current,pcie.link.gen.max,pcie.link.width.current,driver_version,power.max_limit,clocks.max.sm,clocks.max.mem'
    $rows = & nvidia-smi "--query-gpu=$fields" '--format=csv,noheader,nounits'
    if ($LASTEXITCODE -ne 0) { throw 'nvidia-smi failed: NVIDIA driver unavailable.' }
    foreach ($l in $rows) {
        $p = @($l -split ',' | ForEach-Object { $_.Trim() })
        if ($p[0] -eq $Uuid) {
            return [pscustomobject]@{ uuid = $p[0]; name = $p[1]; totalMiB = [int]$p[2]; usedMiB = [int]$p[3]
                temperatureC = [int]$p[4]; limitW = [double]::Parse($(if ($p[5] -match '\d') { $p[5] } else { $p[10] }), [Globalization.CultureInfo]::InvariantCulture); maxLimitW = [double]::Parse($p[10], [Globalization.CultureInfo]::InvariantCulture); ecc = $p[6]; pcie = "gen$($p[7]) x$($p[8])"; driver = $p[9]; maxClockMHz = [int]$p[11]; maxMemoryMHz = [int]$p[12] }
        }
    }
    throw "Card $Uuid is missing. Check the Thunderbolt dock and config\machine.json (nvidia-smi -L)."
}

function Assert-LlmPower {
    <# Purpose: guarantee that the card may use all its power. Input: UUID. When the configured limit is lower than
       the hardware maximum, it is raised; this needs an administrator console. Error: limit too low and not
       changeable. The vendor maximum is never exceeded. #>
    param([Parameter(Mandatory)][string]$Uuid)
    $c = Get-LlmGpu $Uuid
    if ($c.limitW -ge $c.maxLimitW) { return }
    [void](& nvidia-smi -i $Uuid -pl ([int]$c.maxLimitW)); $c = Get-LlmGpu $Uuid
    if ($c.limitW -lt $c.maxLimitW) { throw "Power limited to $($c.limitW) W out of $($c.maxLimitW) W. As administrator: nvidia-smi -i $Uuid -pl $([int]$c.maxLimitW)" }
}

function Get-LlmMeasurement {
    <# Purpose: the measurement that runs now, optimizer or bench. Input: folder of the progress files. Output: its progress with the property 'file', nothing when none runs.
       A process number can be reused by Windows: a process born after the last progress line is not ours. #>
    param([string]$StateFolder = (Get-LlmPath 'state'))
    foreach ($n in 'tuning.json', 'bench.json') {
        $f = Join-Path $StateFolder $n
        if (-not (Test-Path -LiteralPath $f)) { continue }
        $s = Read-LlmJson $f
        if ($s.state -notin 'running', 'auditing') { continue }
        $p = Get-Process -Id $s.pid -ErrorAction SilentlyContinue
        if ($p -and $p.StartTime -le ([datetime]$s.updated).AddSeconds(2)) { return $s | Add-Member -NotePropertyName file -NotePropertyValue $f -PassThru }
    }
}

function Assert-LlmReady {
    <# Purpose: refuse a measurement that would be wrong before anything starts. Inputs: content of config\machine.json, memory of the
       card that others may use (MiB). Output: the card. Error: 'REFUSED: ...' when a measurement runs, or when the card or the RAM is not free, else the errors of Assert-LlmPower. #>
    param([Parameter(Mandatory)]$Machine, [Parameter(Mandatory)][int]$MaxUsedMiB)
    $m = Get-LlmMeasurement   # between two loads the card looks free
    if ($m) { throw "REFUSED: a measurement of $($m.model) is running (process $($m.pid), since $($m.started)). Wait for its end, or stop it: .\Stop-Measurement.ps1" }
    $c = Get-LlmGpu $Machine.gpuUuid
    if ($c.usedMiB -gt $MaxUsedMiB) { throw "REFUSED: $($c.usedMiB) MiB of the card are in use. Free it first (.\Stop-Gateway.ps1, .\Stop-Model.ps1)." }
    $free = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
    if ($free -lt $Machine.minFreeRamGB) { throw ('REFUSED: {0:N1} GB of RAM free, {1} needed.' -f $free, $Machine.minFreeRamGB) }
    Assert-LlmPower $Machine.gpuUuid; $c
}

function Start-LlmDetached {
    <# Purpose: start a long command in its own process and return when it has really begun, so a page never shows a refused run as started.
       Inputs: command line, text file of the output, progress file that the command writes, folder, seconds to wait. Output: the process.
       Error: the last lines of the output when the command ends before it writes its progress, or a message when nothing is written in time. #>
    param([Parameter(Mandatory)][string]$Line, [Parameter(Mandatory)][string]$Log, [Parameter(Mandatory)][string]$StateFile, [Parameter(Mandatory)][string]$Folder, [int]$WaitS = 60)
    $time = { if (Test-Path -LiteralPath $StateFile) { (Get-Item -LiteralPath $StateFile).LastWriteTimeUtc } else { [datetime]::MinValue } }
    $before = & $time
    # Through cmd: the new process must not inherit our output, else a caller that reads it waits until the end.
    $p = Start-Process -FilePath $env:ComSpec -ArgumentList "/d /s /c `"$Line > `"$Log`" 2>&1`"" -WorkingDirectory $Folder -WindowStyle Hidden -PassThru
    $null = $p.Handle   # keeps the exit code readable
    $end = (Get-Date).AddSeconds($WaitS)
    while ((Get-Date) -lt $end) {
        $gone = $p.HasExited   # read before the file: a short run may write and end between the two
        if ((& $time) -gt $before) { return $p }
        if ($gone) {
            $said = (Get-Content -Tail 3 -LiteralPath $Log -ErrorAction SilentlyContinue) -join ' '
            if ($p.ExitCode -eq 2 -and $said -match 'REFUSED: .*') { throw $Matches[0] }
            throw "the command ended (code $($p.ExitCode)) before it began: $said"
        }
        Start-Sleep -Milliseconds 200
    }
    throw "no progress after $WaitS s. Process $($p.Id), text: $Log"
}

function Lock-LlmClock {
    <# Purpose: hold the maximum frequency set by the vendor. Needs an administrator console. Input: UUID. Output:
       true when the clock is locked; otherwise false, with a warning. #>
    param([Parameter(Mandatory)][string]$Uuid)
    $max = [int](& nvidia-smi -i $Uuid '--query-gpu=clocks.max.sm' '--format=csv,noheader,nounits')
    if ($max -le 0) { throw "Maximum frequency unreadable for card $Uuid." }
    $admin = (New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($admin) { [void](& nvidia-smi -i $Uuid -lgc "$max,$max"); if ($LASTEXITCODE -eq 0) { return $true } }
    Write-Warning "Clock not locked at $max MHz: an administrator console is required. The card sets its own frequency."
    $false
}

function Unlock-LlmClock([string]$Uuid) {
    # Gives frequency control back to the driver.
    [void](& nvidia-smi -i $Uuid -rgc)
    if ($LASTEXITCODE -ne 0) { Write-Warning "Clock still locked. As administrator: nvidia-smi -i $Uuid -rgc" }
}

function ConvertFrom-LlmComputeApps {
    <# Purpose: list the UUIDs used by a PID. Inputs: 'uuid, pid' rows, PID. #>
    param([AllowEmptyCollection()][AllowNull()][string[]]$Rows, [int]$ProcessId)
    @($Rows | Where-Object { $_ } | ForEach-Object {
        $p = @($_ -split ',' | ForEach-Object { $_.Trim() })
        if ($p.Count -ge 2 -and $p[1] -eq "$ProcessId") { $p[0] }
    } | Select-Object -Unique)
}

function Assert-LlmIsolation {
    <# Purpose: prove that the server uses only the target card. Error: another card, or none. #>
    param([Parameter(Mandatory)][int[]]$ProcessId, [Parameter(Mandatory)][string]$Uuid)
    $rows = & nvidia-smi '--query-compute-apps=gpu_uuid,pid' '--format=csv,noheader'
    $cards = @($ProcessId | ForEach-Object { ConvertFrom-LlmComputeApps -Rows $rows -ProcessId $_ } | Select-Object -Unique)
    if ($cards.Count -eq 0) { throw "The server (PID $ProcessId) uses no NVIDIA card." }
    $others = @($cards | Where-Object { $_ -ne $Uuid })
    if ($others.Count -gt 0) { throw "Isolation violated: PID $ProcessId also uses $($others -join ', ')." }
}

function Get-LlmProcessTree([int]$Root) {
    <# Purpose: list a process and all its descendants (Ollama computes in a child process). #>
    $all = @(Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId -OperationTimeoutSec 20)
    $tree = New-Object 'Collections.Generic.List[int]'; $tree.Add($Root)
    for ($i = 0; $i -lt $tree.Count; $i++) {
        foreach ($q in $all) { if ($q.ParentProcessId -eq $tree[$i] -and -not $tree.Contains([int]$q.ProcessId)) { $tree.Add([int]$q.ProcessId) } }
    }
    $tree.ToArray()
}

function Get-LlmHostMemory([int]$ProcessId) {
    <# Purpose: read the server memory outside the card. Output: physical RAM and shared GPU memory, in MiB. #>
    $p = Get-Process -Id $ProcessId -ErrorAction Stop
    $g = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -OperationTimeoutSec 20 | Where-Object { $_.Name -like "pid_${ProcessId}_*" })
    if ($g.Count -eq 0) { throw "Shared GPU memory counter not found for PID $ProcessId." }
    [pscustomobject]@{ ramMiB = [int]($p.WorkingSet64 / 1MB); sharedMiB = [int](($g | Measure-Object SharedUsage -Sum).Sum / 1MB) }
}

function Assert-LlmHostMemory {
    <# Purpose: reject a setting that places the model in RAM or shared memory. Limits in machine.json. #>
    param([Parameter(Mandatory)]$Memory, [Parameter(Mandatory)]$Machine)
    if ($Memory.ramMiB -gt $Machine.maxServerRamMiB) { throw "Server RAM: $($Memory.ramMiB) MiB, limit $($Machine.maxServerRamMiB)." }
    if ($Memory.sharedMiB -gt $Machine.maxSharedMemoryMiB) { throw "Shared GPU memory: $($Memory.sharedMiB) MiB, limit $($Machine.maxSharedMemoryMiB)." }
}

function Wait-LlmCooling {
    <# Purpose: wait for the card to cool when it reaches the pause threshold. -BeforeTrial imposes the restart
       temperature before every trial, for equal conditions. Output: none. #>
    param([Parameter(Mandatory)]$Machine, [switch]$BeforeTrial)
    $t = (Get-LlmGpu $Machine.gpuUuid).temperatureC
    if ($t -le $Machine.restartTemperatureC -or (-not $BeforeTrial -and $t -lt $Machine.pauseTemperatureC)) { return }
    Write-Host "  Card at $t C: pause until $($Machine.restartTemperatureC) C." -ForegroundColor Yellow
    $finish = (Get-Date).AddMinutes(10)
    while ((Get-LlmGpu $Machine.gpuUuid).temperatureC -gt $Machine.restartTemperatureC) {
        if ((Get-Date) -gt $finish) { throw 'The card does not cool within 10 minutes: check the dock ventilation.' }
        Start-Sleep -Seconds 5
    }
}

# ----------------------------------------------------------------------- Engine ---

function Install-LlmEngine {
    <# Purpose: install the pinned engine when missing. Output: path of the executable. Error: SHA-256 different
       from the one in config\engines.json. #>
    param([Parameter(Mandatory)]$Config, [string]$Name, [switch]$DryRun)
    if (-not $Name) { $Name = $Config.Engines.default }
    $m = Get-LlmProp $Config.Engines $Name
    if (-not $m) { throw "Engine '$Name' is missing from config\engines.json." }
    if (Get-LlmProp $m 'filePath') {
        # Program installed by the user (Ollama): used without changing it.
        $exe = [Environment]::ExpandEnvironmentVariables($m.filePath)
        if (-not (Test-Path -LiteralPath $exe)) { throw "$Name is not installed: $exe" }
        return $exe
    }
    $folder = Join-Path $Config.Machine.enginesFolder "$(Get-LlmProp $m 'folder' $Name)\$($m.version)"
    $exe = Join-Path $folder $m.executable
    if (Test-Path -LiteralPath $exe) { return $exe }
    if ($DryRun) { Write-Host "[dry run] Would install $Name $($m.version) in $folder"; return $exe }
    if (-not (Get-LlmProp $m 'archives')) { throw "$Name must be built: .\Build-Engine.ps1 -Name $Name" }
    $downloads = $Config.Machine.downloadsFolder
    [void](New-Item -ItemType Directory -Force -Path $downloads, $folder)
    foreach ($a in $m.archives) {
        $zip = Join-Path $downloads $a.name
        if (-not (Test-Path -LiteralPath $zip)) {
            Write-Host "  Downloading $($a.name)"
            & curl.exe -fL --retry 3 --max-time 1800 -o $zip $a.url
            if ($LASTEXITCODE -ne 0) { throw "Download failed: $($a.url)" }
        }
        $h = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
        if ($h -ne $a.sha256) { throw "Unexpected fingerprint for $zip. File not used." }
        if ($zip -match '\.tar\.gz$') { & "$env:SystemRoot\System32\tar.exe" -xzf $zip -C $folder; if ($LASTEXITCODE -ne 0) { throw "Extraction failed: $zip" } }
        else { Expand-Archive -LiteralPath $zip -DestinationPath $folder -Force }
    }
    if (-not (Test-Path -LiteralPath $exe)) { throw "Executable missing after extraction: $exe" }
    $exe
}

# ------------------------------------------------------------------------ Model ---

function Get-LlmModelFiles([Parameter(Mandatory)][string]$File) {
    <# Purpose: every file of a model that may be cut in several GGUF files. Input: its first file, NAME-00001-of-0000N.gguf.
       Output: the paths, only $File for a model in one file. Raises: a file of the series is missing. #>
    if ($File -notmatch '^(.*)-(\d+)-of-(\d+)\.gguf$') { return $File }
    $start = $Matches[1]; $digits = $Matches[2].Length; $count = $Matches[3]
    foreach ($i in 1..[int]$count) {
        $one = '{0}-{1}-of-{2}.gguf' -f $start, "$i".PadLeft($digits, '0'), $count
        if (-not (Test-Path -LiteralPath $one -PathType Leaf)) { throw "The model is not complete, this file is missing: $one" }
        $one
    }
}

function Resolve-LlmModel {
    <# Purpose: find the files of a model. Input: Ollama tag or .gguf path (option -Draft for a draft model).
       Output: files, architecture, kind ('moe' when the file declares experts, 'dense' otherwise), speculation type. #>
    param([Parameter(Mandatory)][string]$Model, [string]$Draft, [string]$OllamaFolder)
    $f = @{ model = $null; draft = $null; projector = $null }; $params = $null
    if ($Model -match '\.gguf$') {
        if (-not (Test-Path -LiteralPath $Model)) { throw "Missing file: $Model" }
        $f.model = (Resolve-Path -LiteralPath $Model).ProviderPath
        $name = [IO.Path]::GetFileNameWithoutExtension($Model) -replace '-0+1-of-\d+$', ''
    } else {
        $tagName = $Model -split ':', 2
        $tag = if ($tagName.Count -eq 2) { $tagName[1] } else { 'latest' }
        $base = [Environment]::ExpandEnvironmentVariables($OllamaFolder)
        $filePath = if ($tagName[0] -match '/') { $tagName[0] } else { "library/$($tagName[0])" }
        $manifest = @("manifests-v2/ollama.com/$filePath/$tag", "manifests-v2/$filePath/$tag", "manifests/registry.ollama.ai/$filePath/$tag", "manifests/$filePath/$tag") |
            ForEach-Object { Join-Path $base $_ } |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
        if (-not $manifest) { throw "Model '$Model' not found in Ollama. See 'ollama list'." }
        foreach ($c in (Read-LlmJson $manifest).layers) {
            $blob = Join-Path $base ('blobs\' + ($c.digest -replace ':', '-'))
            switch ($c.mediaType) {
                'application/vnd.ollama.image.model'     { if (-not $f.model) { $f.model = $blob } }
                'application/vnd.ollama.image.draft'     { $f.draft = $blob }
                'application/vnd.ollama.image.projector' { $f.projector = $blob }
                'application/vnd.ollama.image.params'    { $params = Read-LlmJson $blob }
            }
        }
        $name = $Model
    }
    if ($Draft) { $f.draft = $Draft }
    foreach ($k in 'model', 'draft', 'projector') {
        if ($f[$k] -and -not (Test-Path -LiteralPath $f[$k])) { throw "File $k is missing: $($f[$k])" }
    }
    if (-not $f.model) { throw "No weight file for '$Model'." }
    $kv = [LlmGguf]::Read($f.model)
    $arch = [string]$kv['general.architecture']
    $ctx = if ($kv.ContainsKey("$arch.context_length")) { [int64]$kv["$arch.context_length"] } else { 0 }
    $mtp = if ($kv.ContainsKey("$arch.nextn_predict_layers")) { [int]$kv["$arch.nextn_predict_layers"] } else { 0 }
    $experts = if ($kv.ContainsKey("$arch.expert_count")) { [int]$kv["$arch.expert_count"] } else { 0 }
    $ech = [ordered]@{}
    foreach ($p in 'temperature', 'top_p', 'top_k', 'min_p', 'presence_penalty', 'repeat_penalty') {
        $v = Get-LlmProp $params $p
        if ($null -ne $v) { $ech[$p] = $v }
    }
    [pscustomobject]@{
        name = ($name -replace '[^\w.-]+', '-'); source = $Model; architecture = $arch; kind = $(if ($experts -gt 0) { 'moe' } else { 'dense' }); nativeContext = $ctx
        files = [pscustomobject]$f; sizeGB = [math]::Round((Get-LlmModelFiles $f.model | ForEach-Object { (Get-Item -LiteralPath $_).Length } | Measure-Object -Sum).Sum / 1e9, 2)
        speculation = $(if ($f.draft) { 'draft' } elseif ($mtp -gt 0) { 'mtp' } else { 'none' })
        sampling = [pscustomobject]$ech
    }
}

# ----------------------------------------------------------------------- Server ---

function New-LlmArguments {
    <# Purpose: build the llama-server arguments. Inputs: model, settings (context, kv, speculation, draftTokens,
       gpuSampler, ngram, table), machine. Output: array of strings. table = 'vram': the whole file goes to the
       card, nothing stays in RAM. table = 'disk': file larger than the card; the n-gram table is read from the
       SSD. #>
    param([Parameter(Mandatory)]$Model, [Parameter(Mandatory)]$Settings, [Parameter(Mandatory)]$Machine, [switch]$Images)
    $r = $Settings; $fa = if ($r.ContainsKey('flash') -and -not $r.flash) { 'off' } else { 'on' }
    $a = @('-m', $Model.files.model, '--alias', $Model.name, '-ngl', '99', '-c', "$($r.context)",
        '--parallel', '1', '--fit', 'off', '-fa', $fa, '-ctk', $r.kv, '-ctv', $r.kv, '--jinja',
        '--host', $Machine.host, '--port', "$($Machine.port)",
        '--cache-ram', "$($Machine.cacheRamMiB)", '--ctx-checkpoints', "$($Machine.checkpoints)")
    # Without -ot, llama.cpp keeps the embedding table in host memory even with -ngl 99.
    # The default mode (mmap) keeps a full copy of the file in RAM; dio also avoids the Windows cache.
    switch ($r.table) {
        'vram'   { $a += @('--load-mode', 'dio', '-ot', 'token_embd=CUDA0') }
        'disk' { $a += @('--load-mode', 'mmap', '--lazy-mode', 'on', '-ot', '^token_embd=CUDA0') }
        default  { throw "Unknown table location: $($r.table)" }
    }
    $types = @()
    switch ($r.speculation) {
        'draft' {
            if (-not $Model.files.draft) { throw "No draft model for $($Model.name)." }
            $a += @('-md', $Model.files.draft, '-ngld', '99', '-otd', 'token_embd=CUDA0', '--spec-draft-n-max', "$($r.draftTokens)")
            $types += [string](Get-LlmDraftType $Model.files.draft)
        }
        'mtp'    { $a += @('--spec-draft-n-max', "$($r.draftTokens)"); $types += 'draft-mtp' }
        'none' { }
        default  { throw "Unknown speculation: $($r.speculation)" }
    }
    if ($r.ngram) { $types += 'ngram-mod' }
    if ($types.Count) { $a += @('--spec-type', ($types -join ',')) }
    if ($r.gpuSampler) { $a += '-bs' }
    # Optional settings: when missing, the engine keeps its default value.
    foreach ($o in @(@('batch', '-b'), @('microBatch', '-ub'), @('threads', '-t'), @('pMin', '--spec-draft-p-min'), @('draftKv', '-ctkd'), @('draftKv', '-ctvd'))) {
        if ($r.ContainsKey($o[0]) -and $null -ne $r[$o[0]]) { $a += @($o[1], [Convert]::ToString($r[$o[0]], [Globalization.CultureInfo]::InvariantCulture)) }
    }
    if ($Images -and $Model.files.projector) { $a += @('-mm', $Model.files.projector) }
    $flags = @{ temperature = '--temp'; top_p = '--top-p'; top_k = '--top-k'; min_p = '--min-p'; presence_penalty = '--presence-penalty'; repeat_penalty = '--repeat-penalty' }
    foreach ($p in $Model.sampling.PSObject.Properties) {
        $a += @($flags[$p.Name], ([Convert]::ToString($p.Value, [Globalization.CultureInfo]::InvariantCulture)))
    }
    $a
}

function Get-LlmDraftType([string]$Path) {
    # The exact type depends on the draft header; llama-server refuses a type that does not match.
    $kv = [LlmGguf]::Read($Path); $arch = [string]$kv['general.architecture']
    $keyNames = ($kv.Keys -join ' ')
    if ($arch -notmatch 'dflash|eagle|dspark|lilicorr') { return 'draft-simple' }
    if ($arch -match 'eagle') { return 'draft-eagle3' }
    if ($arch -match 'dspark' -or $keyNames -match 'markov') { return 'draft-dspark' }
    if ($arch -match 'lilicorr' -or $keyNames -match 'scorer') { return 'draft-lilicorr' }
    if ($arch -match 'dflash2' -or $keyNames -match 'selector') { return 'draft-dflash2' }
    'draft-dflash'   # llama-server reads the header and picks the matching driver
}

function Join-LlmArguments([string[]]$Arguments) {
    ($Arguments | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '
}

function Start-LlmGuard {
    <# Purpose: start the thermal guard of an engine. Inputs: engine PID, machine. Error: limit missing or above the
       vendor limit. #>
    param([Parameter(Mandatory)][int]$ProcessId, [Parameter(Mandatory)]$Machine)
    if ($Machine.maxTemperatureC -gt $Machine.vendorMaxTemperatureC) { throw "maxTemperatureC ($($Machine.maxTemperatureC)) exceeds the vendor limit ($($Machine.vendorMaxTemperatureC))." }
    $output = Get-LlmPath 'state\thermal-stop.json'
    if (Test-Path -LiteralPath $output) { Remove-Item -LiteralPath $output }
    $inputTokens = "-i $($Machine.gpuUuid) --query-gpu=temperature.gpu --format=csv,noheader,nounits -lms $($Machine.temperaturePeriodMs)"
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'Thermal-Guard.ps1'), '-Root', "$ProcessId", '-MaxC', "$($Machine.maxTemperatureC)",
        '-SensorSilentS', "$($Machine.sensorSilentS)", '-Output', $output, '-Reader', 'nvidia-smi', '-ReaderArguments', $inputTokens)
    $g = Start-Process powershell.exe -ArgumentList (Join-LlmArguments $a) -WindowStyle Hidden -PassThru
    [void]$g.Handle; $g
}

function Assert-LlmTemperature {
    <# Purpose: report a stop decided by the thermal guard. Error: the guard stopped the engine. #>
    $f = Get-LlmPath 'state\thermal-stop.json'
    if (-not (Test-Path -LiteralPath $f)) { return }
    $o = Read-LlmJson $f
    throw "THERMAL STOP: $($o.reason), $($o.temperatureC) C, limit $($o.limitC) C."
}

function Get-LlmServer {
    <# Purpose: find the server started by these scripts. Output: process, or nothing. The PID, the executable and
       the start time must all match. #>
    $state = Get-LlmPath 'state\server.json'
    if (-not (Test-Path -LiteralPath $state)) { return }
    $e = Read-LlmJson $state
    $p = Get-Process -Id $e.processId -ErrorAction SilentlyContinue
    if ($p -and $p.Path -eq $e.executable -and $p.StartTime.ToString('s') -eq $e.depart) { return $p }
}

function Stop-LlmServer {
    <# Purpose: stop only our server and check that the VRAM is released. #>
    param([Parameter(Mandatory)]$Machine)
    $p = Get-LlmServer
    $state = Get-LlmPath 'state\server.json'
    if ($p) {
        $threads = @(Get-LlmProcessTree $p.Id | Where-Object { $_ -ne $p.Id })
        Stop-Process -Id $p.Id -Force
        foreach ($f in $threads) { Stop-Process -Id $f -Force -ErrorAction SilentlyContinue }
        if (-not $p.WaitForExit(30000)) { throw "The server (PID $($p.Id)) does not stop." }
        $finish = (Get-Date).AddSeconds(20)
        do {
            Start-Sleep -Milliseconds 400
            $l = & nvidia-smi '--query-compute-apps=gpu_uuid,pid' '--format=csv,noheader'
            $remaining = @(@($p.Id) + $threads | ForEach-Object { ConvertFrom-LlmComputeApps -Rows $l -ProcessId $_ })
        } while ($remaining.Count -and (Get-Date) -lt $finish)
        if ($remaining.Count) { throw "The VRAM of PID $($p.Id) is not released." }
    }
    if (Test-Path -LiteralPath $state) { Remove-Item -LiteralPath $state }
    [bool]$p
}

function Start-LlmServer {
    <# Purpose: start an engine on the target card only, under the thermal guard. Output: PID, duration, VRAM.
       Options: environment variables, health address, action at launch (receives the PID), -Deferred when the
       engine loads the model later or has no API (Ollama, Strata), -Interactive to talk to the engine by lines
       (the output then has a 'talk' object), RAM that the engine may not exceed (0: only watched). Errors: busy port, stop while loading, timeout exceeded, isolation
       violated. #>
    param([Parameter(Mandatory)][string]$Exe, [Parameter(Mandatory)][string[]]$Arguments,
        [Parameter(Mandatory)]$Machine, [Parameter(Mandatory)][int]$TimeoutS, [string]$Name = 'model',
        [hashtable]$Environment = @{}, [string]$Health = '/health', [scriptblock]$OnLaunch, [switch]$Deferred, [switch]$Interactive, [int]$RamCapMiB = 0)
    [void](Stop-LlmServer $Machine)
    $sock = New-Object Net.Sockets.TcpClient
    try { $sock.Connect($Machine.host, $Machine.port); $busy = $true } catch { $busy = $false } finally { $sock.Close() }
    if ($busy) { throw "Port $($Machine.port) is used by another program." }
    $log = Get-LlmPath 'state\server.log'
    $vars = @{ CUDA_DEVICE_ORDER = 'PCI_BUS_ID'; CUDA_VISIBLE_DEVICES = $Machine.gpuUuid } + $Environment; $before = @{}; $talk = $null
    try {
        foreach ($k in $vars.Keys) { $before[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, [string]$vars[$k]) }
        if ($Interactive) { $talk = New-Object LlmTalk($Exe, (Join-LlmArguments $Arguments), $log); $p = $talk.Process }
        else { $p = Start-Process -FilePath $Exe -ArgumentList (Join-LlmArguments $Arguments) -PassThru -WindowStyle Hidden `
            -WorkingDirectory (Split-Path -Parent $Exe) -RedirectStandardError $log -RedirectStandardOutput "$log.out" }
    } finally { foreach ($k in $before.Keys) { [Environment]::SetEnvironmentVariable($k, $before[$k]) } }
    [void]$p.Handle
    Write-LlmJson (Get-LlmPath 'state\server.json') ([ordered]@{ processId = $p.Id; executable = $Exe
        depart = $p.StartTime.ToString('s'); model = $Name; port = $Machine.port; arguments = $Arguments })
    if (-not $p.HasExited) { $p.PriorityClass = $Machine.priority }
    if ($RamCapMiB -gt 0) { try { [LlmRam]::Cap($p, [math]::Min(64, $RamCapMiB - 1), $RamCapMiB) } catch { [void](Stop-LlmServer $Machine); throw "RAM cap of $RamCapMiB MiB refused: $($_.Exception.Message)" } }
    if ($OnLaunch) { & $OnLaunch $p.Id }
    $stopwatch = [Diagnostics.Stopwatch]::StartNew()
    try {
        [void](Start-LlmGuard -ProcessId $p.Id -Machine $Machine)
        while ($Health) {
            if ($p.HasExited) {
                Assert-LlmTemperature
                $finish = (Get-Content -LiteralPath $log -Tail 8 -ErrorAction SilentlyContinue) -join "`n"
                throw "llama-server stopped while loading (code $($p.ExitCode)).`n$finish"
            }
            if ($stopwatch.Elapsed.TotalSeconds -gt $TimeoutS) { throw "Model not ready after $TimeoutS s." }
            try { $rep = Invoke-LlmHttp "http://$($Machine.host):$($Machine.port)$Health" $null 3; if ((Get-LlmProp $rep 'status' 'ok') -eq 'ok') { break } } catch { }
            Start-Sleep -Milliseconds 500
        }
        if (-not $Deferred) { Assert-LlmIsolation -ProcessId $p.Id -Uuid $Machine.gpuUuid }
    } catch { [void](Stop-LlmServer $Machine); throw }
    [pscustomobject]@{ process = $p; processId = $p.Id; talk = $talk; loadS = [math]::Round($stopwatch.Elapsed.TotalSeconds, 1); vramMiB = (Get-LlmGpu $Machine.gpuUuid).usedMiB }
}

# ----------------------------------------------------------------- Measurements ---

function Invoke-LlmHttp([string]$Url, $Body, [int]$TimeoutS) {
    # HttpClient: explicit timeout and guaranteed UTF-8, unlike Invoke-RestMethod in 5.1.
    $c = New-Object Net.Http.HttpClient; $c.Timeout = [TimeSpan]::FromSeconds($TimeoutS)
    try {
        if ($null -eq $Body) { $rep = $c.GetAsync($Url).GetAwaiter().GetResult() }
        else {
            $json = ConvertTo-Json -InputObject $Body -Depth 10 -Compress
            $rep = $c.PostAsync($Url, (New-Object Net.Http.StringContent($json, [Text.Encoding]::UTF8, 'application/json'))).GetAwaiter().GetResult()
        }
        $txt = [Text.Encoding]::UTF8.GetString($rep.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult())
        if (-not $rep.IsSuccessStatusCode) { throw "HTTP $([int]$rep.StatusCode) : $($txt.Substring(0, [math]::Min(300, $txt.Length)))" }
        $txt | ConvertFrom-Json
    } finally { $c.Dispose() }
}

$script:Counter = @{ requests = 0; read = 0; generated = 0 }
function Add-LlmTokenUsage([int]$Read, [int]$Generated) { $script:Counter.requests++; $script:Counter.read += $Read; $script:Counter.generated += $Generated }
function Get-LlmTokenUsage { [pscustomobject][ordered]@{ requests = $script:Counter.requests; readTokens = $script:Counter.read; generatedTokens = $script:Counter.generated; total = $script:Counter.read + $script:Counter.generated } }

function Invoke-LlmChat {
    <# Purpose: send a prompt and read the server measurements. Output: text, speeds, acceptance, duration. -Real
       keeps the model sampling instead of temperature 0. #>
    param([Parameter(Mandatory)]$Machine, [Parameter(Mandatory)][string]$Prompt, [Parameter(Mandatory)][int]$MaxTokens,
        [Parameter(Mandatory)][int]$TimeoutS, [int]$Seed = 42, [string]$Effort, [switch]$Real, [switch]$NoEnd)
    $body = @{ messages = @(@{ role = 'user'; content = $Prompt }); max_tokens = $MaxTokens; seed = $Seed; cache_prompt = $false }
    if ($Effort) { $body.reasoning_effort = $Effort }
    if (-not $Real) { $body.temperature = 0 }
    if ($NoEnd) { $body.ignore_eos = $true }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try { $r = Invoke-LlmHttp "http://$($Machine.host):$($Machine.port)/v1/chat/completions" $body $TimeoutS }
    catch { Assert-LlmTemperature; throw }
    $duration = $sw.Elapsed.TotalSeconds; $t = $r.timings
    Add-LlmTokenUsage $t.prompt_n $t.predicted_n
    $proposed = Get-LlmProp $t 'draft_n' 0; $accepted = Get-LlmProp $t 'draft_n_accepted' 0
    [pscustomobject]@{
        text = [string]$r.choices[0].message.content; finish = $r.choices[0].finish_reason; durationS = [math]::Round($duration, 2)
        promptTokens = $t.prompt_n; promptTokS = [math]::Round($t.prompt_per_second, 1); promptMs = [math]::Round($t.prompt_ms, 1)
        tokens = $t.predicted_n; genMs = [math]::Round($t.predicted_ms, 1); genTokS = [math]::Round($t.predicted_per_second, 2)
        acceptance = $(if ($proposed) { [math]::Round($accepted / $proposed, 3) } else { $null })
    }
}

function Get-LlmMedian([double[]]$ValueList) {
    if (-not $ValueList -or $ValueList.Count -eq 0) { throw 'Median impossible: no value.' }
    $v = @($ValueList | Sort-Object); $n = $v.Count
    if ($n % 2) { $v[($n - 1) / 2] } else { ($v[$n / 2 - 1] + $v[$n / 2]) / 2 }
}

$script:Quantities = @('vramMiB', 'temperatureC', 'powerW', 'clockMHz', 'memoryMHz', 'computeUsagePct', 'memoryUsagePct')
$script:Query = 'timestamp,memory.used,temperature.gpu,power.draw,clocks.sm,clocks.mem,utilization.gpu,utilization.memory,clocks_event_reasons.active'

function Start-LlmSampler {
    <# Purpose: read the card during a measurement, every bench.sensorMs milliseconds. Output: object to pass to
       Stop-LlmSampler. #>
    param([Parameter(Mandatory)]$Machine, [Parameter(Mandatory)][int]$PeriodMs)
    # An interrupted script leaves its sensor process orphaned, holding the file open. Only those
    # recognisable by our exact query on this card are closed.
    $signature = "-i $($Machine.gpuUuid) --query-gpu=$script:Query"
    Get-CimInstance Win32_Process -Filter "Name='nvidia-smi.exe'" | Where-Object { "$($_.CommandLine)".Contains($signature) } | ForEach-Object {
        $q = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
        if ($q) { Stop-Process -Id $q.Id -Force; [void]$q.WaitForExit(5000) }
    }
    $f = Get-LlmPath 'state\sensors.csv'
    if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f }
    $p = Start-Process nvidia-smi -PassThru -WindowStyle Hidden -RedirectStandardOutput $f -ArgumentList "$signature --format=csv,noheader,nounits -lms $PeriodMs"
    [pscustomobject]@{ process = $p; file = $f }
}

function Stop-LlmSampler {
    <# Purpose: stop the reading. Input: -Output, CSV file that keeps every raw reading. Output: minimum, mean and
       maximum of each quantity. #>
    param([Parameter(Mandatory)]$Sensor, [string]$Output)
    if (-not $Sensor.process.HasExited) { Stop-Process -Id $Sensor.process.Id -Force; [void]$Sensor.process.WaitForExit(5000) }
    $rows = @(Get-Content -LiteralPath $Sensor.file -ErrorAction SilentlyContinue)
    if ($Output) {
        [void](New-Item -ItemType Directory -Force (Split-Path -Parent $Output))
        [IO.File]::WriteAllLines($Output, [string[]](@("timestamp,$($script:Quantities -join ','),throttleReasons") + @($rows | ForEach-Object { $_ -replace ',\s+', ',' })))
    }
    ConvertFrom-LlmSensors $rows
}

function ConvertFrom-LlmSensors([AllowEmptyCollection()][string[]]$Rows) {
    <# Purpose: summarise the readings. Idle readings before and after the generation are excluded from the
       statistics; dips in the middle count. Output: nothing when no reading is valid. #>
    $inv = [Globalization.CultureInfo]::InvariantCulture; $nb = $script:Quantities.Count
    $v = @(foreach ($l in $Rows) {
        $c = @("$l" -split ',' | ForEach-Object { $_.Trim() }); $n = 0.0
        if ($c.Count -ne $nb + 2 -or $c[-1] -notmatch '^0x[0-9a-fA-F]+$') { continue }
        $x = @($c[1..$nb] | Where-Object { [double]::TryParse($_, 'Float', $inv, [ref]$n) } | ForEach-Object { [double]::Parse($_, $inv) })
        if ($x.Count -eq $nb) { , ($x + @([Convert]::ToInt64($c[-1], 16))) }
    })
    if ($v.Count -eq 0) { return $null }
    $active = @(0..($v.Count - 1) | Where-Object { $v[$_][5] -gt 0 })
    if ($active.Count) { $v = @($v[$active[0]..$active[-1]]) }
    $r = [ordered]@{ loadReadings = $v.Count }
    for ($i = 0; $i -lt $nb; $i++) {
        $m = $v | ForEach-Object { $_[$i] } | Measure-Object -Minimum -Maximum -Average
        $r[$script:Quantities[$i]] = [pscustomobject]@{ min = $m.Minimum; mean = [math]::Round($m.Average, 1); max = $m.Maximum }
    }
    # NVIDIA throttle reasons: 0x4 power limit, 0x80 hardware power brake; 0x20 and 0x40 heat.
    $part = { param($mask) [math]::Round(@($v | Where-Object { $_[$nb] -band $mask }).Count / $v.Count, 2) }
    $r.powerThrottleShare = & $part 0x84; $r.thermalThrottleShare = & $part 0x60
    [pscustomobject]$r
}

function Measure-LlmSpeed {
    <# Purpose: measure the generation speed. Output: overall speed (tokens / time, median per prompt), detail,
       sensors. A warm-up precedes the measurements. #>
    param([Parameter(Mandatory)]$Config, [switch]$Real, [string]$Readings, [int]$Repetitions = $Config.Bench.repetitions)
    $b = $Config.Bench; $m = $Config.Machine
    [void](Invoke-LlmChat $m 'Say hello.' 32 $b.requestTimeoutS)
    Wait-LlmCooling $m
    $sensor = Start-LlmSampler $m $b.sensorMs; $details = @()
    try {
        foreach ($p in $b.prompts) {
            $trials = @(1..$Repetitions | ForEach-Object { Invoke-LlmChat $m $p.text $b.maxTokens $b.requestTimeoutS -Seed ($b.seed + $_ - 1) -Effort $b.reasoningEffort -Real:$Real })
            $acc = @($trials | Where-Object { $null -ne $_.acceptance } | ForEach-Object { $_.acceptance })
            $details += [pscustomobject]@{ id = $p.id; genTokS = [math]::Round((Get-LlmMedian @($trials.genTokS)), 2)
                acceptance = $(if ($acc.Count) { Get-LlmMedian $acc } else { $null }); trials = @($trials.genTokS); tokens = @($trials.tokens) }
        }
    } finally { $s = Stop-LlmSampler $sensor $Readings }
    # Harmonic mean: equals the real speed for the same number of tokens per kind of text.
    $inv = ($details | ForEach-Object { 1 / $_.genTokS } | Measure-Object -Sum).Sum
    [pscustomobject]@{ genTokS = [math]::Round($details.Count / $inv, 2); details = $details; sensors = $s }
}

function Get-LlmOverview {
    <# Purpose: relate the speed, power and temperature of a trial. Input: trial (name, genTokS, details, sensors).
       Output: one overview row; admissible = false when the card exceeded its temperature or was throttled by
       heat. #>
    param([Parameter(Mandatory)]$Trial, [Parameter(Mandatory)]$Machine)
    $k = $Trial.sensors
    if (-not $k) { throw "No sensor reading for trial '$($Trial.name)'." }
    $hot = $k.temperatureC.max -gt $Machine.maxTemperatureC -or $k.thermalThrottleShare -gt 0
    [pscustomobject][ordered]@{
        trial = $Trial.name; tokS = $Trial.genTokS
        maxTokS = ($Trial.details | ForEach-Object { $_.trials } | Measure-Object -Maximum).Maximum
        meanPowerW = $k.powerW.mean; maxPowerW = $k.powerW.max
        meanTemperatureC = $k.temperatureC.mean; maxTemperatureC = $k.temperatureC.max
        joulesPerToken = [math]::Round($k.powerW.mean / $Trial.genTokS, 2)
        limit = $(if ($hot) { 'heat' } elseif ($k.powerThrottleShare -ge 0.5) { 'power' } else { 'no throttling' })
        admissible = -not $hot
    }
}

function Select-LlmBest {
    <# Purpose: choose a trial. Rule: reject the trials that failed or ran too hot; keep those within MinGain of the
       fastest; among them, take the one using the least energy per token. The current trial stays selected when
       no other gains MinGain. #>
    param([Parameter(Mandatory)]$Current, [Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Candidates, [Parameter(Mandatory)][double]$MinGain)
    $ok = @($Candidates | Where-Object { -not $_.error -and $_.overview.admissible -and $_.genTokS -ge $Current.genTokS * (1 + $MinGain) })
    if ($ok.Count -eq 0) { return $Current }
    $max = ($ok | Measure-Object genTokS -Maximum).Maximum
    $ok | Where-Object { $_.genTokS -ge $max * (1 - $MinGain) } | Sort-Object { $_.overview.joulesPerToken } | Select-Object -First 1
}

function Test-LlmAnswer {
    <# Purpose: judge an answer. Inputs: task (type json or regex, expected), text. Output: boolean. #>
    param([Parameter(Mandatory)]$Task, [AllowEmptyString()][string]$Text)
    switch ($Task.type) {
        'regex' { return [regex]::IsMatch(($Text -replace '\*', ''), $Task.expected) }
        'json' {
            try { $o = $Text.Trim() | ConvertFrom-Json } catch { return $false }
            foreach ($p in $Task.expected.PSObject.Properties) { if ((Get-LlmProp $o $p.Name) -ne $p.Value) { return $false } }
            return $true
        }
        default { throw "Unknown check type: $($Task.type)" }
    }
}

function Test-LlmCode {
    <# Purpose: run a Python answer against the hidden tests of a task. Inputs: coding configuration, task, text.
       Output: passed and reason. Details: the last code block is used; lib\code_check.py refuses any access to the
       computer. Errors: Python missing, or a fault of the checker itself. #>
    param([Parameter(Mandatory)]$Coding, [Parameter(Mandatory)]$Task, [AllowEmptyString()][string]$Text)
    $blocks = [regex]::Matches($Text, '(?s)```(?:python|py)?[ \t]*\r?\n(.*?)```')
    if (-not $blocks.Count) { return [pscustomobject]@{ passed = $false; reason = $(if ($Text -match '```') { 'TRUNCATED code block' } else { 'NO CODE BLOCK' }) } }
    $exe = if ($Coding.program -eq 'python') { Get-LlmPython } else { Get-Command $Coding.program -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Path }
    if (-not $exe) { throw "Program '$($Coding.program)' of config\coding.json not found." }
    $i = New-Object Diagnostics.ProcessStartInfo $exe, (Join-LlmArguments @('-I', '-B', (Get-LlmPath 'lib\code_check.py')))
    $i.UseShellExecute = $false; $i.CreateNoWindow = $true; $i.RedirectStandardInput = $true; $i.RedirectStandardOutput = $true; $i.WorkingDirectory = [IO.Path]::GetTempPath()
    $p = [Diagnostics.Process]::Start($i)
    try {
        $out = $p.StandardOutput.ReadToEndAsync()
        $b = $script:Utf8.GetBytes((ConvertTo-Json -Compress @{ code = $blocks[$blocks.Count - 1].Groups[1].Value; tests = $Task.tests })); $p.StandardInput.BaseStream.Write($b, 0, $b.Length); $p.StandardInput.Close()
        if (-not $p.WaitForExit($Coding.timeoutS * 1000)) { & taskkill.exe /PID $p.Id /T /F | Out-Null; return [pscustomobject]@{ passed = $false; reason = "TIMEOUT after $($Coding.timeoutS) s" } }
        if ($p.ExitCode -notin 0, 1, 2) { throw "Code checker failed (code $($p.ExitCode)): $($out.Result)" }
        [pscustomobject]@{ passed = $p.ExitCode -eq 0; reason = "$($out.Result)".Trim() }
    } finally { $p.Dispose() }
}

function Measure-LlmQuality {
    <# Purpose: measure the pass rate and the time per passed task, with the real sampling of the model. Tasks in
       config\quality.json. #>
    param([Parameter(Mandatory)]$Config)
    $q = $Config.Quality
    $res = @(foreach ($t in $q.tasks) {
        $r = Invoke-LlmChat $Config.Machine $t.prompt $q.maxTokens $Config.Bench.requestTimeoutS -Seed $Config.Bench.seed -Effort $q.reasoningEffort -Real
        [pscustomobject]@{ id = $t.id; passed = (Test-LlmAnswer $t $r.text); durationS = $r.durationS; tokens = $r.tokens
            answer = $r.text.Substring([math]::Max(0, $r.text.Length - 200)) }
    })
    $ok = @($res | Where-Object { $_.passed }).Count; $total = ($res | Measure-Object durationS -Sum).Sum
    [pscustomobject]@{ rate = [math]::Round($ok / $res.Count, 3); passedCount = $ok; total = $res.Count
        secondsPerPass = $(if ($ok) { [math]::Round($total / $ok, 2) } else { $null }); tasks = $res }
}

Export-ModuleMember -Function *-Llm*
