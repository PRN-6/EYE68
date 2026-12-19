@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo ERROR: .venv not found. Run setup.bat --with-build first.
    exit /b 1
)

if not exist "models\face_landmarker.task" (
    echo ERROR: models\face_landmarker.task is missing. Run setup.bat first.
    exit /b 1
)

if not exist "assets\eye68.ico" (
    echo Generating application icon...
    "%PY%" assets\make_icon.py
    if errorlevel 1 exit /b 1
)

set "MODE=%1"
if "%MODE%"=="" set "MODE=auto"

if exist "build" rmdir /s /q "build"
if exist "dist\EYE68" rmdir /s /q "dist\EYE68"
mkdir "dist" 2>nul

set "BUILT_OK=0"
set "BUILDER_USED="

if /i "%MODE%"=="pyinstaller" goto :try_pyinstaller

:try_nuitka
echo === Step 1: Compiling standalone executable with Nuitka ===
for /f "delims=" %%D in ('"%PY%" -c "import mediapipe, os; print(os.path.join(os.path.dirname(mediapipe.__file__), 'tasks', 'c', 'libmediapipe.dll'))"') do set "MP_DLL=%%D"
set "MP_DLL_ARG="
if exist "%MP_DLL%" set "MP_DLL_ARG=--include-data-files=%MP_DLL%=mediapipe\tasks\c\libmediapipe.dll"

"%PY%" -m nuitka ^
    --standalone ^
    --msvc=latest ^
    --assume-yes-for-downloads ^
    --windows-console-mode=disable ^
    --enable-plugin=pyside6 ^
    --windows-icon-from-ico=assets\eye68.ico ^
    --company-name=EYE68 ^
    --product-name=EYE68 ^
    --file-version=0.1.0.0 ^
    --product-version=0.1.0.0 ^
    --file-description="EYE68 Eye-Controlled Virtual Cursor" ^
    --output-dir=build\nuitka ^
    --output-filename=EYE68.exe ^
    --include-data-files=models\face_landmarker.task=models\face_landmarker.task ^
    --include-data-files=models\hand_landmarker.task=models\hand_landmarker.task ^
    --include-data-files=models\mobileone_s0_gaze.onnx=models\mobileone_s0_gaze.onnx ^
    --include-data-dir=assets=assets ^
    --include-data-files=THIRD_PARTY_NOTICES.txt=THIRD_PARTY_NOTICES.txt ^
    --include-data-files=LICENSE=LICENSE ^
    %MP_DLL_ARG% ^
    --include-package=mediapipe.tasks.python.vision ^
    --include-package-data=mediapipe ^
    --include-package=onnxruntime ^
    --include-package-data=onnxruntime ^
    --nofollow-import-to=pytest,tkinter,matplotlib,sounddevice,pandas,pyarrow,IPython,notebook,sqlalchemy,streamlit,altair,openai,litellm,torch,tensorflow,faster_whisper,ctranslate2,mediapipe.tasks.python.test,numpy.tests,scipy.tests,sklearn.tests,PIL.tests,onnxruntime.transformers,onnxruntime.tools ^
    main.py

if !errorlevel!==0 if exist "build\nuitka\main.dist\EYE68.exe" (
    move /y "build\nuitka\main.dist" "dist\EYE68" >nul
    set "BUILT_OK=1"
    set "BUILDER_USED=nuitka"
    goto :verify_bundle
)

echo WARNING: Nuitka build failed.
if /i "%MODE%"=="nuitka" exit /b 1
echo === Falling back to PyInstaller ===

:try_pyinstaller
"%PY%" -m PyInstaller --noconfirm --clean packaging\eye68.spec
if !errorlevel!==0 if exist "dist\EYE68\EYE68.exe" (
    set "BUILT_OK=1"
    set "BUILDER_USED=pyinstaller"
    goto :verify_bundle
)

echo ERROR: Both Nuitka and PyInstaller builds failed.
exit /b 1

:verify_bundle
echo.
echo === Build succeeded with %BUILDER_USED%: dist\EYE68\EYE68.exe ===

echo Running compiled self-test...
if exist "dist\selftest.json" del /f /q "dist\selftest.json"
start /wait "" "dist\EYE68\EYE68.exe" --self-test --self-test-out "dist\selftest.json"
if errorlevel 1 (
    echo ERROR: Compiled executable self-test failed. See dist\selftest.json
    if /i "%MODE%"=="auto" if "%BUILDER_USED%"=="nuitka" (
        echo Retrying with PyInstaller fallback due to Nuitka runtime issue...
        if exist "dist\EYE68" rmdir /s /q "dist\EYE68"
        goto :try_pyinstaller
    )
    exit /b 1
)

echo === Step 2: Building Inno Setup installer (EYE68-Setup-x64.exe) ===
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    where iscc >nul 2>&1
    if !errorlevel!==0 for /f "delims=" %%I in ('where iscc') do set "ISCC=%%I"
)

if defined ISCC (
    "%ISCC%" /DSourceDir="dist\EYE68" installer.iss
    if errorlevel 1 exit /b 1
    echo.
    echo Installer ready: dist\EYE68-Setup-x64.exe
) else (
    echo WARNING: Inno Setup (ISCC.exe) not found. Install Inno Setup 6 to build dist\EYE68-Setup-x64.exe.
)

echo Build pipeline finished (%BUILDER_USED%).
endlocal
