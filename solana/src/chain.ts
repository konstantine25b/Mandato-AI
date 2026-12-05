/** What Mandato AI does on the chain besides paying: anchor a receipt, take a refund, read a transaction. */
import {
  address, appendTransactionMessageInstructions, createKeyPairSignerFromBytes, createSolanaRpc, createTransactionMessage,
  getBase64EncodedWireTransaction, getSignatureFromTransaction, pipe, setTransactionMessageFeePayerSigner,
  setTransactionMessageLifetimeUsingBlockhash, signTransactionMessageWithSigners, signature as asSignature,
  type Instruction, type KeyPairSigner,
} from "@solana/kit";
import { getAddMemoInstruction } from "@solana-program/memo";
import {
  findAssociatedTokenPda, getCreateAssociatedTokenIdempotentInstruction, getTransferCheckedInstruction, TOKEN_PROGRAM_ADDRESS,
} from "@solana-program/token";
import { rpcUrl, USDC_DECIMALS, USDC_MINT } from "./config.js";

export const rpc = () => createSolanaRpc(rpcUrl());
export const signerFrom = (key: Uint8Array) => createKeyPairSignerFromBytes(key);

export const ataOf = async (owner: string) => (await findAssociatedTokenPda({
  owner: address(owner), mint: address(USDC_MINT), tokenProgram: TOKEN_PROGRAM_ADDRESS,
}))[0];

export async function createAtaInstruction(payer: KeyPairSigner, owner: string): Promise<Instruction> {
  return getCreateAssociatedTokenIdempotentInstruction({
    payer, ata: await ataOf(owner), owner: address(owner), mint: address(USDC_MINT),
  });
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** The public RPC rate-limits: a read is worth asking again. */
export async function patiently<T>(read: () => Promise<T>, tries = 4, waitMs = 1200): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try { return await read(); } catch (error) {
      if (attempt >= tries) throw error;
      await pause(waitMs * attempt);
    }
  }
}

export async function confirmed(sig: string, timeoutMs = 60_000): Promise<boolean> {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    try {
      const { value } = await rpc().getSignatureStatuses([asSignature(sig)], { searchTransactionHistory: true }).send();
      const status = value[0];
      if (status?.err) return false;
      if (status?.confirmationStatus === "confirmed" || status?.confirmationStatus === "finalized") return true;
    } catch { /* a failed lookup says nothing about the transaction: keep asking */ }
    await pause(1500);
  }
  return false;
}

export async function send(feePayer: KeyPairSigner, instructions: Instruction[], onSigned?: (sig: string) => void): Promise<string> {
  const { value: blockhash } = await patiently(() => rpc().getLatestBlockhash({ commitment: "confirmed" }).send());
  const message = pipe(
    createTransactionMessage({ version: 0 }),
    (m) => setTransactionMessageFeePayerSigner(feePayer, m),
    (m) => setTransactionMessageLifetimeUsingBlockhash(blockhash, m),
    (m) => appendTransactionMessageInstructions(instructions, m),
  );
  const signed = await signTransactionMessageWithSigners(message);
  const sig = getSignatureFromTransaction(signed);
  onSigned?.(sig);  // remembered before it leaves, so a lost answer can never lead to a second transfer
  try {
    await rpc().sendTransaction(getBase64EncodedWireTransaction(signed), { encoding: "base64", preflightCommitment: "confirmed" }).send();
  } catch (error) {
    if (!(await confirmed(sig, 20_000))) throw error;
  }
  if (!(await confirmed(sig))) throw new Error(`transaction ${sig} was not confirmed`);
  return sig;
}

export const memoText = (proposalId: string, receiptHash: string, paymentSignature: string) =>
  `mandato:v1:${proposalId}:${receiptHash}:${paymentSignature}`;

export const anchor = (payer: KeyPairSigner, text: string) => send(payer, [getAddMemoInstruction({ memo: text, signers: [payer] })]);

/** A merchant-initiated refund: the shop signs for its money, Mandato AI pays the network fee. */
export async function refund(feePayer: KeyPairSigner, shop: KeyPairSigner, to: string, units: bigint,
                             onSigned?: (sig: string) => void): Promise<string> {
  return send(feePayer, [
    await createAtaInstruction(feePayer, to),
    getTransferCheckedInstruction({
      source: await ataOf(shop.address), mint: address(USDC_MINT), destination: await ataOf(to),
      authority: shop, amount: units, decimals: USDC_DECIMALS,
    }),
  ], onSigned);
}

