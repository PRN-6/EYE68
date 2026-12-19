<#
.SYNOPSIS
    EYE68 Phase 1 Windows setup script.
    Creates a local .venv (Python 3.10-3.12), installs dependencies, and downloads
    the MediaPipe Face Landmarker model locally so EYE68 runs 100% offline.
#>

param(
    [switch]$RunTests
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "=== EYE68 Phase 1 Setup ===" -ForegroundColor Green

# Locate a compatible Python interpreter (3.10, 3.11, or 3.12).
$PythonExe = $null
foreach ($ver in @("3.12", "3.11", "3.10")) {
    try {
        $found = & py "-$ver" -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $found) {
            $PythonExe = $found.Trim()
            break
        }
    } catch {}
}
if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        $verCheck = & $cmd.Source -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
        if ($verCheck -match "^3\.(10|11|12)$") {
            $PythonExe = $cmd.Source
        }
    }
}
if (-not $PythonExe) {
    throw "Python 3.10, 3.11, or 3.12 is required. Install Python 3.12 for Windows and re-run."
}
Write-Host "Using Python: $PythonExe"

if (-not (Test-Path "$RepoRoot\.venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment at .venv ..."
    & $PythonExe -m venv "$RepoRoot\.venv"
}

$VenvPy = "$RepoRoot\.venv\Scripts\python.exe"
Write-Host "Upgrading pip and installing dependencies ..."
& $VenvPy -m pip install --upgrade pip
& $VenvPy -m pip install -r "$RepoRoot\requirements.txt"

# Download MediaPipe Face Landmarker task bundle once for offline operation.
$ModelDir = "$RepoRoot\models"
$ModelPath = "$ModelDir\face_landmarker.task"
if (-not (Test-Path $ModelDir)) {
    New-Item -ItemType Directory -Force -Path $ModelDir | Out-Null
}
if (-not (Test-Path $ModelPath)) {
    $Url = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task"
    Write-Host "Downloading MediaPipe Face Landmarker model for offline use ..."
    Invoke-WebRequest -Uri $Url -OutFile $ModelPath -UseBasicParsing
    Write-Host "Saved model to $ModelPath"
} else {
    Write-Host "Model already present at $ModelPath"
}

if ($RunTests) {
    Write-Host "Running unit tests ..."
    & $VenvPy -m pytest
}

Write-Host "`nSetup complete! Launch EYE68 with:" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\python.exe main.py"
