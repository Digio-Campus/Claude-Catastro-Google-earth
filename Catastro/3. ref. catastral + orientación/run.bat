@echo off
REM ============================================================
REM  Catastro 3D Extractor - Windows Setup + Runner
REM  Usage: run.bat <refcat> [output_dir]
REM  Example: run.bat 4258802XH6045N0002RP
REM ============================================================

SET REFCAT=%1
SET OUTPUT=%2

IF "%REFCAT%"=="" (
    echo.
    echo  Usage: run.bat ^<refcat^> [output_dir]
    echo  Example: run.bat 4258802XH6045N0002RP
    echo  Example: run.bat 9872023VH5797S0001WX .\output
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Catastro 3D Extractor
echo ============================================================
echo.

REM Check Python
where python >nul 2>&1
IF ERRORLEVEL 1 (
    echo ERROR: Python not found. Install from https://python.org
    pause
    exit /b 1
)

REM Check Node.js
where node >nul 2>&1
IF ERRORLEVEL 1 (
    echo ERROR: Node.js not found. Install from https://nodejs.org
    pause
    exit /b 1
)

REM Install Python deps if needed
pip show simplekml >nul 2>&1
IF ERRORLEVEL 1 (
    echo Installing Python dependencies...
    pip install simplekml
)

REM Run the extractor (it auto-installs Playwright on first run)
IF "%OUTPUT%"=="" (
    python catastro_extractor.py %REFCAT%
) ELSE (
    python catastro_extractor.py %REFCAT% %OUTPUT%
)

pause
