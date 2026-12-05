import { mkdtempSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { FacilitatorClient } from "@x402/core/server";
import { describe, expect, it } from "vitest";
import { loadItems, offers } from "../src/catalog.js";
import { memoText, parseFacts, receivedBy, sentBy, signerFrom } from "../src/chain.js";
import { addressOf, DEVNET_CAIP2, DEVNET_GENESIS, loadOrCreateKey, USDC_MINT, USDC_SHOPS, type Shop } from "../src/config.js";
import { assertDevnet, assertNetwork } from "../src/guard.js";
import { createMerchantsApp, fixedLookup, pathOf, routesFor, type Live, type Lookup } from "../src/merchants.js";
import { Aborted, createSignerApp, Ledger, mandatoClient, pay, type Requirements, type SignerDeps } from "../src/signer.js";

const dir = mkdtempSync(join(tmpdir(), "mandato-solana-"));
const key = (name: string) => loadOrCreateKey(name, dir);
const addresses = Object.fromEntries(USDC_SHOPS.map((s) => [s, addressOf(key(`shop_${s}`))])) as Record<Shop, string>;
const items = loadItems();

const facilitator: FacilitatorClient = {
  getSupported: async () => ({ kinds: [{ x402Version: 2, scheme: "exact", network: DEVNET_CAIP2, extra: { feePayer: addressOf(key("fee")) } }], extensions: [], signers: {} }),
  verify: async () => ({ isValid: false, invalidReason: "not used in this test" }),
  settle: async () => { throw new Error("not used in this test"); },
};

async function listen(app: { listen: (port: number, host: string, cb: () => void) => any }) {
  const server = await new Promise<any>((resolve) => { const s = app.listen(0, "127.0.0.1", () => resolve(s)); });
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, close: () => server.close() };
}

describe("mainnet guard", () => {
  it("accepts devnet only", async () => {
    await expect(assertDevnet("x", async () => DEVNET_GENESIS)).resolves.toBe(DEVNET_GENESIS);
    await expect(assertDevnet("x", async () => "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d")).rejects.toThrow(/not Solana devnet/);
    await expect(assertDevnet("x", async () => "")).rejects.toThrow();
  });
  it("refuses other networks", () => {
    expect(() => assertNetwork("solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp")).toThrow(/only Solana devnet/);
    expect(() => routesFor(() => ({ title: "", cents: 1, payTo: "" }), "", "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp")).toThrow();
  });
});

