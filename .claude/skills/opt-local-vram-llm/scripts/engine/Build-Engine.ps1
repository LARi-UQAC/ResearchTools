# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

<#
.SYNOPSIS
    Builds and installs an engine that has no published Windows version (ik_llama.cpp, strata-turing), reproducibly.
.DESCRIPTION
    Everything is pinned in config\engines.json: repository, commit, patches with their fingerprints, options. The
    CUDA kit is extracted from the official NVIDIA archives, checked by SHA-256, with nothing installed in Windows.
    Required: git, CMake, Ninja and the Visual Studio Build Tools. Duration: 5 to 60 minutes depending on the engine.
.EXAMPLE
    .\Build-Engine.ps1 -Name ik_llama.cpp -DryRun
.EXAMPLE
    .\Build-Engine.ps1 -Name strata-qwen4-rtx8000 -Tasks 3 -Priority BelowNormal   # beside other work
.NOTES
    Exit codes: 0 engine installed, 1 error. The full log is state\build-<name>.log.
#>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Name, [string]$Root, [int]$Tasks, [ValidateSet('Normal', 'BelowNormal', 'High')][string]$Priority, [switch]$DryRun)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Import-Module (Join-Path $PSScriptRoot 'lib\LlmTools.psm1') -Force

function Invoke-Tool([string]$Exe, [string[]]$Arguments) {
    # git writes its progress to stderr: only the exit code matters.
    $before = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Out-Host } finally { $ErrorActionPreference = $before }
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed (code $LASTEXITCODE): $($Arguments -join ' ')" }
}
function Get-File([string]$Url, [string]$FilePath, [string]$Sha) {
    # Downloads when missing, then checks the fingerprint in every case.
    if (-not (Test-Path -LiteralPath $FilePath)) { Invoke-Tool 'curl.exe' @('-fsSL', '--retry', '3', '--max-time', '1800', '-o', $FilePath, $Url) }
    if ($Sha -and (Get-FileHash -LiteralPath $FilePath -Algorithm SHA256).Hash -ne $Sha) { throw "Unexpected fingerprint: $FilePath. File not used." }
}

