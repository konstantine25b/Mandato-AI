/** The console of a USDC shop (our own fictional ones): what agents paid, what is sold, where the money is. */
import { Check, X } from "lucide-react";
import { useState } from "react";
import { api, useAction, usePoll } from "../api";
import { BrandMark } from "../brands";
import { ErrorLine, TYPE_KA } from "../ui";
import Download from "./Download";
import { Address, DevnetChip, ExplorerLink, Money, short } from "./SolanaBits";

const me = api("merchant");
const TABS: [string, string][] = [["orders", "შეკვეთები"], ["catalog", "კატალოგი"], ["wallet", "საფულე"], ["settings", "პარამეტრები"]];
const KINDS = ["ebook", "audiobook", "software", "game_code", "api_call"];
const when = (s: number) => new Date(s * 1000).toLocaleString("ka-GE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
const num = (n: number) => `${n.toFixed(2)} USDC`;
const decimal = (typed: string) => Number(typed.trim().replace(",", "."));  // a comma is how it is written here

interface StoreOrder {
  id: string; at: number; title: string; usdc: number; gel: number; buyer: string | null; state: string; status_ka: string;
  signature: string | null; explorer: string | null; left_usdc: number; refunded_usdc: number; requested_usdc: number | null;
  refunds: { signature: string; usdc: number; explorer: string | null }[];
  digital: { kind: string; value: string } | null; stopped: string | null; refused: string | null; simulated: boolean; requested_why?: string | null; no_order?: boolean;
}
interface StoreProduct { sku: string; title: string; description: string; product_type: string; price: number; stock: number | null; active: boolean }
interface StoreWallet { mode: string; address: string | null; usdc: number | null; sol: number | null; token_account: boolean | null }
type Totals = { in_usdc: number; refunded_usdc: number; net_usdc: number };
interface Reconciliation {
  available: boolean; since: number; orders?: number; refunds?: number; ours?: Totals; chain?: Totals; difference_usdc?: number; match?: boolean;
  unmatched?: { signature: string; usdc: number; where: string; explorer: string | null }[];
}
interface Change { id: string; address: string; old: string; status: string; at: number }
interface StoreSettings {
  mode: string; asset: string; mint: string; network: string; facilitator: string | null; facilitator_ok: boolean | null;
  address: string | null; pending: Change | null; last: Change | null;
}

function RefundDialog({ shop, order, close }: { shop: string; order: StoreOrder; close: () => void }) {
  const asked = order.requested_usdc == null ? null : Math.min(order.requested_usdc, order.left_usdc);
  const suggested = String(asked ?? order.left_usdc);
  const [amount, setAmount] = useState(suggested);
  const { busy, error, run } = useAction();
  const value = decimal(amount);
  const fine = value <= order.left_usdc + 1e-9 && (value >= 0.01 || value === order.left_usdc);
  return (
    <div className="sheet" role="dialog" aria-label="თანხის დაბრუნება">
      <form className="bank-sheet" onSubmit={(e) => {
        e.preventDefault();
        run("refund", async () => {
          // the untouched suggestion of a request means "exactly what was asked"; anything typed is sent as typed
          await me.post(`/api/merchant/${shop}/orders/${order.id}/refund`, { usdc: asked != null && amount === suggested ? null : value });
          close();
        });
      }}>
        <header><b>თანხის დაბრუნება</b><button type="button" onClick={close} aria-label="დახურვა"><X size={16} aria-hidden /></button></header>
        <p className="sum">{order.title}: დასაბრუნებელი დარჩა <b>{num(order.left_usdc)}</b>. თანხა მაღაზიის საფულიდან ბრუნდება ჯაჭვზე.</p>
        <label className="field">რამდენი (USDC)<input inputMode="decimal" aria-label="refund amount" value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <button className="primary big" disabled={!fine || !!busy}>{busy ? <span className="spinner" /> : null} დაბრუნება</button>
        <ErrorLine text={error} />
      </form>
    </div>
  );
}

function OrderCard({ shop, o, refund, refresh }: { shop: string; o: StoreOrder; refund: () => void; refresh: () => Promise<void> }) {
  const [reason, setReason] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  return (
    <article className={`store-order ${o.state === "failed" ? "dim" : ""}`} data-testid="store-order">
      <div className="store-line">
        <span><b>{o.title}</b><small>{when(o.at)} · მყიდველი {o.buyer ? <code title={o.buyer}>{short(o.buyer)}</code> : "Mandato AI (სიმულაცია)"}</small></span>
        <Money usdc={o.usdc} gelValue={o.gel} />
      </div>
      <p className="store-state"><b className={`sale ${o.state}`}>{o.status_ka}</b> <DevnetChip /> {o.explorer ? <ExplorerLink href={o.explorer} /> : o.signature && <em>სიმულაცია</em>}</p>
      {o.stopped && <p className="hint">{o.stopped}</p>}
      {o.digital?.value && o.state !== "refunded" && <div className="download"><Download digital={o.digital} short /> <small>სატესტო</small></div>}
      {o.refunds.map((r) => <p key={r.signature} className="chain-link">დაბრუნდა {num(r.usdc)} {r.explorer ? <ExplorerLink href={r.explorer} /> : <em>(სიმულაცია)</em>}</p>)}
      {o.refused && <p className="hint">უარი დაბრუნებაზე: {o.refused}</p>}
      {o.no_order && <p className="note">თანხა მოვიდა, შეკვეთა კი ვერ შედგა: დააბრუნეთ თანხა.</p>}
      {o.state === "requested" && !o.no_order && <p className="note">მყიდველი ითხოვს {num(o.requested_usdc ?? o.left_usdc)}-ის დაბრუნებას.{o.requested_why && <> <span data-testid="buyer-reason">მიზეზი: <b>{o.requested_why}</b></span></>}</p>}
      {o.left_usdc > 0 && o.state !== "failed" && (
        <div className="actions">
          <button className={o.state === "requested" ? "primary" : ""} onClick={refund}>{o.state === "requested" ? "დაბრუნება" : "თანხის დაბრუნება"}</button>
          {o.state === "requested" && !o.no_order && reason === null && <button onClick={() => setReason("")}>უარი + მიზეზი</button>}
        </div>
      )}
      {o.state === "requested" && reason !== null && (
        <form className="refuse" onSubmit={(e) => {
          e.preventDefault();
          run("refuse", async () => { await me.post(`/api/merchant/${shop}/orders/${o.id}/refuse`, { reason }); setReason(null); await refresh(); });
        }}>
          <input aria-label="refusal reason" placeholder="რატომ ამბობთ უარს?" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button disabled={reason.trim().length < 3 || !!busy}>უარის გაგზავნა</button>
        </form>
      )}
      <ErrorLine text={error} />
    </article>
  );
}

type Polled = { data: StoreOrder[] | null; error: string; refresh: () => Promise<void> };

function Orders({ shop, orders }: { shop: string; orders: Polled }) {
  const { data, error, refresh } = orders;
  const [open, setOpen] = useState<StoreOrder | null>(null);
  // what waits for the merchant comes first; the rest stays newest first
  const sorted = data && [...data].sort((a, b) => Number(b.state === "requested") - Number(a.state === "requested"));
  return (
    <section className="card">
      {sorted?.map((o) => <OrderCard key={o.id} shop={shop} o={o} refund={() => setOpen(o)} refresh={refresh} />)}
      {data && !data.length && <p className="empty">შეკვეთა ჯერ არ არის. აგენტის გადახდა აქ გამოჩნდება.</p>}
      <ErrorLine text={error} />
      {open && <RefundDialog shop={shop} order={open} close={() => { setOpen(null); refresh(); }} />}
    </section>
  );
}

const BLANK: StoreProduct = { sku: "", title: "", description: "", product_type: "ebook", price: 1, stock: null, active: true };

function ProductForm({ shop, product, close }: { shop: string; product: StoreProduct; close: () => void }) {
  const [draft, setDraft] = useState({ ...product, price: String(product.price), stock: product.stock == null ? "" : String(product.stock) });
  const [unlimited, setUnlimited] = useState(product.stock == null);
  const { busy, error, run } = useAction();
  const price = decimal(draft.price);
  const problem = !draft.title.trim() ? "სახელი სავალდებულოა" : !(price >= 0.01 && price <= 100) ? "ფასი 0.01-დან 100 USDC-მდე უნდა იყოს"
    : !unlimited && !/^\d+$/.test(draft.stock) ? "მარაგი მთელი რიცხვია" : "";
  const set = (next: Partial<typeof draft>) => setDraft({ ...draft, ...next });
  return (
    <form className="product-form" aria-label="product" onSubmit={(e) => {
      e.preventDefault();
      const body = { name: draft.title.trim(), description: draft.description, product_type: draft.product_type, price, stock: unlimited ? null : Number(draft.stock), active: draft.active };
      run("save", async () => {
        if (product.sku) await me.put(`/api/merchant/${shop}/products/${product.sku}`, body);
        else await me.post(`/api/merchant/${shop}/products`, body);
        close();
      });
    }}>
      <label className="field">სახელი<input aria-label="product name" value={draft.title} maxLength={120} onChange={(e) => set({ title: e.target.value })} /></label>
      <label className="field">აღწერა<textarea aria-label="product description" rows={2} maxLength={2000} value={draft.description} onChange={(e) => set({ description: e.target.value })} /></label>
      <div className="form-row">
        <label className="field">კატეგორია<select aria-label="product kind" value={draft.product_type} onChange={(e) => set({ product_type: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{TYPE_KA[k] ?? k}</option>)}</select></label>
        <label className="field">ფასი (USDC)<input inputMode="decimal" aria-label="product price" value={draft.price} onChange={(e) => set({ price: e.target.value })} /></label>
        <label className="field">მარაგი<input inputMode="numeric" aria-label="product stock" disabled={unlimited} value={unlimited ? "" : draft.stock} onChange={(e) => set({ stock: e.target.value })} /></label>
      </div>
      <label className="check"><input type="checkbox" checked={unlimited} onChange={(e) => setUnlimited(e.target.checked)} /> შეუზღუდავი (ციფრული)</label>
      <label className="check"><input type="checkbox" checked={draft.active} onChange={(e) => set({ active: e.target.checked })} /> იყიდება</label>
      {problem && <p className="hint">{problem}</p>}
      <div className="actions"><button className="primary" disabled={!!problem || !!busy}>შენახვა</button><button type="button" onClick={close}>გაუქმება</button></div>
      <ErrorLine text={error} />
    </form>
  );
}

function Catalog({ shop }: { shop: string }) {
  const { data, error, refresh } = usePoll<StoreProduct[]>("merchant", `/api/merchant/${shop}/products`, 5000);
  const [editing, setEditing] = useState<string | null>(null);
  const close = () => { setEditing(null); refresh(); };
  return (
    <section className="card">
      {editing === "" ? <ProductForm shop={shop} product={BLANK} close={close} />
        : <button className="primary" onClick={() => setEditing("")}>ახალი პროდუქტი</button>}
      {data?.map((p) => editing === p.sku ? <ProductForm key={p.sku} shop={shop} product={p} close={close} /> : (
        <div key={p.sku} className={`store-line product-line ${p.active ? "" : "dim"}`} data-testid={`product-${p.sku}`}>
          <span><b>{p.title}</b><small>{TYPE_KA[p.product_type] ?? p.product_type} · {p.stock == null ? "შეუზღუდავი" : `მარაგი ${p.stock}`}{!p.active && " · გამორთულია"}{p.stock === 0 && " · ამოიწურა"}</small></span>
          <b>{num(p.price)}</b>
          <button onClick={() => setEditing(p.sku)}>რედაქტირება</button>
        </div>
      ))}
      <p className="hint">ცვლილება მომდევნო 402-ზე მოქმედებს. გადახდილ შეკვეთას ფასი აღარ ეცვლება.</p>
      <ErrorLine text={error} />
    </section>
  );
}

function Wallet({ shop }: { shop: string }) {
  const wallet = usePoll<StoreWallet>("merchant", `/api/merchant/${shop}/wallet`, 15000);
  const books = usePoll<Reconciliation>("merchant", `/api/merchant/${shop}/reconciliation`, 20000);
  const w = wallet.data, r = books.data;
  return (
    <>
      <section className="card" data-testid="store-wallet">
        <h2><BrandMark brand="solana" size={20} /> მაღაზიის საფულე <DevnetChip /></h2>
        {w?.address ? <p><Address value={w.address} /></p> : <p className="hint">{w?.mode === "devnet" ? "საფულე ამ წუთას არ პასუხობს." : "სიმულაცია: ნამდვილი მისამართი არ არის."}</p>}
        <div className="balances">
          {w?.usdc != null && <span className="money big"><b>{num(w.usdc)}</b><small>{w.mode === "devnet" ? "ნაშთი" : "ნაშთი (სიმულაცია)"}</small></span>}
          {w?.sol != null && <span className="money"><b>{w.sol.toFixed(3)} SOL</b><small>საკომისიოს Mandato AI იხდის</small></span>}
        </div>
        {w && <p>USDC ანგარიში: {w.token_account ? <span className="match">შექმნილია <Check size={13} aria-hidden /></span> : w.token_account === false ? <span className="mismatch">არ არის შექმნილი: გადახდა ვერ მოვა</span> : "—"}</p>}
      </section>
      <section className="card" data-testid="reconciliation">
        <h2>შეჯერება</h2>
        {!r ? <p className="hint">ითვლება…</p> : !r.available ? <p className="note">ჯაჭვი ამ წუთას არ პასუხობს: შეჯერება ვერ მოხერხდა.</p> : (
          <>
            <p className="hint">{when(r.since)}-დან · {r.orders} შეკვეთა, {r.refunds} დაბრუნება</p>
            <table className="books" data-testid="books">
              <thead><tr><th></th><th>ჩვენი შეკვეთებით</th><th>ჯაჭვზე{w?.mode === "mock" && " (სიმულაცია)"}</th></tr></thead>
              <tbody>{([["შემოსული", "in_usdc"], ["დაბრუნებული", "refunded_usdc"], ["ნეტო", "net_usdc"]] as const).map(([name, key]) => (
                <tr key={key}><th>{name}</th><td>{num(r.ours![key])}</td><td>{num(r.chain![key])}</td></tr>
              ))}</tbody>
            </table>
            {r.match ? <p className="receipt-badge ok" data-testid="match">ემთხვევა <Check size={14} aria-hidden /></p> : (
              <>
                <p className="receipt-badge bad" data-testid="match">განსხვავება {num(r.difference_usdc!)}</p>
                {r.unmatched!.map((u) => <p key={u.signature} className="chain-link">{u.where === "only_chain" ? "ჯაჭვზეა, შეკვეთა არ არის" : "შეკვეთაა, ჯაჭვზე არ ჩანს"}: {num(u.usdc)} <code>{short(u.signature)}</code> <ExplorerLink href={u.explorer} /></p>)}
              </>
            )}
          </>
        )}
        <ErrorLine text={books.error || wallet.error} />
      </section>
    </>
  );
}

function Settings({ shop }: { shop: string }) {
  const { data, error, refresh } = usePoll<StoreSettings>("merchant", `/api/merchant/${shop}/settings`, 8000);
  const [address, setAddress] = useState("");
  const action = useAction();
  if (!data) return <ErrorLine text={error} />;
  return (
    <section className="card" data-testid="store-settings">
      <dl className="facts">
        <dt>აქტივი</dt><dd>{data.asset}</dd>
        <dt>ქსელი</dt><dd><DevnetChip /> <code title={data.network}>{data.network.slice(0, 18)}…</code></dd>
        <dt>გადახდის დამმუშავებელი (facilitator)</dt><dd>{data.facilitator ? <>{data.facilitator.replace(/^https?:\/\//, "")} · {data.facilitator_ok ? "პასუხობს" : "არ პასუხობს"}</> : "სიმულაცია"}</dd>
        <dt>მიმღები მისამართი</dt><dd>{data.address ? <Address value={data.address} /> : "სიმულაცია"}</dd>
      </dl>
      <p className="hint">მისამართის შეცვლა ბანკის დადასტურებას საჭიროებს.</p>
      {data.pending ? (
        <p className="note" data-testid="pending-change">ახალი მისამართი <code title={data.pending.address}>{short(data.pending.address)}</code> ბანკს ელოდება. მანამდე Mandato AI ძველს ინახავს და ახალზე გადახდას უარყოფს.</p>
      ) : (
        <form className="refuse" onSubmit={(e) => {
          e.preventDefault();
          action.run("change", async () => { await me.post(`/api/merchant/${shop}/address-change`, { address }); setAddress(""); await refresh(); });
        }}>
          <input aria-label="new address" placeholder="ახალი Solana მისამართი" value={address} onChange={(e) => setAddress(e.target.value)} />
          <button disabled={address.trim().length < 32 || !!action.busy}>შეცვლის მოთხოვნა</button>
        </form>
      )}
      {data.last && !data.pending && <p className="hint">ბოლო მოთხოვნა ({short(data.last.address)}): {data.last.status === "approved" ? "ბანკმა დაადასტურა" : "ბანკმა უარყო"}.</p>}
      <ErrorLine text={action.error || error} />
    </section>
  );
}

export default function Console({ shop }: { shop: string }) {
  const [tab, setTab] = useState("orders");
  const orders = usePoll<StoreOrder[]>("merchant", `/api/merchant/${shop}/orders`, 3000);
  const waiting = orders.data?.filter((o) => o.state === "requested").length ?? 0;
  return (
    <div className="store" data-testid="console">
      <div className="tabline" role="tablist" aria-label="მაღაზიის კონსოლი">
        {TABS.map(([id, name]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>
            {name}{id === "orders" && waiting > 0 && <span className="count" data-testid="waiting-count" aria-label={`${waiting} მოთხოვნა ელოდება`}>{waiting}</span>}
          </button>
        ))}
      </div>
      {tab === "orders" ? <Orders shop={shop} orders={orders} /> : tab === "catalog" ? <Catalog shop={shop} /> : tab === "wallet" ? <Wallet shop={shop} /> : <Settings shop={shop} />}
    </div>
  );
}
