@echo off
rem Starts DepositIQ so a phone or tablet on the SAME Wi-Fi can open it. Windows.
rem Use this only on a Wi-Fi you trust (home or office). Anyone on that Wi-Fi can open the site while this runs.
cd /d "%~dp0"
echo.
echo  DepositIQ for phone and tablet - getting ready.
echo.
if not exist .venv (
  echo  Step 1 of 3: creating a private Python environment...
  python -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat
echo  Step 2 of 3: installing libraries...
python -m pip install --disable-pip-version-check -r requirements.txt || goto :fail
echo.
echo  Step 3 of 3: starting.
echo.
echo  On your phone, connected to the same Wi-Fi, open this address:
python -c "import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(('8.8.8.8', 80)); print('      http://' + s.getsockname()[0] + ':8000')"
echo.
echo  If Windows asks about the firewall, choose "Allow" for private networks.
echo  Press Ctrl+C in this window to stop.
echo.
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
goto :eof
:fail
echo.
echo  Something went wrong. Check that Python 3.10 or newer is installed and added to PATH.
pause
