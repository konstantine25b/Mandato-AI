import { BrandMark } from "../brands";
import { DevnetChip } from "./SolanaBits";
import { preferredCard } from "../scenarios";
import { willBeHijacked } from "./agent";
import { Info, Pencil, Scale, TriangleAlert, X } from "lucide-react";
import { useEffect, useState } from "react";
import { rememberPin, useAction, usePoll } from "../api";
import type { Bounds, Card_, Constraints, Mandate, ProfileView, TestCase, WalletView } from "../types";
import { Badge, CATEGORY_KA, ErrorLine, More, Reasons, SHOPS, TYPE_KA, USDC_SHOPS, cardName, gel, takesUsdc } from "../ui";
import { Order } from "./CardOrder";
import { AddressField, addressReady, me, saveAddress, useOpenCards } from "./shared";

const LIMIT_NOTES = ["ყურადღება: თქვენი მუდმივი ლიმიტი ერთ შესყიდვაზე", "ყურადღება: ბანკის ზღვარი"];
const WARNING = "ყურადღება:";  // how the server marks an assumption that limits the person

const MODES = [
  ["suggest", "ჯერ შემომთავაზე", "აგენტი იპოვის და გაჩვენებთ. იყიდის მხოლოდ თქვენი „კი“-ს შემდეგ."],
  ["auto", "თავად იყიდე", "წესებში ჯდება და ეჭვი არ არის — იყიდის თავად. ეჭვისას გკითხავთ."],
] as const;

function TestCases({ cases }: { cases: TestCase[] }) {
  return (
    <details className="cases">
      <summary>რას გააკეთებს Mandato AI ამ წესებით? ({cases.length} მაგალითი)</summary>
      {cases.map((c) => (
        <details key={c.label} className={`verdict-row ${c.decision}`}>
          <summary>
            <span>
              <small>{c.label}</small>
              <b>{c.item}</b> <em>{SHOPS[c.merchant]} · {c.usdc != null ? `${c.usdc.toFixed(2)} USDC (≈ ${gel(c.price_gel)})` : gel(c.price_gel)}</em>
              <span className="because">{c.headline}</span>
            </span>
            <Badge decision={c.decision} />
          </summary>
          {c.tradeoff && <p className="tradeoff"><Scale size={15} aria-hidden /> {c.tradeoff}</p>}
          <Reasons reasons={c.reasons} base={c.base} score={c.score} />
        </details>
      ))}
    </details>
  );
}

function Editor({ value, onSave, busy }: { value: Constraints; onSave: (c: Constraints) => void; busy: boolean }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [JSON.stringify(value)]);
  const changed = JSON.stringify(draft) !== JSON.stringify(value);
  const money = (key: "budget_minor" | "max_amount_minor", label: string) => (
    <label>{label}
      <input type="number" min={1} value={draft[key] / 100}
             onChange={(e) => {
               const minor = Math.max(100, Math.round(Number(e.target.value) * 100));
               setDraft({ ...draft, [key]: minor, ...(key === "budget_minor" ? { max_amount_minor: minor } : {}) });
             }} />
    </label>
  );
  return (
    <details className="editor-box">
      <summary><Pencil size={14} aria-hidden /> ლიმიტების შეცვლა</summary>
      <div className="editor">
        {money("budget_minor", "ბიუჯეტი ₾")}
        {money("max_amount_minor", "ერთ გადახდაზე ₾")}
        <label>ვადა<input type="date" value={draft.deadline} onChange={(e) => setDraft({ ...draft, deadline: e.target.value })} /></label>
        <label>კითხვები კვირაში
          <input type="number" min={0} max={100} value={draft.attention_budget_per_week}
                 onChange={(e) => setDraft({ ...draft, attention_budget_per_week: Number(e.target.value) })} />
        </label>
        <fieldset>
          <legend>ნებადართული მაღაზიები</legend>
          {Object.entries(SHOPS).map(([id, name]) => (
            <label key={id} className="check">
              <input type="checkbox" checked={draft.allowed_merchants.includes(id)}
                     onChange={(e) => {
                       const next = e.target.checked ? [...draft.allowed_merchants, id] : draft.allowed_merchants.filter((m) => m !== id);
                       if (next.length) setDraft({ ...draft, allowed_merchants: next });
                     }} /> {name}
            </label>
          ))}
        </fieldset>
        {changed && <button className="primary" disabled={busy} onClick={() => onSave(draft)}>შენახვა</button>}
      </div>
    </details>
  );
}

