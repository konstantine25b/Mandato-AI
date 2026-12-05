"""Run the control plane: python -m core.main"""

from __future__ import annotations

import logging

import uvicorn

from common.config import get_settings

from .api import create_app
from .services import build_services


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    uvicorn.run(create_app(build_services(settings=settings)), host="127.0.0.1", port=settings.core_port,
                log_level="warning")


if __name__ == "__main__":
    main()