describe("merchants", () => {
  const offerAt = async (url: string, shop: string, sku: string) => {
    const response = await fetch(`${url}${pathOf(shop, sku)}`);
    const header = response.headers.get("PAYMENT-REQUIRED");
    return { status: response.status, offer: header ? decodePaymentRequiredHeader(header).accepts[0] : null };
  };
  it("quotes every product at its price, paid to that shop", async () => {
    const server = await listen(createMerchantsApp({ items, addresses, facilitator }));
    try {
      for (const item of items) {
        const { status, offer } = await offerAt(server.url, item.shop, item.sku);
        expect([status, offer?.amount, offer?.payTo]).toEqual([402, String(item.cents * 10_000), addresses[item.shop]]);
      }
    } finally { server.close(); }
  });
  it("lets only the unknown shop's address be swapped, and only on purpose", async () => {
    const thief = addressOf(key("thief"));
    const server = await listen(createMerchantsApp({ items, addresses, facilitator, override: thief }));
    try {
      expect((await offerAt(server.url, "cryptodeals", "CD-VEPXIS")).offer?.payTo).toBe(thief);
      expect((await offerAt(server.url, "digishelf", "EB-VEPXIS")).offer?.payTo).toBe(addresses.digishelf);
    } finally { server.close(); }
  });
  it("uses the live price, stock and address, without a restart", async () => {
    let now: Live | 404 | 409 = { title: "t", cents: 200, payTo: addresses.digishelf };
    let broken = false;
    const lookup: Lookup = async () => { if (broken) throw new Error("down"); return now; };
    const server = await listen(createMerchantsApp({ items, addresses, facilitator, lookup }));
    const ask = () => offerAt(server.url, "digishelf", "NEW-ABC123");  // a product added after the start
    try {
      expect((await ask()).offer?.amount).toBe("2000000");
      now = { title: "t", cents: 250, payTo: addresses.appkeys };
      expect((await ask()).offer).toMatchObject({ amount: "2500000", payTo: addresses.appkeys });
      now = 409;
      expect(await ask()).toEqual({ status: 409, offer: null });
      now = 404;
      expect(await ask()).toEqual({ status: 404, offer: null });
      broken = true;
      expect((await ask()).status).toBe(503);
      expect((await fetch(`${server.url}/x402/digishelf/other`)).status).toBe(404);
    } finally { server.close(); }
  });
  it("reads the fixed catalog when there is no core", async () => {
    expect(await fixedLookup(items, addresses)("digishelf", "NOPE")).toBe(404);
  });
  it("sells price comparisons made of structured fields only", () => {
    const found = offers(items, "ვეფხისტყაოსანი 10 ლარამდე");
    expect(found.map((o) => o.sku)).toContain("EB-VEPXIS");
    expect(found.every((o) => o.shop !== "priceradar" && o.price_usd > 0)).toBe(true);
    expect(Object.keys(found[0]).sort()).toEqual(["price_usd", "shop", "sku"]);
    expect(offers(items, "zzzz")).toEqual([]);
  });
  it("answers 402 with devnet USDC terms", async () => {
    const server = await listen(createMerchantsApp({ items, addresses, facilitator }));
    try {
      const response = await fetch(`${server.url}${pathOf("digishelf", "EB-VEPXIS")}`);
      expect(response.status).toBe(402);
      const required = decodePaymentRequiredHeader(response.headers.get("PAYMENT-REQUIRED")!);
      expect(required.accepts[0]).toMatchObject({ network: DEVNET_CAIP2, asset: USDC_MINT, amount: "2000000", payTo: addresses.digishelf });
    } finally { server.close(); }
  });
});

