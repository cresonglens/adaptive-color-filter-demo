@echo off
setlocal
cd /d "%~dp0"

rem Prefer the Python 3.15 path shown by the Python install manager.
set "PYTHON_EXE=%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe"
if exist "%PYTHON_EXE%" goto python_found

rem Fall back to python.exe on PATH.
where python >nul 2>nul
if errorlevel 1 goto python_missing
set "PYTHON_EXE=python"

:python_found
echo Checking Python 3.15...
"%PYTHON_EXE%" -c "import sys; print(sys.version); raise SystemExit(0 if sys.version_info[:2] == (3, 15) else 1)"
if errorlevel 1 goto python_failed

if exist "venv\Scripts\python.exe" goto check_venv
echo Creating virtual environment...
"%PYTHON_EXE%" -m venv venv
if errorlevel 1 goto setup_failed

:check_venv
venv\Scripts\python.exe -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 15) else 1)" >nul 2>nul
if errorlevel 1 goto wrong_venv

echo Installing or checking dependencies. This can take several minutes...
venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto setup_failed
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto setup_failed

echo.
echo Starting the app. Keep this window open.
echo When Uvicorn says it is running, open http://127.0.0.1:8000
echo The first image may take time while the segmentation model downloads.
echo.
venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto server_failed
echo The server has stopped.
pause
exit /b 0

:python_missing
echo Python was not found. Install Python 3.15 or add python.exe to PATH.
pause
exit /b 1

:python_failed
echo Could not run Python 3.15. Check the Python installation path.
pause
exit /b 1

:wrong_venv
echo The existing venv was created with a different Python version.
echo Delete the venv folder in this project, then run this file again.
pause
exit /b 1

:setup_failed
echo Setup failed. Read the error above. Python 3.15 may not have compatible PyTorch packages yet.
pause
exit /b 1

:server_failed
echo The backend stopped with an error. Read the error above.
pause
exit /b 1
