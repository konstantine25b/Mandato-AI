import { Lock, MapPin, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api, logout, useAction, usePoll } from "../api";
import type { Mandate, Proposal } from "../types";
import { CATEGORY_KA, Card, ErrorLine, SHOPS, Stage, USDC_SHOPS, cardName, VerdictHead, gel, itemsLine, takesUsdc } from "../ui";
import { Order } from "./CardOrder";
import { SolanaTag, priceText } from "./SolanaBits";
import { BrandMark } from "../brands";
import { AddressField, FxLine, Why, addressReady, useOpenCards } from "./shared";

const bank = api("bank");
interface Inbox { mandates: Mandate[]; approvals: Proposal[]; activity: Proposal[] }
export interface Account { rail_off?: "bank" | "you" | null; id: string; kind: string; label: string; mask: string; state: string; balance: number; held: number; usdc?: number | null }

function Pin({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label>PIN
      <input type="password" inputMode="numeric" maxLength={8} value={value} data-testid="pin"
             onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export function Sign({ m, accounts, done }: { m: Mandate; accounts: Account[]; done: () => void }) {
  const [pin, setPin] = useState("");
  const profile = usePoll<{ address: string }>("bank", "/api/bank/address", 5000);
  const [address, setAddress] = useState("");
  const needsAddress = profile.data?.address === "";
  const [chosen, setChosen] = useState<string[]>(() => (m.constraints.allowed_merchants.every((x) => USDC_SHOPS.includes(x)) ? ["solana_wallet"] : ["card_visa"]));
  useOpenCards(accounts, chosen, setChosen);
  const { busy, error, run } = useAction();
  const c = m.constraints;
  return (
    <Card title="ახალი აგენტის ნებართვა" className="push">
      <p className="quote">„{m.user_text}“</p>
      <dl>
        <dt>სულ</dt><dd><b>{gel(c.budget_minor / 100)}</b></dd>
        <dt>ვადა</dt><dd>{c.deadline}</dd>
        <dt>მაღაზიები</dt><dd>{c.allowed_merchants.map((x) => SHOPS[x]).join(", ")}</dd>
        <dt>კატეგორიები</dt><dd>{c.categories.map((x) => CATEGORY_KA[x] ?? x).join(", ")}</dd>
        <dt>შესყიდვები</dt><dd>{c.max_purchases}</dd>
      </dl>
      {chosen.length > 0 && accounts.length > 0 && accounts
        .filter((a) => chosen.includes(a.id)).every((a) => a.balance - a.held < c.budget_minor / 100) && (
        <p className="questions"><TriangleAlert size={15} aria-hidden /> არჩეულ ბარათზე ბიუჯეტზე ნაკლები თანხაა. გადახდა შეიძლება უარყოფილი იყოს.</p>
      )}
      <fieldset>
        <legend>გადახდის საშუალება (არჩევის რიგით)</legend>
        {accounts.filter((a) => !a.rail_off && (a.kind !== "wallet" || takesUsdc(c))).map((a) => (
          <label key={a.id} className="check">
            <input type="checkbox" checked={chosen.includes(a.id)} data-testid={a.id}
                   onChange={(e) => setChosen(e.target.checked ? [...chosen, a.id] : chosen.filter((x) => x !== a.id))} />
            <span><BrandMark brand={a.kind === "wallet" ? "solana" : "tbc"} size={16} /> {cardName(a)} <small>{a.usdc != null ? `${a.usdc.toFixed(2)} USDC` : gel(a.balance - a.held)}</small></span>
            <Order chosen={chosen} id={a.id} />
          </label>
        ))}
      </fieldset>
      {needsAddress && <AddressField value={address} onChange={setAddress} />}
      <Pin value={pin} onChange={setPin} />
      <div className="actions">
        <button className="primary" disabled={!pin || !chosen.length || !!busy || (needsAddress && !addressReady(address))}
                onClick={() => run("sign", async () => {
                  if (needsAddress) await bank.post("/api/bank/address", { address, pin });
                  await bank.post(`/api/bank/mandates/${m.id}/sign`, { pin, instruments: chosen, content_hash: m.content_hash });
                  done();
                })}>
          ვადასტურებ
        </button>
        <button disabled={!!busy} onClick={() => run("reject", async () => { await bank.post(`/api/bank/mandates/${m.id}/reject`); done(); })}>უარყოფა</button>
      </div>
      <ErrorLine text={error} />
    </Card>
  );
}

export function Approval({ p, accounts, done }: { p: Proposal; accounts: Account[]; done: () => void }) {
  const needsWallet = p.reasons.some((r) => r.code === "GATE_NEEDS_SOLANA");
  const [card, setCard] = useState(needsWallet ? "solana_wallet" : "");
  const [pin, setPin] = useState("");
  const [now, setNow] = useState(Date.now() / 1000);
  const { busy, error, run } = useAction();
  useEffect(() => { const t = setInterval(() => setNow(Date.now() / 1000), 1000); return () => clearInterval(t); }, []);
  const left = Math.max(0, Math.round((p.approval_expires_at ?? now) - now));
  const [address, setAddress] = useState("");
  const [months, setMonths] = useState(6);
  const answer = (approve: boolean) => run(String(approve), async () => {
    if (approve && !p.address && !p.solana) await bank.post("/api/bank/address", { address, pin });
    await bank.post(`/api/bank/approvals/${p.id}`, { approve, pin, instrument: approve && card ? card : null, months: p.installment ? months : null });
    done();
  });
  if (p.installment) {
    return (
      <Card title="ონლაინ განვადების განაცხადი" className="push ask">
        <div className="amount">{priceText(p)}</div>
        <p className="what"><b>{itemsLine(p)}</b><br />{p.merchant_name}</p>
        {p.installment.external && (
          <p className="note">ამ განაცხადს <a href={p.installment.redirect_url} target="_blank" rel="noreferrer">TBC-ის გვერდზე</a> ადასტურებთ; პასუხი აქ თავად გამოჩნდება.</p>
        )}
        <label hidden={p.installment.external}>ვადა (თვე)
          <select value={months} aria-label="months" onChange={(e) => setMonths(Number(e.target.value))}>
            {Object.keys(p.installment.monthly_estimates).map((m) => <option key={m} value={m}>{m} თვე</option>)}
          </select>
        </label>
        <p className="estimate" data-testid="estimate">თვეში დაახლოებით <b>{gel(p.installment.monthly_estimates[String(months)])}</b>
          <small>სავარაუდო გათვლა (სიმულაცია) — ნამდვილ პირობებს ბანკი აჩვენებს</small></p>
        <p className="held"><Lock size={14} aria-hidden /> ეს კრედიტია. სანამ PIN-ით არ დაადასტურებთ, სესხი არ გაიცემა.</p>
        {p.address ? <p className="ship-to"><MapPin size={14} aria-hidden /> {p.address}</p> : <AddressField value={address} onChange={setAddress} />}
        <Pin value={pin} onChange={setPin} />
        <div className="actions">
          <button className="primary" hidden={p.installment.external} disabled={!pin || (!p.address && !addressReady(address)) || !!busy} onClick={() => answer(true)}>განვადების დადასტურება</button>
          <button className="danger" disabled={!!busy} onClick={() => answer(false)}>უარყოფა</button>
        </div>
        <p className="hint">განაცხადი № {p.installment.session_id.slice(0, 8)}</p>
        <ErrorLine text={error} />
      </Card>
    );
  }
  return (
    <Card title={p.user_request ? "თქვენი შესყიდვის მოთხოვნა" : "აგენტი გთხოვთ დასტურს"} className="push ask" extra={<span className="num">{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>}>
      <VerdictHead tone={p.calm ? "calm" : "ASK"} sentence={p.calm ? "" : p.headline} layer={p.decided_by} />
      <div className="amount">{priceText(p)}</div>
      <p className="what"><b>{itemsLine(p)}</b><br />{p.merchant_name}</p>
      <FxLine p={p} />
      <SolanaTag p={p} />
      {needsWallet && <p className="note">გადახდა Solana საფულით ({p.solana?.mode === "devnet" ? "devnet" : "სიმულაცია"}, test USDC).</p>}
      {p.overrides.length > 0 && (
        <div className="override">
          <b className="ic"><TriangleAlert size={16} aria-hidden />ეს თქვენს წესებს სცდება. ერთჯერად გამონაკლისს უშვებთ:</b>
          <ul>{p.reasons.filter((r) => p.overrides.includes(r.code)).map((r) => <li key={r.code}>{r.text_ka}</li>)}</ul>
        </div>
      )}
      {!p.address && !p.solana && <AddressField value={address} onChange={setAddress} />}
      <Pin value={pin} onChange={setPin} />
      <div className="actions">
        <button className="primary" disabled={!pin || (!p.address && !p.solana && !addressReady(address)) || !!busy} onClick={() => answer(true)}>დადასტურება</button>
        <button className="danger" disabled={!!busy} onClick={() => answer(false)}>უარყოფა</button>
      </div>
      <ErrorLine text={error} />
      <Why p={p}>
        {p.auditor.explanation_ka && <p className="hint">აუდიტორი: {p.auditor.explanation_ka}</p>}
        {p.user_request && (
          <label>ბარათი
            <select value={card} onChange={(e) => setCard(e.target.value)} aria-label="card for this purchase">
              <option value="">მანდატის ბარათი</option>
              {accounts.filter((a) => !a.rail_off && (a.kind === "wallet") === !!p.solana).map((a) => <option key={a.id} value={a.id}>{cardName(a)} ({a.usdc != null ? `${a.usdc.toFixed(2)} USDC` : gel(a.balance - a.held)})</option>)}
            </select>
          </label>
        )}
      </Why>
    </Card>
  );
}

const SHORT = 3;

export default function Bank() {
  const inbox = usePoll<Inbox>("bank", "/api/bank/inbox", 1000);
  const accounts = usePoll<Account[]>("bank", "/api/bank/instruments", 2000);
  const [all, setAll] = useState(false);
  const done = () => { inbox.refresh(); accounts.refresh(); };
  const approval = inbox.data?.approvals[0];
  const mandate = approval ? undefined : inbox.data?.mandates[0];
  const waiting = (inbox.data?.approvals.length ?? 0) + (inbox.data?.mandates.length ?? 0) - 1;
  const cards = accounts.data ?? [];
  // the wallet is listed first, so the short list always shows it
  const listed = [...cards].sort((a, b) => Number(b.kind === "wallet") - Number(a.kind === "wallet"));
  const recent = inbox.data?.activity ?? [];
  return (
    <div className="phone">
      <header><span><b>ბანკის აპი</b></span><button onClick={() => logout("bank")}>გასვლა</button></header>
      <p className="lead">აქ TBC ატარებს გადახდას. Mandato AI-მ უკვე გადაწყვიტა, თქვენ ადასტურებთ.</p>
      <ErrorLine text={inbox.error || accounts.error} />
      {approval && <Approval key={approval.id} p={approval} accounts={cards} done={done} />}
      {mandate && <Sign key={mandate.id} m={mandate} accounts={cards} done={done} />}
      {waiting > 0 && <p className="hint">კიდევ {waiting} მოთხოვნა ელოდება.</p>}
      {inbox.data && !approval && !mandate && <p className="empty">ახალი მოთხოვნა არ არის.</p>}
      <Card title="ბარათები" extra={(cards.length > SHORT || recent.length > SHORT) && <button className="quiet" onClick={() => setAll(!all)}>{all ? "ნაკლები" : "ყველა"}</button>}>
        {listed.slice(0, all ? undefined : SHORT).map((a) => (
          <p key={a.id} className="row"><span>{cardName(a)}{a.held ? <small>დაკავებული {gel(a.held)}</small> : null}</span><b>{a.usdc != null ? `${a.usdc.toFixed(2)} USDC` : gel(a.balance)}</b></p>
        ))}
      </Card>
      {!!recent.length && (
        <Card title="ბოლო ოპერაციები">
          {recent.slice(0, all ? undefined : SHORT).map((p) => (
            <p key={p.id} className="row"><span>{itemsLine(p)} · {priceText(p)}</span><Stage p={p} /></p>
          ))}
        </Card>
      )}
    </div>
  );
}
