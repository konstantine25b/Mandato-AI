import { join } from "node:path";
import { anchor, balances, facts, movements, refund, signerFrom, wallet } from "./chain.js";
import { addressOf, coreSecret, coreUrl, keysDir, loadOrCreateKey, mandatoKey, merchantsPort, signerPort, env, type Shop, USDC_SHOPS } from "./config.js";
import { assertDevnet, genesisOf } from "./guard.js";
import { createSignerApp, Ledger, pay, type Authorize } from "./signer.js";
import { rpcUrl } from "./config.js";

await assertDevnet();
const secret = coreSecret("solana_signer_secret");
const key = mandatoKey();
const signer = await signerFrom(key);
const headers = { "content-type": "application/json", "x-mandato-signer-secret": secret };
const authorize: Authorize = async (proposalId, approvalToken, requirements) => {
  const response = await fetch(`${coreUrl()}/internal/solana/authorize`, {
    method: "POST", headers, signal: AbortSignal.timeout(10_000),
    body: JSON.stringify({ proposal_id: proposalId, approval_token: approvalToken, requirements, genesis: await genesisOf(rpcUrl()) }),
  });
  if (!response.ok) return { allow: false, reason: `core refused (${response.status})` };
  return (await response.json()) as { allow: boolean; reason: string };
};
const units = async () => BigInt((await balances(signer.address)).usdc_units);
createSignerApp({
  secret, address: signer.address, authorize, ledger: new Ledger(join(keysDir(), "signer-ledger.json")),
  merchantsBase: env("X402_BASE_URL", `http://127.0.0.1:${merchantsPort()}`),
  maxUsd: async () => {
    const response = await fetch(`${coreUrl()}/internal/solana/limits`, { headers, signal: AbortSignal.timeout(5_000) });
    return ((await response.json()) as { max_usd: number }).max_usd;
  },
  pay: (url, id, token, maxUsd) => pay(url, id, token, { signer, maxUsd, authorize, balanceUnits: units }),
  anchor: (text) => anchor(signer, text),
  refund: async (shop, amount, onSigned) => {
    if (!USDC_SHOPS.includes(shop as Shop)) throw new Error("unknown shop");
    return refund(signer, await signerFrom(loadOrCreateKey(`shop_${shop}`)), addressOf(key), amount, onSigned);
  },
  facts, balances: async () => ({ address: signer.address, ...(await balances(signer.address)) }), wallet, movements,
}).listen(signerPort(), "127.0.0.1", () => console.log(`Mandato AI signer ${signer.address} on :${signerPort()}`));
