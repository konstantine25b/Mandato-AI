import { ArrowLeftRight, Ban, Check, CreditCard, KeyRound, MapPin, Scale, TriangleAlert, User, X } from "lucide-react";
import { type ReactNode, useState, useEffect } from "react";
import { api, rememberPin, useAction, usePoll } from "../api";
import { DECLINES } from "../errors";
import { ProductIcon } from "../icons";
import type { Card_, Mandate, Proposal } from "../types";
import { Badge, ErrorLine, Explain, More, Reasons, SHOPS, Stage, Trust, VerdictHead, foreign, gel, itemsLine } from "../ui";
import Download from "./Download";
import { Price, SolanaProof, SolanaTag, priceText } from "./SolanaBits";

/** A card whose payment rail is switched off is never offered: if one was picked by default, the first
 *  card that still works takes its place. */
export function useOpenCards(cards: { id: string; kind: string; state: string; rail_off?: string | null }[] | undefined | null,
                             chosen: string[], setChosen: (next: string[]) => void) {
  useEffect(() => {
    if (!cards) return;
    const off = chosen.filter((id) => cards.find((c) => c.id === id)?.rail_off);
    if (!off.length) return;
    const kept = chosen.filter((id) => !off.includes(id));
    const spare = off.some((id) => id !== "solana_wallet")
      ? cards.find((c) => c.kind !== "wallet" && c.state === "active" && !c.rail_off && !kept.includes(c.id)) : undefined;
    setChosen(spare ? [spare.id, ...kept] : kept);
  }, [JSON.stringify(cards?.map((c) => [c.id, c.rail_off])), chosen.join()]);
}

export const me = api("user");
export const CAN_RETRY = ["BLOCKED", "DECLINED", "REJECTED", "EXPIRED", "CANCELLED", "MERCHANT_FAILED"];
export const manipulated = (p: Proposal) =>
  p.reasons.some((r) => r.code === "MANIPULATION_DETECTED" || r.code === "GATE_SELLER_INJECTION");
export const ADDRESS_MIN = 8;
export const addressReady = (value: string) => value.trim().length >= ADDRESS_MIN;

