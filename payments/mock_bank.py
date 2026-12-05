"""The MOCK bank process: tpay and Open Banking simulators over one fake ledger.

Endpoints under ``/_sim`` do not exist at TBC. They stand in for what the
cardholder does in a browser or bank app, and let the demo inject failures.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from common.config import get_settings, load_secrets
from common.money import to_gel, to_minor

from .ledger import Ledger
from .openbanking_sim import Consent, ObError, OpenBankingSim, ob_error_handler
from .tbc_errors import Fault, fault_handler
from .tbc_installments_sim import InstallmentSim, build_installment_router
from .tbc_rates_sim import RatesSim, build_rates_router
from .tbc_card_sim import CallbackSender, TpayError, TpaySim, http_callback, tpay_error_handler


class CardholderApproval(BaseModel):
    instrument_id: str


class SimFault(BaseModel):
    operation: str  # create | execution | completion | cancel | details
    mode: str = "error"  # error | error_after_apply


class CustomerAnswer(BaseModel):
    approve: bool
    months: int | None = None


class Force(BaseModel):
    result_code: str


class Return(BaseModel):
    amount: float


def create_app(
    public_url: str | None = None,
    secrets_map: dict[str, str] | None = None,
    send_callback: CallbackSender = http_callback,
    state_file: Path | None = None,
) -> FastAPI:
    keys = secrets_map or load_secrets()
    url = public_url or get_settings().bank_url
    ledger = Ledger()
    tpay = TpaySim(ledger, keys["tpay_apikey"], keys["tpay_client_id"], keys["tpay_client_secret"], url, send_callback)
    banking = OpenBankingSim(ledger, keys["openbanking_token"], url)

    rates = RatesSim(keys["tbc_apikey"])
    loans = InstallmentSim(keys["tbc_apikey"], keys["tbc_apisecret"], url)

    app = FastAPI(title="MOCK bank (TBC tpay, Open Banking, Exchange Rates, Online Installment)", version="0.1")
    app.add_exception_handler(Fault, fault_handler)
    app.add_exception_handler(TpayError, tpay_error_handler)
    app.add_exception_handler(ObError, ob_error_handler)
    app.include_router(tpay.router(), tags=["tpay (MOCK)"])
    app.include_router(banking.router(), tags=["open banking (MOCK)"])
    app.include_router(build_rates_router(rates))

    def save() -> None:
        """Keep what a real bank would never forget: saved cards and authorised consents."""
        if state_file:
            state_file.write_text(json.dumps({
                "saved_cards": tpay.saved_cards, "consents": [asdict(c) for c in banking.consents.values()],
                "installments": loans.applications}))

    if state_file and state_file.exists():
        stored = json.loads(state_file.read_text())
        tpay.saved_cards.update(stored["saved_cards"])
        banking.consents.update({c["consent_id"]: Consent(**c) for c in stored["consents"]})
        loans.applications.update(stored.get("installments", {}))

    def sim_admin(x_sim_key: str | None = Header(None)) -> None:
        if not secrets.compare_digest(x_sim_key or "", keys["sim_admin_key"]):
            raise HTTPException(401, "simulator key required")

    control = APIRouter(prefix="/_sim", dependencies=[Depends(sim_admin)], tags=["simulator control"])

    @control.get("/instruments")
    async def instruments():
        return [
            {"id": i.id, "kind": i.kind, "label": i.label, "mask": i.mask, "state": i.state,
             "balance": to_gel(i.balance_minor), "held": to_gel(i.held_minor)}
            for i in ledger.instruments.values()
        ]

    @control.post("/checkout/{pay_id}/approve")
    async def approve_checkout(pay_id: str, body: CardholderApproval):
        payment = tpay.cardholder_pay(pay_id, body.instrument_id)
        save()
        return tpay.view(payment)

    @control.post("/consents/{consent_id}/approve")
    async def approve_consent(consent_id: str):
        consent = banking.approve_consent(consent_id)
        save()
        return {"transactionStatus": consent.status}

    @control.post("/transfers/{payment_id}/return")
    async def return_transfer(payment_id: str, body: Return):
        t = banking.merchant_return(payment_id, to_minor(body.amount))
        return {"returnedAmount": to_gel(t.returned_minor)}

    @control.post("/fault")
    async def fault(body: SimFault):
        tpay.faults[body.operation] = body.mode
        return {"ok": True}

    @control.post("/force-decline")
    async def force(body: Force):
        ledger.forced_result = body.result_code
        return {"ok": True}

    @control.post("/reset")
    async def reset():
        ledger.reset()
        tpay.reset()
        banking.reset()
        loans.reset()
        save()
        return {"ok": True}

    @control.post("/installments/{session}/customer")
    async def installment_customer(session: str, body: CustomerAnswer):
        """What the customer does on TBC's installment pages: approve (choosing months) or decline."""
        loans.customer(session, body.approve, body.months)
        save()
        return {"ok": True}

    @control.post("/installments/{session}/expire")
    async def installment_expire(session: str):
        loans.get(session)["expires"] = 0
        save()
        return {"ok": True}

    app.include_router(control)
    app.include_router(build_installment_router(loans, save))

    @app.get("/health")
    async def health():
        return {"service": "mock-bank", "mock": True}

    app.state.ledger, app.state.tpay, app.state.banking = ledger, tpay, banking
    app.state.rates, app.state.loans = rates, loans
    return app
