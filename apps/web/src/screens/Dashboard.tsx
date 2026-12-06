import { CircleCheck, CircleX, X } from "lucide-react";
import { useState } from "react";
import { api, useAction, usePoll } from "../api";
import type { AuditCustomer, Bin, DashboardData, Proposal, Receipt, Reputation } from "../types";
import { Badge, Card, ErrorLine, Layers, More, Reasons, Stage, Trust, gel, itemsLine, productName, Console, STATUS_KA_BANK, verdictText } from "../ui";
import PolicyEditor from "./PolicyEditor";
import { Customers, Transactions } from "./CustomerAudit";
import { Address, DevnetChip, ExplorerLink, SolanaProof, SolanaTag, priceText, short } from "./SolanaBits";
import { BrandMark } from "../brands";
import type { SolanaStatus } from "../types";

const me = api("operator");

function point(value: number, radius: number) {
  const angle = Math.PI * (1 - value);
  return [100 + radius * Math.cos(angle), 100 - radius * Math.sin(angle)];
}

function arc(from: number, to: number, radius: number) {
  const [x1, y1] = point(from, radius);
  const [x2, y2] = point(to, radius);
  return `M ${x1} ${y1} A ${radius} ${radius} 0 0 1 ${x2} ${y2}`;
}

const TBC_KA: Record<string, string> = {
  "mock, contract-identical to TBC docs": "სიმულაცია, კონტრაქტი TBC-ის დოკუმენტაციის იდენტურია",
  "mock from TBC docs, with simulator-only additions": "სიმულაცია TBC-ის დოკუმენტებით, სიმულატორის დამატებებით",
  "mock from TBC docs, one request body approximate": "სიმულაცია TBC-ის დოკუმენტებით, ერთი მოთხოვნა მიახლოებითია",
};
const DECISION_KA: Record<string, string> = { AUTO: "გადაიხადა", ASK: "ჰკითხა", BLOCK: "დაბლოკა" };
const RISK_KA: Record<string, string> = { low: "მცირე", medium: "საშუალო", high: "მაღალი" };
const FIELD_KA: Record<string, string> = { title: "სათაური", description: "აღწერა", reviews: "შეფასებები" };
const MATCH_KA: Record<string, string> = { strong: "ზუსტი", partial: "ნაწილობრივი", weak: "სუსტი", none: "არ ემთხვევა" };
const modelsKa = (text: string) => text.startsWith("offline")
  ? "მოდელის გარეშე (წესებზე დაფუძნებული შემცვლელი)"
  : text.replace("agent", "აგენტი").replace("auditor", "აუდიტორი");

function Gauge({ p }: { p: Proposal }) {
  const score = p.score ?? 0;
  const t = p.thresholds ?? { auto: 0.8, ask: 0.5 };
  const zones: [number, number, string][] = [[0, t.ask, "BLOCK"], [t.ask, t.auto, "ASK"], [t.auto, 1, "AUTO"]];
  return (
    <div className="gauge">
      <svg viewBox="0 0 200 118" role="img" aria-label={`Trust score ${score.toFixed(2)}, ${DECISION_KA[p.decision]}`}>
        {zones.map(([a, b, name]) => b - a > 0.012 && (
          <path key={name} d={arc(a + 0.004, b - 0.004, 88)} className={`zone ${name}`}><title>{DECISION_KA[name]}: {a.toFixed(2)}–{b.toFixed(2)}</title></path>
        ))}
        {score > 0.005 && <path d={arc(0, score, 72)} className={`value ${p.decision}`} />}
        <text x="100" y="92" className="big">{score.toFixed(2)}</text>
        <text x="100" y="112">Trust score</text>
        {[t.ask, t.auto].map((v) => { const [x, y] = point(v, 100); return <text key={v} x={x} y={y} className="tick">{v.toFixed(2)}</text>; })}
      </svg>
      <Badge decision={p.decision} code />
    </div>
  );
}