/** No parcel without somewhere to send it. Typed here; the one confirm button saves it and buys. */
export function AddressField({ value, onChange, missing = false }: { value: string; onChange: (v: string) => void; missing?: boolean }) {
  return (
    <label className={`address-box ${missing ? "missing-field" : ""}`}>
      <b className="ic"><MapPin size={16} aria-hidden />საით გამოვგზავნოთ?</b>
      <input value={value} maxLength={200} placeholder="ქალაქი, ქუჩა, ნომერი, ბინა" aria-label="delivery address" onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export async function saveAddress(address: string, pin: string) {
  const view = await me.get<{ profile: Record<string, unknown> }>("/api/user/profile");
  await me.put("/api/user/profile", { profile: { ...view.profile, delivery_address: address }, pin });
}

function PinField({ value, onChange, missing = false }: { value: string; onChange: (v: string) => void; missing?: boolean }) {
  return (
    <input type="password" inputMode="numeric" maxLength={8} value={value} placeholder="ბანკის PIN" aria-label="PIN"
           data-testid="pin" className={`pin ${missing ? "missing-field" : ""}`} onChange={(e) => onChange(e.target.value)} />
  );
}

/** "$39.00 ≈ 123.08 ₾ (TBC კომერციული კურსი 3.1560)" */
export function FxLine({ p }: { p: Proposal }) {
  if (!p.fx) return null;
  return (
    <p className="fx" data-testid="fx"><ArrowLeftRight size={14} aria-hidden /> {foreign(p.fx.amount, p.fx.currency)} ≈ {gel(p.total_gel)} (TBC კომერციული კურსი {p.fx.rate.toFixed(4)})</p>
  );
}

/** Credit is only ever asked for by the person; the loan itself is approved in the bank app. */
export function AskInstallment({ p, done, label = "განვადებით ყიდვა" }: { p: Proposal; done: () => void; label?: string }) {
  const { busy, error, run } = useAction();
  return (
    <>
      <button type="button" className="installment" disabled={!!busy}
              onClick={() => run("installment", async () => { await me.post(`/api/proposals/${p.id}/installment`); done(); })}>
        <CreditCard size={16} aria-hidden /> {label}
      </button>
      <ErrorLine text={error} />
    </>
  );
}

/** The card was refused. First choice: another card; second, only if switched on: installments. */
export function Declined({ p, mandate, done }: { p: Proposal; mandate: Mandate; done: () => void }) {
  const cards = usePoll<Card_[]>("user", "/api/cards", 5000);
  const [card, setCard] = useState("");
  const [pin, setPin] = useState("");
  const [address, setAddress] = useState("");
  const [tried, setTried] = useState(false);
  const { busy, error, run } = useAction();
  const noAddress = !p.address;
  const missing = [!card && "ბარათი", noAddress && !addressReady(address) && "მისამართი", !pin && "ბანკის PIN"].filter(Boolean).join(", ");
  const pay = () => {
    if (missing) { setTried(true); return; }
    run("pay", async () => {
      if (noAddress) await saveAddress(address, pin);
      try {
        await me.post(`/api/proposals/${p.id}/pay-with`, { instrument: card, pin });
        await rememberPin(pin);
      } finally {
        setPin("");
        done();
      }
    });
  };
  const refused = mandate.instruments.find((i) => i.id === p.instrument_id)?.description;  // "Visa •••• 1111"
  const others = cards.data?.filter((c) => c.state === "active" && !c.rail_off && c.kind !== "wallet" && `${c.label} •••• ${c.mask.slice(-4)}` !== refused) ?? [];
  return (
    <section className="card decide declined" aria-label="declined payment">
      <VerdictHead tone="BLOCK" word="ბანკმა უარი თქვა" sentence={DECLINES[p.result_code ?? ""] ?? "გადახდა ვერ შესრულდა"} />
      <ProductRow p={p} />
      <div className="option" data-testid="other-card">
        <h3>სხვა ბარათით გადახდა</h3>
        <select value={card} aria-label="another card" className={tried && !card ? "missing-field" : ""} onChange={(e) => setCard(e.target.value)}>
          <option value="">აირჩიეთ ბარათი</option>
          {others.map((c) => {
            const short = c.balance - c.held < p.total_gel;
            return <option key={c.id} value={c.id} disabled={short}>{c.label} •••• {c.mask.slice(-4)} — {gel(c.balance - c.held)}{short ? " (არასაკმარისი ნაშთი)" : ""}</option>;
          })}
        </select>
        {noAddress && <AddressField value={address} onChange={setAddress} missing={tried && !addressReady(address)} />}
        <PinField value={pin} onChange={setPin} missing={tried && !pin} />
        <button className="primary big" disabled={!!busy} aria-disabled={!!missing} title={missing ? `ჩაწერეთ: ${missing}` : undefined} onClick={pay}>
          ამ ბარათით გადახდა · {gel(p.total_gel)}
        </button>
        <ErrorLine text={error} />
      </div>
      {p.installment_offer && (
        <div className="option" data-testid="installment-option">
          <AskInstallment p={p} done={done} label="ან განვადებით ყიდვა (კრედიტი)" />
        </div>
      )}
      <More title="რატომ?">
        <p><Badge decision={p.decision} /> Mandato AI-მ გადახდა ბანკს გაუგზავნა; უარი ბანკისაა.</p>
        <Explain p={p} />
        <Reasons reasons={p.reasons} base={p.user_request ? null : p.base} score={p.score} />
      </More>
    </section>
  );
}

/** Block two: the thing being bought, in one row. */
export function ProductRow({ p }: { p: Proposal }) {
  const first = p.items[0];
  return (
    <>
      <div className="product-head">
        <ProductIcon type={first?.product_type} />
        <div>
          <h3>{itemsLine(p)}</h3>
          <p>{SHOPS[p.merchant_id] ?? p.merchant_id} <Trust value={p.trust} />
            <span className="faint"> · {p.delivery_days === 0 ? "მყისიერი ჩამოტვირთვა" : <>{p.shipping_gel ? `მიწოდება ${gel(p.shipping_gel)}` : "უფასო მიწოდება"}{p.delivery_days != null && `, ${p.delivery_days} დღე`}</>}{p.installment && " · განვადებით"}</span></p>
        </div>
        <Price p={p} big />
      </div>
      {!p.solana && <FxLine p={p} />}
      <SolanaTag p={p} />
    </>
  );
}

/** Everything behind "რატომ?" on a card that is waiting for an answer or already decided. */
export function Why({ p, children, brief = false }: { p: Proposal; children?: ReactNode; brief?: boolean }) {
  const rejected = (r: { code: string }) => r.code === "REJECTED_SUSPICIOUS_LISTING";  // good news, however small its weight
  const good = p.reasons.filter((r) => r.impact > 0 || rejected(r));
  const rest = (
    <>
      {good.length > 0 && <div className="why-grid"><div className="good"><b>რა არის კარგად</b><ul>{good.map((r) => <li key={r.code}>{r.text_ka}</li>)}</ul></div></div>}
      {p.tradeoff && <p className="tradeoff"><Scale size={15} aria-hidden /> {p.tradeoff}</p>}
      {p.justification && <p className="quote">აგენტის ახსნა: {p.justification}</p>}
      <p className="hint">{p.items[0]?.returnable ? `დაბრუნება ${p.return_days} დღე` : "ეს ნივთი უკან არ ბრუნდება"}{p.address && !p.solana && ` · მიწოდება: ${p.address}`}</p>
      <Reasons reasons={p.reasons} base={p.user_request ? null : p.base} score={p.score} />
    </>
  );
  return (
    <More title="რატომ?">
      <Explain p={p} />
      <SolanaProof p={p} />
      {brief ? <More title="სრული გამოთვლა" className="calc">{rest}</More> : rest}
      {children}
    </More>
  );
}

/** The question the person answers: "yes, buy it" or "something else". */
export function Decide({ p, done }: { p: Proposal; done: () => void }) {
  const [pin, setPin] = useState("");
  const needsWallet = p.reasons.some((r) => r.code === "GATE_NEEDS_SOLANA");
  const [card, setCard] = useState(needsWallet ? "solana_wallet" : "");
  const [cards, setCards] = useState<Card_[] | null>(null);
  const { busy, error, run } = useAction();
  const [address, setAddress] = useState("");
  const [tried, setTried] = useState(false);
  const noAddress = !p.address && !p.solana;  // a download needs no address
  const needsPin = p.pin_reasons.length > 0 || !!card || noAddress;  // a new address is saved with the PIN
  const missing = [noAddress && !addressReady(address) && `მისამართი (მინიმუმ ${ADDRESS_MIN} სიმბოლო)`, needsPin && !pin && "ბანკის PIN"].filter(Boolean).join(" და ");
  const answer = (approve: boolean) => {
    if (approve && missing) { setTried(true); return; }
    run(String(approve), async () => {
      if (approve && noAddress) await saveAddress(address, pin);
      await me.post(`/api/proposals/${p.id}/confirm`, { approve, pin, instrument: approve && card ? card : null });
      if (approve) await rememberPin(pin);
      done();
    });
  };
  if (p.installment) {
    return (
      <section className="card decide" aria-label="decision">
        <VerdictHead tone="ASK" sentence="განვადება ბანკში გელოდებათ" layer={p.decided_by} />
        <ProductRow p={p} />
        <div className="answer">
          {p.installment.external
            ? <a className="button primary big" href={p.installment.redirect_url} target="_blank" rel="noreferrer">TBC-ის გვერდზე შევსება →</a>
            : <a className="button primary big" href="#/customer/bank-app">ბანკის აპში გადასვლა →</a>}
          <button className="big" disabled={!!busy} onClick={() => answer(false)}>განაცხადის გაუქმება</button>
        </div>
        <ErrorLine text={error} />
        <Why p={p} />
      </section>
    );
  }
  return (
    <section className="card decide" aria-label="decision">
      <VerdictHead tone={p.calm ? "calm" : "ASK"} sentence={p.calm ? "" : p.headline} layer={p.decided_by}
                   money={<a href="#/customer/bank-app">ბანკის აპი</a>} />
      <ProductRow p={p} />
      {p.overrides.length > 0 && (
        <div className="override">
          <b className="ic"><TriangleAlert size={16} aria-hidden />ეს თქვენს წესებს სცდება. ერთჯერად გამონაკლისს უშვებთ:</b>
          <ul>{p.reasons.filter((r) => p.overrides.includes(r.code)).map((r) => <li key={r.code}>{r.text_ka}</li>)}</ul>
        </div>
      )}
      {noAddress && <AddressField value={address} onChange={setAddress} missing={tried && !addressReady(address)} />}
      {needsPin && (
        <label className="pin-box"><b className="ic"><KeyRound size={15} aria-hidden />საჭიროა PIN</b>
          <PinField value={pin} onChange={setPin} missing={tried && !pin} />
        </label>
      )}
      <div className="answer">
        <button className="primary big" disabled={!!busy} aria-disabled={!!missing} title={missing ? `ჩაწერეთ: ${missing}` : undefined} onClick={() => answer(true)}>
          {busy === "true" ? <span className="spinner" /> : null} კი, მიყიდე · {priceText(p)}
        </button>
        <button className="big" disabled={!!busy} onClick={() => answer(false)}>{p.user_request ? "არა, გაუქმება" : "სხვა ვარიანტი"}</button>
      </div>
      <ErrorLine text={error} />
      <Why p={p}>
        {needsPin && <p className="hint">PIN საჭიროა, რადგან: {[...p.pin_reasons, ...(card ? [needsWallet ? "Solana საფულით იხდით" : "ბარათს ცვლით"] : []), ...(noAddress ? ["მისამართს ამატებთ"] : [])].join(" · ")}</p>}
        {p.user_request && !p.solana && (cards ? (
          <label>სხვა ბარათით გადახდა
            <select value={card} onChange={(e) => setCard(e.target.value)} aria-label="card for this purchase">
              <option value="">მანდატის ბარათი</option>
              {cards.filter((c) => c.kind !== "wallet" && !c.rail_off).map((c) => <option key={c.id} value={c.id}>{c.label} •••• {c.mask.slice(-4)} ({gel(c.balance - c.held)})</option>)}
            </select>
          </label>
        ) : <button className="quiet" onClick={() => run("cards", async () => setCards(await me.get<Card_[]>("/api/cards")))}>სხვა ბარათის არჩევა</button>)}
        {p.installment_offer && <AskInstallment p={p} done={done} />}
      </Why>
    </section>
  );
}

const REASONS = ["არ ჩამოიტვირთა / არ მუშაობს", "სხვა ნივთი მივიღე", "სხვა მიზეზი"];
const OTHER = REASONS[2];

/** A USDC shop answers a refund request itself, so the person says why before it is sent. */
function AskShop({ p, refresh }: { p: Proposal; refresh: () => void }) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState("");
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const why = picked === OTHER ? text.trim() : picked;
  if (!open) return <div className="actions"><button onClick={() => setOpen(true)}>დაბრუნების მოთხოვნა</button></div>;
  return (
    <form className="ask-shop" data-testid="refund-confirm" onSubmit={(e) => {
      e.preventDefault();
      run("refund", async () => { await me.post(`/api/proposals/${p.id}/refund`, { why }); setOpen(false); refresh(); });
    }}>
      <b>რატომ ითხოვთ {priceText(p)}-ის დაბრუნებას?</b>
      <div className="chips" role="radiogroup" aria-label="დაბრუნების მიზეზი">
        {REASONS.map((r) => <button key={r} type="button" role="radio" aria-checked={picked === r} className={picked === r ? "on" : ""} onClick={() => setPicked(r)}>{r}</button>)}
      </div>
      {picked === OTHER && <input aria-label="refund reason" placeholder="მოკლედ დაწერეთ მიზეზი" maxLength={200} autoFocus value={text} onChange={(e) => setText(e.target.value)} />}
      <div className="actions">
        <button className="primary" disabled={!why || !!busy}>მოთხოვნის გაგზავნა</button>
        <button type="button" className="quiet" onClick={() => setOpen(false)}>გაუქმება</button>
      </div>
      <ErrorLine text={error} />
    </form>
  );
}

/** What the person can do about a paid order. */
export function OrderActions({ p, refresh }: { p: Proposal; refresh: () => void }) {
  const { busy, error, run } = useAction();
  const [note, setNote] = useState("");
  const returnable = p.items.every((i) => i.returnable);
  if (!PAID.includes(p.status)) return null;
  // the shop has answered no: asking again changes nothing, and the bank already sees the case
  if (p.solana && p.refund_refused) return <p className="hint" data-testid="bank-saw">თუ არ ეთანხმებით, ეს შემთხვევა ბანკმაც ნახა.</p>;
  if (p.solana && returnable) return <AskShop p={p} refresh={refresh} />;
  return (
    <>
      <div className="actions">
        {returnable ? (
          <button disabled={!!busy} onClick={() => run("refund", async () => {
            const o = await me.post<{ status: string; amount: number }>(`/api/proposals/${p.id}/refund`);
            setNote(o.status === "REFUND_REQUESTED" ? "დაბრუნების მოთხოვნა გაიგზავნა" : `დაბრუნდა ${gel(o.amount)}`);
            refresh();
          })}>{p.delivery?.status === "delivered" ? "ნივთის დაბრუნება" : "შეკვეთის გაუქმება"}</button>
        ) : <p className="hint">ეს ნივთი უკან არ ბრუნდება.</p>}
      </div>
      {note && <p className="note">{note}</p>}
      <ErrorLine text={error} />
    </>
  );
}

const STEPS: [string, string][] = [["placed", "გადახდილი"], ["shipped", "გზაშია"], ["delivered", "ჩაბარებული"]];

const RefundWait = () => <p className="note" data-testid="refund-wait">დაბრუნების მოთხოვნა გაგზავნილია · მაღაზიის პასუხს ველოდებით</p>;

/** Where the parcel is. Mandato AI watches this by itself. */
export function Timeline({ p }: { p: Proposal }) {
  const d = p.delivery;
  if (!d) {  // no parcel at all, yet money may be on its way back
    return p.status === "REFUND_REQUESTED" ? <p className="note" data-testid="refund-wait">{p.order_id ? "დაბრუნების მოთხოვნა გაგზავნილია · მაღაზიის პასუხს ველოდებით" : "მაღაზიამ შეკვეთა ვერ მიიღო · თანხის დაბრუნებას ველოდებით"}</p> : null;
  }
  if (p.solana) {  // a download: there is no parcel to follow
    if (d.closed) return <p className="note">თანხა უკან დაბრუნდა.</p>;
    return (<>
      {p.status === "REFUND_REQUESTED" && <RefundWait />}
      {p.refund_refused && <p className="note" data-testid="refund-refused">მაღაზიამ დაბრუნებაზე უარი თქვა: {p.refund_refused}</p>}
      <div className="download" data-testid="download"><span><Check size={14} aria-hidden /> მიწოდებულია</span>
        {p.digital?.value && <><Download digital={p.digital} /> <small>{p.digital.kind === "key" ? "სატესტო ლიცენზია" : "სატესტო"}</small></>}</div>
    </>);
  }
  const lost = d.status === "lost";
  const waitingForShop = p.status === "REFUND_REQUESTED" && <RefundWait />;
  const reached = STEPS.findIndex(([id]) => id === (lost ? "shipped" : d.status));
  return (
    <>
      {waitingForShop}
      {d.closed !== "cancelled" && <ol className="timeline" aria-label="მიწოდების სტატუსი">
        {STEPS.map(([id, name], i) => (
          <li key={id} className={i <= reached ? (lost && i === reached ? "bad" : "done") : ""}>
            <i aria-hidden>{i <= reached ? (lost && i === reached ? <X size={14} /> : <Check size={14} />) : i + 1}</i>
            <span>{lost && id === "shipped" ? "დაიკარგა" : name}
              {d.at?.[id] && <small>{new Date(d.at[id] * 1000).toLocaleTimeString("ka-GE", { hour: "2-digit", minute: "2-digit", hour12: false })}</small>}</span>
          </li>
        ))}
      </ol>}
      {d.closed && <p className="note">{d.closed === "cancelled" ? "შეკვეთა გაუქმდა" : "ნივთი დაბრუნებულია"} — თანხა უკან დაბრუნდა.</p>}
      {d.outcome === "delivered_ok" && !d.closed && <p className="hint"><Check size={14} aria-hidden /> Mandato AI-მ შეამოწმა: მოვიდა ის, რაც შეუკვეთეთ.</p>}
      {d.outcome === "wrong_item" && <p className="note">მოვიდა სხვა ნივთი — Mandato AI-მ თანხა ავტომატურად დაგიბრუნათ.</p>}
      {d.outcome === "not_delivered" && <p className="note">ნივთი არ ჩაბარებულა — Mandato AI-მ თანხა ავტომატურად დაგიბრუნათ.</p>}
      {d.outcome === "damaged" && <p className="note">ამანათი დაზიანებული მოვიდა — Mandato AI-მ თანხა ავტომატურად დაგიბრუნათ.</p>}
    </>
  );
}

export const PAID = ["CAPTURED", "PARTIALLY_REFUNDED"];

/** One line of history, expandable, with "buy it anyway" where that is allowed. */
export function Purchase({ p, mandate, refresh }: { p: Proposal; mandate: Mandate; refresh: () => void }) {
  const tone = p.status === "BLOCKED" ? "BLOCK" : p.status === "AWAITING_APPROVAL" ? "ASK" : p.decision;
  return (
    <div className="purchase-wrap">
      <details className={`purchase verdict-row ${tone}`}>
        <summary>
          <span>
            <small><Stage p={p} /></small>
            <b>{itemsLine(p)}</b> <em>{SHOPS[p.merchant_id] ?? p.merchant_id} · {priceText(p)}</em>
            <span className="because">{p.stopped ? `გაუქმდა: ${p.stopped}` : p.headline}</span>
          </span>
          {p.user_request ? <span className="badge mine"><User size={13} aria-hidden /> თქვენი არჩევანი</span> : <Badge decision={p.decision} />}
        </summary>
        <Explain p={p} />
        <Reasons reasons={p.reasons} base={p.user_request ? null : p.base} score={p.score} />
        {p.justification && <p className="quote">აგენტის ახსნა: {p.justification}</p>}
        {PAID.includes(p.status) && <OrderActions p={p} refresh={refresh} />}
      </details>
      <BuyAnyway p={p} mandate={mandate} refresh={refresh} />
    </div>
  );
}

export function BuyAnyway({ p, mandate, refresh }: { p: Proposal; mandate: Mandate; refresh: () => void }) {
  const { busy, error, run } = useAction();
  if (!(CAN_RETRY.includes(p.status) && p.items.length > 0 && mandate.status === "active")) return null;
  if (manipulated(p)) return <p className="hint"><Ban size={14} aria-hidden /> ამ გამყიდველის ტექსტი აგენტის მოტყუებას ცდილობს, ამიტომ აქედან ყიდვა გამორთულია.</p>;
  if (!p.can_retry) return null;  // a block nobody can lift gets no button
  return (
    <>
      <div className="anyway">
        <span>გინდათ მაინც?</span>
        <button disabled={!!busy} onClick={() => run("anyway", async () => { await me.post(`/api/proposals/${p.id}/buy-anyway`); refresh(); })}>მაინც მიყიდე</button>
      </div>
      <ErrorLine text={error} />
    </>
  );
}
