"""State of one MOCK shop: catalog and signed checkouts in memory, orders optionally saved to a file."""

from __future__ import annotations

import copy
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

import jwt

from common.crypto import SigningKey, sha256_b64url, verify_jws
from common.schemas import Checkout, LineItem, Product
from common.shop_directory import SHOPS, delivery_fee_minor
from common.taxonomy import CATEGORIES, PRODUCT_TYPES

CATALOGS = Path(__file__).parent / "catalogs"
CHECKOUT_TTL = 3600
PRODUCT_FIELDS = tuple(Product.model_fields)


class ShopError(Exception):
    def __init__(self, code: str, detail: str, status: int = 400):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.status = code, detail, status


class Shop:
    def __init__(
        self, shop_id: str, key: SigningKey, seconds_per_day: float = 0.0, orders_file: Path | None = None
    ) -> None:
        self.shop_id, self.key, self.seconds_per_day = shop_id, key, seconds_per_day
        self.orders_file = orders_file
        self._catalog = json.loads((CATALOGS / f"{shop_id}.json").read_text())
        self.name: str = self._catalog["name"]
        self.currency: str = SHOPS[shop_id].currency
        self._restore()
        if orders_file is not None and orders_file.exists():
            self.orders = json.loads(orders_file.read_text())
        if self.catalog_file is not None and self.catalog_file.exists():
            self.products = json.loads(self.catalog_file.read_text())

    def reset(self) -> None:
        self._restore()
        self._save()
        if self.catalog_file is not None and self.catalog_file.exists():
            self.catalog_file.unlink()

    @property
    def usdc(self) -> bool:
        return "usdc" in SHOPS[self.shop_id].accepts

    @property
    def catalog_file(self) -> Path | None:
        """A merchant who manages the catalog keeps their changes over a restart."""
        return self.orders_file.with_suffix(".catalog.json") if self.orders_file and self.usdc else None

    def _save_catalog(self) -> None:
        if self.catalog_file is None:
            return
        self.catalog_file.parent.mkdir(parents=True, exist_ok=True)
        draft = self.catalog_file.with_suffix(".tmp")
        draft.write_text(json.dumps(self.products, ensure_ascii=False))
        draft.replace(self.catalog_file)

    def _save(self) -> None:
        """A restart must not lose parcels that are on their way."""
        if self.orders_file is None:
            return
        self.orders_file.parent.mkdir(parents=True, exist_ok=True)
        draft = self.orders_file.with_suffix(".tmp")
        draft.write_text(json.dumps(self.orders, ensure_ascii=False))
        draft.replace(self.orders_file)

    def _restore(self) -> None:
        self.products: dict[str, dict] = {p["sku"]: copy.deepcopy(p) for p in self._catalog["products"]}
        self.checkouts: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.usdc_paid: list[dict[str, str]] = []  # settlements reported by the x402 paywall
        self.order_mode = "ok"  # ok | reject
        self.fulfilment = "normal"  # normal | wrong_item | lost | damaged

    def product(self, sku: str) -> dict:
        item = self.products.get(sku)
        if item is None:
            raise ShopError("UNKNOWN_SKU", f"no product {sku}", 404)
        return item

    @staticmethod
    def available(item: dict) -> bool:
        """On sale, not marked out of stock, and not sold out (stock None = unlimited)."""
        return bool(item["in_stock"]) and item.get("active", True) and (item.get("stock") is None or item["stock"] > 0)

    def structured(self, sku: str) -> Product:
        item = self.product(sku)
        return Product(**{k: item[k] for k in PRODUCT_FIELDS if k in item} | {"in_stock": self.available(item)})

    # -- the merchant's own catalog (USDC shops) ------------------------------
    def add_product(self, fields: dict[str, Any]) -> dict[str, Any]:
        if not self.usdc:
            raise ShopError("NOT_MANAGED", "this shop's catalog is not managed here", 404)
        sku = f"NEW-{secrets.token_hex(3).upper()}"
        kind = fields["product_type"]
        self.products[sku] = {
            "sku": sku, "product_type": kind, "category": "digital", "brand": self.name, "model": fields["name"],
            "title": fields["name"], "description": fields.get("description", ""), "reviews": [], "tags": [],
            "price_minor": round(fields["price"] * 100), "rating": 4.0, "delivery_days": 0,
            "returnable": kind not in ("game_code", "api_call"), "in_stock": True,
            "stock": fields.get("stock"), "active": fields.get("active", True),
        }
        self._save_catalog()
        return self.products[sku]

    def edit_product(self, sku: str, fields: dict[str, Any]) -> dict[str, Any]:
        item = self.product(sku)
        if "name" in fields:
            item["title"] = item["model"] = fields["name"]
        if "description" in fields:
            item["description"] = fields["description"]
        if "price" in fields:
            item["price_minor"] = round(fields["price"] * 100)
        if "product_type" in fields and fields["product_type"] != item["product_type"]:
            item["product_type"] = fields["product_type"]
            item["returnable"] = fields["product_type"] not in ("game_code", "api_call")  # a used code cannot come back
        if "stock" in fields:
            item["stock"] = fields["stock"]
        if "active" in fields:
            item["active"] = fields["active"]
        self._save_catalog()
        return item

    def listing(self, sku: str) -> dict[str, Any]:
        """Search-result row: structured facts plus the merchant's short title."""
        p = self.structured(sku).model_dump()
        price, fee = p.pop("price_minor") / 100, delivery_fee_minor(self.shop_id, self.product(sku)["price_minor"]) / 100
        money = ({"price_gel": price, "delivery_fee_gel": fee} if self.currency == "GEL"
                 else {"price": price, "currency": self.currency, "delivery_fee": fee})  # a foreign shop knows no GEL
        return {"merchant_id": self.shop_id, "title": self.product(sku)["title"], **money, **p}

    def search(
        self, query: str = "", product_type: str | None = None, category: str | None = None,
        max_price_gel: float | None = None, limit: int = 20,
    ) -> list[dict[str, Any]]:
        words = [w for w in query.lower().split() if w]
        hits = []
        for sku, p in self.products.items():
            if not p.get("active", True):
                continue
            if product_type and p["product_type"] != product_type:
                continue
            if category and p["category"] != category:
                continue
            if max_price_gel is not None and self.currency == "GEL" and p["price_minor"] > max_price_gel * 100:
                continue
            _, english, georgian, stems = PRODUCT_TYPES[p["product_type"]]
            category_ka, category_stems = CATEGORIES[p["category"]]
            haystack = " ".join([p["title"], p["brand"], p["model"], p["product_type"], p["category"], english,
                                 georgian, category_ka, *p["tags"]]).lower()
            # Georgian words are inflected ("სათამაშოს"), so match word stems as well.
            if words and not any(w in haystack or any(s in w for s in (*stems, *category_stems)) for w in words):
                continue
            hits.append(self.listing(sku))
        hits.sort(key=lambda h: (not h["in_stock"], -h["rating"], h.get("price_gel", h.get("price"))))
        return hits[:limit]

    # -- checkout (UCP-style, signed by the merchant) -------------------------
    def create_checkout(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        if not items or len(items) > 20:
            raise ShopError("BAD_CART", "a cart holds 1-20 lines")
        usdc = "usdc" in SHOPS[self.shop_id].accepts
        if usdc and (len(items) != 1 or items[0].get("quantity", 1) != 1):
            raise ShopError("BAD_CART", "a digital purchase is one item, one copy")
        lines = []
        for entry in items:
            sku, qty = str(entry.get("sku", "")), entry.get("quantity", 1)
            p = self.product(sku)
            if not p.get("active", True):
                raise ShopError("UNKNOWN_SKU", f"{sku} is not on sale", 404)
            if not self.available(p):
                raise ShopError("OUT_OF_STOCK", f"{sku} is out of stock")
            if not isinstance(qty, int) or not 1 <= qty <= 100:
                raise ShopError("BAD_CART", "quantity must be an integer from 1 to 100")
            lines.append(LineItem(sku=sku, title=p["title"], quantity=qty,
                                  unit_price_minor=p["price_minor"], product=self.structured(sku)))
        now = int(time.time())
        subtotal = sum(l.unit_price_minor * l.quantity for l in lines)
        shipping = delivery_fee_minor(self.shop_id, subtotal)
        checkout = Checkout(
            checkout_id=f"chk_{self.shop_id}_{secrets.token_hex(6)}", merchant_id=self.shop_id, line_items=lines,
            shipping_minor=shipping, total_minor=subtotal + shipping,
            currency=self.currency, delivery_days=max(l.product.delivery_days for l in lines),
            returnable=all(l.product.returnable for l in lines), iat=now, exp=now + CHECKOUT_TTL,
        )
        token = self.key.sign(checkout.model_dump(exclude={"fx"}), typ="checkout+jwt")
        self.checkouts[checkout.checkout_id] = {"jwt": token, "checkout": checkout}
        suffix = "_gel" if self.currency == "GEL" else ""
        paywall = {}
        if usdc:
            base = os.environ.get("X402_BASE_URL") or f"http://127.0.0.1:{os.environ.get('X402_PORT') or 8030}"
            paywall = {"x402_url": f"{base}/x402/{self.shop_id}/buy/{lines[0].sku}",
                       "payment_required": {"scheme": "exact", "network": "solana-devnet",
                                            "amount_usdc": checkout.total_minor / 100}}
        return {
            **paywall,
            "checkout_id": checkout.checkout_id, "checkout_jwt": token, f"total{suffix}": checkout.total_minor / 100,
            f"delivery_fee{suffix}": shipping / 100, "currency": self.currency,
            "delivery_days": checkout.delivery_days, "returnable": checkout.returnable,
        }

    def checkout_state(self, checkout_id: str) -> dict[str, Any]:
        """Is the cart still what the merchant signed? Mandato AI asks before paying."""
        entry = self.checkouts.get(checkout_id)
        if entry is None:
            raise ShopError("UNKNOWN_CHECKOUT", checkout_id, 404)
        checkout: Checkout = entry["checkout"]
        problem = None
        if checkout.exp < time.time():
            problem = "EXPIRED"
        for line in checkout.line_items:
            p = self.products.get(line.sku)
            if p is None or not self.available(p):
                problem = "OUT_OF_STOCK"
            elif p["price_minor"] != line.unit_price_minor or p["title"] != line.title:
                problem = "CART_CHANGED"
        return {
            "checkout_id": checkout_id, "checkout_hash": sha256_b64url(entry["jwt"]),
            "valid": problem is None, "problem": problem,
        }

    # -- orders ---------------------------------------------------------------
    def place_order(
        self, checkout_mandate: str, mandato_jwk: dict[str, str], payment_reference: str, address: str = ""
    ) -> dict[str, Any]:
        """Accept an order only with an AP2-style closed Checkout Mandate signed by Mandato AI."""
        try:
            mandate = verify_jws(checkout_mandate, mandato_jwk, typ="mandate+jwt")
        except jwt.InvalidTokenError as exc:
            raise ShopError("BAD_MANDATE", str(exc), 401) from exc
        if mandate.get("vct") != "mandate.checkout.1":
            raise ShopError("BAD_MANDATE", "not a closed checkout mandate", 401)
        token = mandate.get("checkout_jwt", "")
        if mandate.get("checkout_hash") != sha256_b64url(token):
            raise ShopError("BAD_MANDATE", "checkout hash mismatch", 401)
        try:
            checkout = Checkout(**verify_jws(token, self.key.public_jwk, typ="checkout+jwt"))
        except jwt.InvalidTokenError as exc:
            raise ShopError("BAD_CHECKOUT", str(exc)) from exc
        for order in self.orders.values():
            if order["checkout_id"] == checkout.checkout_id and order["status"] != "cancelled":
                return order  # idempotent
        if self.order_mode == "reject":
            raise ShopError("MERCHANT_FAILURE", "the shop cannot accept orders right now", 503)
        state = self.checkout_state(checkout.checkout_id)
        # a USDC order whose money already settled is honoured even if the listing changed in the same second
        if not state["valid"] and not (self.usdc and self._settlement({l.sku for l in checkout.line_items})):
            raise ShopError(state["problem"], "cart is no longer valid", 409)
        order_id = f"ord_{secrets.token_hex(6)}"
        self.orders[order_id] = {
            "order_id": order_id, "checkout_id": checkout.checkout_id, "status": "placed",
            "payment_reference": payment_reference, "created": time.time(), "address": address,
            "delivery_days": checkout.delivery_days,
            "items": [{"sku": l.sku, "quantity": l.quantity} for l in checkout.line_items],
            "delivered_items": [], "condition": None,
            "events": [{"at": time.time(), "status": "placed"}],
        }
        if self.usdc:  # a download is handed over with the order
            order = self.orders[order_id]
            order.update(status="delivered", delivered_items=copy.deepcopy(order["items"]), condition="ok",
                         digital=self._download(checkout.line_items[0]))
            order["events"].append({"at": time.time(), "status": "delivered"})
            sold = self.products.get(checkout.line_items[0].sku)
            if sold and sold.get("stock") is not None:
                sold["stock"] = max(sold["stock"] - 1, 0)
                self._save_catalog()
        if settled := self._settlement({l.sku for l in checkout.line_items}):
            self.orders[order_id]["payment_signature"] = settled
        self._save()
        return self.orders[order_id]

    def _download(self, line: Any) -> dict[str, str]:
        """MOCK goods: a made-up licence key or download link. api_call answers in the payment response itself."""
        kind = line.product.product_type
        if kind in ("software", "game_code"):
            return {"kind": "key", "value": "MOCK-" + "-".join(secrets.token_hex(2).upper() for _ in range(3))}
        if kind in ("ebook", "audiobook"):
            return {"kind": "link", "value": f"download://{self.shop_id}/{line.sku}/{secrets.token_hex(4)}"}
        return {}

    def _settlement(self, skus: set[str]) -> str:
        """The newest USDC payment the paywall reported for these goods that no order has claimed yet."""
        claimed = {o.get("payment_signature") for o in self.orders.values()}
        return next((p["signature"] for p in reversed(self.usdc_paid)
                     if p["sku"] in skus and p["signature"] not in claimed), "")

    def order(self, order_id: str) -> dict[str, Any]:
        if order_id not in self.orders:
            raise ShopError("UNKNOWN_ORDER", order_id, 404)
        self._move(self.orders[order_id])
        return self.orders[order_id]

    def _move(self, order: dict[str, Any]) -> None:
        """Accelerated courier: shipped after a third of the delivery time, delivered at its end."""
        if self.seconds_per_day <= 0:
            return
        total = self.seconds_per_day * max(order["delivery_days"], 1)
        elapsed = time.time() - order["created"]
        if order["status"] == "placed" and elapsed >= total / 3:
            self._step(order)
        if order["status"] == "shipped" and elapsed >= total:
            self._step(order)

    def all_orders(self) -> list[dict[str, Any]]:
        return [self.order(order_id) for order_id in list(self.orders)]

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        order = self.order(order_id)
        order["status"] = "cancelled"
        order["events"].append({"at": time.time(), "status": "cancelled"})
        self._save()
        return order

    def advance_order(self, order_id: str) -> dict[str, Any]:
        """Move an order one step by hand (test panel)."""
        order = self.order(order_id)
        self._step(order)
        return order

    def _step(self, order: dict[str, Any]) -> None:
        if order["status"] == "placed":
            order["status"] = "shipped"
        elif order["status"] == "shipped":
            if self.fulfilment == "lost":
                order["status"] = "lost"
            else:
                order["status"] = "delivered"
                delivered = copy.deepcopy(order["items"])
                if self.fulfilment == "wrong_item":
                    wanted = {i["sku"] for i in delivered}
                    other = min(
                        (p for p in self.products.values() if p["sku"] not in wanted), key=lambda p: p["price_minor"]
                    )
                    delivered[0] = {"sku": other["sku"], "quantity": delivered[0]["quantity"]}
                order["delivered_items"] = delivered
                order["condition"] = "damaged" if self.fulfilment == "damaged" else "ok"
        else:
            return
        order["events"].append({"at": time.time(), "status": order["status"]})
        self._save()
