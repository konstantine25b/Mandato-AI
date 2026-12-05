/** Mandato AI's x402 signer. Nothing is signed unless the core says yes to exactly these payment terms. */
import { timingSafeEqual } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { x402Client } from "@x402/core/client";
import { decodePaymentResponseHeader } from "@x402/core/http";
import type { PaymentRequirements } from "@x402/core/types";
import { toClientSvmSigner } from "@x402/svm";
import { ExactSvmScheme } from "@x402/svm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import express from "express";
import type { KeyPairSigner } from "@solana/kit";
import { DEVNET_CAIP2, USDC_MINT, rpcUrl } from "./config.js";

export interface Requirements { network: string; asset: string; payTo: string; amount: string }
export type Verdict = { allow: boolean; reason: string };
export type Authorize = (proposalId: string, approvalToken: string, requirements: Requirements) => Promise<Verdict>;
export interface Paid { signature: string; payTo: string; amount: string; network: string; body: unknown }

export class Aborted extends Error { constructor(public code: "ABORTED" | "INSUFFICIENT" | "FAILED", message: string) { super(message); } }

const terms = (r: PaymentRequirements): Requirements => ({
  network: r.network, asset: r.asset, payTo: r.payTo, amount: String((r as { amount?: string }).amount ?? ""),
});

/** A client that asks the core before every signature. The USD cap is the bank's bound; Mandato AI is the real limit. */
export function mandatoClient(options: {
  signer: KeyPairSigner; maxUsd: number; authorize: Authorize; proposalId: string; approvalToken: string;
  balanceUnits: () => Promise<bigint>; seen: { requirements?: Requirements; refused?: Aborted; signing?: boolean };
}) {
  const client = new x402Client()
    .register(DEVNET_CAIP2, new ExactSvmScheme(toClientSvmSigner(options.signer), { rpcUrl: rpcUrl() }))
    .setSpendControls({ maxAmountPerPayment: `$${options.maxUsd}` });
  client.onBeforePaymentCreation(async ({ selectedRequirements }) => {
    const wanted = terms(selectedRequirements);
    options.seen.requirements = wanted;
    const refuse = (code: "ABORTED" | "INSUFFICIENT", reason: string) => {
      options.seen.refused = new Aborted(code, reason);
      return { abort: true as const, reason };
    };
    if (wanted.network !== DEVNET_CAIP2 || wanted.asset !== USDC_MINT) return refuse("ABORTED", "not devnet USDC");
    let verdict: Verdict;
    try { verdict = await options.authorize(options.proposalId, options.approvalToken, wanted); }
    catch { return refuse("ABORTED", "Mandato AI არ პასუხობს, ხელი არ მოეწერა"); }
    if (!verdict.allow) return refuse("ABORTED", verdict.reason);
    let held: bigint;
    try { held = await options.balanceUnits(); } catch { return refuse("ABORTED", "ქსელი არ პასუხობს, ხელი არ მოეწერა"); }
    if (held < BigInt(wanted.amount)) return refuse("INSUFFICIENT", "insufficient USDC");
    options.seen.signing = true;  // from here on a payment may leave this process
    return undefined;
  });
  return client;
}

/** Results are remembered by proposal, so a retried request can never pay twice. */
export class Ledger {
  private data: Record<string, any> = {};
  constructor(private path = "") { if (path && existsSync(path)) this.data = JSON.parse(readFileSync(path, "utf8")); }
  get(key: string) { return this.data[key]; }
  set(key: string, value: unknown) {
    this.data[key] = value;
    if (this.path) { mkdirSync(dirname(this.path), { recursive: true }); writeFileSync(this.path, JSON.stringify(this.data)); }
  }
}

export async function pay(url: string, proposalId: string, approvalToken: string, deps: {
  signer: KeyPairSigner; maxUsd: number; authorize: Authorize; balanceUnits: () => Promise<bigint>; fetch?: typeof fetch;
}): Promise<Paid> {
  const seen: { requirements?: Requirements; refused?: Aborted; signing?: boolean } = {};
  const client = mandatoClient({ ...deps, proposalId, approvalToken, seen });
  let response: Response;
  try {
    response = await wrapFetchWithPayment(deps.fetch ?? fetch, client)(url, { signal: AbortSignal.timeout(90_000) });
  } catch (error) {
    if (seen.refused) throw seen.refused;
    // nothing was signed (paywall down, catalog gone, bad offer): that is a clean failure, not an unknown payment
    if (!seen.signing) throw new Aborted("FAILED", `მაღაზიის გადახდის გვერდი ვერ პასუხობს, ხელი არ მოეწერა (${String((error as Error).message).slice(0, 120)})`);
    throw error;
  }
  const header = response.headers.get("PAYMENT-RESPONSE");
  if (!response.ok || !header) {
    if (seen.refused) throw seen.refused;
    const text = await response.text().catch(() => "");
    throw new Aborted(/insufficient/i.test(text) ? "INSUFFICIENT" : "FAILED", `payment refused (${response.status}) ${text.slice(0, 200)}`);
  }
  const settled = decodePaymentResponseHeader(header);
  if (!settled.success) throw new Aborted("FAILED", settled.errorReason ?? "settlement failed");
  return { signature: settled.transaction, payTo: seen.requirements!.payTo, amount: seen.requirements!.amount,
           network: seen.requirements!.network, body: await response.json().catch(() => null) };
}

export interface SignerDeps {
  secret: string; address: string; maxUsd: () => Promise<number>; authorize: Authorize; ledger: Ledger;
  pay: (url: string, proposalId: string, approvalToken: string, maxUsd: number) => Promise<Paid>;
  anchor: (text: string) => Promise<string>;
  refund: (shop: string, units: bigint, onSigned: (signature: string) => void) => Promise<string>;
  facts: (signature: string) => Promise<unknown>;
  balances: () => Promise<unknown>;
  wallet?: (owner: string) => Promise<unknown>;
  movements?: (owner: string, since: number) => Promise<unknown>;
  merchantsBase: string;
}

