# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

param([int]$Id,[string]$Csv,[int]$MaxRam,[int]$MaxShared)
Import-Module "$PSScriptRoot\..\lib\LlmTools.psm1" -Force; Import-Module "$PSScriptRoot\..\lib\LlmBench.psm1" -Force
$x = Start-BenchMemory $Id $Csv 500 $MaxRam $MaxShared; while (Get-Process -Id $Id -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 300 }; $x.ps.Stop()