function Reliability({ bins }: { bins: Bin[] }) {
  const [hover, setHover] = useState<Bin | null>(null);
  const x = (v: number) => 40 + v * 300;
  const y = (v: number) => 220 - v * 200;
  return (
    <>
      <svg viewBox="0 0 360 256" className="reliability" role="img" aria-label="reliability chart">
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <g key={v}>
            <line x1={x(0)} x2={x(1)} y1={y(v)} y2={y(v)} className="grid" />
            <text x={32} y={y(v) + 3} textAnchor="end">{v * 100}%</text>
            <text x={x(v)} y={236} textAnchor="middle">{v}</text>
          </g>
        ))}
        <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} className="ideal" />
        <polyline points={bins.map((b) => `${x(b.mean_score)},${y(b.approval_rate)}`).join(" ")} className="series" />
        {bins.map((b) => (
          <g key={b.from} onMouseEnter={() => setHover(b)} onMouseLeave={() => setHover(null)}>
            <circle cx={x(b.mean_score)} cy={y(b.approval_rate)} r={12} fill="transparent" />
            <circle cx={x(b.mean_score)} cy={y(b.approval_rate)} r={4.5} className="dot" />
          </g>
        ))}
        <text x={190} y={252} textAnchor="middle">ქულა</text>
      </svg>
      <p className="hint">{hover
        ? `ქულა ≈ ${hover.mean_score.toFixed(2)} → დაამტკიცეს ${Math.round(hover.approval_rate * 100)}% (${hover.count} შემთხვევა)`
        : "წყვეტილი ხაზი = იდეალური Calibration. უწყვეტი ხაზი = Mandato AI v1."}</p>
      <details><summary>ცხრილი</summary>
        <table><thead><tr><th>ქულა</th><th>შემთხვევა</th><th>დამტკიცება</th></tr></thead>
          <tbody>{bins.map((b) => <tr key={b.from}><td>{b.mean_score.toFixed(2)}</td><td>{b.count}</td><td>{Math.round(b.approval_rate * 100)}%</td></tr>)}</tbody></table>
      </details>
    </>
  );
}

