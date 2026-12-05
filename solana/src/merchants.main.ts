import { loadItems } from "./catalog.js";
import { coreSecret, coreUrl, env, merchantsPort, shopAddress, USDC_SHOPS, type Shop } from "./config.js";
import { assertDevnet } from "./guard.js";
import { createMerchantsApp, type Live, type Lookup } from "./merchants.js";

await assertDevnet();
const addresses = Object.fromEntries(USDC_SHOPS.map((s) => [s, shopAddress(s)])) as Record<Shop, string>;
const shopUrl = (shop: string) => env(`${shop.toUpperCase()}_URL`, `http://127.0.0.1:${env(`${shop.toUpperCase()}_PORT`, String(8019 + USDC_SHOPS.indexOf(shop as Shop)))}`);
/** Price, stock and receiving address as they are right now, from Mandato AI. */
const lookup: Lookup = async (shop, sku) => {
  const response = await fetch(`${coreUrl()}/internal/solana/product/${shop}/${sku}`, {
    headers: { "x-mandato-signer-secret": coreSecret("solana_signer_secret") }, signal: AbortSignal.timeout(5_000),
  });
  if (response.status === 404 || response.status === 409) return response.status;
  if (!response.ok) throw new Error(`core answered ${response.status}`);
  return (await response.json()) as Live;
};
createMerchantsApp({
  items: loadItems(), addresses, lookup, override: env("MERCHANT_PAYTO_OVERRIDE"),
  onSettled: async ({ shop, sku, signature, payer }) => {
    await fetch(`${shopUrl(shop)}/api/x402/paid`, {
      method: "POST", headers: { "content-type": "application/json", "x-mandato-token": coreSecret("core_to_shop_token") },
      body: JSON.stringify({ sku, signature, payer }), signal: AbortSignal.timeout(5_000),
    });
  },
}).listen(merchantsPort(), "127.0.0.1", () => console.log(`x402 merchants on :${merchantsPort()}`));
