@echo off
setlocal enabledelayedexpansion

echo ============================================
echo   Building WhoPrint Windows Executable
echo ============================================

set "ROOT_DIR=%CD%"
set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo [1/5] Generating WhoPrint icon and PNG assets...
"%PYTHON_EXE%" utils\generate_assets.py
if errorlevel 1 (
    echo ERROR: Asset generation failed.
    exit /b 1
)

echo [2/5] Running automated test suite...
"%PYTHON_EXE%" -m pytest -v
if errorlevel 1 (
    echo ERROR: Tests failed. Aborting build.
    exit /b 1
)

echo [3/5] Cleaning previous build artifacts...
if exist "build" rmdir /s /q "build"
if exist "dist\WhoPrint" rmdir /s /q "dist\WhoPrint"
if exist "dist\WhoPrint.exe" del /f /q "dist\WhoPrint.exe"

echo [4/5] Building one-folder distribution for dependency verification...
"%PYTHON_EXE%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    --onedir ^
    --distpath "build\onedir_dist" ^
    --workpath "build\onedir_work" ^
    --specpath "build" ^
    --name "WhoPrint" ^
    --icon "%ROOT_DIR%\assets\logo.ico" ^
    --add-data "%ROOT_DIR%\assets;assets" ^
    --add-data "%ROOT_DIR%\database\schema.sql;database" ^
    --collect-data "customtkinter" ^
    --hidden-import "zk" ^
    --hidden-import "openpyxl" ^
    --hidden-import "PIL._tkinter_finder" ^
    "%ROOT_DIR%\main.py"

if errorlevel 1 (
    echo ERROR: PyInstaller one-folder build failed.
    exit /b 1
)

if not exist "build\onedir_dist\WhoPrint\WhoPrint.exe" (
    echo ERROR: One-folder executable missing.
    exit /b 1
)

echo [5/5] Building standalone one-file dist\WhoPrint.exe...
"%PYTHON_EXE%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    --onefile ^
    --distpath "dist" ^
    --workpath "build\onefile_work" ^
    --specpath "build" ^
    --name "WhoPrint" ^
    --icon "%ROOT_DIR%\assets\logo.ico" ^
    --add-data "%ROOT_DIR%\assets;assets" ^
    --add-data "%ROOT_DIR%\database\schema.sql;database" ^
    --collect-data "customtkinter" ^
    --hidden-import "zk" ^
    --hidden-import "openpyxl" ^
    --hidden-import "PIL._tkinter_finder" ^
    "%ROOT_DIR%\main.py"

if errorlevel 1 (
    echo ERROR: PyInstaller one-file build failed.
    exit /b 1
)

echo ============================================
echo   Build Complete: dist\WhoPrint.exe
echo ============================================
exit /b 0