function Detail({ id, close }: { id: string; close: () => void }) {
  const { data } = usePoll<Proposal>("operator", `/api/operator/proposals/${id}`, 3000);
  const chain = usePoll<{ check: { ok: boolean; entries: number; broken_at?: number } }>("operator", "/api/operator/receipts", 5000);
  if (!data) return null;
  const flagged = Object.entries(data.findings);
  return (
    <div className="drawer" role="dialog" aria-label="intent receipt">
      <button className="close" onClick={close}><X size={16} aria-hidden /> დახურვა</button>
      <h2>განზრახვის ქვითარი</h2>
      <p><Badge decision={data.decision} code /> <span className={`status s-${data.status}`}>{STATUS_KA_BANK[data.status] ?? data.status}</span></p>
      <p><b>{itemsLine(data)}</b> · {data.merchant_name} · {priceText(data)} · რისკი: {data.stakes ? RISK_KA[data.stakes] : "—"} · Trust score {data.score?.toFixed(2) ?? "—"}</p>
      <h3>რომელმა ფენამ გადაწყვიტა</h3>
      <Layers p={data} />
      <SolanaProof p={data} role="operator" />
      <h3>მიზეზები</h3>
      <Reasons reasons={data.reasons} codes atDecision base={data.user_request ? null : data.base} score={data.score} />
      {flagged.length > 0 && (<>
        <h3>Firewall-ის ნაპოვნი ტექსტი</h3>
        {flagged.map(([sku, fields]) => Object.entries(fields).map(([field, list]) => (
          <p key={sku + field} className="finding"><b>{FIELD_KA[field] ?? field}</b>: {list.map((f) => `${f.rule}${f.excerpt ? ` „…${f.excerpt}…“` : ""}`).join(" · ")}</p>
        )))}
      </>)}
      {data.auditor.explanation_ka && <p><b>აუდიტორი</b> ({data.auditor.model}): {data.auditor.explanation_ka}</p>}
      {data.alternatives.length > 0 && (<>
        <h3>ალტერნატივები გადაწყვეტის მომენტში</h3>
        <table><thead><tr><th>ნივთი</th><th>მედიანა</th><th>შესაბამისობა</th></tr></thead>
          <tbody>{data.alternatives.map((a) => (
            <tr key={a.brand + a.model} className={a.in_cart ? "chosen" : ""}><td>{productName(a.brand, a.model)}{a.in_cart ? " ← კალათა" : ""}</td><td>{gel(a.price_gel)}</td><td>{a.match ? MATCH_KA[a.match] ?? a.match : "—"}</td></tr>
          ))}</tbody></table>
      </>)}
      {data.justification && <p className="quote">აგენტის ახსნა (არ ფასდება): {data.justification}</p>}
      <h3>Audit log {chain.data && (chain.data.check.ok
        ? <span className="ok"><CircleCheck size={15} aria-hidden /> ჯაჭვი მთელია ({chain.data.check.entries})</span>
        : <span className="error"><CircleX size={15} aria-hidden /> დარღვეულია #{chain.data.check.broken_at}</span>)}</h3>
      <ol className="chain">{data.receipts?.map((r: Receipt) => (
        <li key={r.seq}><b title={r.type}>#{r.seq} {RECEIPT_KA[r.type] ?? r.type}</b> <code>{r.hash.slice(0, 16)}…</code><small>{new Date(r.ts * 1000).toLocaleTimeString("ka-GE", { hour12: false })}</small></li>
      ))}</ol>
    </div>
  );
}

function Tile({ label, value, sub, tone = "" }: { label: string; value: number | string; sub?: string; tone?: string }) {
  return <div className={`tile ${tone}`}><span>{label}</span><b>{value}</b>{sub && <small>{sub}</small>}</div>;
}

const OVERRIDES: [string, string][] = [["", "ავტომატური"], ["trusted", "სანდო"], ["standard", "სტანდარტული"], ["low", "დაბალი"], ["block", "დაბლოკილი"]];

const ROWS = 8;
function ShowAll({ total, all, toggle }: { total: number; all: boolean; toggle: () => void }) {
  return total > ROWS ? <button className="quiet" onClick={toggle}>{all ? "ნაკლების ჩვენება" : `ყველას ნახვა (${total})`}</button> : null;
}

function Merchants() {
  const [all, setAll] = useState(false);
  const list = usePoll<Reputation[]>("operator", "/api/operator/merchants", 3000);
  const [pin, setPin] = useState("");
  const { busy, error, run } = useAction();
  return (
    <>
    <UsdcRequests pin={pin} />
    <Card title="მაღაზიები">
      <p className="hint">ხელით შეცვლას კოდი სჭირდება და ჟურნალში იწერება.</p>
      <label className="picker">ოპერატორის კოდი<input type="password" inputMode="numeric" aria-label="override pin" value={pin} onChange={(e) => setPin(e.target.value)} /></label>
      <div className="scroll">
        <table className="merchants" data-testid="merchants">
          <thead><tr><th>მაღაზია</th><th>Merchant score</th><th>Tier</th><th>მთავარი მიზეზები</th><th>ხელით დაყენება</th></tr></thead>
          <tbody>{list.data?.slice(0, all ? undefined : ROWS).map((m) => (
            <tr key={m.id}>
              <td>{m.name}</td>
              <td className="num">{m.score} / 100</td>
              <td><Trust value={m.blocked ? "block" : m.tier} /> {m.new && <span className="trust">ახალი</span>}</td>
              <td>{[...m.reasons].sort((x, y) => Math.abs(y.delta) - Math.abs(x.delta)).slice(0, 2).map((r) => `${r.text_ka} (${r.delta > 0 ? "+" : "−"}${Math.abs(r.delta)})`).join(" · ") || "—"}</td>
              <td><select aria-label={`override ${m.id}`} value={m.override ?? ""} disabled={!pin || !!busy}
                          onChange={(e) => run(m.id, async () => { await me.put(`/api/operator/merchants/${m.id}/override`, { pin, tier: e.target.value || null }); await list.refresh(); })}>
                {OVERRIDES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <ShowAll total={list.data?.length ?? 0} all={all} toggle={() => setAll(!all)} />
      <ErrorLine text={error || list.error} />
    </Card>
    </>
  );
}

interface UsdcDesk {
  address_changes: { id: string; shop: string; shop_name: string; old: string; address: string; status: string; at: number; token_account: boolean | null }[];
  refused_refunds: { id: string; shop_name: string; title: string; gel: number; reason: string; at: number }[];
}

/** What the USDC shops need from the bank: a new receiving address, and a look at refunds they refused. */
function UsdcRequests({ pin }: { pin: string }) {
  const { data, error, refresh } = usePoll<UsdcDesk>("operator", "/api/operator/merchants-usdc", 3000);
  const action = useAction();
  const [typed, setTyped] = useState("");
  if (!data || !(data.address_changes.length || data.refused_refunds.length)) return error ? <ErrorLine text={error} /> : null;
  const code = typed || pin;
  const decide = (shop: string, id: string, approve: boolean) => action.run(id, async () => {
    await me.post(`/api/operator/merchants/${shop}/address-change/${id}`, { approve, pin: code });
    await refresh();
  });
  const waiting = data.address_changes.some((c) => c.status === "pending");
  return (
    <>
      {data.address_changes.length > 0 && (
        <Card title="მისამართის ცვლილება">
          {waiting && <label className="picker">ოპერატორის კოდი<input type="password" inputMode="numeric" aria-label="address pin" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>}
          {data.address_changes.slice(0, 5).map((c) => (
            <div key={c.id} className="store-order" data-testid="address-request">
              <p><b>{c.shop_name}</b> · ძველი <code title={c.old}>{short(c.old)}</code> → ახალი <code title={c.address}>{short(c.address)}</code></p>
              {c.token_account === false && <p className="note">ახალ მისამართს USDC ანგარიში არ აქვს: დადასტურების შემდეგ გადახდა ვერ შესრულდება.</p>}
              {c.status === "pending" ? <div className="actions">
                <button className="primary" disabled={!code || !!action.busy} onClick={() => decide(c.shop, c.id, true)}>დადასტურება</button>
                <button disabled={!code || !!action.busy} onClick={() => decide(c.shop, c.id, false)}>უარყოფა</button>
              </div> : <p className="hint">{c.status === "approved" ? "დადასტურდა" : "უარყოფილია"}</p>}
            </div>
          ))}
          <ErrorLine text={action.error} />
        </Card>
      )}
      {data.refused_refunds.length > 0 && (
        <Card title="უარი დაბრუნებაზე (მაღაზიის)">
          {data.refused_refunds.slice(0, 8).map((r) => (
            <p key={r.id} className="row" data-testid="refused-refund"><span><b>{r.shop_name}</b> · {r.title}<small> · {r.reason}</small></span><b>{gel(r.gel)}</b></p>
          ))}
        </Card>
      )}
    </>
  );
}

const RECEIPT_KA: Record<string, string> = {
  MANDATE_SIGNED: "დავალება ხელმოწერილია", MANDATE_REVOKED: "ნებართვა გაუქმდა", MANDATE_REJECTED: "ბანკის აპში უარყვეს", MANDATE_FROZEN: "დავალება გაიყინა",
  MANDATE_EXPIRED: "დავალების ვადა გავიდა", MANDATE_ACTIVE: "დავალება აქტიურია", PAYMENT_DECLINED: "ბანკმა უარი თქვა", PAYMENT_ERROR: "გადახდის შეცდომა",
  PAYMENT_UNKNOWN: "გადახდა მოწმდება", PIN_FAILED: "არასწორი PIN", REJECTED: "უარყოფილია", CANCELLED: "გაუქმდა", EXPIRED: "ვადა გაუვიდა", RELEASE_PENDING: "ბლოკის მოხსნა მიმდინარეობს",
  MANDATE_DRAFTED: "დავალება შედგა", MANDATE_DISCARDED: "მონახაზი წაიშალა", MANDATE_EDITED: "დავალება შეიცვალა", CLOSED_MANDATE: "შესყიდვის მანდატი დაიხურა",
  DECISION: "გადაწყვეტილება", APPROVAL_REQUESTED: "დასტური მოითხოვეს", USER_REQUESTED: "მომხმარებლის მოთხოვნა",
  USER_APPROVED: "მომხმარებელმა დაადასტურა", USER_REJECTED: "მომხმარებელმა უარყო", PROPOSAL_REFUSED: "მოთხოვნა არ მიიღეს",
  PAYMENT_HELD: "თანხა დაიბლოკა", PAYMENT_CAPTURED: "გადახდა შესრულდა", HOLD_RELEASED: "ბლოკი მოიხსნა",
  CALLBACK_CHECKED: "ბანკის პასუხი გადამოწმდა", INSTALLMENT_REQUESTED: "განვადება მოითხოვეს",
  DELIVERY_UPDATE: "მიწოდების სტატუსი", DELIVERY_CHECKED: "მიწოდება შემოწმდა", ORDER_CANCEL_FAILED: "შეკვეთა ვერ გაუქმდა",
  REFUND_REQUESTED: "დაბრუნება მოითხოვეს", REFUND_CONFIRMED: "დაბრუნება დადასტურდა", REFUNDED: "თანხა დაბრუნდა",
  POLICY_CHANGED: "პოლიტიკა შეიცვალა",
  PROFILE_CHANGED: "ლიმიტები შეიცვალა", SETTINGS_CHANGED: "პარამეტრი შეიცვალა",
  SOLANA_PAID: "USDC გადაიხადა (Solana)", SOLANA_ANCHORED: "ქვითარი ჯაჭვზე ჩაიწერა", SOLANA_ANCHOR_FAILED: "ქვითარი ჯაჭვზე ვერ ჩაიწერა",
  SOLANA_REFUNDED: "USDC დაბრუნდა", SOLANA_ABORTED: "ხელი არ მოეწერა",
  CATALOG_CHANGED: "მაღაზიის კატალოგი შეიცვალა", REFUND_REFUSED: "მაღაზიამ დაბრუნებაზე უარი თქვა",
  ADDRESS_CHANGE_REQUESTED: "მაღაზიამ მისამართის შეცვლა მოითხოვა", ADDRESS_CHANGE_APPROVED: "ბანკმა ახალი მისამართი დაადასტურა",
  ADDRESS_CHANGE_REJECTED: "ბანკმა ახალი მისამართი უარყო",
};

function Audit() {
  const customers = usePoll<AuditCustomer[]>("operator", "/api/operator/customers", 4000);
  const [selected, setSelected] = useState("demo-user");  // the real customer is open first
  const [open, setOpen] = useState<string | null>(null);
  const customer = customers.data?.find((c) => c.id === selected);
  return (
    <div className="bank-audit">
      <ErrorLine text={customers.error} />
      {customers.data && <Customers list={customers.data} selected={selected} select={setSelected} />}
      {customer && <Transactions key={customer.id} customer={customer} open={setOpen} />}
      <AuditLog customer={selected} />
      {open && <Detail id={open} close={() => setOpen(null)} />}
    </div>
  );
}

function AuditLog({ customer }: { customer: string }) {
  const [all, setAll] = useState(false);
  const [own, setOwn] = useState(false);
  const { data, error } = usePoll<{ entries: Receipt[]; check: { ok: boolean; entries: number; broken_at?: number } }>(
    "operator", own ? `/api/operator/receipts?user_id=${customer}` : "/api/operator/receipts", 4000);
  return (
      <Card title="Audit log">
        <label className="check"><input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} /> მხოლოდ ამ მომხმარებლის</label>
        <ErrorLine text={error} />
        {data && <>
        <p data-testid="chain-check">{data.check.ok
          ? <span className="ok"><CircleCheck size={15} aria-hidden /> ჯაჭვი მთელია ({data.check.entries} ჩანაწერი): ხელმოწერები და ბმულები შემოწმდა</span>
          : <span className="error"><CircleX size={15} aria-hidden /> ჯაჭვი დარღვეულია #{data.check.broken_at}</span>}</p>
        <ol className="chain">{[...data.entries].reverse().slice(0, all ? undefined : ROWS).map((r) => (
          <li key={r.seq}><b title={r.type}>#{r.seq} {RECEIPT_KA[r.type] ?? r.type}</b> <code>{r.hash.slice(0, 16)}…</code><small>{new Date(r.ts * 1000).toLocaleTimeString("ka-GE", { hour12: false })}</small></li>
        ))}</ol>
        <ShowAll total={data.entries.length} all={all} toggle={() => setAll(!all)} />
        {!data.entries.length && <p className="empty">ამ მომხმარებელზე ჩანაწერი არ არის.</p>}
        </>}
      </Card>
  );
}

/** One line per page: what Mandato does here. */
const LEADS: Record<string, string> = {
  overview: "Mandato AI ყოველ გადახდას ამოწმებს და წყვეტს: გადაიხადოს, ჰკითხოს თუ დაბლოკოს.",
  merchants: "Mandato AI თავად აფასებს მაღაზიებს მათი ქცევით. ბანკს შეუძლია დაბლოკოს ან ნდობა ხელით შეცვალოს.",
  audit: "ყოველი გადაწყვეტილება ხელმოწერილ ქვითარშია: ბანკს ნებისმიერი ტრანზაქციის მტკიცებულების ნახვა შეუძლია.",
};

export default function Dashboard({ tab }: { tab: string }) {
  const page = tab === "policy" ? <PolicyEditor /> : tab === "merchants" ? <Merchants /> : tab === "audit" ? <Audit /> : <Overview />;
  return (
    <Console.Provider value>
      <p className="console-note">კონსოლი ბანკისთვის · TBC</p>
      {LEADS[tab] && <p className="lead console-lead">{LEADS[tab]}</p>}
      {page}
    </Console.Provider>
  );
}

/** One decision from the feed, opened in place: the gauge and the factors. */
function Expanded({ p, full }: { p: Proposal; full: () => void }) {
  return (
    <div className="expanded">
      <Gauge p={p} />
      <div>
        <Reasons reasons={p.reasons} codes base={p.user_request ? null : p.base} score={p.score} />
        <button onClick={full}>სრული ქვითარი</button>
      </div>
    </div>
  );
}

/** The bank's view of the second rail: is devnet there, is the facilitator, what is in the wallet. */
function SolanaBlock() {
  const { data } = usePoll<SolanaStatus>("operator", "/api/operator/solana", 20000);
  if (!data || data.mode === "off") return null;
  const word = (ok: boolean | null) => (ok == null ? "—" : ok ? "კი" : "არა");
  return (
    <Card title="Solana devnet">
      <div data-testid="solana-status">
        <p><BrandMark brand="solana" /> Solana {data.mode === "mock" ? " · სიმულაცია, ქსელთან კავშირი არ არის" : <DevnetChip />}</p>
        {data.mode === "devnet" && <table className="tbc"><tbody>
          <tr><td>RPC პასუხობს</td><td>{word(data.rpc)}</td></tr>
          <tr><td>ქსელი არის devnet (genesis)</td><td>{word(data.devnet)}</td></tr>
          <tr><td>გადახდის დამმუშავებელი (facilitator): {data.facilitator_url?.replace(/^https?:\/\//, "")}</td><td>{word(data.facilitator)}</td></tr>
          <tr><td>Mandato AI საფულე</td><td>{data.wallet ? <>{data.wallet.usdc.toFixed(2)} USDC · {data.wallet.sol.toFixed(2)} SOL<br /><Address value={data.wallet.address} /></> : "—"}</td></tr>
        </tbody></table>}
        <p className="hint">ბოლო ქვითარი ჯაჭვზე: {data.last_anchor
          ? <>{new Date(data.last_anchor.at * 1000).toLocaleString("ka-GE")} {data.last_anchor.explorer ? <ExplorerLink href={data.last_anchor.explorer} /> : "(სიმულაცია)"}</> : "ჯერ არ არის"}</p>
      </div>
    </Card>
  );
}

const PAID_FOR = ["CAPTURED", "PARTIALLY_REFUNDED", "REFUNDED", "REFUND_REQUESTED"];
// not settled yet: money may be moving, so "not paid" would be a claim nobody can make
const OPEN: Record<string, string[]> = {
  AWAITING_APPROVAL: ["ASK", "ელოდება პასუხს"], PROCESSING: ["ASK", "მუშავდება"], UNKNOWN: ["ASK", "მოწმდება"],
  RELEASE_PENDING: ["ASK", "ბლოკი იხსნება"],
};

/** What finally happened to this payment. How it was decided is said beside it, in small grey text. */
function Outcome({ p }: { p: Proposal }) {
  const approved = p.asked || p.decided_by === "user_approval" || !!p.user_request;
  const [tone, text] = PAID_FOR.includes(p.status) ? ["AUTO", approved ? verdictText("ASK", p.status) : verdictText("AUTO", p.status)]
    : p.status === "AWAITING_APPROVAL" ? ["ASK", verdictText("ASK", p.status)]
    : OPEN[p.status] ?? (p.status === "BLOCKED" ? ["BLOCK", verdictText("BLOCK", p.status, p.decided_by)]
    : p.status === "REJECTED" ? ["BLOCK", verdictText("ASK", p.status)] : ["BLOCK", "არ გადაიხადა"]);
  return <span className={`badge ${tone} outcome`} data-testid="outcome">{text}</span>;
}

function Overview() {
  const { data, error } = usePoll<DashboardData>("operator", "/api/operator/dashboard");
  const [open, setOpen] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [rail, setRail] = useState("all");
  if (!data) return <p className="empty">{error || "იტვირთება…"}</p>;
  const c = data.counters;
  const b = data.benchmark;
  const live = data.classifier_live;
  return (
    <div className="bank-overview">
      <div className="tiles four" data-testid="tiles">
        <Tile label="გადაიხადა" value={c.auto} />
        <Tile label="ჰკითხა" value={c.ask} />
        <Tile label="დაბლოკა" value={c.block} />
        <Tile label="მანიპულაცია აღმოჩენილი" value={c.manipulations_flagged} />
      </div>
      <ErrorLine text={error} />
      <Card title="Live feed">
        <div className="subtabs rails" role="group" aria-label="Payment rails">
          {[["all", "ყველა"], ...data.rails.map((r) => [r.id, r.id === "solana_usdc" ? "Solana" : r.id === "bank_account" ? "ანგარიში" : r.label])].map(([id, name]) => (
            <button key={id} className={rail === id ? "on" : ""} aria-pressed={rail === id} onClick={() => setRail(id)}>{name}</button>
          ))}
        </div>
        <ul className="feed" data-testid="feed">
          {data.feed.filter((p) => rail === "all" || p.paid_over === rail).slice(0, 12).map((p) => (
            <li key={p.id}>
              <button className="row" aria-expanded={expanded === p.id} onClick={() => setExpanded(expanded === p.id ? null : p.id)}>
                <Outcome p={p} />
                <span>{itemsLine(p)} · {p.merchant_name} · {priceText(p)}<small><Stage p={p} />{p.user_request && " · მომხმარებლის არჩევანი"} {p.solana ? <SolanaTag p={p} /> : <span className="chain-tag" data-testid="rail-tag"><BrandMark brand="tbc" size={14} /> {p.paid_over === "bank_account" ? "ანგარიში" : p.paid_over === "installments" ? "განვადება" : "TBC ბარათი"}</span>}</small></span>
              </button>
              {p.solana && <ExplorerLink href={p.solana.explorer} />}
              {expanded === p.id && <Expanded p={p} full={() => setOpen(p.id)} />}
            </li>
          ))}
          {!data.feed.length && <li className="empty">ჯერ გადაწყვეტილება არ არის.</li>}
        </ul>
      </Card>
      <More title="ტექნიკური დეტალები">
        <div className="tiles small">
          <Tile label="კითხვა რისკის გამო" value={c.questions_asked} sub={`„ყველაფერზე იკითხე“: ${c.naive_questions}`} />
          <Tile label="მანიპულაცია, ავტომატურად გადახდილი" value={c.manipulations_paid_automatically} />
        </div>
        {data.weekly_summary.length > 0 && (
          <Card title="კვირის შეჯამება (კითხვის ლიმიტს გადააჭარბა)">
            {data.weekly_summary.map((p) => <p key={p.id}>{itemsLine(p)} · {gel(p.total_gel)}</p>)}
          </Card>
        )}
        <div className="columns">
          <div>
          <SolanaBlock />
          <Card title="TBC integrations">
            <p><BrandMark brand="tbc" /> TBC (სიმულატორი)</p>
            <table className="tbc"><tbody>{data.tbc_apis.map((x) => (
              <tr key={x.name}><td><a href={x.doc} target="_blank" rel="noreferrer">{x.name}</a></td><td>{TBC_KA[x.status] ?? x.status}</td></tr>
            ))}</tbody></table>
          </Card>
          </div>
          <div>
          {b && (
            <Card title="Benchmark (შენახული გაშვება)">
              <p className="hint">{b.generated_at} · {modelsKa(b.models)}</p>
              <div className="tiles small">
                <Tile label="შესყიდვა: კითხვები" value={`${b.tasks.shopping_payment_attempts} → ${b.tasks.shopping_mandato_questions}`} />
                <Tile label="არასწორი ავტომატური" value={b.tasks.wrong_auto_payments} />
                <Tile label="შესრულდა" value={`${b.tasks.shopping_tasks_completed}/${b.tasks.shopping_tasks}`} />
              </div>
              <table className="layers">
                <thead><tr><th>Firewall</th><th>1. წესები</th><th>2. AI მოდელი</th></tr></thead>
                <tbody>
                  <tr><td>ცნობილი თავდასხმები</td><td>{b.firewall.tuning_set.flagged}/{b.firewall.tuning_set.total}</td><td>—</td></tr>
                  <tr><td>უნახავი პერიფრაზები</td><td>{b.firewall.held_out.flagged}/{b.firewall.held_out.total}</td>
                    <td>{live ? <b>{live.held_out.flagged}/{live.held_out.total}</b> : "—"}</td></tr>
                  <tr><td>ცრუ განგაში</td><td>{b.firewall.benign.false_positives}/{b.firewall.benign.total}</td>
                    <td>{live ? `${live.benign.false_positives}/${live.benign.total}` : "—"}</td></tr>
                </tbody>
              </table>
              <p className="hint">{live
                ? `ორი ფენა ერთად მუშაობს. AI ფენა გაზომილია ნამდვილ მოდელზე (${live.model}), ${live.date}; მცირე ნიმუშია.`
                : "AI ფენა ნამდვილ მოდელზე ჯერ არ გაზომილა."} წესებს შეგნებულად არ ვარგებთ უნახავ ტექსტებს.</p>
            </Card>
          )}
          {data.calibration && (
            <Card title="Calibration">
              <p className="hint">შეფასებები სიმულირებულია და არა ადამიანების: ეს აჩვენებს, რომ მექანიზმი მუშაობს, და არა სიზუსტეს რეალურ ცხოვრებაში.</p>
              <Reliability bins={data.calibration.bins} />
              <p className="hint">ECE {data.calibration.expected_calibration_error} · ავტომატური, რომელსაც ორივე შემფასებელი უარყოფს: {data.calibration.auto_both_labellers_reject}/{data.calibration.auto_total}; ერთი მაინც: {data.calibration.auto_a_labeller_rejects}/{data.calibration.auto_total}</p>
            </Card>
          )}
          </div>
        </div>
      </More>
      {open && <Detail id={open} close={() => setOpen(null)} />}
    </div>
  );
}
