"""Run the MOCK bank: python -m payments.main"""

from __future__ import annotations

import uvicorn

from common.config import data_dir, get_settings

from .mock_bank import create_app


def main() -> None:
    uvicorn.run(create_app(state_file=data_dir() / "mock_bank.json"), host="127.0.0.1", port=get_settings().bank_port, log_level="warning")


if __name__ == "__main__":
    main()