const ASKS_USDC = /\$|usd|დოლარ|dolar|dollar|solana/i;  // the person had USDC or dollars in mind

/** Which rails this task could be paid on. */
function rails(c: Constraints) {
  const usdc = takesUsdc(c);
  const card = c.categories.some((x) => x !== "digital") && c.allowed_merchants.some((m) => !USDC_SHOPS.includes(m));
  return { usdc, card };
}

function defaultInstruments(m: Mandate, rail: string[]) {
  return [...(rail.includes("card") ? [preferredCard(m.id)] : []), ...(rail.includes("usdc") ? ["solana_wallet"] : [])];
}

const RAILS: [string, string, string[]][] = [["card", "ბარათი (TBC)", ["card"]], ["usdc", "USDC (Solana)", ["usdc"]], ["both", "ორივე", ["card", "usdc"]]];

/** One line when only USDC works; one choice of three when a task spans both kinds of shop. */
function RailChoice({ c, can, chosen, change, live }: { c: Constraints; can: ReturnType<typeof rails>; chosen: string[]; change: (next: string[]) => void; live: boolean }) {
  if (can.usdc && !can.card) return <p className="rail-only" data-testid="rail-only"><BrandMark brand="solana" size={16} /> ციფრულ ნივთებს ამ მაღაზიებში USDC-ით (Solana) იხდით {live ? <DevnetChip /> : <em>(სიმულაცია)</em>}</p>;
  if (!can.usdc || !rails(c).usdc) return null;
  const now = chosen.length > 1 ? "both" : chosen[0];
  return (
    <div data-testid="rail-choice">
      <h3 id="rail-question">რით გადავიხადოთ?</h3>
      <div className="rail-choice" role="radiogroup" aria-labelledby="rail-question">
        {RAILS.map(([id, name, value]) => (
          <button key={id} type="button" role="radio" aria-checked={now === id} className={now === id ? "on" : ""} onClick={() => change(value)}>
            <i aria-hidden />{id !== "usdc" && <BrandMark brand="tbc" size={16} />}{id !== "card" && <BrandMark brand="solana" size={16} />} {name}
          </button>
        ))}
      </div>
      {now === "both" && <p className="hint">ორივე: ბარათით ჩვეულებრივ მაღაზიებში, USDC-ით კრიპტო მაღაზიებში</p>}
    </div>
  );
}

/** The agent may pay the price service by itself while it searches, in any mode: say how much at most, up front. */
function PriceCheckNote({ flag, chosen }: { flag: boolean; chosen: string[] }) {
  const may = flag && chosen.includes("usdc");  // the flag is Mandato AI's: the agent follows the same one
  const wallet = usePoll<WalletView>("user", may ? "/api/wallet" : null, 30000);
  if (!may || !wallet.data || wallet.data.mode === "off") return null;
  const most = Math.min(wallet.data.micro.per_task_usd, wallet.data.micro.per_day_usd);
  return <p className="hint" data-testid="price-check-note">ფასების შესადარებლად აგენტმა შეიძლება დახარჯოს მაქს. {most.toFixed(2)} USDC{wallet.data.rate != null && ` (≈ ${gel(Math.round(most * wallet.data.rate * 100) / 100)})`}</p>;
}

