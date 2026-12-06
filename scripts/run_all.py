"""Start the whole demo: python scripts/run_all.py   (Ctrl-C stops everything)

    --reset   start from an empty database
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.config import SHOP_IDS, data_dir, get_settings  # noqa: E402


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def build_web() -> None:
    web = ROOT / "apps" / "web"
    dist = web / "dist" / "index.html"
    newest = max(p.stat().st_mtime for p in [*web.glob("src/**/*"), web / "index.html"] if p.is_file())
    if dist.exists() and dist.stat().st_mtime >= newest:
        return
    if shutil.which("npm") is None:
        raise SystemExit("Node.js is needed to build the web screens: brew install node")
    if not (web / "node_modules").exists():
        subprocess.run(["npm", "install", "--no-fund", "--no-audit"], cwd=web, check=True)
    subprocess.run(["npm", "run", "build"], cwd=web, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    ports = [settings.core_port, settings.agent_port, settings.bank_port, *settings.shop_ports.values()]
    busy = [p for p in ports if not port_free(p)]
    if busy:
        raise SystemExit(f"ports already in use: {busy} (is the demo already running?)")
    if args.reset:
        for path in [*data_dir().glob("mandato.db*"), *data_dir().glob("mock_bank.json"),
                     *data_dir().glob("shops/*.json")]:
            path.unlink()
    build_web()
    data_dir()

    services = [
        ("bank", ["-m", "payments.main"], settings.bank_url),
        *((shop, ["-m", "shops.server", "--shop", shop], settings.shop_url(shop)) for shop in SHOP_IDS),
        ("core", ["-m", "core.main"], settings.core_url),
        ("agent", ["-m", "agent.server"], settings.agent_url),
    ]
    processes: list[tuple[str, subprocess.Popen]] = []
    node: list[tuple[str, str, str]] = []  # Solana devnet services, started after the core (they read its secrets)
    if settings.solana_mode == "devnet":
        if not (ROOT / "solana" / "node_modules").exists():
            subprocess.run(["npm", "install", "--no-fund", "--no-audit"], cwd=ROOT / "solana", check=True)
        node = [("x402-shops", "merchants", f"{settings.x402_url}/health"),
                ("signer", "signer", f"{settings.solana_signer_url}/health")]
        if "127.0.0.1" in os.environ.get("X402_FACILITATOR_URL", ""):
            node.insert(0, ("facilitator", "facilitator", f"{os.environ['X402_FACILITATOR_URL']}/health"))

    def stop(*_: object) -> None:
        for _, process in processes:
            if process.poll() is None:
                process.terminate()
        for _, process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        for name, command, url in services:
            process = subprocess.Popen([sys.executable, *command], cwd=ROOT)
            processes.append((name, process))
            deadline = time.time() + 30
            while True:
                if process.poll() is not None:
                    raise SystemExit(f"{name} stopped during startup (exit {process.returncode})")
                try:
                    if httpx.get(f"{url}/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.time() > deadline:
                    raise SystemExit(f"{name} did not answer on {url}")
                time.sleep(0.2)
            print(f"  ✓ {name:<10} {url}", flush=True)
        for name, script, url in node:
            process = subprocess.Popen(["npm", "run", "--silent", script], cwd=ROOT / "solana")
            processes.append((name, process))
            deadline = time.time() + 60
            while True:
                if process.poll() is not None:
                    raise SystemExit(f"{name} stopped during startup (exit {process.returncode})")
                try:
                    if httpx.get(url, timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.time() > deadline:
                    raise SystemExit(f"{name} did not answer on {url}")
                time.sleep(0.3)
            print(f"  ✓ {name:<10} {url}", flush=True)
        print(
            f"\nModels: {settings.llm_provider}"
            + (f"  — {settings.llm_warning}" if settings.llm_warning else "")
            + f"\n\nOpen {settings.core_url}/#/customer/agent      code {settings.user_passcode}"
            f"\n     {settings.core_url}/#/customer/bank-app   PIN  {settings.bank_pin}"
            f"\n     {settings.core_url}/#/mandato/overview    code {settings.operator_passcode}"
            f"\n     {settings.core_url}/#/merchant            code {settings.merchant_passcode}\n\nCtrl-C to stop.",
            flush=True,
        )
        while True:
            for name, process in processes:
                if process.poll() is not None:
                    raise SystemExit(f"{name} exited unexpectedly (exit {process.returncode})")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop()


if __name__ == "__main__":
    main()
