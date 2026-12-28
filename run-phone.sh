#!/bin/sh
# Starts DepositIQ so a phone or tablet on the SAME Wi-Fi can open it. Mac and Linux.
# Use this only on a Wi-Fi you trust. Anyone on that Wi-Fi can open the site while this runs.
cd "$(dirname "$0")" || exit 1
[ -d .venv ] || { echo "Step 1 of 3: creating a private Python environment..."; python3 -m venv .venv || exit 1; }
. .venv/bin/activate
echo "Step 2 of 3: installing libraries..."
python -m pip install --disable-pip-version-check -r backend/requirements.txt || exit 1
echo "Step 3 of 3: starting. On your phone, on the same Wi-Fi, open this address:"
python -c "import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(('8.8.8.8', 80)); print('      http://' + s.getsockname()[0] + ':8000')"
python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
