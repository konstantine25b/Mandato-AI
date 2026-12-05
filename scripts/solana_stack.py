"""The whole demo on Solana devnet, on its own ports and data folder, for the devnet checks.

Used by solana_check.py and ``ui_check.py --devnet``. TEST FUNDS ONLY: every Node
service refuses to start unless the RPC's genesis hash is devnet's.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data" / "solana-check"
SHOPS_IN_ORDER = ("techshop", "gadgethub", "zoomstore", "bookhouse", "homeplus", "sportline", "kidsworld", "globalbox",
                  "digishelf", "appkeys", "priceradar", "cryptodeals")
SIGNER_PORT, PROXY_PORT = 8231, 8240


def environment() -> None:
    """Must run before anything reads the settings."""
    os.environ.update({
        "CORE_PORT": "8200", "AGENT_PORT": "8201", "BANK_PORT": "8202", "X402_PORT": "8230",
        "SOLANA_SIGNER_PORT": str(SIGNER_PORT), "SOLANA_SIGNER_URL": f"http://127.0.0.1:{PROXY_PORT}",
        "X402_BASE_URL": "http://127.0.0.1:8230", "CORE_URL": "http://127.0.0.1:8200",
        "SOLANA_MODE": "devnet", "LLM_PROVIDER": "offline", "MANDATO_DATA_DIR": str(DATA),
        "DELIVERY_SECONDS_PER_DAY": "0",  # nothing moves by itself while we look
        **{f"{shop.upper()}_PORT": str(8211 + i) for i, shop in enumerate(SHOPS_IN_ORDER)},
    })
    for name in ("SOLANA_SIGNER_KEY_OVERRIDE", "MERCHANT_PAYTO_OVERRIDE"):
        os.environ.pop(name, None)


class CountingProxy:
    """Stands between the core and the signer, so "the signer was never asked" is measured, not assumed."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def _forward(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                outer.calls.append(f"{self.command} {self.path}")
                try:
                    answer = httpx.request(
                        self.command, f"http://127.0.0.1:{SIGNER_PORT}{self.path}", content=body, timeout=115,
                        headers={k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length")})
                    status, out = answer.status_code, answer.content
                except httpx.HTTPError as exc:
                    status, out = 504, f'{{"code":"UNKNOWN","error":"{type(exc).__name__}"}}'.encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = _forward

        self.server = ThreadingHTTPServer(("127.0.0.1", PROXY_PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def paid(self) -> list[str]:
        return [c for c in self.calls if c == "POST /pay"]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Stack:
    def __init__(self) -> None:
        environment()
        from common.config import SHOP_IDS, get_settings

        assert tuple(SHOP_IDS) == SHOPS_IN_ORDER, "the shop list changed: update SHOPS_IN_ORDER"
        self.settings = get_settings()
        self.processes: dict[str, subprocess.Popen] = {}
        self.proxy: CountingProxy | None = None
        self.log = None

    def _start(self, name: str, command: list[str], cwd: Path, health: str, extra: dict[str, str] | None = None) -> None:
        process = subprocess.Popen(command, cwd=cwd, env={**os.environ, **(extra or {})}, stdout=self.log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        self.processes[name] = process
        until = time.time() + 90
        while True:
            if process.poll() is not None:
                raise RuntimeError(f"{name} stopped during startup; see {DATA / 'stack.log'}")
            try:
                if httpx.get(health, timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            if time.time() > until:
                raise RuntimeError(f"{name} did not answer on {health}")
            time.sleep(0.3)

    def stop(self, name: str) -> None:
        process = self.processes.pop(name, None)
        if process is None:
            return
        try:  # npm starts node as a child: signal the whole group
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=8)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(0.5)

    def start_merchants(self, **env: str) -> None:
        self.stop("merchants")
        self._start("merchants", ["npm", "run", "--silent", "merchants"], ROOT / "solana",
                    f"{self.settings.x402_url}/health", env)

    def start_signer(self, **env: str) -> None:
        self.stop("signer")
        self._start("signer", ["npm", "run", "--silent", "signer"], ROOT / "solana",
                    f"http://127.0.0.1:{SIGNER_PORT}/health", env)

    def start(self) -> None:
        shutil.rmtree(DATA, ignore_errors=True)
        DATA.mkdir(parents=True)
        self.log = (DATA / "stack.log").open("w")
        s = self.settings
        services = [("bank", "payments.main", [], s.bank_url),
                    *((shop, "shops.server", ["--shop", shop], s.shop_url(shop)) for shop in SHOPS_IN_ORDER),
                    ("core", "core.main", [], s.core_url), ("agent", "agent.server", [], s.agent_url)]
        for name, module, args, url in services:
            self._start(name, [sys.executable, "-m", module, *args], ROOT, f"{url}/health")
        self.proxy = CountingProxy()
        self.start_merchants()
        self.start_signer()

    def close(self) -> None:
        for name in list(self.processes)[::-1]:
            self.stop(name)
        if self.proxy:
            self.proxy.close()
        if self.log:
            self.log.close()
