"""Plan R2: no emoji anywhere in the interface or in texts the server shows to people."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# pictographs, technical symbols such as the hourglass, dingbats and miscellaneous symbols, emoji selectors
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u20E3\u25B6\u25C0\u21BA\u21BB]")
PLACES = ("apps/web/src", "apps/web/index.html", "core", "agent", "common", "shops", "payments")


def files():
    for place in PLACES:
        path = ROOT / place
        for f in [path] if path.is_file() else path.rglob("*"):
            if f.suffix in (".py", ".ts", ".tsx", ".css", ".html", ".json") and "__pycache__" not in f.parts:
                yield f


@pytest.mark.parametrize("path", sorted(files()), ids=lambda p: str(p.relative_to(ROOT)))
def test_no_emoji(path):
    found = [(n, line.strip()[:80]) for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if EMOJI.search(line)]
    assert not found, found
