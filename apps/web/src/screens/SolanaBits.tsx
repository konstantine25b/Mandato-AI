/** Everything a screen shows about USDC on Solana devnet. Only real devnet signatures become links. */
import { Check, Copy, ExternalLink, TriangleAlert } from "lucide-react";
import { useContext, useState } from "react";
import { usePoll } from "../api";
import { BrandMark } from "../brands";
import type { Proposal } from "../types";
import { Console, gel } from "../ui";

/** A link is rendered only for a devnet Explorer address: a mainnet link is refused, whatever the server says. */
const DEVNET_ONLY = /^https:\/\/explorer\.solana\.com\/(tx|address)\/[1-9A-HJ-NP-Za-km-z]{32,90}\?cluster=devnet$/;

export function ExplorerLink({ href, label = "Explorer-ის ბმული" }: { href: string | null | undefined; label?: string }) {
  if (!href || !DEVNET_ONLY.test(href)) return null;
  return <a className="sol-link" href={href} target="_blank" rel="noreferrer">{label} <ExternalLink size={13} aria-hidden /></a>;
}

export const DevnetChip = () => <span className="devnet-chip">Devnet</span>;

export const short = (address: string) => `${address.slice(0, 4)}…${address.slice(-4)}`;

export function Address({ value, match }: { value: string; match?: boolean | null }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="address">
      <code title={value}>{short(value)}</code>
      <button type="button" className="icon" aria-label="მისამართის კოპირება" onClick={() => {
        navigator.clipboard.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => undefined);
      }}>{copied ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}</button>
      <ExplorerLink href={`https://explorer.solana.com/address/${value}?cluster=devnet`} label="Explorer" />
      {match != null && <span className={match ? "match" : "mismatch"}>
        {match ? <><Check size={13} aria-hidden /> რეესტრთან ემთხვევა</> : <><TriangleAlert size={13} aria-hidden /> რეესტრს არ ემთხვევა</>}</span>}
    </span>
  );
}

/** Crypto first, lari underneath. */
export function Money({ usdc, gelValue, big = false }: { usdc: number; gelValue?: number | null; big?: boolean }) {
  return (
    <span className={`money ${big ? "big" : ""}`}>
      <b>{usdc.toFixed(2)} USDC</b>{gelValue != null && <small>≈ {gel(gelValue)}</small>}
    </span>
  );
}

/** The price of any payment: two amounts for a Solana one, lari for the rest. */
export function Price({ p, big = false }: { p: Pick<Proposal, "solana" | "total_gel">; big?: boolean }) {
  return p.solana ? <Money usdc={p.solana.usdc} gelValue={p.total_gel} big={big} /> : <strong>{gel(p.total_gel)}</strong>;
}

export const priceText = (p: Pick<Proposal, "solana" | "total_gel">) =>
  p.solana ? `${p.solana.usdc.toFixed(2)} USDC (≈ ${gel(p.total_gel)})` : gel(p.total_gel);

export function SolanaTag({ p }: { p: Pick<Proposal, "solana"> }) {
  const console_ = useContext(Console);
  if (!p.solana) return null;
  const live = p.solana.mode === "devnet";
  return (
    <span className="chain-tag" data-testid="solana-tag">
      <BrandMark brand="solana" size={16} /> Solana {live ? <DevnetChip /> : <em>· სიმულაცია</em>}
      {live && !console_ && <ExplorerLink href={p.solana.explorer} label="Explorer" />}
    </span>
  );
}

const STEPS: [string, string][] = [["sent", "გაგზავნილი"], ["confirmed", "დადასტურებული"], ["final", "საბოლოო"]];
interface Chain { stage: string; receipt: string }

/** Live status of the payment and whether the on-chain memo names our journal entry. */
export function useChain(id: string, role: "user" | "operator") {
  return usePoll<Chain>(role, `/api/proposals/${id}/chain`, 4000).data;
}

export function ChainStatus({ id, role = "user", simulated, compact = false }: { id: string; role?: "user" | "operator"; simulated: boolean; compact?: boolean }) {
  const { data } = usePoll<Chain>(role, `/api/proposals/${id}/chain`, 4000);
  if (!data || data.stage === "none") return null;
  const reached = STEPS.findIndex(([s]) => s === data.stage);
  return (
    <div className="chain-status">
      {reached >= 0
        ? <ol aria-label="ტრანზაქციის სტატუსი">{STEPS.map(([s, name], i) => <li key={s} className={i <= reached ? "done" : ""}>{name}</li>)}</ol>
        : <p className="note">{data.stage === "failed" ? "ტრანზაქცია ჯაჭვზე ვერ შესრულდა" : "ჯაჭვი ამ წუთას არ პასუხობს"}</p>}
      {data.receipt === "verified" && <p className="receipt-badge ok" data-testid="receipt-badge">{compact ? <>ქვითარი ბლოკჩეინზე <Check size={14} aria-hidden /></> : <><Check size={14} aria-hidden /> ქვითარი ბლოკჩეინზე · დადასტურებული</>}{simulated && " (სიმულაცია)"}</p>}
      {data.receipt === "pending" && <p className="hint" data-testid="receipt-pending">ქვითარი ბლოკჩეინზე: მოლოდინში</p>}
      {(data.receipt === "failed" || data.receipt === "unknown") && <p className="receipt-badge bad" data-testid="receipt-badge"><TriangleAlert size={14} aria-hidden /> შემოწმება ვერ მოხერხდა</p>}
    </div>
  );
}

function Entry({ label, signature, explorer }: { label: string; signature: string; explorer: string | null }) {
  return (
    <p className="chain-link">{label}: <code title={signature}>{short(signature)}</code>{" "}
      {explorer ? <ExplorerLink href={explorer} /> : <em>სიმულაცია</em>}</p>
  );
}

export function SolanaProof({ p, role = "user" }: { p: Pick<Proposal, "solana" | "id">; role?: "user" | "operator" }) {
  const s = p.solana;
  if (!s?.signature) return null;
  return (
    <div className="solana-proof" data-testid="solana-proof">
      <ChainStatus id={p.id} role={role} simulated={s.mode === "mock"} />
      <Entry label={`გადახდა ${s.usdc.toFixed(2)} USDC`} signature={s.signature} explorer={s.explorer} />
      {s.memo && <Entry label="ქვითარი ჯაჭვზე (memo)" signature={s.memo} explorer={s.memo_explorer} />}
      {s.refunds.map((r) => <Entry key={r.signature} label={`დაბრუნება ${r.usdc.toFixed(2)} USDC`} signature={r.signature} explorer={r.explorer} />)}
      {s.pay_to ? <p className="chain-link">მიმღები: <Address value={s.pay_to} match={s.registry_match} /></p>
        : s.registry_match != null && <p className="chain-link"><span className="match"><Check size={13} aria-hidden /> მიმღები რეესტრთან ემთხვევა (სიმულაცია)</span></p>}
    </div>
  );
}
