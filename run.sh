#!/bin/sh
# Starts DepositIQ on this computer. Mac and Linux.
cd "$(dirname "$0")" || exit 1
echo "DepositIQ - getting ready. The first start takes 1 to 3 minutes."
[ -d .venv ] || { echo "Step 1 of 3: creating a private Python environment..."; python3 -m venv .venv || exit 1; }
. .venv/bin/activate
echo "Step 2 of 3: installing libraries..."
python -m pip install --disable-pip-version-check -r backend/requirements.txt || exit 1
echo "Step 3 of 3: starting. Open http://localhost:8000 in your browser. Press Ctrl+C to stop."
python -m uvicorn app.main:app --app-dir backend --port 8000
