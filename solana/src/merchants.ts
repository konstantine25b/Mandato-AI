/** One paywalled route per product of the USDC shops (x402 "exact" scheme on Solana devnet). */
import { HTTPFacilitatorClient, x402ResourceServer, type FacilitatorClient, type RoutesConfig } from "@x402/core/server";
import { paymentMiddleware } from "@x402/express";
import { ExactSvmScheme } from "@x402/svm/exact/server";
import express from "express";
import { offers, type Item } from "./catalog.js";
import { DEVNET_CAIP2, facilitatorUrl, type Shop } from "./config.js";
import { assertNetwork } from "./guard.js";

export const pathOf = (shop: string, sku: string) => `/x402/${shop}/buy/${sku}`;
export const dollars = (cents: number) => `$${(cents / 100).toFixed(2)}`;

/** What the shop asks for right now: read from the live catalog before every 402. */
export interface Live { title: string; cents: number; payTo: string }
export type Lookup = (shop: string, sku: string) => Promise<Live | 404 | 409>;

/** The catalog files and fixed addresses, for tests that run without Mandato AI. */
export const fixedLookup = (items: Item[], addresses: Record<Shop, string>): Lookup => async (shop, sku) => {
  const item = items.find((i) => i.shop === shop && i.sku === sku);
  return item ? { title: item.title, cents: item.cents, payTo: addresses[item.shop] } : 404;
};

const ROUTE = /^\/x402\/([a-z]+)\/buy\/([A-Za-z0-9_-]{1,40})$/;

/** One paywalled route for every product; price and receiving address are decided per request.
 *  `override` exists only for the payTo-swap attack on the unknown shop. */
export function routesFor(live: (path: string) => Live, override = "", network = DEVNET_CAIP2): RoutesConfig {
  assertNetwork(network);
  return {
    "GET /x402/:shop/buy/:sku": {
      accepts: [{
        scheme: "exact", network: network as `${string}:${string}`,
        price: (context) => dollars(live(context.path).cents),
        payTo: (context) => (context.path.startsWith("/x402/cryptodeals/") && override ? override : live(context.path).payTo),
      }],
      description: "digital goods (demo shop)", mimeType: "application/json",
    },
  };
}

export interface Settled { shop: string; sku: string; signature: string; payer: string }

export function createMerchantsApp(options: {
  items: Item[]; addresses: Record<Shop, string>; override?: string; facilitator?: FacilitatorClient; lookup?: Lookup;
  onSettled?: (settled: Settled) => Promise<void>; syncOnStart?: boolean;
}) {
  const lookup = options.lookup ?? fixedLookup(options.items, options.addresses);
  const facilitator = options.facilitator ?? new HTTPFacilitatorClient({ url: facilitatorUrl() });
  const server = new x402ResourceServer(facilitator).register(DEVNET_CAIP2, new ExactSvmScheme());
  server.onAfterSettle(async (context) => {  // runs before the buyer gets the goods
    const url = String((context.paymentPayload as { resource?: { url?: string } }).resource?.url ?? "");
    const match = url.match(/\/x402\/([a-z]+)\/buy\/([A-Za-z0-9_-]+)/);
    if (match && context.result.success) {
      await options.onSettled?.({ shop: match[1], sku: match[2], signature: context.result.transaction,
                                  payer: context.result.payer ?? "" }).catch((e: unknown) => console.error("shop not told:", e));
    }
  });
  const app = express();
  app.get("/health", (_req, res) => { res.json({ service: "x402-merchants", network: DEVNET_CAIP2 }); });
  const seen = new Map<string, Live>();  // what each path offers, refreshed just before the paywall prices it
  app.use("/x402", async (req, res, next) => {
    const path = `/x402${req.path}`;
    const match = path.match(ROUTE);
    if (!match) { res.status(404).json({ error: "no such product" }); return; }
    try {
      const found = await lookup(match[1], match[2]);
      if (found === 404 || found === 409) {  // not on sale or sold out: no price is quoted at all
        res.status(found).json({ error: found === 404 ? "no such product" : "out of stock" });
        return;
      }
      seen.set(path, found);
      next();
    } catch (error) {
      res.status(503).json({ error: `catalog unreachable: ${String((error as Error).message).slice(0, 100)}` });
    }
  });
  app.use(paymentMiddleware(routesFor((path) => seen.get(path)!, options.override), server, undefined, undefined,
                            options.syncOnStart ?? true));
  app.get("/x402/:shop/buy/:sku", (req, res) => {
    const { shop, sku } = req.params;
    if (shop === "priceradar") {
      const query = String(req.query.q ?? "").slice(0, 80);
      // matched on the catalog, priced live: a merchant's change or a sold-out item shows at once
      Promise.all(offers(options.items, query).map(async (o) => {
        const now = await lookup(o.shop, o.sku).catch(() => 404 as const);
        return typeof now === "number" ? null : { ...o, price_usd: now.cents / 100 };
      })).then((found) => res.json({ shop, sku, query, offers: found.filter(Boolean), mock_data: true }));
      return;
    }
    res.json({ shop, sku, title: seen.get(`/x402/${shop}/buy/${sku}`)?.title, delivered: `download://${shop}/${sku}` });
  });
  return app;
}
