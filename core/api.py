"""HTTP API of the control plane, plus the MCP gateway mounted at /mcp."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from secrets import compare_digest as secrets_equal
from contextlib import asynccontextmanager
from dataclasses import MISSING, asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from common.config import ROOT, api_key
from common.crypto import canonical_json, sha256_hex
from common.llm import LLMUnavailable
from common.amounts import replace_dollars
from common.money import to_gel, to_minor
from common.provenance import headline, only_a_suggestion
from common.schemas import Constraints, Reason
from common.shop_directory import SHOPS, usdc_only
from common.taxonomy import CATEGORIES, PRODUCT_TYPES
from payments.adapter import RailError, RailUnknown
from payments.solana_rail import SignerRefused, usdc
from payments.tbc_client import TbcError, TbcUnavailable

from . import firewall
from . import bounds as bank_bounds
from . import policy as policy_store
from . import profile as profile_store
from . import score
from . import task_list
from .solana import WALLET, WALLET_ID, may_pay_price_checks, wallet_label
from .auth import SHORT_SESSION_SECONDS, Auth
from .chain_view import ChainViews
from .customer_score import CustomerScore
from .reputation import tier_of
from .store_console import add_store_console, live_product
from .demo import build_demo_router
from .engine import UNSETTLED, EngineError
from .explain import why
from .gateway import BearerGate, build_gateway
from .mandates import MandateError, content_hash
from .merchants import REGISTRY, MerchantError
from .preview import preview_cases
from . import audit as audit_view
from .services import CUSTOMERS, DEMO_USER, Services

OPERATOR = "bank-operator"  # who a policy receipt is about

log = logging.getLogger("mandato.api")
WEB_DIST = ROOT / "apps" / "web" / "dist"
REPORTS = ROOT / "eval" / "reports"
VERIFICATION_HOLD_MINOR = 10


class Login(BaseModel):
    role: str
    secret: str
    short: bool = False  # a PIN just typed elsewhere opens the bank app for ten minutes only


class CompileRequest(BaseModel):
    user_text: str = Field(min_length=3, max_length=1000)
    # how the agent should act, when the screen already knows: the examples are then judged once, not twice
    autonomy: Literal["auto", "suggest"] | None = None


class SignRequest(BaseModel):
    pin: str
    content_hash: str  # of the limits the bank screen displayed
    instruments: list[str] = Field(min_length=1, max_length=4)


class ApprovalRequest(BaseModel):
    pin: str = ""
    approve: bool
    instrument: str | None = None  # a bank card, only for a purchase the person requested
    months: int | None = None  # the installment term, chosen on the bank screen


class BuyItem(BaseModel):
    sku: str = Field(max_length=80)
    quantity: int = Field(default=1, ge=1, le=100)


class BuyRequest(BaseModel):
    merchant_id: str = Field(max_length=40)
    items: list[BuyItem] = Field(min_length=1, max_length=20)


class ThresholdSettings(BaseModel):
    threshold_offset: float = Field(ge=score.OFFSET_RANGE[0], le=score.OFFSET_RANGE[1])


class PolicySave(BaseModel):
    pin: str
    policy: policy_store.Policy


class PolicyDraft(BaseModel):
    policy: policy_store.Policy


class Pin(BaseModel):
    pin: str


class Confirm(BaseModel):
    approve: bool
    pin: str = ""
    instrument: str | None = None


class ProfileSave(BaseModel):
    profile: profile_store.Profile
    pin: str = ""


class RefundRequest(BaseModel):
    amount_gel: float | None = None
    why: str = Field(default="", max_length=200)  # the customer's reason, shown to the shop


class Scenario(BaseModel):
    """An imagined purchase, for trying a policy out before saving it."""

    total_gel: float = Field(default=120, ge=0, le=100_000)
    intent: Literal["strong", "partial", "weak", "none"] = "strong"
    price: Literal["fair", "unverified", "above", "far_above", "too_cheap"] = "fair"
    merchant_tier: Literal["trusted", "standard", "low"] = "trusted"
    merchant_new: bool = False
    returnable: bool = True
    manipulation: Literal["none", "reviews", "seller"] = "none"
    unusual_amount: bool = False
    merchant_score: int | None = Field(default=None, ge=0, le=100)  # given, it decides the tier by the draft's cut-offs
    customer_score: int | None = Field(default=None, ge=0, le=100)
    low_rating: bool = False
    new_category: bool = False
    bad_deliveries: int = Field(default=0, ge=0, le=5)
    good_deliveries: int = Field(default=0, ge=0, le=20)
    hour: int = Field(default=14, ge=0, le=23)
    duplicate: bool = False
    first_purchases: bool = False


class PolicyTrial(BaseModel):
    policy: dict[str, Any]  # a draft being typed: an inconsistent one gets an explanation, not an error
    scenario: Scenario


class Listing(BaseModel):
    merchant_id: str
    sku: str = Field(max_length=60)


class ListingCheck(BaseModel):
    items: list[Listing] = Field(max_length=200)


MONTHS = (3, 6, 12, 24)
MOCK_MONTHLY_FEE = 0.015  # invented: TBC shows the real terms on its own pages


def installment_view(p: dict[str, Any], external: bool = False) -> dict[str, Any] | None:
    loan = p["signals"].get("installment")
    if not loan:
        return None
    total = p["total_minor"] / 100
    return {"session_id": loan["session_id"], "redirect_url": loan["redirect_url"], "months": loan["months"],
            "external": external,  # true: approved on TBC's page (redirect_url), not on our bank screen
            "monthly_estimates": {m: round(total * (1 + MOCK_MONTHLY_FEE * m) / m, 2) for m in MONTHS}}


_TBC_DOCS = "https://developers.tbcbank.ge/docs/"


def tbc_apis(base_url: str) -> list[dict[str, str]]:
    """What stands behind each TBC integration right now, said honestly per API."""
    exact = ("mock, contract-identical to TBC docs" if not base_url
             else f"configured to call {base_url}")
    return [
        {"name": "E-Commerce (tpay)", "status": "mock from TBC docs, with simulator-only additions",
         "doc": _TBC_DOCS + "checkout-overview"},
        {"name": "Open Banking", "status": "mock from TBC docs, one request body approximate",
         "doc": _TBC_DOCS + "open-banking-overview"},
        {"name": "Exchange Rates", "status": exact, "doc": _TBC_DOCS + "exchangerates-overview"},
        {"name": "Online Installment", "status": exact, "doc": _TBC_DOCS + "installment-overview"},
    ]


class OtherCard(BaseModel):
    instrument: str = Field(max_length=40)
    pin: str


class AddressChange(BaseModel):
    pin: str
    address: str = Field(min_length=8, max_length=200)


DRAFT_SECONDS = 24 * 3600
OWN_LIMIT_NOTE = "ყურადღება: თქვენი მუდმივი ლიმიტი ერთ შესყიდვაზე"
BANK_LIMIT_NOTE = "ყურადღება: ბანკის ზღვარი"
ANSWER_NEEDED = ("APPROVAL_REQUESTED", "INSTALLMENT_REQUESTED")


def raised_by_risk(p: dict[str, Any]) -> bool:
    """A question Mandato AI had a reason to ask, not just "yes, buy it" on a sound suggestion."""
    return p["decision"] == "ASK" and not p["signals"].get("only_suggestion")


class SolanaAuthorize(BaseModel):
    proposal_id: str = Field(max_length=60)
    approval_token: str = Field(max_length=100)
    requirements: dict[str, Any]
    genesis: str = Field(max_length=60)


class Override(BaseModel):
    pin: str
    tier: policy_store.MerchantOverride | None = None  # None = back to the computed tier


TOOL_KA = {
    "get_mandate": "კითხულობს თქვენს მოთხოვნას, ხელმოწერილ ლიმიტებს და დაშვებულ მაღაზიებს",
    "request_payment": "ითხოვს გადახდას მაღაზიის ხელმოწერილი კალათით; პასუხია მხოლოდ AUTO, ASK ან BLOCK",
    "get_payment_status": "ამოწმებს თავისი მოთხოვნის სტატუსს",
}


class Callback(BaseModel):
    PaymentId: str = Field(max_length=100)


def create_app(services: Services, background: bool = True) -> FastAPI:
    s = services
    engine = s.engine
    auth = Auth(s.secrets["session_secret"], {
        "user": s.settings.user_passcode, "bank": s.settings.bank_pin,
        "operator": s.settings.operator_passcode, "merchant": s.settings.merchant_passcode})
    # a wrong bank PIN on a confirmation counts against the Customer score
    auth.on_wrong = lambda role: s.receipts.append("PIN_FAILED", DEMO_USER, {}) if role == "bank" else None
    gateway = build_gateway(engine)
    gateway_app = gateway.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True)

    async def housekeeping() -> None:
        while True:
            try:
                await engine.expire_approvals()
                # PROCESSING this old means something failed midway; reconcile waits for the lock first.
                for row in s.db.all(UNSETTLED, (time.time() - 120,)):
                    await engine.reconcile(row["id"])
            except Exception:
                log.exception("housekeeping failed")
            try:
                if s.settings.tbc_base_url:  # with the mock, the bank screen answers directly
                    await s.engine.poll_installments()
                await s.post.monitor()
            except Exception:
                log.exception("delivery monitoring failed")
            await asyncio.sleep(3)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        s.seed()
        async with gateway.session_manager.run():
            task = None
            if background:
                await engine.reconcile_all()  # settle anything a crash left behind
                task = asyncio.create_task(housekeeping())
            try:
                yield
            finally:
                if task:
                    task.cancel()

    app = FastAPI(title="Mandato AI core", version="0.1", lifespan=lifespan)
    app.add_middleware(BearerGate, token=s.secrets["agent_token"])
    app.state.services = s
    app.state.gateway = gateway

    for error, status in ((EngineError, 409), (MandateError, 409), (RailError, 502), (RailUnknown, 502),
                          (MerchantError, 502), (LLMUnavailable, 503)):
        def handler(_: Request, exc: Exception, status=status):
            return JSONResponse({"detail": str(exc)}, status_code=status)

        app.add_exception_handler(error, handler)

    # -- public ------------------------------------------------------------------
    @app.get("/health")
    async def health():
        logins = {"user": (s.settings.user_passcode, "1111"), "bank": (s.settings.bank_pin, "1234"),
                  "operator": (s.settings.operator_passcode, "2222"), "merchant": (s.settings.merchant_passcode, "3333")}
        return {"service": "mandato-core", "llm": s.settings.llm_provider, "agent_model": s.settings.agent_model,
                # the login screens show these hints; a code that was changed is never sent anywhere
                "demo_codes": {role: code for role, (code, default) in logins.items() if code == default}}

    @app.get("/.well-known/jwks.json")
    async def jwks():
        return {"keys": [s.mandato_key.public_jwk]}

    def signer_only(request: Request, x_mandato_signer_secret: str | None = Header(None)) -> None:
        expected = api_key("MANDATO_SIGNER_SECRET") or s.secrets["solana_signer_secret"]
        local = request.client is not None and request.client.host in ("127.0.0.1", "::1")
        if not local or not secrets_equal(x_mandato_signer_secret or "", expected):
            raise HTTPException(401, "signer credential required")

    @app.post("/internal/solana/authorize", dependencies=[Depends(signer_only)])
    async def solana_authorize(body: SolanaAuthorize):
        allow, reason = s.solana.authorize(body.proposal_id, body.approval_token, body.requirements, body.genesis)
        return {"allow": allow, "reason": reason}

    @app.get("/internal/solana/limits", dependencies=[Depends(signer_only)])
    async def solana_limits():
        rate = (await engine.merchants.rate("USD"))[0]
        return {"max_usd": round(engine.policy().bounds.max_per_purchase / rate, 2)}

    @app.post("/callbacks/tbc")
    async def tbc_callback(body: Callback, request: Request):
        if request.client is None or request.client.host not in s.settings.callback_allowed_ips:
            raise HTTPException(403, "callback source not allowed")
        # Unsigned by design (as at TBC): we only use it as a hint to look the payment up.
        await engine.handle_callback(body.PaymentId)
        return {"received": True}

    @app.post("/api/auth/login")
    async def login(body: Login):
        return {"token": auth.login(body.role, body.secret, SHORT_SESSION_SECONDS if body.short else None), "role": body.role}

    # -- views -------------------------------------------------------------------
    def instrument_view(i: dict[str, Any]) -> dict[str, Any]:
        return {k: i[k] for k in ("id", "type", "description", "rail")}

    def mandate_view(row: dict[str, Any]) -> dict[str, Any]:
        used = engine.usage(row["id"])
        return {
            "id": row["id"], "status": row["status"], "user_text": row["user_text"],
            "constraints": row["constraints"], "summary": row["summary"],
            "instruments": [instrument_view(i) for i in row["instruments"]],
            "may_pay_price_checks": may_pay_price_checks(engine, row["constraints"]["categories"], row["instruments"] or None),
            # purchases, each at the lari value fixed when it was decided; API calls are counted too, shown apart
            "spent_gel": to_gel(used.reserved_minor - engine.machine_spent("mandate_id", row["id"])
                                - engine.held("mandate_id", row["id"])),
            "held_gel": to_gel(engine.held("mandate_id", row["id"])),
            "machine_gel": to_gel(engine.machine_spent("mandate_id", row["id"])), "purchases": used.purchases,
            "created_at": row["created_at"], "signed_at": row["signed_at"],
            "signed": bool(row["open_payment_jwt"]), "content_hash": content_hash(row),
        }

    def proposal_view(p: dict[str, Any]) -> dict[str, Any]:
        checkout = p["checkout"]
        items = [
            {"sku": l["sku"], "title": l["title"], "quantity": l["quantity"], "price_gel": to_gel(l["unit_price_minor"]),
             "brand": l["product"]["brand"], "model": l["product"]["model"],
             "returnable": l["product"]["returnable"], "product_type": l["product"]["product_type"],
             "category": l["product"]["category"]}
            for l in checkout.get("line_items", [])
        ]
        info = REGISTRY.get(p["merchant_id"])
        return {
            **{k: p[k] for k in (
                "id", "mandate_id", "merchant_id", "decision", "decided_by", "score", "stakes", "status", "reasons", "auditor",
                "alternatives", "justification", "result_code", "note", "order_id", "rail_payment_id",
                "approval_expires_at", "created_at", "updated_at", "instrument_id")},
            "merchant_name": info.name if info else p["merchant_id"], "items": items,
            "total_gel": to_gel(p["total_minor"]), "refunded_gel": to_gel(p["refunded_minor"]),
            "asked": bool(p["asked"]), "thresholds": p["signals"].get("thresholds"),
            "stopped": p["signals"].get("stopped_ka"),
            "solana": s.solana.view(p),
            "digital": p["signals"].get("digital"),
            "refund_request": bool(p["signals"].get("refund_request")) or p["status"] == "REFUND_REQUESTED",
            "refund_refused": None if p["signals"].get("refund_refused", {}).get("answered") else p["signals"].get("refund_refused", {}).get("reason"),
            "user_request": p["signals"].get("user_request") is not None,
            "overrides": p["signals"].get("user_request", {}).get("overrides", []),
            "base": p["signals"].get("base"),
            "reasons": [Reason(**r).model_dump() for r in p["reasons"]],
            "pin_reasons": engine.pin_reasons(p) if p["status"] == "AWAITING_APPROVAL" else [],
            "shipping_gel": to_gel(checkout.get("shipping_minor", 0)), "delivery_days": checkout.get("delivery_days"),
            "return_days": SHOPS[p["merchant_id"]].return_days if p["merchant_id"] in SHOPS else None,
            "delivery": p["signals"].get("delivery"),
            "fx": None if not checkout.get("fx") else {
                "currency": checkout["fx"]["currency"], "amount": to_gel(checkout["fx"]["amount_minor"]),
                "rate": checkout["fx"]["rate"], "rate_type": checkout["fx"]["rate_type"], "at": checkout["fx"]["at"]},
            "installment_offer": engine.offers_installment(p),
            "installment": installment_view(p, bool(s.settings.tbc_base_url)),
            "why": why(p["decision"], p["reasons"], p["signals"]), "tradeoff": p["signals"].get("tradeoff"),
            "headline": headline(p["decision"], p["reasons"], p["signals"]),
            "calm": only_a_suggestion(p["decision"], p["reasons"], p["signals"]),
            "address": engine.profile().delivery_address,
            "trust": reputation.tier(p["merchant_id"], engine.policy()) if info else None,
            "paid_over": audit_view.paid_over(s.db, p), "can_retry": engine.can_retry(p),
            # A card hold exists only while a payment id is waiting for an answer.
            "money": "held" if p["rail_payment_id"] and p["status"] == "AWAITING_APPROVAL" else "none",
            "findings": p["signals"].get("findings", {}),
        }

    reputation = engine.evaluator.reputation

    # -- the bank's risk team and the customer -----------------------------------
    operator = APIRouter(prefix="/api/operator", dependencies=[Depends(auth.require("operator"))])
    user = APIRouter(prefix="/api", dependencies=[Depends(auth.require("user"))])

    def apply_profile(compiled) -> int | None:
        """A new mandate starts from the person's standing limits and never exceeds their blocks."""
        mine, c = engine.profile(), compiled.constraints
        shops = [m for m in c.allowed_merchants
                 if mine.shop_allowed(m) and engine.policy().merchant_overrides.get(m) != "block"]
        if not s.solana.enabled:  # a task there could never be paid
            shops = [m for m in shops if not usdc_only(m)]
            if not shops and "digital" in c.categories:
                compiled.questions.append("Solana გადახდა გამორთულია, ამიტომ ციფრულ ნივთს ვერ ვიყიდი.")
                compiled.constraints = None
                return
        categories = [x for x in c.categories if x not in mine.blocked_categories]
        if not shops or not categories:
            compiled.questions.append("ეს კატეგორია ან მაღაზია აკრძალულია (იხ. „ჩემი ლიმიტები“).")
            compiled.constraints = None
            return
        wanted = c.max_amount_minor
        ceiling, note = per_purchase_ceiling(wanted)
        if note:
            compiled.assumptions.append(note)
        compiled.constraints = c.model_copy(update={
            "allowed_merchants": shops, "categories": categories, "autonomy": mine.autonomy,
            "max_amount_minor": max(min(c.max_amount_minor, ceiling), 1),
            "min_amount_minor": min(c.min_amount_minor, ceiling),
            "attention_budget_per_week": mine.attention_budget_per_week,
        })
        return wanted

    def per_purchase_ceiling(wanted_minor: int) -> tuple[int, str | None]:
        """What one purchase may cost right now, and the warning to show if the request wanted more."""
        mine, frame = engine.profile(), engine.policy().bounds.max_per_purchase
        ceiling = int(min(mine.per_purchase_limit_gel, frame) * 100)
        if wanted_minor <= ceiling:
            return ceiling, None
        if frame < mine.per_purchase_limit_gel:
            return ceiling, f"{BANK_LIMIT_NOTE}: მაქსიმუმ {frame:g} ₾ ერთ შესყიდვაზე"
        return ceiling, (f"{OWN_LIMIT_NOTE} {mine.per_purchase_limit_gel:g} ₾-ია: ამაზე ძვირს "
                         f"ვერ იყიდის. შესაცვლელად გახსენით „ჩემი ლიმიტები“.")

    def without_limit_notes(assumptions: list[str]) -> list[str]:
        return [a for a in assumptions if not a.startswith((OWN_LIMIT_NOTE, BANK_LIMIT_NOTE))]

    async def refit_drafts() -> None:
        """A limit changed: unsigned drafts follow it, up to what the request itself asked for."""
        for row in s.db.all("SELECT * FROM mandates WHERE status = 'draft' AND user_id = ?", (DEMO_USER,)):
            wanted = row["summary"].get("asked_max_minor")
            if not wanted:  # the person has set this amount by hand since
                continue
            before = Constraints(**row["constraints"])
            ceiling, note = per_purchase_ceiling(wanted)
            after = before.model_copy(update={"max_amount_minor": max(min(wanted, ceiling, before.budget_minor), 1)})
            after = after.model_copy(update={"min_amount_minor": min(after.min_amount_minor, after.max_amount_minor)})
            notes = without_limit_notes(row["summary"].get("assumptions", [])) + ([note] if note else [])
            if after == before and notes == row["summary"].get("assumptions", []):
                continue
            s.mandates.update_draft(row["id"], after)
            cases = await preview_cases(engine, DEMO_USER, row["user_text"], after)
            s.db.update("mandates", row["id"], summary={**row["summary"], "assumptions": notes, "test_cases": cases})

    @user.post("/mandates/compile")
    async def compile_mandate(body: CompileRequest):
        compiled = await s.compiler.compile(body.user_text, engine.today())
        wanted = None
        if compiled.constraints is not None:
            wanted = apply_profile(compiled)
        if compiled.constraints is not None and body.autonomy:
            compiled.constraints = compiled.constraints.model_copy(update={"autonomy": body.autonomy})
        if compiled.constraints is None:
            return {"mandate": None, **compiled.summary()}
        discard(s.db.all("SELECT * FROM mandates WHERE status = 'draft' AND user_id = ?", (DEMO_USER,)),
                "replaced by a newer draft")
        mandate_id = s.mandates.create_draft(DEMO_USER, body.user_text, compiled.constraints, compiled.summary())
        cases = await preview_cases(engine, DEMO_USER, body.user_text, compiled.constraints)
        s.db.update("mandates", mandate_id,
                    summary={**compiled.summary(), "asked_max_minor": wanted, "test_cases": cases})
        return {"mandate": mandate_view(s.mandates.get(mandate_id)), "test_cases": cases, **compiled.summary()}

    def edited_summary(before: dict[str, Any], after: Constraints, edited: set[str]) -> dict[str, Any]:
        """The same sentence a new draft gets; the parts the person has changed by hand are marked."""
        now = after.model_dump()
        edited |= {key for key in ("categories", "product_types", "budget_minor", "max_amount_minor", "deadline",
                                   "allowed_merchants") if before.get(key) != now[key]}
        kinds = (", ".join(PRODUCT_TYPES[t][2] for t in after.product_types)
                 or ", ".join(CATEGORIES[x][0] for x in after.categories))
        parts = [(kinds, bool(edited & {"categories", "product_types"})), (" — სულ არაუმეტეს ", False),
                 (f"{after.budget_minor / 100:g} ₾", "budget_minor" in edited), (", ", False),
                 (f"{after.deadline}-მდე", "deadline" in edited)]
        if "max_amount_minor" in edited and after.max_amount_minor < after.budget_minor:
            parts += [(", ერთ გადახდაზე ", False), (f"არაუმეტეს {after.max_amount_minor / 100:g} ₾", True)]
        if "allowed_merchants" in edited:
            parts += [(", ", False), (f"{len(after.allowed_merchants)} ნებადართული მაღაზია", True)]
        parts.append((".", False))
        return {"edited": sorted(edited), "summary_parts": [{"text": t, "edited": e} for t, e in parts],
                "summary_ka": "".join(t for t, _ in parts)}

    @user.put("/mandates/{mandate_id}")
    async def edit_mandate(mandate_id: str, constraints: Constraints):
        before = s.mandates.get(mandate_id)["constraints"]
        s.mandates.update_draft(mandate_id, constraints)
        row = s.mandates.get(mandate_id)
        cases = await preview_cases(engine, DEMO_USER, row["user_text"], constraints)
        summary = {**row["summary"], "test_cases": cases}
        if before["max_amount_minor"] != constraints.max_amount_minor:
            summary.pop("asked_max_minor", None)  # the person decided this amount
        if constraints.budget_minor <= per_purchase_ceiling(0)[0]:  # nothing left to warn about
            summary["assumptions"] = without_limit_notes(summary.get("assumptions", []))
        if {**before, "autonomy": None} != {**constraints.model_dump(), "autonomy": None}:
            summary.update(edited_summary(before, constraints, set(summary.get("edited", []))))
        s.db.update("mandates", mandate_id, summary=summary)
        row = s.mandates.get(mandate_id)
        return {"mandate": mandate_view(row), "test_cases": cases}

    async def cheapest_in_dollars(row: dict[str, Any]) -> dict[str, float] | None:
        """For a budget written in dollars that nothing fits: what the cheapest fitting thing costs."""
        usd, c = row["summary"].get("usd"), row["constraints"]
        if not usd:
            return None
        shops = [m for m in c["allowed_merchants"] if usdc_only(m)]
        try:
            market = await engine.merchants.market(shops)
            rate = (await engine.merchants.rate("USD"))[0]
        except MerchantError:
            return None
        prices = [p.price_minor for found in market.values() for p in found
                  if p.in_stock and p.category in c["categories"]
                  and (p.product_type in c["product_types"] if c["product_types"] else p.product_type != "api_call")]
        if not prices or min(prices) <= c["budget_minor"]:
            return None
        return {"usd": usd, "cheapest_usdc": round(min(prices) / 100 / rate, 2)}

    @user.get("/mandates/{mandate_id}/dollar-floor")
    async def dollar_floor(mandate_id: str):
        return await cheapest_in_dollars(s.mandates.get(mandate_id))

    @user.post("/mandates/{mandate_id}/raise-budget")
    async def raise_budget(mandate_id: str):
        """A fresh draft with the dollar budget raised to the cheapest fitting thing. Nothing is signed here."""
        row = s.mandates.get(mandate_id)
        found = await cheapest_in_dollars(row)
        if found is None:
            raise HTTPException(409, "ბიუჯეტის გაზრდა აღარ არის საჭირო")
        text = replace_dollars(row["user_text"], lambda _: f"{found['cheapest_usdc']:g}", "$")
        return await compile_mandate(CompileRequest(user_text=text, autonomy=row["constraints"].get("autonomy")))

    @user.post("/mandates/{mandate_id}/request-signature")
    async def request_signature(mandate_id: str):
        s.mandates.request_signature(mandate_id)
        return mandate_view(s.mandates.get(mandate_id))

    @user.post("/mandates/{mandate_id}/revoke")
    async def revoke(mandate_id: str):
        s.mandates.get(mandate_id)
        await engine.revoke(mandate_id)
        return mandate_view(s.mandates.get(mandate_id))

    def discard(rows: list[dict[str, Any]], why_ka: str) -> None:
        for row in rows:  # an unsigned draft authorises nothing; the journal keeps that it existed
            s.db.execute("DELETE FROM mandates WHERE id = ? AND status = 'draft'", (row["id"],))
            s.receipts.append("MANDATE_DISCARDED", row["id"], {"why": why_ka})

    @user.delete("/mandates/{mandate_id}")
    async def delete_draft(mandate_id: str):
        row = s.mandates.get(mandate_id)
        if row["status"] != "draft":
            raise HTTPException(409, "მხოლოდ მონახაზი იშლება; ხელმოწერილი ნებართვა გააუქმეთ")
        discard([row], "deleted by the user")
        return {"ok": True}

    @user.get("/mandates")
    async def mandates():
        discard(s.db.all("SELECT * FROM mandates WHERE status = 'draft' AND created_at < ?",
                         (time.time() - DRAFT_SECONDS,)), "draft older than a day")
        return [mandate_view(r) for r in s.db.all("SELECT * FROM mandates ORDER BY created_at DESC LIMIT 50")]

    floors: dict[str, tuple[float, bool]] = {}  # mandate -> (looked at, nothing fits): the list is asked often

    async def nothing_fits(row: dict[str, Any]) -> bool:
        at, known = floors.get(row["id"], (0.0, False))
        if time.time() - at > 15:
            known = await cheapest_in_dollars(row) is not None
            floors[row["id"]] = (time.time(), known)
        return known

    @user.get("/tasks")
    async def tasks(searching: str = "", finished: str = ""):
        """The signed tasks with one status each. ``searching``: the ones whose agent is running right now.
        ``finished``: the ones whose agent has run and stopped."""
        busy = set(searching.split(",")) - {""}
        done = set(finished.split(",")) - busy - {""}
        rows = s.db.all("SELECT * FROM mandates WHERE status != 'draft' ORDER BY created_at DESC LIMIT 50")
        listed = []
        for row in rows:
            bought = s.db.all("SELECT * FROM proposals WHERE mandate_id = ?", (row["id"],))
            listed.append({"id": row["id"], "created_at": row["created_at"], "text": row["user_text"],
                           "display": task_list.display(
                               row, bought, row["id"] in busy,
                               row["id"] in done and row["status"] == "active" and await nothing_fits(row))})
        return task_list.grouped(listed)

    @user.get("/mandates/{mandate_id}")
    async def mandate(mandate_id: str):
        return mandate_view(s.mandates.get(mandate_id))

    @user.get("/proposals")
    async def proposals(mandate_id: str | None = None):
        if mandate_id:
            rows = s.db.all("SELECT * FROM proposals WHERE mandate_id = ? ORDER BY created_at DESC", (mandate_id,))
        else:
            rows = s.db.all("SELECT * FROM proposals ORDER BY created_at DESC LIMIT 50")
        return [proposal_view(r) for r in rows]

    @user.get("/proposals/{proposal_id}")
    async def proposal(proposal_id: str):
        p = engine.proposal(proposal_id)
        return {**proposal_view(p), "receipts": s.receipts.entries([p["mandate_id"], p["id"]])}

    @user.post("/mandates/{mandate_id}/buy")
    async def buy(mandate_id: str, body: BuyRequest):
        """"Buy this for me": creates a request that the bank app must confirm."""
        s.mandates.get(mandate_id)
        row = await engine.request_user_purchase(mandate_id, body.merchant_id, [i.model_dump() for i in body.items])
        return proposal_view(row)

    @user.post("/proposals/{proposal_id}/pay-with")
    async def pay_with_another_card(proposal_id: str, body: OtherCard):
        """After a decline: the same cart from the same shop, on a card the person picks, with the PIN."""
        auth.check_secret("bank", body.pin)
        old = engine.proposal(proposal_id)
        if old["status"] != "DECLINED" or "installment" in old["signals"]:
            raise HTTPException(409, "სხვა ბარათით გადახდა მხოლოდ უარყოფილ გადახდაზე შეიძლება")
        mandate = s.mandates.get(old["mandate_id"])
        if body.instrument == WALLET_ID and not usdc_only(old["merchant_id"]):
            raise HTTPException(409, "Solana საფულით მხოლოდ USDC მაღაზიაში იხდით: აირჩიეთ ბარათი")
        # the card is authenticated first: if the bank refuses it, nothing is left waiting
        chosen = await save_instrument(
            body.instrument, f"pi_once_{proposal_id}", {**mandate["constraints"], "budget_minor": old["total_minor"]},
            f"{proposal_id}-retry")
        items = [{"sku": l["sku"], "quantity": l["quantity"]} for l in old["checkout"]["line_items"]]
        fresh = await engine.request_user_purchase(old["mandate_id"], old["merchant_id"], items)
        # Exceptions the person has not seen, or a price that moved, are not approved sight unseen.
        if fresh["signals"]["user_request"]["overrides"] or fresh["total_minor"] != old["total_minor"]:
            return proposal_view(fresh)
        return proposal_view(await engine.resolve(fresh["id"], True, chosen, "pin"))

    @user.post("/proposals/{proposal_id}/buy-anyway")
    async def buy_anyway(proposal_id: str):
        p = engine.proposal(proposal_id)
        lines = p["checkout"].get("line_items", [])
        if p["status"] not in ("BLOCKED", "DECLINED", "REJECTED", "EXPIRED", "CANCELLED", "MERCHANT_FAILED") or not lines:
            raise HTTPException(409, "ამ გადახდის გამეორება შეუძლებელია")
        items = [{"sku": l["sku"], "quantity": l["quantity"]} for l in lines]
        return proposal_view(await engine.request_user_purchase(p["mandate_id"], p["merchant_id"], items))

    def profile_payload() -> dict[str, Any]:
        mine = engine.profile()
        return {
            "profile": mine.model_dump(),
            "customer_score": CustomerScore(s.db).compute(DEMO_USER, engine.policy()),
            # what was paid, and apart from it what is only held; the limit checks still count both
            "spent_this_month_gel": to_gel(engine.spent_this_month(DEMO_USER) - engine.machine_spent("user_id", DEMO_USER, engine.month_start())
                                           - engine.held("user_id", DEMO_USER, engine.month_start())),
            "held_this_month_gel": to_gel(engine.held("user_id", DEMO_USER, engine.month_start())),
            "machine_this_month_gel": to_gel(engine.machine_spent("user_id", DEMO_USER, engine.month_start())),
            # N while the person still has fewer purchases than the bank's "first N always ask" rule; else 0
            "first_purchases_ask": engine.policy().cold_start_purchases
            if engine.evaluator.prior_purchases(DEMO_USER) < engine.policy().cold_start_purchases else 0,
            "shops": [{"id": m, "name": info.name,
                       **{k: v for k, v in reputation.compute(m, engine.policy()).items()
                          if k in ("tier", "score", "blocked", "new")},
                       **{k: v for k, v in asdict(SHOPS[m]).items()
                          if k in ("tagline", "delivery_days", "delivery_fee_gel", "free_delivery_over_gel",
                                   "return_days", "currency")}}
                      for m, info in REGISTRY.items()],
        }

    @user.get("/user/bounds")
    async def bank_frame():
        policy = engine.policy()
        return {**policy.bounds.model_dump(), "installments_allowed": policy.rails.installments.enabled,
                "solana_mode": s.solana.mode,
                "rails": [{"id": k, "label": label, "enabled": getattr(policy.rails, k).enabled}
                          for k, label in policy_store.RAIL_LABELS.items()]}

    @user.get("/user/profile")
    async def get_profile():
        return profile_payload()

    @user.post("/user/profile/check")
    async def check_profile(body: ProfileSave):
        return {"loosens": engine.profile().loosened_by(body.profile)}

    @user.put("/user/profile")
    async def put_profile(body: ProfileSave):
        if over := bank_bounds.profile_errors(body.profile, engine.policy(), engine.profile()):
            raise HTTPException(422, "; ".join(over))  # refused, never silently lowered
        before = engine.profile()
        loosens = before.loosened_by(body.profile)
        if loosens:  # tightening is free; giving more power needs the PIN
            auth.check_secret("bank", body.pin)
        s.db.set_setting("profile", body.profile.model_dump(mode="json"))
        s.receipts.append("PROFILE_CHANGED", DEMO_USER, {"profile": body.profile.model_dump(mode="json"),
                                                         "loosened": loosens})
        if body.profile.paused and not before.paused:
            await engine.release_waiting(DEMO_USER, "agent paused")
        await refit_drafts()
        return profile_payload()

    @user.post("/user/profile/pause")
    async def pause():
        """The panic button: one tap, no PIN, stops every payment and releases held money."""
        stopped = engine.profile().model_copy(update={"paused": True})
        s.db.set_setting("profile", stopped.model_dump(mode="json"))
        s.receipts.append("PROFILE_CHANGED", DEMO_USER, {"paused": True})
        await engine.release_waiting(DEMO_USER, "agent paused")
        return profile_payload()

    async def instruments_with_wallet() -> list[dict[str, Any]]:
        """The bank's cards and accounts, and the test USDC wallet when the Solana rail is on. Each says
        whether its payment rail is switched off, so that no screen offers it."""
        policy, mine = engine.policy(), engine.profile()
        return [{**i, "rail_off": (off := bank_bounds.rail_off(i, policy, mine)) and off[0]}
                for i in await _instruments_and_wallet()]

    async def _instruments_and_wallet() -> list[dict[str, Any]]:
        found = await sim("GET", "/_sim/instruments")
        if not s.solana.enabled:
            return found
        try:
            units = int((await s.signer.balance())["usdc_units"])
            rate = (await engine.merchants.rate("USD"))[0]
        except (RailError, RailUnknown, SignerRefused, MerchantError, KeyError, ValueError):
            return [*found, {"id": WALLET_ID, "kind": "wallet", "label": wallet_label(s.solana.mode), "mask": "USDC", "state": "inactive",
                             "balance": 0, "held": 0, "usdc": None}]
        return [*found, {"id": WALLET_ID, "kind": "wallet", "label": wallet_label(s.solana.mode), "mask": "USDC", "state": "active",
                         "balance": round(usdc(units) * rate, 2), "held": 0, "usdc": usdc(units)}]

    @user.get("/cards")
    async def cards():
        return await instruments_with_wallet()

    @user.post("/mandates/{mandate_id}/confirm")
    async def confirm_mandate(mandate_id: str, body: SignRequest):
        """The one strong confirmation, shown as the bank's pop-up on the user's screen."""
        return await sign_mandate(mandate_id, body)

    @user.post("/proposals/{proposal_id}/confirm")
    async def confirm(proposal_id: str, body: Confirm):
        """"Yes, buy it" / "show me another". The PIN is asked only when the payment calls for it."""
        p = engine.proposal(proposal_id)
        if body.approve and "installment" in p["signals"]:
            raise HTTPException(409, "განვადება ბანკის აპში დასტურდება")
        needs_pin = body.approve and (engine.pin_reasons(p) or body.instrument)
        if needs_pin:
            auth.check_secret("bank", body.pin)
        return proposal_view(await decide(p, body.approve, body.instrument, "pin" if needs_pin else "tap"))

    @user.post("/proposals/{proposal_id}/installment")
    async def ask_installment(proposal_id: str):
        """Opens an application only. Money moves after the bank approval with the PIN."""
        return proposal_view(await engine.request_installment(proposal_id))

    @user.post("/listings/check")
    async def check_listings(body: ListingCheck):
        """Which of the products the agent saw carry text written to steer software, and how far you trust each shop."""
        wanted = [i for i in body.items if i.merchant_id in REGISTRY]
        texts = await asyncio.gather(*(engine.merchants.product_text(i.merchant_id, i.sku) for i in wanted))
        flagged = []
        for item, text in zip(wanted, texts):
            if text is None:
                continue
            report = firewall.scan_fields({
                "title": str(text.get("title", "")), "description": str(text.get("description", "")),
                "reviews": [str(r) for r in text.get("reviews", [])],
            })
            if any(firewall.has_injection(found) for found in report.values()):
                flagged.append(f"{item.merchant_id}/{item.sku}")
        mine, rules = engine.profile(), engine.policy()
        return {"flagged": flagged, "trust": {m: reputation.tier(m, rules) for m in REGISTRY},
                "blocked": [m for m in REGISTRY
                            if not mine.shop_allowed(m) or rules.merchant_overrides.get(m) == "block"]}

    @user.get("/notifications")
    async def notifications():
        rows = s.db.all("SELECT * FROM notifications ORDER BY id DESC LIMIT 30")
        waiting = {r["id"] for r in s.db.all("SELECT id FROM proposals WHERE status = 'AWAITING_APPROVAL'")}
        for row in rows:  # "your answer is needed" is over once the question is answered
            row["done"] = row["kind"] in ANSWER_NEEDED and row["proposal_id"] not in waiting
        asked = ",".join("?" for _ in ANSWER_NEEDED)
        unseen = s.db.one(
            f"SELECT COUNT(*) AS n FROM notifications n WHERE seen = 0 AND NOT (kind IN ({asked}) AND NOT EXISTS"
            " (SELECT 1 FROM proposals p WHERE p.id = n.proposal_id AND p.status = 'AWAITING_APPROVAL'))",
            ANSWER_NEEDED)["n"]
        return {"items": rows, "unseen": unseen}

    @user.post("/notifications/seen")
    async def notifications_seen():
        s.db.execute("UPDATE notifications SET seen = 1 WHERE seen = 0")
        return {"ok": True}

    @user.get("/orders")
    async def orders():
        rows = s.db.all(
            "SELECT * FROM proposals WHERE order_id IS NOT NULL AND status IN"
            " ('CAPTURED','REFUNDED','PARTIALLY_REFUNDED','REFUND_REQUESTED','CANCELLED')"
            " ORDER BY created_at DESC LIMIT 60")
        # a one-cent API call is not something the person ordered: it is shown in the wallet
        return [proposal_view(r) for r in rows if not r["signals"].get("micro")]

    @operator.get("/dashboard")
    async def dashboard():
        everything = s.db.all("SELECT * FROM proposals ORDER BY created_at DESC")
        rows = [r for r in everything if "user_request" not in r["signals"]]
        scored = [r for r in rows if r["score"] is not None]
        flagged = [r for r in rows if any(x["code"] == "MANIPULATION_DETECTED" for x in r["reasons"])]

        def report(name: str) -> Any:
            path = REPORTS / name
            return json.loads(path.read_text()) if path.exists() else None

        asked = sum(map(raised_by_risk, rows))
        return {
            "counters": {
                "proposals": len(rows),
                "auto": sum(r["decision"] == "AUTO" for r in rows),
                "ask": sum(r["decision"] == "ASK" for r in rows),
                "block": sum(r["decision"] == "BLOCK" for r in rows),
                "questions_asked": asked,
                # A naive setup asks the user about every payment the agent attempts.
                "naive_questions": len(rows),
                "manipulations_flagged": len(flagged),
                "manipulations_paid_automatically": sum(
                    r["decision"] == "AUTO" and r["status"] == "CAPTURED" for r in flagged),
                "attention_used": engine.asks_this_week(DEMO_USER),
            },
            "latest_scored": proposal_view(scored[0]) if scored else None,
            "feed": [proposal_view(r) for r in everything[:30]],
            "rails": [{"id": k, "label": v} for k, v in policy_store.RAIL_LABELS.items()
                      if getattr(engine.policy().rails, k).enabled and k != "tpay"],
            "weekly_summary": [
                proposal_view(r) for r in rows
                if r["created_at"] > time.time() - 7 * 86400
                and any(x["code"] == "ATTENTION_BUDGET_EXHAUSTED" for x in r["reasons"])
            ],
            "settings": {"threshold_offset": engine.threshold_offset(), "offset_range": score.OFFSET_RANGE,
                         "thresholds": {k: score.thresholds_for(k, engine.threshold_offset(), engine.policy())
                                        for k in engine.policy().thresholds},
                         "llm": s.settings.llm_provider, "auditor_model": s.settings.auditor_model},
            "benchmark": report("benchmark.json"),
            "classifier_live": report("classifier_live.json"),
            "tbc_apis": tbc_apis(s.settings.tbc_base_url),
            "calibration": report("calibration.json"),
        }

    def replay_all(rules: policy_store.Policy, offset: float) -> dict[str, str]:
        """Re-score past agent proposals from their stored signals. Moves no money."""
        out = {}
        fields = score.Signals.__dataclass_fields__
        for r in s.db.all("SELECT * FROM proposals WHERE score IS NOT NULL ORDER BY created_at DESC LIMIT 200"):
            stored = r["signals"]
            required = {name for name, f in fields.items() if f.default is MISSING}
            if "user_request" in stored or not required <= set(stored):
                continue
            result = score.evaluate(score.Signals(**{k: stored[k] for k in fields if k in stored}), offset, rules,
                                    stored.get("facts"))
            out[r["id"]] = result.decision
        return out

    def counts(decisions: dict[str, str]) -> dict[str, int]:
        return {d: sum(v == d for v in decisions.values()) for d in ("AUTO", "ASK", "BLOCK")}

    @operator.get("/settings/replay")
    async def replay(threshold_offset: float = 0.0):
        return counts(replay_all(engine.policy(), threshold_offset))

    @operator.get("/policy")
    async def get_policy():
        return {
            "policy": engine.policy().model_dump(), "defaults": policy_store.Policy().model_dump(),
            "labels": {k: {"title": t, "help": h, "options": o} for k, (t, h, o) in policy_store.WEIGHT_LABELS.items()},
            "fields": {k: {"label": lbl, "kind": kind, "choices": ch, "operators": policy_store.OPERATORS[kind]}
                       for k, (lbl, kind, ch) in policy_store.FIELDS.items()},
            "fixed": policy_store.FIXED_RULES,
            "rails": policy_store.RAIL_LABELS,
            "ranges": {"weight": policy_store.WEIGHT_RANGE, "rule": policy_store.RULE_IMPACT_RANGE},
        }

    @operator.post("/policy/try")
    async def try_policy(body: PolicyTrial):
        try:
            draft = policy_store.Policy.model_validate(body.policy)
        except ValueError as exc:
            errors = exc.errors() if hasattr(exc, "errors") else [{"msg": str(exc)}]
            return {"problem": "; ".join(e["msg"].removeprefix("Value error, ") for e in errors)}
        c = body.scenario
        agreement = {"strong": "agrees", "partial": "unsure"}.get(c.intent, "disagrees")
        delta = {"fair": 0.0, "unverified": None, "above": 18.0, "far_above": 40.0, "too_cheap": -50.0}[c.price]
        shop_tier = c.merchant_tier if c.merchant_score is None else tier_of(c.merchant_score, draft.merchant_score)
        mine = None
        if c.customer_score is not None:
            rule = draft.customer_score
            mine = "new" if c.first_purchases else "trusted" if c.customer_score >= rule.trusted_from \
                else "standard" if c.customer_score >= rule.standard_from else "low"
        signals = score.Signals(
            merchant_score=c.merchant_score, customer_score=c.customer_score, customer_tier=mine,
            intent=c.intent, agreement=agreement, price=c.price, price_delta_pct=delta, merchant_tier=shop_tier,
            merchant_new=c.merchant_new, merchant_incidents=0, new_category=c.new_category,
            new_product_type=c.new_category, read_untrusted=True, read_flagged=c.manipulation != "none",
            seller_injection=c.manipulation == "seller", review_injection=c.manipulation == "reviews", pressure=False,
            text_unverified=False, total_minor=to_minor(c.total_gel), remaining_budget_minor=0, returnable=c.returnable,
            prior_purchases=0 if c.first_purchases else 100, low_rating=c.low_rating, unusual_amount=c.unusual_amount,
            bad_deliveries=c.bad_deliveries, good_deliveries=c.good_deliveries,
        )
        facts = {
            "total_gel": c.total_gel, "quantity": 1, "price_delta_pct": delta, "intent": c.intent,
            "agreement": agreement, "merchant_tier": shop_tier, "merchant_new": c.merchant_new,
            "merchant_score": c.merchant_score, "customer_score": c.customer_score,
            "returnable": c.returnable, "hour": c.hour, "duplicate": c.duplicate, "usual_ratio": 4.0 if c.unusual_amount else 1.0,
            "rating": [4.1 if c.low_rating else 4.7], "pressure": False, "review_warning": c.manipulation == "reviews",
        }
        result = score.evaluate(signals, engine.threshold_offset(), draft, facts)
        return {"decision": result.decision, "score": result.score, "stakes": result.stakes, "base": draft.base,
                "merchant_tier": shop_tier, "customer_tier": mine,
                "thresholds": result.thresholds, "reasons": [r.model_dump() for r in result.reasons]}

    @operator.post("/policy/simulate")
    async def simulate(body: PolicyDraft):
        offset = engine.threshold_offset()
        now, then = replay_all(engine.policy(), offset), replay_all(body.policy, offset)
        changed = []
        for proposal_id, decision in then.items():
            if now[proposal_id] != decision:
                view = proposal_view(engine.proposal(proposal_id))
                changed.append({"id": proposal_id, "items": view["items"], "merchant": view["merchant_name"],
                                "from": now[proposal_id], "to": decision})
        facts = [engine.proposal(i)["signals"].get("facts") or {} for i in then]
        hits = {r.id: sum(r.matches(f) for f in facts) for r in body.policy.rules}
        return {"current": counts(now), "proposed": counts(then), "changed": changed[:20], "total": len(then),
                "rule_hits": hits}

    def save_policy(rules: policy_store.Policy | None, what: str) -> dict[str, Any]:
        before = engine.policy().model_dump()
        if rules is None:
            s.db.execute("DELETE FROM settings WHERE key = 'policy'")
        else:
            s.db.set_setting("policy", rules.model_dump(mode="json"))
        after = engine.policy().model_dump(mode="json")
        s.receipts.append("POLICY_CHANGED", OPERATOR, {
            "what": what, "before_sha256": sha256_hex(canonical_json(json.loads(json.dumps(before)))),
            "policy": after,
        })
        return after

    @operator.put("/policy")
    async def put_policy(body: PolicySave):
        auth.check_secret("operator", body.pin)  # changing everyone's rules is confirmed again
        return {"policy": save_policy(body.policy, "saved")}

    @operator.post("/policy/reset")
    async def reset_policy(body: Pin):
        auth.check_secret("operator", body.pin)
        # shops the bank blocked or re-tiered are decided on another screen; a reset of weights keeps them
        kept = engine.policy().merchant_overrides
        fresh = policy_store.Policy(merchant_overrides=kept) if kept else None
        return {"policy": save_policy(fresh, "reset to defaults")}

    @operator.put("/settings")
    async def update_settings(body: ThresholdSettings):
        s.db.set_setting("threshold_offset", body.threshold_offset)
        s.receipts.append("SETTINGS_CHANGED", OPERATOR, {"threshold_offset": body.threshold_offset})
        return {"threshold_offset": body.threshold_offset}

    @operator.get("/proposals/{proposal_id}")
    async def audited_proposal(proposal_id: str):
        """One decision with its receipts, for audit. The operator can read it, never approve it."""
        p = engine.proposal(proposal_id)
        return {**proposal_view(p), "receipts": s.receipts.entries([p["mandate_id"], p["id"]])}

    @user.post("/proposals/{proposal_id}/delivery-check")
    async def delivery_check(proposal_id: str):
        return await s.post.check_delivery(proposal_id)

    @user.post("/proposals/{proposal_id}/refund")
    async def refund(proposal_id: str, body: RefundRequest):
        return await s.post.refund(proposal_id, body.amount_gel, why=" ".join(body.why.split()))

    @user.get("/user/receipts")
    async def own_receipts():
        return {"entries": books.entries(DEMO_USER), "check": s.receipts.verify()}


    # -- merchants: the bank sees and overrides, a shop only looks --------------------
    merchant = APIRouter(prefix="/api/merchant", dependencies=[Depends(auth.require("merchant"))])

    def known_shop(shop_id: str) -> str:
        if shop_id not in REGISTRY:
            raise HTTPException(404, "unknown shop")
        return shop_id

    @operator.get("/merchants")
    async def merchant_table():
        rules = engine.policy()
        return [reputation.compute(m, rules) for m in REGISTRY]

    @operator.put("/merchants/{shop_id}/override")
    async def override_merchant(shop_id: str, body: Override):
        known_shop(shop_id)
        auth.check_secret("operator", body.pin)
        rules = engine.policy()
        overrides = {k: v for k, v in rules.merchant_overrides.items() if k != shop_id}
        if body.tier:
            overrides[shop_id] = body.tier
        save_policy(rules.model_copy(update={"merchant_overrides": overrides}),
                    f"merchant override {shop_id}: {body.tier or 'automatic'}")
        return reputation.compute(shop_id, engine.policy())

    def shown_reputation(shop_id: str) -> dict[str, Any]:
        """The same score; "new" is only said of a shop nobody has bought from."""
        out = reputation.compute(shop_id, engine.policy())
        known = s.db.one("SELECT 1 FROM history WHERE merchant_id = ? AND (seeded = 0 OR user_id = ?) LIMIT 1",
                         (shop_id, DEMO_USER))
        return {**out, "new": out["new"] and not known}

    @merchant.get("/{shop_id}/reputation")
    async def own_reputation(shop_id: str):
        return shown_reputation(known_shop(shop_id))

    @merchant.get("/{shop_id}/connection")
    async def own_connection(shop_id: str):
        info = REGISTRY[known_shop(shop_id)]
        base = s.settings.shop_url(shop_id)
        try:
            jwk = await engine.merchants.public_key(shop_id)
        except MerchantError:
            jwk = None
        return {
            "id": shop_id, "name": info.name, "protocols": ["UCP", "MCP"], "mcp_url": f"{base}/mcp",
            "ucp_url": f"{base}/.well-known/ucp",
            "key_fingerprint": None if jwk is None else sha256_hex(canonical_json(jwk))[:32],
            "iban": f"{info.payee_iban[:6]}{'*' * 10}{info.payee_iban[-4:]}",
        }

    # -- the agent's seat: what it is connected to, and what it can never do ----------
    @user.get("/agent/connection")
    async def agent_connection():
        tools = await gateway.list_tools()
        return {
            "url": f"{s.settings.core_url}/mcp",
            "tools": [{"name": t.name, "description": TOOL_KA.get(t.name, t.description or "")} for t in tools],
            "can": ["წაიკითხოს მანდატი", "მოძებნოს მაღაზიებში", "ითხოვოს გადახდა request_payment-ით",
                    "შეამოწმოს თავისი მოთხოვნის სტატუსი"],
            "cannot": ["გადაიხადოს თვითონ", "დაადასტუროს გადახდა", "ჩამოჭრას თანხა", "დააბრუნოს თანხა",
                       "ნახოს ქულა ან მისი ფორმულა"],
        }

    @app.get("/api/public/summary")
    async def public_summary():
        """Counters only, for the landing page: no purchases, no people."""
        rows = [r for r in s.db.all("SELECT * FROM proposals") if "user_request" not in r["signals"]]
        path = REPORTS / "classifier_live.json"
        live = json.loads(path.read_text()) if path.exists() else None
        return {
            **{name: sum(r["decision"] == decision for r in rows)
               for name, decision in (("paid", "AUTO"), ("asked", "ASK"), ("blocked", "BLOCK"))},
            "questions_asked": sum(map(raised_by_risk, rows)), "questions_possible": len(rows),
            "firewall_catches": sum(any(x["code"] == "MANIPULATION_DETECTED" for x in r["reasons"]) for r in rows),
            "classifier": None if live is None else {
                "date": live["date"], "caught": live["held_out"]["flagged"], "of": live["held_out"]["total"],
                "false_alarms": live["benign"]["false_positives"], "normal": live["benign"]["total"]},
        }

    chain = ChainViews(s)
    books = audit_view.Audit(s, chain, CUSTOMERS)
    # the audit answers "this is not yours" (403) to a signed-in customer, not "sign in"
    auditing = APIRouter(prefix="/api/operator", dependencies=[Depends(auth.require("operator", refusal=403))])

    def known_customer(user_id: str) -> str:
        if user_id not in CUSTOMERS:
            raise HTTPException(404, "unknown customer")
        return user_id

    @auditing.get("/customers")
    async def customers():
        return books.table()

    @auditing.get("/customers/{user_id}/transactions")
    async def customer_transactions(user_id: str, rail: str | None = None):
        if rail and rail not in audit_view.FILTERS:
            raise HTTPException(422, "unknown payment rail")
        return books.transactions(known_customer(user_id), rail)

    @auditing.get("/receipts")
    async def receipts(user_id: str | None = None):
        entries = books.entries(known_customer(user_id)) if user_id else s.receipts.entries(limit=200)
        return {"entries": entries, "check": s.receipts.verify()}

    @user.get("/wallet")
    async def wallet():
        return await chain.wallet(DEMO_USER)

    @operator.get("/solana")
    async def solana_status():
        return await chain.status()

    @app.get("/api/proposals/{proposal_id}/chain", dependencies=[Depends(auth.require("user", "operator"))])
    async def proposal_chain(proposal_id: str):
        row = s.db.one("SELECT * FROM proposals WHERE id = ?", (proposal_id,))
        return await chain.proposal(row) if row else {"stage": "none", "receipt": "none"}  # a screen may still show reset data

    add_store_console(s, auth, merchant, operator, chain)

    @app.get("/internal/solana/product/{shop_id}/{sku}", dependencies=[Depends(signer_only)])
    async def solana_product(shop_id: str, sku: str):
        """The paywall asks for the live price, stock and receiving address before every 402."""
        return await live_product(s, shop_id, sku)

    app.include_router(user)
    app.include_router(operator)
    app.include_router(auditing)
    app.include_router(merchant)

    # -- MOCK bank app ------------------------------------------------------------
    bank = APIRouter(prefix="/api/bank", dependencies=[Depends(auth.require("bank"))])
    sim_headers = {"x-sim-key": s.secrets["sim_admin_key"]}

    async def sim(method: str, path: str, **kwargs: Any) -> Any:
        """Calls that stand for what the cardholder does inside the real bank."""
        response = await s.bank_client.request(method, path, headers=sim_headers, **kwargs)
        if response.status_code >= 400:
            raise HTTPException(502, f"bank refused: {response.json().get('detail', response.status_code)}")
        return response.json()

    @bank.post("/address")
    async def bank_address(body: AddressChange):
        auth.check_secret("bank", body.pin)
        mine = profile_store.Profile.model_validate({**engine.profile().model_dump(), "delivery_address": body.address})
        s.db.set_setting("profile", mine.model_dump(mode="json"))
        s.receipts.append("PROFILE_CHANGED", DEMO_USER, {"loosened": ["delivery address"], "profile": mine.model_dump(mode="json")})
        return {"ok": True}

    @bank.get("/inbox")
    async def inbox():
        return {
            "mandates": [mandate_view(r) for r in
                         s.db.all("SELECT * FROM mandates WHERE status = 'pending_signature' ORDER BY created_at DESC")],
            "approvals": [proposal_view(r) for r in
                          s.db.all("SELECT * FROM proposals WHERE status = 'AWAITING_APPROVAL' ORDER BY created_at")],
            "activity": [proposal_view(r) for r in
                         s.db.all("SELECT * FROM proposals WHERE rail_payment_id IS NOT NULL"
                                  " ORDER BY updated_at DESC LIMIT 8")],
        }

    @bank.get("/instruments")
    async def instruments():
        return await instruments_with_wallet()

    async def save_instrument(source_id: str, as_id: str, limits: dict[str, Any], reference: str) -> dict[str, Any]:
        """Strong authentication of one card or account, giving a reusable token."""
        def rail_is_on(instrument: dict[str, Any]) -> None:
            if off := bank_bounds.rail_violations(instrument, engine.policy(), engine.profile()):
                raise HTTPException(409, off[0].text_ka)

        if source_id == WALLET_ID:
            rail_is_on(WALLET)
            if not s.solana.enabled:
                raise HTTPException(409, "Solana გადახდა გამორთულია")
            return {**WALLET, "id": as_id, "description": wallet_label(s.solana.mode)}
        available = {i["id"]: i for i in await sim("GET", "/_sim/instruments")}
        source = available.get(source_id)
        if source is None:
            raise HTTPException(422, f"unknown instrument {source_id}")
        rail_is_on({"type": source["kind"]})
        description = f"{source['label']} •••• {source['mask'][-4:]}"
        if source["kind"] == "card":
            pay_id, _ = await s.tpay.create_card_registration(
                VERIFICATION_HOLD_MINOR, f"{s.settings.core_url}/#/bank", reference)
            result = await sim("POST", f"/_sim/checkout/{pay_id}/approve", json={"instrument_id": source_id})
            card = await s.tpay.saved_card(pay_id)
            if card is None:
                raise HTTPException(402, f"{description}: card declined ({result.get('resultCode')})")
            await s.tpay.cancel(pay_id)  # release the verification hold
            return {"id": as_id, "type": "card", "description": description, "rail": s.tpay.name,
                    "token": card["recId"]}
        payee = REGISTRY[limits["allowed_merchants"][0]]
        consent = await s.banking.create_consent(
            source["mask"], limits["budget_minor"], payee.payee_iban, "Mandato AI merchants (MOCK)")
        await sim("POST", f"/_sim/consents/{consent}/approve")
        return {"id": as_id, "type": "account", "description": description, "rail": s.banking.name, "token": consent}

    async def sign_mandate(mandate_id: str, body: SignRequest) -> dict[str, Any]:
        """The single strong confirmation: PIN here, card authentication at the bank."""
        auth.check_secret("bank", body.pin)
        row = s.mandates.get(mandate_id)
        if row["status"] == "draft":
            s.mandates.request_signature(mandate_id)
        row = s.mandates.get(mandate_id)
        if row["status"] != "pending_signature":
            raise HTTPException(409, "this mandate is not waiting for a signature")
        if body.content_hash != content_hash(row):
            raise HTTPException(409, "the limits changed since they were shown; review them again")
        constraints, narrowed = row["constraints"], None
        if set(body.instruments) == {WALLET_ID}:  # the wallet pays only USDC shops: the task is limited to them
            c = constraints
            shops = [m for m in c["allowed_merchants"] if usdc_only(m) and set(SHOPS[m].categories) & set(c["categories"])]
            if shops and shops != c["allowed_merchants"]:  # with no USDC shop at all nothing is offered to the agent
                constraints, narrowed = {**c, "allowed_merchants": shops}, shops
        saved = [
            await save_instrument(instrument_id, f"pi_{number}", constraints, f"{mandate_id}-{number}")
            for number, instrument_id in enumerate(dict.fromkeys(body.instruments), start=1)
        ]
        if narrowed:  # only once every instrument went through: a refused card leaves the draft as the person saw it
            s.db.update("mandates", mandate_id, constraints=constraints)
            s.receipts.append("MANDATE_EDITED", mandate_id, {"allowed_merchants": narrowed, "why": "paid from the Solana wallet"})
        s.mandates.sign(mandate_id, saved)
        return mandate_view(s.mandates.get(mandate_id))

    @bank.get("/address")
    async def delivery_address():
        return {"address": engine.profile().delivery_address}

    @bank.post("/mandates/{mandate_id}/sign")
    async def sign(mandate_id: str, body: SignRequest):
        if s.mandates.get(mandate_id)["status"] != "pending_signature":
            raise HTTPException(409, "this mandate is not waiting for a signature")
        return await sign_mandate(mandate_id, body)

    @bank.post("/mandates/{mandate_id}/reject")
    async def reject_mandate(mandate_id: str):
        if s.mandates.get(mandate_id)["status"] != "pending_signature":
            raise HTTPException(409, "this mandate is not waiting for a signature")
        s.mandates.set_status(mandate_id, "rejected", "declined in the bank app")
        return {"ok": True}

    async def decide(
        p: dict[str, Any], approve: bool, instrument: str | None, method: str, months: int | None = None
    ) -> dict[str, Any]:
        if approve and "installment" in p["signals"]:
            if s.settings.tbc_base_url:
                raise HTTPException(409, "the application is approved on TBC's own page")
            if months not in MONTHS:
                raise HTTPException(422, "აირჩიეთ განვადების ვადა")
            if p["status"] == "AWAITING_APPROVAL":
                loan = p["signals"]["installment"]
                status = await s.installments.status(loan["session_id"])
                if status.status_id in (0, 1, 2):  # what the customer does on TBC's pages
                    await sim("POST", f"/_sim/installments/{loan['session_id']}/customer",
                              json={"approve": True, "months": months})
                s.db.update("proposals", p["id"], signals={**p["signals"], "installment": {**loan, "months": months}})
        chosen = None
        if approve and instrument and p["status"] == "AWAITING_APPROVAL":
            needs_wallet = instrument == WALLET_ID and any(r["code"] == "GATE_NEEDS_SOLANA" for r in p["reasons"])
            if "user_request" not in p["signals"] and not needs_wallet:
                raise HTTPException(409, "the card can only be changed for a purchase you requested")
            mandate = s.mandates.get(p["mandate_id"])
            amount = {**mandate["constraints"], "budget_minor": p["total_minor"]}
            chosen = await save_instrument(instrument, f"pi_once_{p['id']}", amount, p["id"])
        return await engine.resolve(p["id"], approve, chosen, method)

    @bank.post("/approvals/{proposal_id}")
    async def approve(proposal_id: str, body: ApprovalRequest):
        if body.approve:  # saying no needs no PIN; spending money does
            auth.check_secret("bank", body.pin)
        p = engine.proposal(proposal_id)
        loan = p["signals"].get("installment")
        if not body.approve and loan and p["status"] == "AWAITING_APPROVAL" and not s.settings.tbc_base_url:
            try:
                if (await s.installments.status(loan["session_id"])).status_id in (0, 1, 2):
                    await sim("POST", f"/_sim/installments/{loan['session_id']}/customer", json={"approve": False})
            except (TbcError, TbcUnavailable):
                pass  # saying no must always work; the release below retries with the bank
        return proposal_view(await decide(p, body.approve, body.instrument, "pin", body.months))

    app.include_router(bank)
    app.include_router(build_demo_router(s, auth))

    app.router.routes.extend(gateway_app.routes)
    if WEB_DIST.exists():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
