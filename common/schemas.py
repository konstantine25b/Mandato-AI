"""Data contracts between the agent, the shops, Mandato AI and the payment rails."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .provenance import LAYERS, layer_of

Decision = Literal["AUTO", "ASK", "BLOCK"]
Stakes = Literal["low", "medium", "high"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Product(Strict):
    """Structured, enumerable product facts. Contains no merchant free text."""

    sku: str
    product_type: str
    category: str
    brand: str
    model: str
    price_minor: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)
    delivery_days: int = Field(ge=0)
    returnable: bool
    in_stock: bool = True
    tags: list[str] = Field(default_factory=list)


class LineItem(Strict):
    sku: str
    title: str
    quantity: int = Field(ge=1, le=100)
    unit_price_minor: int = Field(gt=0)
    product: Product


class Checkout(Strict):
    """Payload of the merchant-signed checkout JWT."""

    checkout_id: str
    merchant_id: str
    line_items: list[LineItem] = Field(min_length=1, max_length=20)
    shipping_minor: int = Field(default=0, ge=0)  # delivery fee, included in the total
    total_minor: int = Field(gt=0)
    currency: Literal["GEL", "USD", "EUR"] = "GEL"
    # filled by Mandato AI after converting a foreign checkout to GEL; a merchant may not send it
    fx: dict[str, Any] | None = None
    delivery_days: int = Field(ge=0)
    returnable: bool
    iat: int
    exp: int


class Constraints(Strict):
    """What the user authorised. Maps onto AP2 open mandate constraints."""

    categories: list[str] = Field(min_length=1)
    product_types: list[str] = Field(default_factory=list)  # empty = any type in the categories
    purpose: str = ""
    budget_minor: int = Field(gt=0)
    min_amount_minor: int = Field(default=500, ge=0)
    max_amount_minor: int = Field(gt=0)
    currency: Literal["GEL"] = "GEL"
    deadline: str  # ISO date: goods must be able to arrive by then
    allowed_merchants: list[str] = Field(min_length=1)
    max_purchases: int = Field(default=1, ge=1, le=100)
    max_items: int = Field(default=1, ge=1, le=100)  # units per payment
    attention_budget_per_week: int = Field(default=3, ge=0, le=100)
    autonomy: Literal["auto", "suggest"] = "auto"  # suggest: show the choice and wait for "yes, buy it"


class AgentTrace(BaseModel):
    """Filled by the agent's harness, not by the model. Mandato AI treats it as a hint
    that can only add suspicion: a missing trace counts as contaminated."""

    read_untrusted_text: bool = True
    untrusted_reads: list[dict[str, str]] = Field(default_factory=list, max_length=200)  # [{merchant, sku}]
    alternatives_seen: int = 0


class Reason(BaseModel):
    code: str
    impact: float = 0.0
    detail: str = ""
    text_ka: str = ""
    layer: str = ""  # which layer produced it; filled from the code unless the producer says otherwise

    @model_validator(mode="after")
    def know_the_layer(self) -> "Reason":
        if not self.layer:
            self.layer = layer_of(self.code)
        if self.layer not in LAYERS:
            raise ValueError(f"unknown layer {self.layer}")
        return self


class ScoreResult(BaseModel):
    decision: Decision
    score: float
    stakes: Stakes
    reasons: list[Reason]
    thresholds: dict[str, float]
    signals: dict[str, Any] = Field(default_factory=dict)
