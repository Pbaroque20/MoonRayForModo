# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
# rhea_nrc.dll (rhea/nrc/CMakeLists.txt) with Visual C++ 2022 Build Tools, Ninja and nvcc. tiny-cuda-nn's source and a
# CUDA folder (the toolchain's nvcc, cudart and nvrtc archives merged) come from downloads/nrc. Then nrc_selftest.exe
# with MinGW, which loads the DLL as the XPU2 session will.
# Usage: build_nrc.ps1 [-Arch 86] [-Out <folder>]
param([string]$Arch = '86', [string]$Out = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot)
if (-not $Out) { $Out = Join-Path $root 'test-results\nrc\build' }
$tcnn = Join-Path $root 'downloads\nrc\tiny-cuda-nn'
$cuda = Join-Path $root 'downloads\nrc\cuda-12.8'
$vs = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools'
$cmake = "$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
$ninja = "$vs\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe"
foreach ($p in $tcnn, "$cuda\bin\nvcc.exe", $cmake, $ninja) { if (-not (Test-Path $p)) { throw "missing: $p" } }
New-Item -ItemType Directory -Force $Out | Out-Null
$src = $PSScriptRoot -replace '\\', '/'
$t = $tcnn -replace '\\', '/'
$c = $cuda -replace '\\', '/'
$configure = "`"$cmake`" -S `"$src`" -B `"$Out`" -G Ninja -DCMAKE_MAKE_PROGRAM=`"$($ninja -replace '\\','/')`" -DCMAKE_BUILD_TYPE=Release " +
             "-DCMAKE_CUDA_COMPILER=`"$c/bin/nvcc.exe`" -DCUDAToolkit_ROOT=`"$c`" -DCMAKE_CUDA_ARCHITECTURES=$Arch -DTCNN_CUDA_ARCHITECTURES=$Arch " +
             "-DTCNN_SOURCE=`"$t`" -DTCNN_BUILD_WITH_RTC=OFF -DTCNN_ALLOW_CUBLAS_CUSOLVER=OFF"
$build = "`"$cmake`" --build `"$Out`" --config Release"
# PATH: the CUDA folder's bin for nvcc's own tools; vcvars64 for cl, link and the Windows SDK.
$line = "set `"PATH=$cuda\bin;%PATH%`" && set `"CUDA_PATH=$cuda`" && call `"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul && $configure && $build"
# Native tools write warnings to stderr (vcvars: vswhere.exe not found): not errors here; the exit code decides.
$ErrorActionPreference = 'Continue'
cmd /c "$line 2>&1"
if ($LASTEXITCODE -ne 0) { throw "rhea_nrc.dll: build failed ($LASTEXITCODE)" }
$dll = Join-Path $Out 'rhea_nrc.dll'
if (-not (Test-Path $dll)) { throw "rhea_nrc.dll not made" }
# The self-test, MinGW (as the session).
$gxx = Join-Path $root 'toolchain\msys64\ucrt64\bin\g++.exe'
$env:PATH = (Split-Path $gxx) + ';' + $env:PATH
& $gxx -O2 -std=c++17 -I $PSScriptRoot (Join-Path $PSScriptRoot 'nrc_selftest.cc') -o (Join-Path $Out 'nrc_selftest.exe')
if ($LASTEXITCODE -ne 0) { throw "nrc_selftest: compile failed" }
Write-Output "rhea_nrc.dll: $dll"
