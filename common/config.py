"""Settings shared by every process. Secrets are generated once into data/secrets.json.

All services run on one laptop for the demo, so they share this file. In a real
deployment each service would receive only its own secrets: the agent, for
example, only ever reads ``agent_token`` and the shop URLs.
"""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from .shop_directory import SHOPS

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SHOP_IDS = tuple(SHOPS)


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").split("#")[0].strip()
    return value or default


def api_key(name: str) -> str:
    return _env(name, "")


# provider -> (agent, auditor + classifier, mandate compiler)
DEFAULT_MODELS = {
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
    "gemini": ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash"),
    "offline": ("offline", "offline", "offline"),
}
_CREDENTIALS = {"anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), "gemini": ("GEMINI_API_KEY",)}


def data_dir() -> Path:
    path = Path(_env("MANDATO_DATA_DIR", "") or _env("NDOBA_DATA_DIR", str(ROOT / "data")))  # old name still read
    path.mkdir(parents=True, exist_ok=True)
    return path


_SECRET_NAMES = (
    "agent_token",  # shopping agent -> Mandato AI MCP gateway (propose only)
    "agent_control_token",  # demo controls -> agent service (start a run)
    "session_secret",  # signs UI login sessions
    "tpay_apikey",
    "tpay_client_id",
    "tpay_client_secret",
    "openbanking_token",
    "sim_admin_key",  # mock-bank control endpoints
    "shop_admin_token",
    "core_to_shop_token",
    "tbc_apikey",  # developer app key and secret for Exchange Rates and Online Installment
    "tbc_apisecret",
    "solana_signer_secret",  # core <-> the local Solana signer (Node)
)


def load_secrets() -> dict[str, str]:
    path = data_dir() / "secrets.json"
    current: dict[str, str] = json.loads(path.read_text()) if path.exists() else {}
    missing = [n for n in _SECRET_NAMES if n not in current]
    if missing:
        for name in missing:
            current[name] = secrets.token_hex(24)
        # Exclusive create so two services starting together agree on one file.
        if not path.exists():
            try:
                with path.open("x") as fh:
                    json.dump(current, fh, indent=2)
            except FileExistsError:
                return load_secrets()
        else:
            path.write_text(json.dumps(current, indent=2))
        path.chmod(0o600)
    return current


@dataclass(frozen=True)
class Settings:
    core_port: int = field(default_factory=lambda: int(_env("CORE_PORT", "8000")))
    agent_port: int = field(default_factory=lambda: int(_env("AGENT_PORT", "8001")))
    bank_port: int = field(default_factory=lambda: int(_env("BANK_PORT", "8002")))
    shop_ports: dict[str, int] = field(
        default_factory=lambda: {
            shop: int(_env(f"{shop.upper()}_PORT", str(8011 + i))) for i, shop in enumerate(SHOP_IDS)
        }
    )
    # Demo logins. They guard the mock bank and user screens on localhost only.
    user_passcode: str = field(default_factory=lambda: _env("DEMO_USER_PASSCODE", "1111"))
    bank_pin: str = field(default_factory=lambda: _env("DEMO_BANK_PIN", "1234"))
    operator_passcode: str = field(default_factory=lambda: _env("OPERATOR_PASSCODE", "2222"))  # bank risk team
    merchant_passcode: str = field(default_factory=lambda: _env("MERCHANT_PASSCODE", "3333"))
    # Solana rail (test funds only): off | mock (in-process stand-in) | devnet (the Node services in solana/)
    solana_mode: str = field(default_factory=lambda: _env("SOLANA_MODE", "mock").lower())
    x402_url: str = field(default_factory=lambda: _env("X402_BASE_URL", f"http://127.0.0.1:{_env('X402_PORT', '8030')}"))
    solana_signer_url: str = field(default_factory=lambda: _env("SOLANA_SIGNER_URL", f"http://127.0.0.1:{_env('SOLANA_SIGNER_PORT', '8031')}"))
    # Local mock bank by default. Real TBC publishes 193.104.20.44, .45 and 185.52.80.44, .45.
    callback_allowed_ips: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            ip.strip() for ip in _env("CALLBACK_ALLOWED_IPS", "127.0.0.1").split(",") if ip.strip()
        )
    )
    # Test orders move on their own; this many seconds stand for one delivery day (0 = never).
    delivery_seconds_per_day: float = field(default_factory=lambda: float(_env("DELIVERY_SECONDS_PER_DAY", "20")))
    approval_ttl_seconds: int = field(default_factory=lambda: int(_env("APPROVAL_TTL_SECONDS", "900")))

    # TBC Exchange Rates and Online Installment. Empty = the MOCK bank on this machine. Setting
    # TBC_BASE_URL=https://test-api.tbcbank.ge (with real developer credentials) is the whole switch.
    tbc_base_url: str = field(default_factory=lambda: _env("TBC_BASE_URL", ""))
    tbc_merchant_key: str = field(default_factory=lambda: _env("TBC_INSTALLMENT_MERCHANT_KEY", "MerchantIntegrationTesting"))
    tbc_campaign_id: str = field(default_factory=lambda: _env("TBC_CAMPAIGN_ID", "1"))

    @property
    def requested_provider(self) -> str:
        return _env("LLM_PROVIDER", "auto").lower()

    @property
    def llm_provider(self) -> str:
        """``anthropic``, ``gemini`` or the labelled ``offline`` stand-in.

        ``auto`` picks Anthropic when its key is present. Gemini is used only when
        asked for by name. A provider without a key falls back to offline.
        """
        choice = self.requested_provider
        if choice == "auto":
            choice = "anthropic"
        if choice in _CREDENTIALS and any(api_key(name) for name in _CREDENTIALS[choice]):
            return choice
        return "offline"

    @property
    def llm_warning(self) -> str:
        if self.llm_provider != "offline" or self.requested_provider == "offline":
            return ""
        wanted = "ANTHROPIC_API_KEY" if self.requested_provider in ("auto", "anthropic") else (
            "GEMINI_API_KEY" if self.requested_provider == "gemini" else f"a supported LLM_PROVIDER, not {self.requested_provider!r}")
        return f"no model in use: set {wanted} in .env (keyword stand-ins are running instead)"

    def _model(self, name: str, index: int) -> str:
        return _env(name, DEFAULT_MODELS[self.llm_provider][index])

    @property
    def agent_model(self) -> str:
        return self._model("AGENT_MODEL", 0)

    @property
    def auditor_model(self) -> str:
        return self._model("AUDITOR_MODEL", 1)

    @property
    def compiler_model(self) -> str:
        return self._model("COMPILER_MODEL", 2)

    @property
    def core_url(self) -> str:
        return _env("CORE_URL", f"http://127.0.0.1:{self.core_port}")

    @property
    def bank_url(self) -> str:
        return _env("BANK_URL", f"http://127.0.0.1:{self.bank_port}")

    @property
    def agent_url(self) -> str:
        return _env("AGENT_URL", f"http://127.0.0.1:{self.agent_port}")

    def shop_url(self, shop: str) -> str:
        return _env(f"{shop.upper()}_URL", f"http://127.0.0.1:{self.shop_ports[shop]}")


def get_settings() -> Settings:
    return Settings()
