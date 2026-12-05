import os
import tempfile

# Tests never touch the developer's data folder or call a paid API.
os.environ["MANDATO_DATA_DIR"] = tempfile.mkdtemp(prefix="mandato-test-")
os.environ["LLM_PROVIDER"] = "offline"
os.environ["DELIVERY_SECONDS_PER_DAY"] = "0"  # tests move orders by hand

import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"
