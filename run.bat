@echo off
rem Starts DepositIQ on this computer. Windows.
cd /d "%~dp0"
echo.
echo  DepositIQ - getting ready. The first start takes 1 to 3 minutes.
echo.
if not exist .venv (
  echo  Step 1 of 3: creating a private Python environment...
  python -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat
echo  Step 2 of 3: installing libraries...
python -m pip install --disable-pip-version-check -r backend\requirements.txt || goto :fail
echo.
echo  Step 3 of 3: starting. When you see "Uvicorn running", open http://localhost:8000 in your browser.
echo  Press Ctrl+C in this window to stop.
echo.
python -m uvicorn app.main:app --app-dir backend --port 8000
goto :eof
:fail
echo.
echo  Something went wrong. Check that Python 3.10 or newer is installed and added to PATH.
pause