export function createSignerApp(deps: SignerDeps) {
  const app = express();
  app.use(express.json({ limit: "64kb" }));
  app.get("/health", (_req, res) => { res.json({ service: "mandato-signer", network: DEVNET_CAIP2, address: deps.address }); });
  app.use((req, res, next) => {  // localhost only is not enough: every call carries the shared secret
    const given = Buffer.from(String(req.header("x-mandato-signer-secret") ?? ""));
    const expected = Buffer.from(deps.secret);
    if (given.length !== expected.length || !timingSafeEqual(given, expected)) { res.status(401).json({ error: "signer secret required" }); return; }
    next();
  });
  const safely = (work: (req: express.Request) => Promise<unknown>) => async (req: express.Request, res: express.Response) => {
    try { res.json(await work(req)); } catch (error) {
      const aborted = error instanceof Aborted;
      const timeout = !aborted && /timeout|aborted|fetch failed|not confirmed/i.test(String(error));
      res.status(aborted ? 409 : timeout ? 504 : 502).json({ code: aborted ? error.code : timeout ? "UNKNOWN" : "RPC", error: String((error as Error).message ?? error).slice(0, 300) });
    }
  };
  app.post("/pay", safely(async (req) => {
    const { url, proposal_id: id, approval_token: token } = req.body as { url: string; proposal_id: string; approval_token: string };
    if (!url.startsWith(`${deps.merchantsBase}/x402/`)) throw new Aborted("ABORTED", "unknown payment address");
    const before = deps.ledger.get(`pay:${id}`);
    if (before?.signature) return before;
    if (before?.pending) throw new Error("the earlier attempt was not confirmed (timeout)");
    const maxUsd = await deps.maxUsd().catch(() => { throw new Aborted("ABORTED", "Mandato AI არ პასუხობს, ხელი არ მოეწერა"); });
    deps.ledger.set(`pay:${id}`, { pending: true });
    try {
      const paid = await deps.pay(url, id, token, maxUsd);
      deps.ledger.set(`pay:${id}`, paid);
      return paid;
    } catch (error) {
      if (error instanceof Aborted) deps.ledger.set(`pay:${id}`, undefined);  // nothing was signed or the chain refused it
      throw error;
    }
  }));
  app.post("/anchor", safely(async (req) => {
    const { proposal_id: id, receipt_hash: hash, payment_signature: payment } = req.body as Record<string, string>;
    return { signature: await deps.anchor(`mandato:v1:${id}:${hash}:${payment}`) };
  }));
  const finish = (key: string, payment: string, signature: string, amount: string) => {
    deps.ledger.set(key, { signature, amount });
    deps.ledger.set(`refunded:${payment}`, (BigInt(deps.ledger.get(`refunded:${payment}`) ?? "0") + BigInt(amount)).toString());
    deps.ledger.set(`refunds:${payment}`, [...(deps.ledger.get(`refunds:${payment}`) ?? []), { signature, units: amount }]);
    deps.ledger.set(`pending:${payment}`, undefined);
    return { signature, amount };
  };
  /** A refund that was sent but never confirmed to us: look on the chain before anything else is done. */
  const settle = async (payment: string) => {
    const open = deps.ledger.get(`pending:${payment}`) as { key: string; signature: string; amount: string; at: number } | undefined;
    if (!open) return;
    const found = await deps.facts(open.signature) as { found?: boolean; failed?: boolean };
    if (found.found && !found.failed) finish(open.key, payment, open.signature, open.amount);
    else if (found.found || Date.now() - open.at > 150_000) deps.ledger.set(`pending:${payment}`, undefined);  // failed, or its blockhash expired
    else throw new Error("an earlier refund is not confirmed yet (timeout)");
  };
  app.post("/refund", safely(async (req) => {
    const { shop, amount, proposal_id: id, payment_signature: payment, refund_id: refundId } = req.body as Record<string, string>;
    const key = `refund:${id}:${refundId}`;
    await settle(payment);
    const before = deps.ledger.get(key);
    if (before) {
      if (before.amount !== amount) throw new Aborted("ABORTED", "an earlier refund of a different amount already went through");
      return before;
    }
    let sent = false;
    try {
      const signature = await deps.refund(shop, BigInt(amount), (sig) => {
        sent = true;
        deps.ledger.set(`pending:${payment}`, { key, signature: sig, amount, at: Date.now() });
      });
      return finish(key, payment, signature, amount);
    } catch (error) {
      if (sent) throw new Error(`refund sent but not confirmed (timeout): ${String((error as Error).message).slice(0, 120)}`);
      throw error;
    }
  }));
  app.get("/status/:signature", safely(async (req) => {
    const signature = String(req.params.signature);
    await settle(signature).catch(() => undefined);  // still open: report what is certain
    return { ...(await deps.facts(signature) as object), refunded_units: deps.ledger.get(`refunded:${signature}`) ?? "0",
             refunds: deps.ledger.get(`refunds:${signature}`) ?? [] };
  }));
  app.get("/by-proposal/:id", safely(async (req) => deps.ledger.get(`pay:${req.params.id}`) ?? {}));
  app.get("/balance", safely(async () => deps.balances()));
  app.get("/wallet/:address", safely(async (req) => deps.wallet!(String(req.params.address))));
  app.get("/movements/:address", safely(async (req) => deps.movements!(String(req.params.address), Number(req.query.since ?? 0))));
  return app;
}
