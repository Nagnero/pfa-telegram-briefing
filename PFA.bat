@echo off
rem PFA desktop app launcher (run from source; the installed app does not use this file).
rem - Needs Node.js (https://nodejs.org).
rem - Installs desktop components (npm install) when missing or when package-lock.json changed.
rem - Builds the screen (npm run build) when missing or when any renderer source is newer than the build.
rem - Creates the Python environment when missing (conda environment pfa, else a Python 3.12 venv in %LOCALAPPDATA%\PFA\venv).
rem - Installs core Python packages when missing or when requirements.txt changed since the last install.
setlocal
cd /d "%~dp0desktop"
where node >nul 2>&1
if errorlevel 1 goto nonode
where npm >nul 2>&1
if errorlevel 1 goto nonode
if not exist "node_modules\electron" goto install
if not exist "node_modules\vite" goto install
powershell -NoProfile -Command "if ((Get-Item 'package-lock.json').LastWriteTime -gt (Get-Item 'node_modules\.package-lock.json' -ErrorAction SilentlyContinue).LastWriteTime) { exit 1 }" >nul 2>&1
if errorlevel 1 goto install
goto build
:install
echo Installing PFA desktop components. Please wait...
call npm install --no-fund --no-audit
if errorlevel 1 (
  echo.
  echo [Error] Could not install components. Check your internet connection and Node.js, then try again.
  pause
  exit /b 1
)
:build
if not exist "renderer\dist\index.html" goto dobuild
powershell -NoProfile -Command "$b=(Get-Item 'renderer\dist\index.html').LastWriteTime; $n=@(Get-ChildItem -Recurse -File 'renderer\src','renderer\public' -ErrorAction SilentlyContinue) + @(Get-Item 'renderer\index.html','renderer\vite.config.*','renderer\tsconfig.json','package.json' -ErrorAction SilentlyContinue) | Where-Object { $_.LastWriteTime -gt $b } | Select-Object -First 1; if ($n) { exit 1 }" >nul 2>&1
if not errorlevel 1 goto run
:dobuild
echo Building the PFA screen. Please wait...
call npm run build
if errorlevel 1 (
  echo.
  echo [Error] Could not build the PFA screen. Run "npm run build" in the desktop folder to see the details.
  pause
  exit /b 1
)
:run
rem Python: PFA_PYTHON, else conda environment pfa, else the venv; none of them -> create one.
set "PFA_PY=%PFA_PYTHON%"
if not "%PFA_PY%"=="" goto havepy
set "PFA_PY=%USERPROFILE%\anaconda3\envs\pfa\python.exe"
if exist "%PFA_PY%" goto havepy
set "PFA_PY=%LOCALAPPDATA%\PFA\venv\Scripts\python.exe"
if exist "%PFA_PY%" goto havepy
call :makepy
if errorlevel 1 (
  echo.
  echo [Error] Could not create the Python environment. Install Anaconda or Python 3.12 ^(https://www.python.org/downloads/^), then run PFA.bat again.
  pause
  exit /b 1
)
:havepy
if not exist "%PFA_PY%" (
  echo.
  echo [Error] Python not found: "%PFA_PY%"
  pause
  exit /b 1
)
rem The app looks for the conda environment under %USERPROFILE%\anaconda3 only, so always tell it which Python to use.
set "PFA_PYTHON=%PFA_PY%"
set "PFA_REQ=%~dp0requirements.txt"
set "PFA_REQ_DONE=%LOCALAPPDATA%\PFA\requirements.installed.txt"
"%PFA_PY%" -c "import kiwipiepy, fastapi, telethon" >nul 2>&1
if errorlevel 1 goto pip
if not exist "%PFA_REQ_DONE%" goto pip
fc /b "%PFA_REQ%" "%PFA_REQ_DONE%" >nul 2>&1
if not errorlevel 1 goto start
:pip
echo Installing PFA core packages. Please wait...
"%PFA_PY%" -m pip install -r "%PFA_REQ%"
if errorlevel 1 (
  echo.
  echo [Error] Could not install core packages. Run: "%PFA_PY%" -m pip install -r requirements.txt
  pause
  exit /b 1
)
if not exist "%LOCALAPPDATA%\PFA" mkdir "%LOCALAPPDATA%\PFA"
copy /y "%PFA_REQ%" "%PFA_REQ_DONE%" >nul
:start
start "" "node_modules\electron\dist\electron.exe" .
endlocal
exit /b 0

:nonode
echo.
echo [Error] Node.js is required to run PFA from source. Install it from https://nodejs.org (LTS), open a new window, and run PFA.bat again.
echo To use PFA without Node.js, install it with the installer instead.
pause
exit /b 1

:makepy
rem Creates the Python 3.12 environment: conda first (environment pfa), then a venv from the py launcher.
set "CONDA="
for /f "delims=" %%C in ('where conda 2^>nul') do if not defined CONDA set "CONDA=%%C"
if not defined CONDA if exist "%USERPROFILE%\anaconda3\condabin\conda.bat" set "CONDA=%USERPROFILE%\anaconda3\condabin\conda.bat"
if not defined CONDA if exist "%USERPROFILE%\miniconda3\condabin\conda.bat" set "CONDA=%USERPROFILE%\miniconda3\condabin\conda.bat"
if not defined CONDA if exist "%LOCALAPPDATA%\anaconda3\condabin\conda.bat" set "CONDA=%LOCALAPPDATA%\anaconda3\condabin\conda.bat"
if not defined CONDA if exist "%LOCALAPPDATA%\miniconda3\condabin\conda.bat" set "CONDA=%LOCALAPPDATA%\miniconda3\condabin\conda.bat"
if not defined CONDA if exist "%ProgramData%\anaconda3\condabin\conda.bat" set "CONDA=%ProgramData%\anaconda3\condabin\conda.bat"
if not defined CONDA if exist "%ProgramData%\miniconda3\condabin\conda.bat" set "CONDA=%ProgramData%\miniconda3\condabin\conda.bat"
if not defined CONDA goto makevenv
echo Creating conda environment pfa ^(a few minutes, first time only^)...
call "%CONDA%" create -y -n pfa python=3.12
if errorlevel 1 exit /b 1
set "PFA_PY="
for /f "delims=" %%P in ('call "%CONDA%" run -n pfa python -c "import sys;print(sys.executable)" 2^>nul') do set "PFA_PY=%%P"
if defined PFA_PY if exist "%PFA_PY%" exit /b 0
exit /b 1
:makevenv
where py >nul 2>&1
if errorlevel 1 exit /b 1
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 exit /b 1
echo Creating Python virtual environment...
py -3.12 -m venv "%LOCALAPPDATA%\PFA\venv"
if errorlevel 1 exit /b 1
set "PFA_PY=%LOCALAPPDATA%\PFA\venv\Scripts\python.exe"
if not exist "%PFA_PY%" exit /b 1
exit /b 0
