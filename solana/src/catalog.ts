/** The USDC shops' goods, read from the same catalogs the MCP shops serve. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ROOT, USDC_SHOPS, type Shop } from "./config.js";

export interface Item { shop: Shop; sku: string; title: string; cents: number }

export function loadItems(root = ROOT): Item[] {
  return USDC_SHOPS.flatMap((shop) => {
    const catalog = JSON.parse(readFileSync(join(root, "shops", "catalogs", `${shop}.json`), "utf8")) as {
      products: { sku: string; title: string; price_minor: number }[];
    };
    return catalog.products.map((p) => ({ shop, sku: p.sku, title: p.title, cents: p.price_minor }));
  });
}

export interface Offer { shop: Shop; sku: string; price_usd: number }

/** What the price radar sells for a cent: the matching goods of the other USDC shops, cheapest of the best matches first.
 *  Only structured fields go back to the agent, never a seller's text. */
export function offers(items: Item[], query: string, limit = 5): Offer[] {
  const words = query.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter((w) => w.length >= 4);
  return items.filter((i) => i.shop !== "priceradar")
    .map((i) => ({ i, hits: words.filter((w) => i.title.toLowerCase().includes(w)).length }))
    .filter((x) => x.hits > 0)
    .sort((a, b) => b.hits - a.hits || a.i.cents - b.i.cents)
    .slice(0, limit)
    .map(({ i }) => ({ shop: i.shop, sku: i.sku, price_usd: i.cents / 100 }));
}
