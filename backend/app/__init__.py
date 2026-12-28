"""DepositIQ application package. Reads a local .env file, if there is one, before anything else."""
import os
from pathlib import Path


def _load_env() -> None:
    path = Path(__file__).resolve().parents[2] / ".env"      # the project folder, beside run.bat
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:                                   # an empty value never overrides anything
            os.environ.setdefault(key.strip(), value)


_load_env()
