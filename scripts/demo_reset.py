"""One command to put the demo back to its starting state: clean history, agent not paused.

    python scripts/demo_reset.py                 # a returning customer (history and address on file)
    python scripts/demo_reset.py --new-customer  # no history, no address

Works while the demo is running, and also when it is stopped.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.config import data_dir, get_settings  # noqa: E402


def clear_files() -> None:
    for path in [*data_dir().glob("mandato.db*"), *data_dir().glob("mock_bank.json"), *data_dir().glob("shops/*.json")]:
        path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--new-customer", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    try:
        with httpx.Client(base_url=settings.core_url, timeout=30) as api:
            login = api.post("/api/auth/login", json={"role": "user", "secret": settings.user_passcode})
            login.raise_for_status()
            auth = {"authorization": f"Bearer {login.json()['token']}"}
            api.post("/api/demo/reset", json={"with_history": not args.new_customer}, headers=auth).raise_for_status()
            profile = api.get("/api/user/profile", headers=auth).json()["profile"]
    except httpx.ConnectError:
        clear_files()
        print("the demo was not running: its saved data is cleared, run_all will start fresh"
              + (" (as a returning customer)" if args.new_customer else ""))
        return 0
    print(f"reset done · agent paused: {profile['paused']} · address on file: {bool(profile['delivery_address'])}")
    return 1 if profile["paused"] else 0


if __name__ == "__main__":
    sys.exit(main())
