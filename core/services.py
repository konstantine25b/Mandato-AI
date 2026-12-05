"""Builds the control plane from its parts, so tests can swap any network client."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx

from common.config import Settings, data_dir, get_settings, load_secrets, api_key
from common.crypto import SigningKey
from common.providers import json_model
from payments.adapter import PaymentRail
from payments.solana_rail import HttpSigner, SolanaRail
from payments.tbc_installments import InstallmentRail, TbcInstallments
from payments.tbc_openbanking import OpenBankingRail
from payments.tbc_rates import TbcRates
from payments.tpay_rail import TpayRail

from .audit import seed_customers
from .auditor import Auditor, build_auditor
from .classifier import ModelTextClassifier, TextClassifier
from .compiler import Compiler, DollarCompiler, build_compiler
from .db import Database
from .engine import Engine
from .evaluate import Evaluator
from .mandates import MandateService
from .merchants import Merchants
from .notify import Notifier
from .postpurchase import PostPurchase
from .receipts import ReceiptLog
from .solana import MockSigner, Solana

DEMO_USER = "demo-user"
DEMO_ADDRESS = "თბილისი, მზიური ქ. 7, ბინა 12"  # made up
# MOCK purchase history so the demo user is past the cold-start period.
SEED_HISTORY = (
    ("techshop", "cable", "accessories", 2_500, 61),
    ("techshop", "powerbank", "accessories", 8_900, 44),
    ("techshop", "headphones", "electronics", 11_900, 30),
    ("techshop", "speaker", "electronics", 10_900, 12),
)
# Who the bank can audit. Only the first has an agent here; the other two are invented card-only
# customers whose past purchases are seeded history, clearly marked as such.
CUSTOMERS = {
    DEMO_USER: {"name": "დემო მომხმარებელი", "seeded": False},
    "demo-card-1": {"name": "ნინო", "seeded": True, "paused": False, "history": (
        ("techshop", "headphones", "electronics", 13_900, 2), ("bookhouse", "book", "books", 3_200, 9),
        ("techshop", "cable", "accessories", 1_900, 26), ("homeplus", "kettle", "home", 11_500, 48))},
    "demo-card-2": {"name": "ლევან", "seeded": True, "paused": True, "history": (
        ("sportline", "ball", "sports", 8_600, 4), ("techshop", "speaker", "electronics", 10_900, 33))},
}


@dataclass
class Services:
    settings: Settings
    secrets: dict[str, str]
    db: Database
    receipts: ReceiptLog
    mandates: MandateService
    merchants: Merchants
    engine: Engine
    post: PostPurchase
    compiler: Compiler
    tpay: TpayRail
    installments: TbcInstallments
    rates: TbcRates
    banking: OpenBankingRail
    mandato_key: SigningKey
    bank_client: httpx.AsyncClient
    shop_clients: dict[str, httpx.AsyncClient]
    solana: Solana
    signer: object

    def seed(self, with_history: bool = True) -> None:
        """A returning customer has a purchase history and an address on file; a new one has neither."""
        if self.db.setting("solana_since") is None:  # reconciliation counts from the start of this journal
            self.db.set_setting("solana_since", time.time())
        seed_customers(self.db, CUSTOMERS)
        if with_history and self.db.setting("profile") is None:
            self.db.set_setting("profile", {"delivery_address": DEMO_ADDRESS})
        if with_history and not self.db.one("SELECT id FROM history WHERE user_id = ?", (DEMO_USER,)):
            for merchant, product_type, category, amount, days_ago in SEED_HISTORY:
                self.db.insert(
                    "history", user_id=DEMO_USER, merchant_id=merchant, product_type=product_type,
                    category=category, amount_minor=amount, ts=time.time() - days_ago * 86400, seeded=1,
                )


def build_services(
    *, settings: Settings | None = None, db_path: Path | str | None = None,
    bank_client: httpx.AsyncClient | None = None, shop_clients: dict[str, httpx.AsyncClient] | None = None,
    auditor: Auditor | None = None, compiler: Compiler | None = None, today: Callable[[], date] = date.today,
    classifier: TextClassifier | None = None,
) -> Services:
    settings = settings or get_settings()
    keys = load_secrets()
    root = data_dir()
    db = Database(db_path or root / "mandato.db")
    mandato_key = SigningKey.load_or_create(root / "keys" / "mandato.pem")
    user_key = SigningKey.load_or_create(root / "keys" / "demo_user_bank_surface.pem")
    receipts = ReceiptLog(db, mandato_key)
    receipts.listeners.append(Notifier(db))
    mandates = MandateService(db, receipts, user_key, mandato_key)
    bank_client = bank_client or httpx.AsyncClient(base_url=settings.bank_url, timeout=15)
    shop_clients = shop_clients or {
        shop: httpx.AsyncClient(base_url=settings.shop_url(shop), timeout=8) for shop in settings.shop_ports
    }
    # Exchange Rates and Online Installment: the MOCK bank unless TBC_BASE_URL says otherwise.
    tbc_client = httpx.AsyncClient(base_url=settings.tbc_base_url, timeout=15) if settings.tbc_base_url else bank_client
    tbc_key = api_key("TBC_API_KEY") or keys["tbc_apikey"]
    rates = TbcRates(tbc_client, tbc_key)
    installments = TbcInstallments(tbc_client, tbc_key, api_key("TBC_API_SECRET") or keys["tbc_apisecret"],
                                   settings.tbc_merchant_key, settings.tbc_campaign_id)
    merchants = Merchants(db, shop_clients, keys["core_to_shop_token"], rates)
    tpay = TpayRail(
        bank_client, keys["tpay_apikey"], keys["tpay_client_id"], keys["tpay_client_secret"],
        callback_url=f"{settings.core_url}/callbacks/tbc",
    )
    banking = OpenBankingRail(bank_client, keys["openbanking_token"])
    loans = InstallmentRail(installments)
    solana = Solana(db, settings.solana_mode, settings.x402_url)
    signer = (HttpSigner(settings.solana_signer_url, api_key("MANDATO_SIGNER_SECRET") or keys["solana_signer_secret"])
              if settings.solana_mode == "devnet" else MockSigner(solana))
    wallet = SolanaRail(signer, solana.terms, solana.paid)
    rails: dict[str, PaymentRail] = {tpay.name: tpay, banking.name: banking, loans.name: loans, wallet.name: wallet}
    screening = json_model(settings, settings.auditor_model)
    if classifier is None and screening is not None:
        classifier = ModelTextClassifier(screening)
    evaluator = Evaluator(db, merchants, auditor or build_auditor(screening), classifier)
    engine = Engine(
        db=db, receipts=receipts, mandates=mandates, merchants=merchants, evaluator=evaluator, rails=rails,
        mandato_key=mandato_key, user_key=user_key, approval_ttl=settings.approval_ttl_seconds, today=today,
        installments=installments,
    )
    engine.solana = solana
    return Services(
        settings=settings, secrets=keys, db=db, receipts=receipts, mandates=mandates, merchants=merchants,
        engine=engine, post=PostPurchase(engine), solana=solana, signer=signer,
        compiler=DollarCompiler(compiler or build_compiler(json_model(settings, settings.compiler_model)), merchants.rate),
        tpay=tpay, banking=banking, installments=installments, rates=rates, mandato_key=mandato_key, bank_client=bank_client, shop_clients=shop_clients,
    )
