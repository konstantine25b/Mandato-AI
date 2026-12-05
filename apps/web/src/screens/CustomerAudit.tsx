/** The bank's audit by customer: who they are, what their agent did, and the proof of each payment.
 *  Read-only: nothing on this page approves or changes anything. */
import { ChevronRight, CircleCheck, CircleX } from "lucide-react";
import { useState } from "react";
import { usePoll } from "../api";
import { BrandMark } from "../brands";
import type { AuditCustomer, AuditRow, PolicyView } from "../types";
import { Card, ErrorLine, STATUS_KA_BANK, Verdict, gel } from "../ui";
import { ExplorerLink, Money, short, useChain } from "./SolanaBits";

const TIER_KA: Record<string, string> = { trusted: "სანდო", standard: "სტანდარტული", low: "დაბალი", new: "ახალი" };
const RAIL: Record<string, string> = { tbc_card: "TBC ბარათი", bank_account: "ანგარიში", installments: "განვადება", solana_usdc: "Solana" };
const SHOWN = 20;
const when = (s: number) => new Date(s * 1000).toLocaleString("ka-GE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

function Numbers({ c }: { c: AuditCustomer }) {
  return (
    <>
      <span>აგენტი {c.paused ? "შეჩერებულია" : "ჩართულია"}</span>
      <span><small>ამ თვეში</small> <b className="num">{gel(c.month_gel)}</b> · <b className="num">{c.month_usdc.toFixed(2)} USDC</b></span>
      <span><small>ტრანზაქცია</small> <b className="num">{c.transactions}</b> · <small>დაბლოკილი</small> <b className="num">{c.blocked}</b></span>
    </>
  );
}

export function Customers({ list, selected, select }: { list: AuditCustomer[]; selected: string; select: (id: string) => void }) {
  return (
    <Card title="მომხმარებლები">
      <div className="audit-customers" data-testid="customers">
        {list.map((c) => (
          <button key={c.id} className={c.id === selected ? "on" : ""} aria-pressed={c.id === selected} onClick={() => select(c.id)}>
            <span className="name"><b>{c.name}</b>{c.demo && <em className="demo-tag">დემო</em>}</span>
            <span className="score"><span className="wide-only">Customer score </span>{c.score} / 100 <span className={`trust wide-only ${c.tier}`}>{TIER_KA[c.tier]}</span></span>
            <span className="numbers"><Numbers c={c} /></span>
            <ChevronRight className="narrow-only" size={16} aria-hidden />
          </button>
        ))}
      </div>
    </Card>
  );
}

const Sound = ({ ok }: { ok: boolean | null }) => (ok
  ? <span className="proof-ok"><CircleCheck size={13} aria-hidden /> ქვითარი შემოწმდა</span>
  : <span className="proof-bad"><CircleX size={13} aria-hidden /> ვერ შემოწმდა</span>);

/** One badge for both checks: our journal entry, and the memo that anchors it on the chain. */
function Anchored({ id, ok }: { id: string; ok: boolean | null }) {
  const chain = useChain(id, "operator");
  if (!ok) return <Sound ok={ok} />;
  if (chain?.receipt === "verified") return <span className="proof-ok" data-testid="receipt-badge"><CircleCheck size={13} aria-hidden /> ქვითარი შემოწმდა · ბლოკჩეინზე</span>;
  if (chain?.receipt === "failed") return <span className="proof-bad" data-testid="receipt-badge"><CircleX size={13} aria-hidden /> ბლოკჩეინზე ვერ დადასტურდა</span>;
  return <span className="proof-ok"><CircleCheck size={13} aria-hidden /> ქვითარი შემოწმდა{chain?.receipt === "pending" && " · ბლოკჩეინზე მოლოდინში"}</span>;
}

const Links = ({ explorer, memo }: { explorer?: string | null; memo?: string | null }) => (
  <span className="links"><ExplorerLink href={explorer} label="Solana Explorer" />{memo && <ExplorerLink href={memo} label="memo" />}</span>
);

/** The proof column: at most two lines. Where it is on top, whether it checks out underneath. */
function Proof({ r, open }: { r: AuditRow; open: (id: string) => void }) {
  if (r.kind === "seeded") return <small>ქვითარი არ აქვს</small>;
  if (r.kind === "checks") {
    return (
      <>
        <details className="checks"><summary>ტრანზაქციები ({r.count})</summary>
          {r.checks!.map((i) => (
            <p key={i.signature}><code title={i.signature}>{short(i.signature)}</code> {r.solana!.mode === "devnet" ? <Links explorer={i.explorer} memo={i.memo_explorer} /> : <em>სიმულაცია</em>}
              <button className="linklike" onClick={() => open(i.proposal_id)}>დეტალები</button></p>
          ))}
        </details>
        <Sound ok={r.receipt_ok} />
      </>
    );
  }
  const chain = r.solana?.signature;
  return (
    <>
      {chain ? (r.solana!.mode === "devnet" ? <Links explorer={r.solana!.explorer} memo={r.solana!.memo_explorer} /> : <em>სიმულაცია</em>)
        : r.payment_id && <code title={r.payment_id}>{r.payment_id.length > 14 ? `${r.payment_id.slice(0, 13)}…` : r.payment_id}</code>}
      {chain && r.kind === "purchase" && r.solana!.mode === "devnet" ? <Anchored id={r.proposal_id!} ok={r.receipt_ok} /> : <Sound ok={r.receipt_ok} />}
    </>
  );
}

function Row({ r, open }: { r: AuditRow; open: (id: string) => void }) {
  const clickable = !!r.proposal_id && r.kind !== "checks";
  return (
    <li className={`audit-row ${r.kind}`} data-testid="audit-row" data-rail={r.rail} data-kind={r.kind}
        onClick={(e) => { if (clickable && !(e.target as HTMLElement).closest("a, button, details")) open(r.proposal_id!); }}>
      <span className="at">{when(r.at)}</span>
      <span className="what">
        <b>{r.kind === "checks" ? `ფასის შემოწმება ×${r.count}` : r.kind === "refund" ? `დაბრუნება · ${r.items}` : r.items || "კალათა ვერ წაიკითხა"}</b>
        <small>{[r.task, r.shop_name].filter(Boolean).join(" · ")}</small>
      </span>
      <span className="amount">{r.usdc != null ? <Money usdc={r.usdc} gelValue={r.amount_gel} /> : <strong>{gel(r.amount_gel)}</strong>}</span>
      <span className="rail"><BrandMark brand={r.rail === "solana_usdc" ? "solana" : "tbc"} size={16} /> {RAIL[r.rail]}</span>
      <span className="verdict">{r.decision ? <Verdict decision={r.decision} status={r.status} who={r.decided_by} approved={r.approved} /> : <small>—</small>}</span>
      <span className="audit-state">
        <span>{STATUS_KA_BANK[r.status] ?? r.status}</span>{r.refund_refused && <small className="error">დაბრუნებაზე უარი: {r.refund_refused}</small>}
        {clickable && <button className="linklike" onClick={() => open(r.proposal_id!)}>დეტალები</button>}
      </span>
      <span className="proof"><Proof r={r} open={open} /></span>
    </li>
  );
}

export function Transactions({ customer, open }: { customer: AuditCustomer; open: (id: string) => void }) {
  const [rail, setRail] = useState("all");
  const [all, setAll] = useState(false);
  const policy = usePoll<PolicyView>("operator", "/api/operator/policy", 15000);
  const rows = usePoll<AuditRow[]>("operator", `/api/operator/customers/${customer.id}/transactions${rail === "all" ? "" : `?rail=${rail}`}`, 4000);
  const rails = policy.data?.policy.rails;
  const chips = [["all", "ყველა"], ...([["tbc_card", "TBC ბარათი / tpay"], ["bank_account", "საბანკო ანგარიში"], ["installments", "განვადება"], ["solana_usdc", "Solana · USDC"]] as const)
    .filter(([id]) => rails?.[id]?.enabled)];
  const list = rows.data ?? [];
  return (
    <Card title={`${customer.name}: აგენტის ტრანზაქციები`}>
      <p className="customer-numbers narrow-only" data-testid="selected-numbers"><Numbers c={customer} /></p>
      <div className="subtabs rails" role="group" aria-label="Payment rails">
        {chips.map(([id, name]) => <button key={id} className={rail === id ? "on" : ""} aria-pressed={rail === id} onClick={() => { setRail(id); setAll(false); }}>{name}</button>)}
      </div>
      <ol className="audit-rows" data-testid="transactions">
        {list.slice(0, all ? undefined : SHOWN).map((r) => <Row key={r.key} r={r} open={open} />)}
      </ol>
      {rows.data && !list.length && <p className="empty">ტრანზაქცია არ არის.</p>}
      {list.length > SHOWN && <button className="quiet" onClick={() => setAll(!all)}>{all ? "ნაკლების ჩვენება" : `ყველას ნახვა (${list.length})`}</button>}
      <ErrorLine text={rows.error} />
    </Card>
  );
}
