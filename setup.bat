@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo === EYE68 Development Setup ===

where py >nul 2>&1
if %errorlevel%==0 (
    for %%V in (3.12 3.11 3.10) do (
        py -%%V -c "import sys" >nul 2>&1
        if !errorlevel!==0 (
            set "PY_CMD=py -%%V"
            goto :found_py
        )
    )
)
where python >nul 2>&1
if %errorlevel%==0 (
    set "PY_CMD=python"
    goto :found_py
)

echo ERROR: Python 3.10, 3.11, or 3.12 is required for development setup.
exit /b 1

:found_py
echo Using interpreter: %PY_CMD%

if not exist ".venv\Scripts\python.exe" (
    echo Creating .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 exit /b 1
)

echo Installing runtime and packaging dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

if "%1"=="--with-build" (
    ".venv\Scripts\python.exe" -m pip install "nuitka>=2.5" ordered-set zstandard "pyinstaller>=6.10" "pillow>=10.0" "onnxruntime>=1.18"
    if errorlevel 1 exit /b 1
)

if not exist "models" mkdir "models"
if not exist "models\face_landmarker.task" (
    echo Downloading MediaPipe Face Landmarker model for offline use ...
    powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task' -OutFile 'models\face_landmarker.task' -UseBasicParsing"
    if errorlevel 1 exit /b 1
)

if not exist "models\hand_landmarker.task" (
    echo Downloading MediaPipe Hand Landmarker model for offline gesture tracking ...
    powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task' -OutFile 'models\hand_landmarker.task' -UseBasicParsing"
    if errorlevel 1 exit /b 1
)

if not exist "models\mobileone_s0_gaze.onnx" (
    echo Downloading MobileOne-S0 Gaze360 ONNX model for hybrid neural gaze tracking ...
    powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://github.com/yakhyo/gaze-estimation/releases/download/weights/mobileone_s0_gaze.onnx' -OutFile 'models\mobileone_s0_gaze.onnx' -UseBasicParsing"
    if errorlevel 1 exit /b 1
)

if not exist "assets\eye68.ico" (
    ".venv\Scripts\python.exe" "assets\make_icon.py"
)

echo.
echo Setup complete. Run EYE68 in dev mode with: run-dev.bat
echo Build a standalone installer with: build.bat
endlocal
