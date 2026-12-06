import { Ban, Hand, KeyRound, Lock, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { rememberPin, useAction } from "../api";
import type { Bounds, Profile, ProfileView } from "../types";
import { CATEGORY_KA, ErrorLine, SHOPS, Trust, foreign, gel } from "../ui";
import { me } from "./shared";

const CUSTOMER_TIER_KA: Record<string, string> = { trusted: "სანდო", standard: "სტანდარტული", low: "დაბალი", new: "ახალი" };
const money = (v: number, currency: string) => (currency === "GEL" ? gel(v) : foreign(v, currency));

const refusal = (max: number) => `ბანკის ზღვარი: მაქსიმუმ ${max} ₾`;

function Money({ label, help, value, onChange, max, saved }: { label: string; help: string; value: number; onChange: (v: number) => void; max: number; saved: number }) {
  const over = value > max && value !== saved;  // a newly typed value past the bound is refused
  return (
    <div className="setting">
      <div><b>{label}</b>{help && <small>{help}</small>}<small className="bound">ბანკის მაქსიმუმი: {max} ₾</small>
        {over && <small className="error" role="alert">{refusal(max)}</small>}
        {!over && value > max && <small className="error">ბანკმა ზღვარი დაწია: ახლა მოქმედებს {max} ₾</small>}</div>
      <label className="money"><input type="number" min={0} value={value} aria-label={label} aria-invalid={over}
                                      onChange={(e) => onChange(Math.max(0, Number(e.target.value)))} /> ₾</label>
    </div>
  );
}

function ShopList({ title, empty, chosen, other, shops, onChange }: {
  title: string; empty: string; chosen: string[]; other: string[]; shops: ProfileView["shops"]; onChange: (next: string[]) => void;
}) {
  return (
    <div className="shop-list">
      <h3>{title}</h3>
      <div className="chips toggles">
        {chosen.map((id) => (
          <button key={id} aria-label={`${SHOPS[id]} ამოშლა`} onClick={() => onChange(chosen.filter((x) => x !== id))}>{SHOPS[id]} <X size={13} aria-hidden /></button>
        ))}
        {!chosen.length && <p className="hint">{empty}</p>}
      </div>
      <select value="" aria-label={`${title}: დამატება`} onChange={(e) => e.target.value && onChange([...chosen, e.target.value].sort())}>
        <option value="">მაღაზიის დამატება…</option>
        {shops.filter((s) => !chosen.includes(s.id) && !other.includes(s.id)).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
    </div>
  );
}

function Count({ label, help, value, onChange, max, step = 1, unit = "" }: {
  label: string; help: string; value: number; onChange: (v: number) => void; max: number; step?: number; unit?: string;
}) {
  return (
    <div className="setting">
      <div><b>{label}</b>{help && <small>{help}</small>}</div>
      <label className="money"><input type="number" min={0} max={max} step={step} value={value} aria-label={label}
                                      onChange={(e) => onChange(Math.max(0, Math.min(max, Number(e.target.value))))} /> {unit}</label>
    </div>
  );
}

function Toggle({ label, help, checked, onChange, disabled }: { label: string; help: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <label className="setting toggle-row">
      <div><b>{label}</b>{help && <small>{help}</small>}</div>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} aria-label={label} onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

export default function Limits() {
  const [view, setView] = useState<ProfileView | null>(null);
  const [draft, setDraft] = useState<Profile | null>(null);
  const [loosens, setLoosens] = useState<string[]>([]);
  const [pin, setPin] = useState("");
  const [saved, setSaved] = useState(false);
  const [brand, setBrand] = useState("");
  const [bounds, setBounds] = useState<Bounds | null>(null);
  const { busy, error, run } = useAction();
  const load = async () => {
    const [v, b] = await Promise.all([me.get<ProfileView>("/api/user/profile"), me.get<Bounds>("/api/user/bounds")]);
    setView(v); setBounds(b); setDraft(v.profile);
  };
  useEffect(() => { run("load", load); }, []);
  useEffect(() => {  // sent here to raise one particular limit
    const field = sessionStorage.getItem("mandato.focus");
    if (!view || !field) return;
    sessionStorage.removeItem("mandato.focus");
    setTimeout(() => document.querySelector<HTMLInputElement>(`input[aria-label="${field}"]`)?.focus(), 50);
  }, [!!view]);
  useEffect(() => {
    if (draft) me.post<{ loosens: string[] }>("/api/user/profile/check", { profile: draft }).then((o) => setLoosens(o.loosens)).catch(() => setLoosens([]));
  }, [JSON.stringify(draft)]);
  if (!view || !draft || !bounds) return <p className="empty">{error || "იტვირთება…"}</p>;
  const changed = JSON.stringify(draft) !== JSON.stringify(view.profile);
  const set = (patch: Partial<Profile>) => { setDraft({ ...draft, ...patch }); setSaved(false); };
  const over = (key: "per_purchase_limit_gel" | "monthly_limit_gel" | "daily_limit_gel" | "no_pin_limit_gel", max: number) =>
    draft[key] > max && draft[key] !== view.profile[key];
  const creditOver = draft.installments_allowed
    && (draft.installment_max_gel !== view.profile.installment_max_gel || !view.profile.installments_allowed)
    && (!bounds.installments_allowed || draft.installment_max_gel > bounds.max_per_purchase);
  const refused = over("per_purchase_limit_gel", bounds.max_per_purchase) || over("monthly_limit_gel", bounds.max_monthly)
    || over("daily_limit_gel", bounds.max_monthly) || over("no_pin_limit_gel", bounds.max_auto_amount) || creditOver;
  return (
    <div className="limits-page">
      <h1>ჩემი ლიმიტები</h1>
      <p className="lead">ბანკის ჩარჩოს შიგნით. მოქმედებს ყველა დავალებაზე.</p>

      <section className="card" data-testid="customer-score">
        <p className="score-title"><b>Customer score {view.customer_score.score} / 100</b> <span className={`trust ${view.customer_score.tier}`}>{CUSTOMER_TIER_KA[view.customer_score.tier]}</span></p>
        <details className="more flat">
          <summary>რატომ?</summary>
          <div className="more-body">
            <ul className="deltas">
              <li><span>საწყისი</span><b>{view.customer_score.start}</b></li>
              {view.customer_score.reasons.map((r) => <li key={r.code}><span>{r.text_ka}</span><b className={r.delta > 0 ? "up" : "down"}>{r.delta > 0 ? "+" : "−"}{Math.abs(r.delta)}</b></li>)}
            </ul>
            <p className="hint">{view.customer_score.tier === "new" && "ახალი მომხმარებელი ხართ, ამიტომ ქულა გადაწყვეტილებაზე ჯერ არ მოქმედებს. "}ბანკი ითვლის ბოლო {view.customer_score.window_days} დღის მიხედვით; თქვენ ვერ შეცვლით.</p>
          </div>
        </details>
      </section>

      <section className="card">
        <h2>როგორ იმოქმედოს აგენტმა</h2>
        <div className="modes" role="radiogroup">
          <button role="radio" aria-checked={draft.autonomy === "suggest"} className={draft.autonomy === "suggest" ? "on" : ""} onClick={() => set({ autonomy: "suggest" })}>
            <b className="ic"><Hand size={16} aria-hidden />ჯერ შემომთავაზე</b><span>არაფერს იყიდის თქვენი „კი“-ს გარეშე.</span></button>
          <button role="radio" aria-checked={draft.autonomy === "auto"} className={draft.autonomy === "auto" ? "on" : ""} onClick={() => set({ autonomy: "auto" })}>
            <b className="ic"><Zap size={16} aria-hidden />თავად იყიდე</b><span>უსაფრთხო შესყიდვას თავად გააკეთებს, ეჭვისას გკითხავთ.</span></button>
        </div>
      </section>

      <section className="card">
        <h2>ფულის ლიმიტები</h2>
        <Money max={bounds.max_per_purchase} label="ერთ შესყიდვაზე" help="" saved={view.profile.per_purchase_limit_gel} value={draft.per_purchase_limit_gel} onChange={(v) => set({ per_purchase_limit_gel: v })} />
        <Money max={bounds.max_monthly} label="თვეში სულ" help={`დახარჯული: ${gel(view.spent_this_month_gel)}${view.held_this_month_gel ? ` · დაკავებული: ${gel(view.held_this_month_gel)}` : ""}`} saved={view.profile.monthly_limit_gel} value={draft.monthly_limit_gel} onChange={(v) => set({ monthly_limit_gel: v })} />
      </section>

      <section className="card">
        <h2>მიწოდების მისამართი</h2>
        <input value={draft.delivery_address} aria-label="მიწოდების მისამართი" maxLength={200} placeholder="ქალაქი, ქუჩა, ბინა, ტელეფონი"
               onChange={(e) => set({ delivery_address: e.target.value })} />
        <p className="hint">შეცვლას PIN სჭირდება.</p>
      </section>

      <section className="card">
        <Toggle label="ყველაფრის შეჩერება" help="დაკავებული თანხა მაშინვე თავისუფლდება." checked={draft.paused} onChange={(v) => set({ paused: v })} />
      </section>

      <section className="card">
        <details className="more flat">
          <summary>დამატებითი პარამეტრები</summary>
          <div className="more-body">
            <h3>დღიური ლიმიტები და PIN</h3>
        <Money max={bounds.max_monthly} label="დღეში სულ" help="0 = გამორთული" saved={view.profile.daily_limit_gel} value={draft.daily_limit_gel} onChange={(v) => set({ daily_limit_gel: v })} />
        <Count label="შესყიდვები დღეში" help="0 = გამორთული" max={100} value={draft.daily_purchase_limit} onChange={(v) => set({ daily_purchase_limit: Math.round(v) })} />
        <Money max={bounds.max_auto_amount} label="PIN-ის გარეშე დადასტურება" help="0 = ყოველთვის PIN" saved={view.profile.no_pin_limit_gel} value={draft.no_pin_limit_gel} onChange={(v) => set({ no_pin_limit_gel: Math.min(v, 1000) })} />
            <h3>Payment rails</h3>
        {bounds.rails.filter((r) => r.id !== "installments").map((r) => (
          <label key={r.id} className="setting toggle-row">
            <div><b>{r.label}</b><small>{r.enabled ? "შეგიძლიათ გამორთოთ თქვენთვის" : "ბანკმა გამორთო"}</small></div>
            <input type="checkbox" role="switch" aria-label={r.label} disabled={!r.enabled} checked={r.enabled && !draft.rails_off.includes(r.id)}
                   onChange={(e) => set({ rails_off: e.target.checked ? draft.rails_off.filter((x) => x !== r.id) : [...draft.rails_off, r.id] })} />
          </label>
        ))}
            <h3>განვადება (კრედიტი)</h3>
        <Toggle label="განვადება ნებადართულია" help="ადასტურებთ მხოლოდ თქვენ, PIN-ით." disabled={!bounds.installments_allowed && !draft.installments_allowed} checked={draft.installments_allowed} onChange={(v) => set({ installments_allowed: v })} />
        {!bounds.installments_allowed && <p className="error">ბანკის ზღვარი: განვადება გამორთულია</p>}
        <Money max={bounds.max_per_purchase} label="განვადების მაქსიმალური თანხა" help="" saved={view.profile.installment_max_gel} value={draft.installment_max_gel} onChange={(v) => set({ installment_max_gel: v })} />
            <h3>ჩემი მაღაზიები</h3>
        <div className="two-lists">
          <ShopList title="ნებადართული" empty="სია ცარიელია: ნებისმიერი მაღაზია." shops={view.shops} chosen={draft.shops_allow} other={draft.shops_block} onChange={(shops_allow) => set({ shops_allow })} />
          <ShopList title="დაბლოკილი" empty="არცერთი." shops={view.shops} chosen={draft.shops_block} other={draft.shops_allow} onChange={(shops_block) => set({ shops_block })} />
        </div>
        {view.shops.map((shop) => (
          <div key={shop.id} className="setting">
            <div><b>{shop.name}</b><small>{shop.tagline} · მიწოდება {money(shop.delivery_fee_gel, shop.currency)} (უფასო {money(shop.free_delivery_over_gel, shop.currency)}-დან), {shop.delivery_days} დღე · დაბრუნება {shop.return_days} დღე</small></div>
            <span className="rating">Merchant score {shop.score} / 100 · <Trust value={shop.blocked ? "block" : shop.tier} /></span>
          </div>
        ))}
            <h3>რა არ იყიდოს საერთოდ</h3>
        <div className="chips toggles">
          {Object.entries(CATEGORY_KA).map(([id, name]) => {
            const off = draft.blocked_categories.includes(id);
            return (
              <button key={id} aria-pressed={off} className={off ? "off" : ""}
                      onClick={() => set({ blocked_categories: (off ? draft.blocked_categories.filter((x) => x !== id) : [...draft.blocked_categories, id]).sort() })}>
                {off && <Ban size={13} aria-hidden />} {name}
              </button>
            );
          })}
        </div>
            <h3>ბრენდები, რომლებიც არ გინდათ</h3>
        <form className="inline-add" onSubmit={(e) => {
          e.preventDefault();
          const name = brand.trim();
          if (name && !draft.blocked_brands.some((b) => b.toLowerCase() === name.toLowerCase())) set({ blocked_brands: [...draft.blocked_brands, name] });
          setBrand("");
        }}>
          <input value={brand} maxLength={40} placeholder="მაგ. NoName" aria-label="ბრენდის დამატება" onChange={(e) => setBrand(e.target.value)} />
          <button disabled={!brand.trim()}>დამატება</button>
        </form>
        <div className="chips toggles">
          {draft.blocked_brands.map((b) => (
            <button key={b} className="off" aria-label={`${b} ამოშლა`} onClick={() => set({ blocked_brands: draft.blocked_brands.filter((x) => x !== b) })}><Ban size={13} aria-hidden /> {b} <X size={13} aria-hidden /></button>
          ))}
          {!draft.blocked_brands.length && <p className="hint">სია ცარიელია.</p>}
        </div>
            <h3>როდის გკითხოთ ყოველთვის</h3>
        <Toggle label="განმეორებით ყიდვაზე" help="30 დღეში" checked={draft.ask_duplicate} onChange={(v) => set({ ask_duplicate: v })} />
        <Toggle label="არაჩვეულებრივად დიდ თანხაზე" help="ჩვეულზე 3-ჯერ მეტი" checked={draft.ask_unusual_amount} onChange={(v) => set({ ask_unusual_amount: v })} />
        <Toggle label="ღამით" help="23:00-დან 08:00-მდე." checked={draft.ask_at_night} onChange={(v) => set({ ask_at_night: v })} />
        <Count label="ამ თანხაზე ძვირზე" help="0 = გამორთული" max={100000} unit="₾" value={draft.ask_above_gel} onChange={(v) => set({ ask_above_gel: v })} />
        <Count label="თუ მიწოდება ამაზე მეტ დღეს გრძელდება" help="0 = გამორთული" max={60} unit="დღე" value={draft.max_delivery_days} onChange={(v) => set({ max_delivery_days: Math.round(v) })} />
        <Count label="თუ რეიტინგი ამაზე დაბალია" help="0–5, 0 = გამორთული" max={5} step={0.1} unit="ქულა" value={draft.min_rating} onChange={(v) => set({ min_rating: v })} />
        <Toggle label="ახალ მაღაზიაში" help="" checked={draft.ask_new_shop} onChange={(v) => set({ ask_new_shop: v })} />
        <Toggle label="დაუბრუნებელ ნივთზე" help="" checked={draft.ask_non_returnable} onChange={(v) => set({ ask_non_returnable: v })} />
        <div className="setting">
          <div><b>ეჭვის კითხვები კვირაში</b><small>ამოწურვის შემდეგ იბლოკება</small></div>
          <label className="money"><input type="number" min={0} max={100} value={draft.attention_budget_per_week} aria-label="კითხვები კვირაში"
                                          onChange={(e) => set({ attention_budget_per_week: Math.max(0, Math.min(100, Number(e.target.value))) })} /></label>
        </div>

          </div>
        </details>
      </section>

      <details className="protections">
        <summary>რაც ყოველთვის დაცულია <span>ნახვა</span></summary>
        <ul>
          <li><Lock size={14} aria-hidden /> აგენტს გადახდის ხელსაწყო არ აქვს: ის მხოლოდ გთავაზობთ ან ითხოვს.</li>
          <li><Lock size={14} aria-hidden /> ფასი მოდის მხოლოდ მაღაზიის ხელმოწერილი კალათიდან.</li>
          <li><Lock size={14} aria-hidden /> ლიმიტის გადაჭარბება, ბარათის შეცვლა და საეჭვო გადახდა ყოველთვის PIN-ს ითხოვს.</li>
          <li><Lock size={14} aria-hidden /> გამყიდველი, რომელიც აგენტის მოტყუებას ცდილობს, იბლოკება.</li>
          <li><Lock size={14} aria-hidden /> ყველა ნაბიჯი იწერება ხელმოწერილ ჟურნალში.</li>
        </ul>
      </details>

      {(changed || saved || error) && <div className="savebar">
        <span>
          {refused ? <span className="error">ბანკის ზღვარს სცდება: შეამცირეთ მონიშნული თანხა</span> : !changed ? (saved ? "შენახულია" : "ცვლილება არ არის")
            : loosens.length ? <><KeyRound size={15} aria-hidden /> <b>PIN საჭიროა</b>, რადგან აგენტს მეტ თავისუფლებას აძლევთ: {loosens.join(" · ")}</> : "ამკაცრებთ წესებს — PIN არ არის საჭირო"}
        </span>
        {changed && loosens.length > 0 && <input type="password" inputMode="numeric" placeholder="ბანკის PIN" aria-label="profile pin" value={pin} onChange={(e) => setPin(e.target.value)} />}
        <button className="primary" disabled={!changed || refused || !!busy || (loosens.length > 0 && !pin)} onClick={() => run("save", async () => {
          await me.put("/api/user/profile", { profile: draft, pin }); await rememberPin(pin); setPin(""); await load(); setSaved(true);
        })}>შენახვა</button>
        <ErrorLine text={error} />
      </div>}
    </div>
  );
}