export async function balances(owner: string): Promise<{ sol: number; usdc_units: string }> {
  const lamports = (await patiently(() => rpc().getBalance(address(owner)).send())).value;
  const ata = await ataOf(owner);
  // only a missing account means zero: a failed read must never look like an empty wallet
  const exists = (await patiently(() => rpc().getAccountInfo(ata, { encoding: "base64" }).send())).value !== null;
  const units = exists ? (await patiently(() => rpc().getTokenAccountBalance(ata).send())).value.amount : "0";
  return { sol: Number(lamports) / 1e9, usdc_units: units };
}

export interface Transfer { mint: string; amount: string; source_owner: string; destination_owner: string }
export interface Facts { found: boolean; status: string; failed: boolean; transfers: Transfer[]; memos: string[] }

/** The transfers and memos of a parsed (jsonParsed) transaction, with owners resolved from its token balances. */
export function parseFacts(tx: any, status: string): Facts {
  if (!tx) return { found: false, status: status || "unknown", failed: false, transfers: [], memos: [] };
  const keys: string[] = tx.transaction.message.accountKeys.map((k: any) => String(k.pubkey ?? k));
  const owners = new Map<string, string>();
  for (const b of [...(tx.meta?.preTokenBalances ?? []), ...(tx.meta?.postTokenBalances ?? [])]) owners.set(keys[b.accountIndex], b.owner);
  const all: any[] = [...tx.transaction.message.instructions, ...(tx.meta?.innerInstructions ?? []).flatMap((i: any) => i.instructions)];
  const transfers = all.filter((i) => i.program === "spl-token" && i.parsed?.type === "transferChecked").map((i) => {
    const info = i.parsed.info;
    return { mint: String(info.mint), amount: String(info.tokenAmount.amount),
             source_owner: owners.get(String(info.source)) ?? String(info.authority ?? ""),
             destination_owner: owners.get(String(info.destination)) ?? "" };
  });
  const memos = all.filter((i) => i.program === "spl-memo").map((i) => String(i.parsed));
  return { found: true, status, failed: Boolean(tx.meta?.err), transfers, memos };
}

export async function facts(sig: string): Promise<Facts> {
  const { value } = await patiently(() => rpc().getSignatureStatuses([asSignature(sig)], { searchTransactionHistory: true }).send());
  const status = value[0]?.confirmationStatus ?? "";
  const tx = await patiently(() => rpc().getTransaction(asSignature(sig), { encoding: "jsonParsed", maxSupportedTransactionVersion: 1 as 0, commitment: "confirmed" }).send());  // the hosted facilitator settles version 1 transactions
  return parseFacts(tx, String(status));
}

/** A wallet as a merchant sees it: balances and whether its USDC token account exists. */
export async function wallet(owner: string) {
  const account = (await rpc().getAccountInfo(await ataOf(owner), { encoding: "base64" }).send()).value;
  return { address: owner, ...(await balances(owner)), token_account: account !== null };
}

export interface Movement { signature: string; units: string; at: number }

const known = new Map<string, Facts>();  // a confirmed transaction never changes

/** USDC that arrived at and left this owner since the given time, read from its token account's history. */
export async function movements(owner: string, since: number, read: (sig: string) => Promise<Facts> = facts) {
  const account = await ataOf(owner);
  const list = await patiently(() => rpc().getSignaturesForAddress(account, { limit: 100, commitment: "confirmed" }).send());
  const incoming: Movement[] = [];
  const outgoing: Movement[] = [];
  for (const entry of list) {
    const at = Number(entry.blockTime ?? 0);
    if (entry.err || at < since) continue;
    const sig = String(entry.signature);
    const tx = known.get(sig) ?? await read(sig);
    if (tx.found) known.set(sig, tx);
    const got = receivedBy(tx, owner), gave = sentBy(tx, owner);
    if (got > 0n) incoming.push({ signature: sig, units: got.toString(), at });
    if (gave > 0n) outgoing.push({ signature: sig, units: gave.toString(), at });
  }
  return { incoming, outgoing };
}

const moved = (tx: Facts, match: (t: Transfer) => boolean) => tx.transfers
  .filter((t) => t.mint === USDC_MINT && t.destination_owner !== t.source_owner && match(t))
  .reduce((sum, t) => sum + BigInt(t.amount), 0n);
export const receivedBy = (tx: Facts, owner: string) => moved(tx, (t) => t.destination_owner === owner);
export const sentBy = (tx: Facts, owner: string) => moved(tx, (t) => t.source_owner === owner);