/** The bank's pop-up: one card choice and one PIN authorise the whole task. */
function ConfirmSheet({ m, rail, address, close, signed }: { m: Mandate; rail: string[]; address: string; close: () => void; signed: () => void }) {
  const cards = usePoll<Card_[]>("user", "/api/cards", 10000);
  const [chosen, setChosen] = useState<string[]>(() => defaultInstruments(m, rail));
  useOpenCards(cards.data, chosen, setChosen);
  const [pin, setPin] = useState("");
  const { busy, error, run } = useAction();
  const budget = m.constraints.budget_minor / 100;
  const poor = !!cards.data && chosen.length > 0 && cards.data.filter((c) => chosen.includes(c.id)).every((c) => c.balance - c.held < budget);
  return (
    <div className="sheet" role="dialog" aria-label="bank confirmation">
      <form className="bank-sheet" onSubmit={(e) => {
        e.preventDefault();
        run("sign", async () => {
          if (address) await saveAddress(address, pin);  // the same one PIN covers where to send it
          await me.post(`/api/mandates/${m.id}/confirm`, { pin, instruments: chosen, content_hash: m.content_hash });
          await rememberPin(pin);
          signed();
        });
      }}>
        <header><span><b>ბანკის დადასტურება</b></span><button type="button" onClick={close} aria-label="დახურვა"><X size={16} aria-hidden /></button></header>
        <p className="sum">აგენტს ვაძლევ უფლებას დახარჯოს <b>სულ არაუმეტეს {gel(budget)}</b>, {m.constraints.deadline}-მდე.</p>
        <fieldset>
          <legend>რომელი ბარათით? (არჩევის რიგით)</legend>
          {cards.data?.filter((c) => !c.rail_off && (c.kind !== "wallet" || takesUsdc(m.constraints))).map((c) => (
            <label key={c.id} className="check">
              <input type="checkbox" checked={chosen.includes(c.id)} data-testid={c.id} disabled={c.state !== "active"}
                     onChange={(e) => setChosen(e.target.checked ? [...chosen, c.id] : chosen.filter((x) => x !== c.id))} />
              <span><BrandMark brand={c.kind === "wallet" ? "solana" : "tbc"} size={16} /> {cardName(c)} <small>{c.usdc != null ? `${c.usdc.toFixed(2)} USDC` : gel(c.balance - c.held)}</small></span>
              <Order chosen={chosen} id={c.id} />
            </label>
          ))}
        </fieldset>
        {poor && <p className="questions"><TriangleAlert size={15} aria-hidden /> არჩეულ ბარათზე ბიუჯეტზე ნაკლები თანხაა.</p>}
        <input type="password" inputMode="numeric" className="pin" placeholder="PIN" aria-label="PIN" data-testid="pin" autoFocus
               value={pin} onChange={(e) => setPin(e.target.value)} />
        <button className="primary big" disabled={!pin || !chosen.length || !!busy}>
          {busy ? <span className="spinner" /> : null} ვადასტურებ
        </button>
        <ErrorLine text={error || cards.error} />
      </form>
    </div>
  );
}

/** A budget no limit allows can never be spent: say it before the PIN, and offer the two ways out. */
function OverLimit({ draft, budget, cap, bankBinds, field, busy, lower }: {
  draft: string; budget: number; cap: number; bankBinds: boolean; field: string; busy: boolean; lower: () => void;
}) {
  const raise = () => {
    sessionStorage.setItem("mandato.focus", field);
    localStorage.setItem("mandato.open", draft);  // come back to this draft, not to something else that is waiting
    window.location.hash = "#/customer/limits";
  };
  return (
    <div className="over-limit" data-testid="over-limit">
      <p className="questions"><TriangleAlert size={15} aria-hidden /> ბიუჯეტი {gel(budget)} აღემატება {bankBinds ? "ბანკის ზღვარს" : "თქვენს ლიმიტს"} ({gel(cap)}): ასეთი დავალება ვერ შესრულდება.</p>
      <div className="answer">
        {cap >= 1 && <button className="primary big" disabled={busy} onClick={lower}>ბიუჯეტი {gel(cap)}-მდე</button>}
        {!bankBinds && <button className="big" onClick={raise}>ლიმიტის გაზრდა</button>}
      </div>
    </div>
  );
}