try {
    if (-not $Root) { $Root = Get-LlmHome }
    $cfg = Get-LlmConfig; $d = Get-LlmProp $cfg.Engines $Name
    if (-not $d) { throw "Engine '$Name' is missing from config\engines.json." }
    $c = Get-LlmProp $d 'build'; if (-not $c) { throw "$Name is not built here: it is downloaded or already installed." }
    $t = $cfg.Engines.cudaKit; if (-not $Tasks) { $Tasks = $t.tasks }; if (-not $Priority) { $Priority = $cfg.Machine.priority }
    $downloads = $cfg.Machine.downloadsFolder
    $src = Join-Path $Root "sources\$Name"; $bld = Join-Path $Root "build\$Name"; $dest = Join-Path $cfg.Machine.enginesFolder "$Name\$($d.version)"
    Write-Host "Sources : $($c.repository) @ $($c.commit)`nCompilation : $bld`nInstallation : $dest"
    foreach ($o in 'git', 'cmake', 'ninja') { if (-not (Get-Command $o -ErrorAction SilentlyContinue)) { throw "Missing tool: $o" } }
    if (-not (Test-Path -LiteralPath $t.vcvars)) { throw "Visual Studio Build Tools are missing: $($t.vcvars)" }
    if ($DryRun) { Write-Host '[dry run] Nothing is downloaded or built.'; exit 0 }
    [void](New-Item -ItemType Directory -Force -Path $downloads, (Join-Path $Root 'sources'), $bld, $dest)

    if (-not (Test-Path -LiteralPath (Join-Path $t.folder 'bin\nvcc.exe'))) {
        Write-Host "CUDA kit in $($t.folder)"
        $mf = Join-Path $downloads 'cuda-manifest.json'; Get-File $t.manifest $mf ''; $man = Read-LlmJson $mf
        foreach ($k in $t.components) {
            $w = $man.$k.'windows-x86_64'; $zip = Join-Path $downloads (Split-Path -Leaf $w.relative_path); Get-File ($t.base + $w.relative_path) $zip $w.sha256
            $x = Join-Path $downloads "_excerpt-$k"; Expand-Archive -LiteralPath $zip -DestinationPath $x -Force
            foreach ($r in Get-ChildItem -LiteralPath $x -Directory) { [void](New-Item -ItemType Directory -Force $t.folder); Copy-Item -Path (Join-Path $r.FullName '*') -Destination $t.folder -Recurse -Force }
            Remove-Item -LiteralPath $x -Recurse -Force
        }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $src '.git'))) {
        Invoke-Tool 'git' @('init', '-q', $src); Invoke-Tool 'git' @('-C', $src, 'remote', 'add', 'origin', $c.repository)
        Invoke-Tool 'git' @('-C', $src, 'fetch', '-q', '--depth', '1', 'origin', $c.commit); Invoke-Tool 'git' @('-C', $src, 'checkout', '-q', 'FETCH_HEAD')
        # Patches applied in order: 'url' for a public patch, 'file' for a patch of this project.
        foreach ($p in @(Get-LlmProp $c 'patches' | Where-Object { $_ })) {
            $local = Get-LlmProp $p 'file'; $f = if ($local) { Get-LlmPath $local } else { Join-Path $downloads $p.name }
            if ($local -and -not (Test-Path -LiteralPath $f)) { throw "Missing patch: $f" }
            Get-File (Get-LlmProp $p 'url') $f $p.sha256; Invoke-Tool 'git' @('-C', $src, 'apply', $f)
        }
    }
    if ((& git -C $src rev-parse HEAD) -ne $c.commit) { throw "Folder $src is not at commit $($c.commit)." }

    # An engine that also runs on the laptop card names its own list of architectures.
    $arch = Get-LlmProp $c 'architecture'; if (-not $arch) { $arch = $t.architecture }
    $cuda = $t.folder -replace '\\', '/'; $sourceDir = (Join-Path $src $c.subfolder).TrimEnd('\'); $log = Get-LlmPath "state\build-$Name.log"; $cmd = Get-LlmPath "state\build-$Name.cmd"
    [void](New-Item -ItemType Directory -Force (Split-Path -Parent $log))
    [IO.File]::WriteAllLines($cmd, [string[]]@('@echo off', "call `"$($t.vcvars)`" -vcvars_ver=$($t.vcvarsVersion) >nul || exit /b 1", "set `"CUDA_PATH=$($t.folder)`"", "set `"PATH=$($t.folder)\bin;%PATH%`"",
        "cmake -G Ninja -S `"$sourceDir`" -B `"$bld`" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=$arch -DCMAKE_CUDA_COMPILER=$cuda/bin/nvcc.exe -DCUDAToolkit_ROOT=$cuda $($c.options -join ' ') || exit /b 1", "cmake --build `"$bld`" --target $($c.target) -j $Tasks || exit /b 1"), [Text.Encoding]::Default)
    Write-Host "Build running. Log: $log"
    $p = Start-Process cmd.exe -ArgumentList "/c `"`"$cmd`" > `"$log`" 2>&1`"" -WindowStyle Hidden -PassThru; [void]$p.Handle; $p.PriorityClass = $Priority; $p.WaitForExit()
    if ($p.ExitCode -ne 0) { throw "Build failed (code $($p.ExitCode)).`n$((Get-Content -LiteralPath $log -Tail 12) -join "`n")" }

    $prod = Join-Path $bld $c.products
    Get-ChildItem -LiteralPath $prod -File | Where-Object { $_.Extension -in '.exe', '.dll' } | Copy-Item -Destination $dest -Force
    Get-ChildItem -LiteralPath (Join-Path $t.folder 'bin') -Recurse -File | Where-Object { $_.Name -match '^(cublas|cublasLt|cudart)64_\d+\.dll$' } | Copy-Item -Destination $dest -Force
    $exe = Join-Path $dest $d.executable; if (-not (Test-Path -LiteralPath $exe)) { throw "Executable missing after the build: $exe" }
    Invoke-Tool $exe @('--version')  # llama.cpp prints its version on the error stream
    Write-Host "Installed: $exe`nSHA-256: $((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash)" -ForegroundColor Green
    exit 0
} catch { Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