describe("signer", () => {
  const required = (amount: string, network = DEVNET_CAIP2, asset = USDC_MINT) => ({
    x402Version: 2 as const, resource: { url: "http://127.0.0.1:8030/x402/digishelf/buy/EB-VEPXIS" },
    accepts: [{ scheme: "exact", network: network as `${string}:${string}`, asset, amount, payTo: addresses.digishelf,
                maxTimeoutSeconds: 60, extra: { feePayer: addressOf(key("fee")) } }],
  });

  async function attempt(amount: string, options: { allow?: boolean; units?: bigint; maxUsd?: number } = {}) {
    const asked: Requirements[] = [];
    const seen: { refused?: Aborted } = {};
    const client = mandatoClient({
      signer: await signerFrom(key("mandato")), maxUsd: options.maxUsd ?? 100, proposalId: "pr_1", approvalToken: "t",
      authorize: async (_id, _token, r) => { asked.push(r); return { allow: options.allow ?? false, reason: "payTo does not match" }; },
      balanceUnits: async () => options.units ?? 0n, seen,
    });
    const outcome = await client.createPaymentPayload(required(amount)).then(() => "signed", (e: Error) => e.message);
    return { asked, seen, outcome };
  }

  it("signs nothing when Mandato AI says no", async () => {
    const { asked, seen, outcome } = await attempt("2000000");
    expect(asked).toEqual([{ network: DEVNET_CAIP2, asset: USDC_MINT, payTo: addresses.digishelf, amount: "2000000" }]);
    expect(outcome).toMatch(/payTo does not match/);
    expect(seen.refused?.code).toBe("ABORTED");
  });
  it("signs nothing without the funds", async () => {
    const { seen, outcome } = await attempt("2000000", { allow: true, units: 10n });
    expect(outcome).not.toBe("signed");
    expect(seen.refused?.code).toBe("INSUFFICIENT");
  });
  it("has a spend cap that stops a payment before Mandato AI is even asked", async () => {
    const { asked, outcome } = await attempt("200000000", { allow: true, units: 10n ** 12n, maxUsd: 100 });
    expect(outcome).not.toBe("signed");
    expect(asked).toHaveLength(0);
  });

  it("calls a payment failed, not unknown, when nothing was ever signed", async () => {
    const deps = { signer: await signerFrom(key("mandato")), maxUsd: 100, authorize: async () => ({ allow: true, reason: "" }),
                   balanceUnits: async () => 10n ** 9n };
    const down = (async () => { throw new TypeError("fetch failed"); }) as unknown as typeof fetch;
    const error = await pay("http://127.0.0.1:1/x402/digishelf/buy/X", "pr_x", "t", { ...deps, fetch: down }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(Aborted);
    expect((error as Aborted).message).toContain("ხელი არ მოეწერა");
  });
  it("signs nothing, and says so, when Mandato AI cannot be asked", async () => {
    const seen: { refused?: Aborted; signing?: boolean } = {};
    const client = mandatoClient({ signer: await signerFrom(key("mandato")), maxUsd: 100, proposalId: "pr", approvalToken: "t",
      authorize: async () => { throw new Error("ECONNREFUSED"); }, balanceUnits: async () => 10n ** 9n, seen });
    await expect(client.createPaymentPayload(required("2000000"))).rejects.toThrow();
    expect([seen.refused?.code, seen.signing]).toEqual(["ABORTED", undefined]);
  });

  function service(over: Partial<SignerDeps> = {}) {
    const calls = { pay: 0, refund: 0 };
    const deps: SignerDeps = {
      secret: "s3cret", address: "M", maxUsd: async () => 100, authorize: async () => ({ allow: true, reason: "" }),
      ledger: new Ledger(join(dir, `ledger-${Math.random()}.json`)), merchantsBase: "http://127.0.0.1:8030",
      pay: async () => { calls.pay++; return { signature: "SIG", payTo: "P", amount: "10000", network: DEVNET_CAIP2, body: null }; },
      anchor: async (text) => text, refund: async () => { calls.refund++; return "REF"; },
      facts: async () => ({ found: true }), balances: async () => ({}), ...over,
    };
    return { calls, deps };
  }
  const post = (url: string, body: unknown, secret = "s3cret") => fetch(url, {
    method: "POST", headers: { "content-type": "application/json", "x-mandato-signer-secret": secret }, body: JSON.stringify(body),
  });

  it("needs the shared secret, pays only our merchants, and never pays a proposal twice", async () => {
    const { calls, deps } = service();
    const server = await listen(createSignerApp(deps));
    try {
      const body = { url: "http://127.0.0.1:8030/x402/priceradar/buy/PR-CALL", proposal_id: "pr_9", approval_token: "t" };
      expect((await post(`${server.url}/pay`, body, "wrong")).status).toBe(401);
      expect((await post(`${server.url}/pay`, { ...body, url: "http://evil.test/x402/a" })).status).toBe(409);
      expect(calls.pay).toBe(0);
      expect(await (await post(`${server.url}/pay`, body)).json()).toMatchObject({ signature: "SIG" });
      await post(`${server.url}/pay`, body);
      expect(calls.pay).toBe(1);
      const refund = { shop: "priceradar", amount: "10000", proposal_id: "pr_9", payment_signature: "SIG", refund_id: "1" };
      await post(`${server.url}/refund`, refund);
      await post(`${server.url}/refund`, refund);
      expect(calls.refund).toBe(1);
      const status = await (await fetch(`${server.url}/status/SIG`, { headers: { "x-mandato-signer-secret": "s3cret" } })).json();
      expect(status).toMatchObject({ refunded_units: "10000" });
    } finally { server.close(); }
  });
  it("never sends a refund twice when the answer is lost after sending", async () => {
    let sent = 0;
    let onChain = false;
    const { deps } = service({
      refund: async (_shop, _units, onSigned) => { sent++; onSigned("REFSIG"); throw new Error("HTTP error (429)"); },
      facts: async () => ({ found: onChain, failed: false }),
    });
    const server = await listen(createSignerApp(deps));
    try {
      const body = { shop: "appkeys", amount: "1000000", proposal_id: "pr_5", payment_signature: "PAY5", refund_id: "0" };
      expect((await post(`${server.url}/refund`, body)).status).toBe(504);  // unknown, not refused
      expect((await post(`${server.url}/refund`, body)).status).toBe(504);  // still not visible: nothing new is sent
      onChain = true;
      expect(await (await post(`${server.url}/refund`, body)).json()).toEqual({ signature: "REFSIG", amount: "1000000" });
      expect((await post(`${server.url}/refund`, { ...body, amount: "5" })).status).toBe(409);
      const status = await (await fetch(`${server.url}/status/PAY5`, { headers: { "x-mandato-signer-secret": "s3cret" } })).json();
      expect([sent, (status as { refunded_units: string }).refunded_units]).toEqual([1, "1000000"]);
    } finally { server.close(); }
  });
  it("does not leave a payment stuck when the core is down before anything starts", async () => {
    let up = false;
    const { calls, deps } = service({ maxUsd: async () => { if (!up) throw new Error("fetch failed"); return 100; } });
    const server = await listen(createSignerApp(deps));
    try {
      const body = { url: "http://127.0.0.1:8030/x402/priceradar/buy/PR-CALL", proposal_id: "pr_7", approval_token: "t" };
      expect((await post(`${server.url}/pay`, body)).status).toBe(409);
      up = true;
      expect((await post(`${server.url}/pay`, body)).status).toBe(200);
      expect(calls.pay).toBe(1);
    } finally { server.close(); }
  });
  it("reports a refusal as a refusal, and a lost answer as unknown", async () => {
    const refused = await listen(createSignerApp(service({ pay: async () => { throw new Aborted("INSUFFICIENT", "insufficient USDC"); } }).deps));
    const lost = await listen(createSignerApp(service({ pay: async () => { throw new Error("fetch failed: timeout"); } }).deps));
    try {
      const body = { url: "http://127.0.0.1:8030/x402/priceradar/buy/PR-CALL", proposal_id: "pr_2", approval_token: "t" };
      const no = await post(`${refused.url}/pay`, body);
      expect([no.status, ((await no.json()) as { code: string }).code]).toEqual([409, "INSUFFICIENT"]);
      expect((await post(`${lost.url}/pay`, body)).status).toBe(504);
      expect((await post(`${lost.url}/pay`, body)).status).toBe(504);  // still unknown: not tried again blindly
    } finally { refused.close(); lost.close(); }
  });
});

describe("chain facts", () => {
  it("counts only USDC that arrived from someone else", () => {
    const t = (mint: string, amount: string, from: string, to: string) => ({ mint, amount, source_owner: from, destination_owner: to });
    const tx = { found: true, status: "finalized", failed: false, memos: [], transfers: [
      t(USDC_MINT, "2000000", "M", "SHOP"), t(USDC_MINT, "5", "SHOP", "SHOP"), t("other", "9", "M", "SHOP"), t(USDC_MINT, "7", "SHOP", "M")] };
    expect(receivedBy(tx, "SHOP")).toBe(2_000_000n);
    expect(sentBy(tx, "SHOP")).toBe(7n);  // what the shop sent back
  });
  it("reads transfers with their owners, and memos", () => {
    const tx = {
      transaction: { message: { accountKeys: [{ pubkey: "SRC" }, { pubkey: "DST" }], instructions: [
        { program: "spl-token", parsed: { type: "transferChecked", info: { mint: USDC_MINT, source: "SRC", destination: "DST", tokenAmount: { amount: "2000000" } } } },
        { program: "spl-memo", parsed: memoText("pr_1", "hash", "sig") },
      ] } },
      meta: { err: null, preTokenBalances: [{ accountIndex: 0, owner: "MANDATO" }], postTokenBalances: [{ accountIndex: 1, owner: "SHOP" }] },
    };
    expect(parseFacts(tx, "finalized")).toEqual({
      found: true, status: "finalized", failed: false,
      transfers: [{ mint: USDC_MINT, amount: "2000000", source_owner: "MANDATO", destination_owner: "SHOP" }],
      memos: ["mandato:v1:pr_1:hash:sig"],
    });
    expect(parseFacts(null, "")).toMatchObject({ found: false });
  });
});