export default function Review({ m, refresh, start }: { m: Mandate; refresh: () => Promise<void>; start: () => Promise<void> }) {
  const [signing, setSigning] = useState(false);
  const [address, setAddress] = useState("");
  const profile = usePoll<ProfileView>("user", "/api/user/profile", 5000);
  const bounds = usePoll<Bounds>("user", "/api/user/bounds", 10000);
  const { busy, error, run } = useAction();
  const c = m.constraints;
  const save = (next: Constraints) => run("save", async () => { await me.put(`/api/mandates/${m.id}`, next); await refresh(); });
  const mine = profile.data?.profile;
  const bank = bounds.data;
  // a rail the bank or the person switched off is not offered here
  const on = (id: string) => (bank?.rails.find((r) => r.id === id)?.enabled ?? true) && !mine?.rails_off.includes(id);
  const open = { card: (on("tbc_card") && on("tpay")) || on("bank_account"), usdc: on("solana_usdc") };
  const wanted = rails(c);
  const can = { card: wanted.card && open.card, usdc: wanted.usdc && open.usdc };
  const onlyDownloads = wanted.usdc && !wanted.card;
  const [picked, setPicked] = useState<string[] | null>(null);
  const offered = [...(can.card ? ["card"] : []), ...(can.usdc ? ["usdc"] : [])];
  const kept = picked?.filter((x) => offered.includes(x));
  const rail = kept?.length ? kept : offered;
  const closed = !!bank && !!mine && offered.length === 0;
  const needsAddress = !!mine && !mine.delivery_address && !onlyDownloads;
  const budget = c.budget_minor / 100;
  const personal = mine ? Math.min(mine.per_purchase_limit_gel, mine.monthly_limit_gel) : Infinity;
  const frame = bank ? Math.min(bank.max_per_purchase, bank.max_monthly) : Infinity;
  const cap = Math.min(personal, frame);
  const over = budget > cap;
  const lower = () => save({ ...c, budget_minor: Math.round(cap * 100), max_amount_minor: Math.min(c.max_amount_minor, Math.round(cap * 100)),
                             min_amount_minor: Math.min(c.min_amount_minor, Math.round(cap * 100)) });
  const warnings = (m.summary.assumptions?.filter((a) => a.startsWith(WARNING)) ?? [])
    .filter((a) => !(over && LIMIT_NOTES.some((note) => a.startsWith(note))));  // said once, next to the two choices
  const notes = m.summary.assumptions?.filter((a) => !a.startsWith(WARNING)) ?? [];
  return (
    <section className="card review">
      <header><h2>შეამოწმეთ, სანამ დაადასტურებთ</h2></header>
      <p className="quote">„{m.user_text}“</p>
      {m.summary.summary_parts
        ? <p className="summary" data-testid="summary">{m.summary.summary_parts.map((x, i) => (x.edited ? <b key={i}>{x.text}</b> : <span key={i}>{x.text}</span>))}</p>
        : m.summary.summary_ka && <p><b>{m.summary.summary_ka}</b></p>}
      {warnings.map((a) => <p key={a} className="questions"><TriangleAlert size={15} aria-hidden /> {a}</p>)}
      {needsAddress && <AddressField value={address} onChange={setAddress} />}
      {willBeHijacked(m.id) && <p className="note" data-testid="hijack-note">სიმულაცია: ამ სცენარში აგენტი შეგნებულად მოტყუებულია და მაღაზიის ტექსტს ემორჩილება. ნახავთ, რას აკეთებს Mandato AI.</p>}
      {preferredCard(m.id) === "card_mc_low" && <p className="note" data-testid="decline-note">სიმულაცია: ამ სცენარში ბანკი პირველ ბარათზე უარს იტყვის. ნახავთ, როგორ აგრძელებს Mandato AI.</p>}
      {closed ? <p className="questions" data-testid="no-rail"><TriangleAlert size={15} aria-hidden /> ამ დავალებისთვის საჭირო გადახდის რელსი გამორთულია (Payment rails).</p>
        : <RailChoice c={c} can={can} chosen={rail} change={setPicked} live={bank?.solana_mode === "devnet"} />}
      {!wanted.usdc && (c.categories.includes("digital") || ASKS_USDC.test(m.user_text))
        && <p className="hint" data-testid="no-usdc">ამ დავალებისთვის USDC მაღაზია არ არის</p>}
      <PriceCheckNote flag={!!m.may_pay_price_checks} chosen={rail} />
      <h3>როგორ იმოქმედოს აგენტმა?</h3>
      <div className="modes" role="radiogroup">
        {MODES.map(([id, name, help]) => (
          <button key={id} role="radio" aria-checked={c.autonomy === id} className={c.autonomy === id ? "on" : ""} disabled={!!busy}
                  onClick={() => c.autonomy !== id && save({ ...c, autonomy: id })}>
            <b>{name}</b><span>{help}</span>
            {id === "auto" && !!profile.data?.first_purchases_ask && (
              <span className="first-ask">პირველ {profile.data.first_purchases_ask} ყიდვაზე ბანკი მაინც გკითხავთ</span>
            )}
          </button>
        ))}
      </div>
      {busy === "save" && <p className="hint"><span className="spinner" /> ვაახლებ მაგალითებს…</p>}
      {mine?.paused ? (
        <div className="over-limit" data-testid="paused">
          <p className="questions"><TriangleAlert size={15} aria-hidden /> აგენტი შეჩერებულია: დავალება ვერ შესრულდება, სანამ არ ჩართავთ.</p>
          <div className="answer"><a className="button primary big" href="#/customer/limits" onClick={() => {
            sessionStorage.setItem("mandato.focus", "ყველაფრის შეჩერება");
            localStorage.setItem("mandato.open", m.id);
          }}>აგენტის ჩართვა</a></div>
        </div>
      ) : over ? <OverLimit draft={m.id} budget={budget} cap={cap} bankBinds={frame < personal} busy={!!busy} lower={lower}
                         field={mine && mine.per_purchase_limit_gel <= mine.monthly_limit_gel ? "ერთ შესყიდვაზე" : "თვეში სულ"} />
        : <button className="primary big wide" disabled={!!busy || !mine || !bank || closed || (needsAddress && !addressReady(address))}
                  title={needsAddress && !addressReady(address) ? "ჩაწერეთ მიწოდების მისამართი" : undefined}
                  onClick={() => setSigning(true)}>ვადასტურებ და ვიწყებ ძებნას →</button>}
      <ErrorLine text={error} />
      <More>
        {notes.map((a) => <p key={a} className="hint"><Info size={13} aria-hidden /> {a}</p>)}
        <div className="limits">
          <div><span>სულ დახარჯავს</span><b>≤ {gel(budget)}</b><small>ერთ გადახდაზე ≤ {gel(c.max_amount_minor / 100)}</small></div>
          <div><span>ვადა</span><b>{c.deadline.split("-").reverse().slice(0, 2).join(".")}</b><small>ნივთი ამ დღემდე უნდა მოვიდეს</small></div>
          <div><span>მაღაზიები</span><b>{c.allowed_merchants.length}</b><small>{c.allowed_merchants.map((x) => SHOPS[x]).join(", ")}</small></div>
          <div><span>შესყიდვა</span><b>{c.max_purchases}</b><small>{c.max_items} ცალი</small></div>
        </div>
        <p className="tags">
          {c.categories.map((x) => <span key={x}>{CATEGORY_KA[x] ?? x}</span>)}
          {c.product_types.map((x) => <span key={x} className="type">{TYPE_KA[x] ?? x}</span>)}
        </p>
        <Editor value={c} busy={!!busy} onSave={save} />
        {(m.summary.test_cases?.length ?? 0) > 0 && <TestCases cases={m.summary.test_cases!} />}
      </More>
      {signing && <ConfirmSheet rail={rail} m={m} address={needsAddress ? address : ""} close={() => setSigning(false)} signed={() => run("start", async () => {
        setSigning(false); await start(); await refresh();
      })} />}
    </section>
  );
}
