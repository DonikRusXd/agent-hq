@echo off
setlocal DisableDelayedExpansion
rem Use only in an extracted trusted Agent HQ release; no administrator rights needed.
pushd "%~dp0.." || exit /b 1
if not exist "hq.py" goto missing_files
where.exe py.exe >nul 2>nul
if not errorlevel 1 (
    py.exe -3 -c "import sqlite3,sys;sys.exit(sys.version_info[:2] < (3,10))" >nul 2>nul
    if not errorlevel 1 goto found_py
)
where.exe python.exe >nul 2>nul
if not errorlevel 1 (
    python.exe -c "import sqlite3,sys;sys.exit(sys.version_info[:2] < (3,10))" >nul 2>nul
    if not errorlevel 1 goto found_python
)
echo Agent HQ needs Python 3.10 or later with SQLite. Then open this launcher again.
goto failed

:found_py
set "interpreter=py.exe -3"
goto launch
:found_python
set "interpreter=python.exe"
:launch
if /i "%~1"=="--check" goto checked
rem Do not override the runtime default or the caller's JARVIS_HQ_DATA_DIR.
echo Open the local address printed below. To stop, press Ctrl+C here.
%interpreter% -B hq.py serve --port 0
if errorlevel 1 goto failed
goto done
:checked
echo Agent HQ: Python and SQLite are available.
%interpreter% -B -c "import hq; print(hq.data_dir())"
if errorlevel 1 goto failed
:done
popd
exit /b 0

:missing_files
echo Extract the whole ZIP to a folder first. hq.py was not found.
:failed
if /i not "%~1"=="--check" pause
popd
exit /b 1
