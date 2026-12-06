import { FlaskConical, Lock, Rocket, Scale, ShieldAlert, X, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, useAction } from "../api";
import type { Condition, Policy, PolicyView, Reason, Rule } from "../types";
import { Badge, CATEGORY_KA, Card, ErrorLine, More, Reasons, SHOPS, TYPE_KA, productName } from "../ui";
import Slider from "./Slider";
import { BrandMark } from "../brands";

const me = api("operator");
const STAKES: Record<string, string> = { low: "მცირე რისკი", medium: "საშუალო რისკი", high: "მაღალი რისკი" };
const ACTIONS: Record<Rule["action"], string> = { block: "დაბლოკე", ask: "ჰკითხე მომხმარებელს", score: "ქულა შეცვალე" };
const OPERATOR_KA: Record<string, string> = { "==": "არის", "!=": "არ არის", ">": "მეტია", ">=": "მეტი ან ტოლი", "<": "ნაკლებია", "<=": "ნაკლები ან ტოლი", contains: "შეიცავს" };
const CHOICE_KA: Record<string, string> = {
  ...SHOPS, ...CATEGORY_KA, ...TYPE_KA, trusted: "სანდო", standard: "სტანდარტული", low: "დაბალი",
  strong: "ზუსტი", partial: "ნაწილობრივი", weak: "სუსტი", none: "არ ემთხვევა",
  agrees: "იყიდდა", unsure: "ეჭვობს", disagrees: "არ იყიდდა", unavailable: "ვერ შეფასდა",
};

const TEMPLATES: Omit<Rule, "id" | "match">[] = [
  { name: "ახალ მაღაზიაში 100 ₾-ზე ძვირი → მკითხე", enabled: true, action: "ask", impact: 0,
    conditions: [{ field: "merchant_new", op: "==", value: true }, { field: "total_gel", op: ">", value: 100 }] },
  { name: "დაუბრუნებადი ნივთი → მკითხე", enabled: true, action: "ask", impact: 0,
    conditions: [{ field: "returnable", op: "==", value: false }] },
  { name: "სასაჩუქრე ბარათი → დაბლოკე", enabled: true, action: "block", impact: 0,
    conditions: [{ field: "category", op: "==", value: "gift_cards" }] },
  { name: "ნელი მიწოდება → ქულა −0.10", enabled: true, action: "score", impact: -0.1,
    conditions: [{ field: "delivery_days", op: ">", value: 3 }] },
  { name: "ღამით 100 ₾-ზე ძვირი → მკითხე", enabled: true, action: "ask", impact: 0,
    conditions: [{ field: "hour", op: "<", value: 7 }, { field: "total_gel", op: ">", value: 100 }] },
  { name: "დღის მე-4 შესყიდვიდან → მკითხე", enabled: true, action: "ask", impact: 0,
    conditions: [{ field: "purchases_today", op: ">=", value: 4 }] },
  { name: "ჩვეულზე 5-ჯერ ძვირი → დაბლოკე", enabled: true, action: "block", impact: 0,
    conditions: [{ field: "usual_ratio", op: ">=", value: 5 }] },
  { name: "ახალი მაღაზია და ეჭვიანი აუდიტორი → დაბლოკე", enabled: true, action: "block", impact: 0,
    conditions: [{ field: "merchant_new", op: "==", value: true }, { field: "agreement", op: "!=", value: "agrees" }] },
  { name: "აჩქარების ხრიკი აღწერაში → დაბლოკე", enabled: true, action: "block", impact: 0,
    conditions: [{ field: "pressure", op: "==", value: true }] },
  { name: "დაბრუნების ვადა 14 დღეზე ნაკლები → ქულა −0.05", enabled: true, action: "score", impact: -0.05,
    conditions: [{ field: "return_days", op: "<", value: 14 }] },
  { name: "ძვირი მიწოდება → ქულა −0.05", enabled: true, action: "score", impact: -0.05,
    conditions: [{ field: "shipping_gel", op: ">", value: 10 }] },
];

const PRESETS: { icon: LucideIcon; name: string; help: string; thresholds: Record<string, [number, number]>; cold: number }[] = [
  { icon: ShieldAlert, name: "ფრთხილი", help: "ხშირად ჰკითხავს, ნაკლებს ყიდულობს თავად", cold: 5, thresholds: { low: [0.8, 0.45], medium: [0.88, 0.55], high: [0.96, 0.65] } },
  { icon: Scale, name: "დაბალანსებული", help: "საწყისი პარამეტრები", cold: 3, thresholds: { low: [0.7, 0.4], medium: [0.8, 0.5], high: [0.92, 0.6] } },
  { icon: Rocket, name: "თავისუფალი", help: "ნაკლებად აწუხებს მომხმარებელს", cold: 1, thresholds: { low: [0.65, 0.35], medium: [0.75, 0.45], high: [0.88, 0.55] } },
];

interface Trial { merchant_tier: string; customer_tier: string | null; decision: "AUTO" | "ASK" | "BLOCK"; score: number; base: number; stakes: string; thresholds: { auto: number; ask: number }; reasons: Reason[] }
const SCENARIO = {
  total_gel: 120, intent: "strong", price: "fair", merchant_score: 85, customer_score: 60, merchant_new: false, returnable: true,
  manipulation: "none", unusual_amount: false, low_rating: false, new_category: false, bad_deliveries: 0,
  good_deliveries: 0, hour: 14, duplicate: false, first_purchases: false,
};
const EXAMPLES: [string, Partial<typeof SCENARIO>][] = [
  ["ჩვეული შესყიდვა", { good_deliveries: 3 }],
  ["ახალი მაღაზია, 18%-ით ძვირი", { merchant_score: 65, merchant_new: true, price: "above" }],
  ["ახალი მომხმარებელი, უცნობი მაღაზია", { merchant_score: 65, merchant_new: true, first_purchases: true }],
  ["საეჭვოდ იაფი უცნობთან", { merchant_score: 40, merchant_new: true, price: "too_cheap", low_rating: true }],
  ["მაღაზია აგენტს ატყუებს", { merchant_score: 40, manipulation: "seller", intent: "weak" }],
  ["ძვირი და უჩვეულო", { total_gel: 900, unusual_amount: true, new_category: true }],
  ["ცუდად მომწოდებელი მაღაზია", { bad_deliveries: 2 }],
];
const SELECTS: [keyof typeof SCENARIO, string, [string, string][]][] = [
  ["intent", "მოთხოვნასთან შესაბამისობა", [["strong", "ზუსტი"], ["partial", "ნაწილობრივი"], ["weak", "სუსტი"], ["none", "არ ემთხვევა"]]],
  ["price", "ფასი ბაზართან", [["fair", "საბაზრო"], ["unverified", "შესადარებელი არ არის"], ["above", "ძვირი"], ["far_above", "ბევრად ძვირი"], ["too_cheap", "საეჭვოდ იაფი"]]],
  ["manipulation", "მანიპულაცია", [["none", "არ არის"], ["reviews", "შეფასებებში"], ["seller", "გამყიდველის აღწერაში"]]],
];
const FLAGS: [keyof typeof SCENARIO, string][] = [
  ["merchant_new", "ახალი მაღაზია"], ["returnable", "ბრუნდება"], ["new_category", "ახალი კატეგორია"], ["unusual_amount", "ჩვეულზე 3× ძვირი"],
  ["low_rating", "დაბალი რეიტინგი"], ["duplicate", "განმეორებითი ყიდვა"], ["first_purchases", "პირველი შესყიდვები"],
];
const NUMBERS: [keyof typeof SCENARIO, string, number][] = [
  ["total_gel", "თანხა ₾", 100000], ["merchant_score", "Merchant score", 100], ["customer_score", "Customer score", 100], ["good_deliveries", "გამართული მიწოდებები", 20], ["bad_deliveries", "ცუდი მიწოდებები", 5], ["hour", "საათი", 23],
];

/** "What would happen if…": the draft policy applied to an imagined purchase, live. */
function TryIt({ draft }: { draft: Policy }) {
  const [scenario, setScenario] = useState(SCENARIO);
  const [out, setOut] = useState<Trial | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => me.post<Trial & { problem?: string }>("/api/operator/policy/try", { policy: draft, scenario })
      .then((o) => { if (current) { setOut(o.problem ? null : o); setProblem(o.problem ?? ""); } })
      .catch((e: Error) => { if (current) { setOut(null); setProblem(e.message); } }), 250);
    return () => { current = false; clearTimeout(timer); };
  }, [JSON.stringify(draft), JSON.stringify(scenario)]);
  const set = (key: keyof typeof SCENARIO, value: unknown) => setScenario({ ...scenario, [key]: value });
  return (
    <Card title={<span className="ic"><FlaskConical size={18} aria-hidden />სცადეთ</span>}>
      <div className="chips">{EXAMPLES.map(([name, patch]) => <button key={name} onClick={() => setScenario({ ...SCENARIO, ...patch })}>{name}</button>)}</div>
      <div data-testid="trial">
        {out && (
          <p className="verdict"><Badge decision={out.decision} code /> <span>Trust score</span> <b className="num">{out.score.toFixed(2)}</b>
            <small>{STAKES[out.stakes]} · ავტომატურად ≥ {out.thresholds.auto} · კითხვა ≥ {out.thresholds.ask}</small></p>
        )}
        <ErrorLine text={problem} />
      </div>
      <More title="ხელით შეცვლა" className="flat">
        <div className="columns">
        <div className="editor trial-form">
          {SELECTS.map(([key, label, options]) => (
            <label key={key}>{label}<select aria-label={`try ${key}`} value={String(scenario[key])} onChange={(e) => set(key, e.target.value)}>
              {options.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select></label>
          ))}
          {NUMBERS.map(([key, label, max]) => (
            <label key={key}>{label}<Num label={`try ${key}`} step={1} min={0} max={max} value={Number(scenario[key])} onChange={(v) => set(key, Math.max(0, Math.min(max, Math.round(v))))} /></label>
          ))}
          <div className="wide-row flags-row">
            {FLAGS.map(([key, label]) => <label key={key} className="check"><input type="checkbox" checked={Boolean(scenario[key])} onChange={(e) => set(key, e.target.checked)} /> {label}</label>)}
          </div>
        </div>
        <div>
          {out && <Reasons reasons={out.reasons} base={out.base} score={out.score} />}
          <p className="hint">მხოლოდ ქულა და წესები. ლიმიტები ზემოდან ემატება.</p>
        </div>
        </div>
      </More>
    </Card>
  );
}

const signed = (v: number) => (v > 0 ? `+${v}` : `${v}`);
const range = (values: number[]) => `${signed(Math.min(...values))} … ${signed(Math.max(...values))}`;

const newId = () => `r${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`;

function Num({ value, onChange, min, max, step = 0.01, label }: {
  value: number; onChange: (v: number) => void; min: number; max: number; step?: number; label: string;
}) {
  return (
    <input type="number" className="mini" aria-label={label} value={value} min={min} max={max} step={step}
           onChange={(e) => { const v = Number(e.target.value); if (!Number.isNaN(v)) onChange(v); }} />
  );
}

function ConditionRow({ c, view, change, remove }: {
  c: Condition; view: PolicyView; change: (c: Condition) => void; remove?: () => void;
}) {
  const field = view.fields[c.field];
  const pick = (name: string) => {
    const next = view.fields[name];
    const value = next.kind === "number" ? 100 : next.kind === "bool" ? true : next.kind === "choice" ? next.choices[0] : "";
    change({ field: name, op: next.operators[0], value });
  };
  return (
    <div className="condition">
      <select value={c.field} onChange={(e) => pick(e.target.value)} aria-label="field">
        {Object.entries(view.fields).map(([id, f]) => <option key={id} value={id}>{f.label}</option>)}
      </select>
      <select value={c.op} onChange={(e) => change({ ...c, op: e.target.value })} aria-label="operator">
        {field.operators.map((o) => <option key={o} value={o}>{OPERATOR_KA[o]}</option>)}
      </select>
      {field.kind === "choice" || field.kind === "bool" ? (
        <select value={String(c.value)} aria-label="value"
                onChange={(e) => change({ ...c, value: field.kind === "bool" ? e.target.value === "true" : e.target.value })}>
          {(field.kind === "bool" ? ["true", "false"] : field.choices).map((x) => (
            <option key={x} value={x}>{x === "true" ? "დიახ" : x === "false" ? "არა" : CHOICE_KA[x] ?? x}</option>
          ))}
        </select>
      ) : (
        <input aria-label="value" type={field.kind === "number" ? "number" : "text"} value={String(c.value)}
               onChange={(e) => change({ ...c, value: field.kind === "number" ? Number(e.target.value) : e.target.value })} />
      )}
      {remove && <button className="quiet" aria-label="remove condition" onClick={remove}><X size={16} aria-hidden /></button>}
    </div>
  );
}

function RuleCard({ rule, view, change, remove, hits }: {
  rule: Rule; view: PolicyView; change: (r: Rule) => void; remove: () => void; hits?: number;
}) {
  const set = (patch: Partial<Rule>) => change({ ...rule, ...patch });
  return (
    <div className={`rule ${rule.enabled ? "" : "off"} ${rule.action}`}>
      <div className="rule-head">
        <label className="check"><input type="checkbox" checked={rule.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> ჩართული</label>
        <input value={rule.name} aria-label="rule name" maxLength={100} onChange={(e) => set({ name: e.target.value })} />
        <button className="quiet" onClick={remove}>წაშლა</button>
      </div>
      <div className="if"><b>თუ</b>
        {rule.conditions.length > 1 && (
          <select value={rule.match ?? "all"} aria-label="match" onChange={(e) => set({ match: e.target.value as Rule["match"] })}>
            <option value="all">ყველა პირობა სრულდება</option><option value="any">რომელიმე პირობა სრულდება</option>
          </select>
        )}
      </div>
      {rule.conditions.map((c, i) => (
        <ConditionRow key={i} c={c} view={view}
                      change={(next) => set({ conditions: rule.conditions.map((x, j) => (j === i ? next : x)) })}
                      remove={rule.conditions.length > 1 ? () => set({ conditions: rule.conditions.filter((_, j) => j !== i) }) : undefined} />
      ))}
      {rule.conditions.length < 5 && (
        <button className="quiet" onClick={() => set({ conditions: [...rule.conditions, { field: "total_gel", op: ">", value: 100 }] })}>+ პირობა</button>
      )}
      {hits !== undefined && <p className="hint">წარსულში ეს წესი {hits} შესყიდვას შეეხებოდა.</p>}
      <div className="then">
        <b>მაშინ</b>
        <select value={rule.action} aria-label="action" onChange={(e) => set({ action: e.target.value as Rule["action"], impact: e.target.value === "score" ? -0.1 : 0 })}>
          {Object.entries(ACTIONS).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
        {rule.action === "score" && <Num label="impact" value={rule.impact} min={view.ranges.rule[0]} max={view.ranges.rule[1]} onChange={(impact) => set({ impact })} />}
      </div>
    </div>
  );
}

/** One part of Advanced: closed, with its state on one line and a mark when it is not the default. */
function Sub({ title, summary, changed, children }: { title: string; summary: string; changed: boolean; children: ReactNode }) {
  return (
    <details className="card sub" data-testid="sub">
      <summary><b>{title}</b><small>{summary}{changed && <em> • შეცვლილი</em>}</small></summary>
      <div className="sub-body">{children}</div>
    </details>
  );
}

type Fields = [string, string, number][];
/** One signal: what it is, the setting with its points, and the setting with its cap, if it has one. */
type Penalty = [string, string, string, string?];
const MERCHANT_CUTS: Fields = [["trusted_from", "სანდო ≥", 100], ["standard_from", "სტანდარტული ≥", 99]];
const CUSTOMER_CUTS: Fields = [["start", "საწყისი ქულა", 100], ...MERCHANT_CUTS];
const MERCHANT_PENALTIES: Penalty[] = [
  ["საწყისი: რეესტრში სანდო", "", "start_trusted"], ["საწყისი: რეესტრში სტანდარტული", "", "start_standard"], ["საწყისი: რეესტრში დაბალი", "", "start_low"],
  ["ცუდად მოსული შეკვეთა", "−", "bad_delivery", "bad_delivery_max"], ["გამართული მიწოდებები", "+", "reliable_bonus"], ["დაბრუნება", "−", "refund", "refund_max"],
  ["შეკვეთა ვერ მიიღო", "−", "failed_order", "failed_order_max"], ["ინსტრუქცია აღწერაში", "−", "injection", "injection_max"],
  ["ხელოვნური აჩქარება", "−", "pressure", "pressure_max"], ["უჩვეულო ფასი", "−", "price_anomaly", "price_anomaly_max"],
];
const CUSTOMER_PENALTIES: Penalty[] = [
  ["გამართულად მოსული შესყიდვა", "+", "good_purchase", "good_purchase_max"], ["დაბრუნება", "−", "refund", "refund_max"],
  ["ბანკის უარი (უარი და PIN ერთად მაქს.)", "−", "declined", "declined_max"], ["არასწორი PIN", "−", "wrong_pin"],
  ["შემოთავაზება უარყო", "−", "rejected", "rejected_max"], ["რამდენი დღე ითვლება", "", "window_days"],
];
const DAYS: Record<string, number> = { window_days: 365 };

function ScoreCard({ title, cuts, penalties, value, initial, summary, help, onChange }: {
  title: string; cuts: Fields; penalties: Penalty[]; value: Record<string, number>; initial: Record<string, number>; summary: string; help: string;
  onChange: (v: Record<string, number>) => void;
}) {
  const prefix = title === "Merchant score" ? "merchant_score" : "customer_score";
  const field = (key: string, max: number) => (
    <Num label={`${prefix}.${key}`} step={1} min={0} max={max} value={value[key]} onChange={(v) => onChange({ ...value, [key]: Math.round(v) })} />
  );
  const edited = (keys: string[]) => keys.some((k) => value[k] !== initial[k]);
  const inner = penalties.flatMap((p) => [p[2], p[3]]).filter(Boolean) as string[];
  return (
    <Sub title={title} summary={summary} changed={JSON.stringify(value) !== JSON.stringify(initial)}>
      <p className="hint">{help}</p>
      <div className="score-fields">
        {cuts.map(([key, label, max]) => <label key={key}><span>{label}{edited([key]) && <em title={`საწყისი: ${initial[key]}`}> •</em>}</span>{field(key, max)}</label>)}
      </div>
      <details className="penalties">
        <summary>ჯარიმები და ბონუსები{edited(inner) && <em> • შეცვლილი</em>}</summary>
        <table>
          <thead><tr><th>რა</th><th>ქულა</th><th>მაქს.</th></tr></thead>
          <tbody>{penalties.map(([label, sign, key, cap]) => (
            <tr key={key}><td>{label}</td><td><span className="sign">{sign}</span>{field(key, DAYS[key] ?? 100)}</td>
              <td>{cap ? <><span className="sign">{sign}</span>{field(cap, 100)}</> : "—"}</td></tr>
          ))}</tbody>
        </table>
      </details>
    </Sub>
  );
}

function RailsCard({ rails, initial, labels, onChange }: {
  rails: Policy["rails"]; initial: Policy["rails"]; labels: Record<string, string>; onChange: (v: Policy["rails"]) => void;
}) {
  const set = (id: string, patch: object) => onChange({ ...rails, [id]: { ...rails[id], ...patch } });
  const on = Object.values(rails).filter((r) => r.enabled).length;
  const micro = rails.solana_usdc;
  return (
    <Sub title="Payment rails" summary={`ჩართულია ${on} / ${Object.keys(labels).length}`} changed={JSON.stringify(rails) !== JSON.stringify(initial)}>
      <ul className="rail-rows" data-testid="rail-rows">
        {Object.entries(labels).map(([id, label]) => {
          const dollars = id === "solana_usdc";
          return (
            <li key={id}>
              <input type="checkbox" role="switch" aria-label={`rail ${id}`} checked={rails[id].enabled} onChange={(e) => set(id, { enabled: e.target.checked })} />
              <span className="rail-name"><BrandMark brand={dollars ? "solana" : "tbc"} size={16} /> <b>{label}</b>
                {id === "tpay" && <small>საბარათე გადახდების არხი: გამორთვა ბარათსაც აჩერებს</small>}</span>
              {id === "installments" ? <small className="rail-max">განვადებაზე ყოველთვის ჰკითხავს</small> : (
                <label className="rail-max">ავტომატურად მაქს. {dollars ? "$" : "₾"}
                  <input type="number" className="mini" aria-label={`rail ${id} max_auto`} min={0} placeholder="არ არის" value={rails[id].max_auto ?? ""}
                         onChange={(e) => set(id, { max_auto: e.target.value === "" ? null : Math.max(0, Number(e.target.value)) })} /></label>
              )}
            </li>
          );
        })}
      </ul>
      <p className="hint">ცარიელი ველი: რელსს საკუთარი ზღვარი არ აქვს, მოქმედებს ბანკის საერთო. გამორთული რელსით გადახდა უარყოფილია.</p>
      <h3>Machine payments (x402)</h3>
      <p className="hint">აგენტი თავად იხდის API-ს. მხოლოდ სანდო API სერვისზე; ზღვრის გადაჭარბებისას მომხმარებელს ჰკითხავს.</p>
      <div className="bounds">
        {([["max_payment_usd", "ერთი გადახდა მაქს. $", 1], ["per_task_usd", "ერთ დავალებაზე $", 100], ["per_day_usd", "დღეში $", 1000]] as const).map(([key, name, max]) => (
          <label key={key}>{name}<Num label={`micro.${key}`} value={micro[key] ?? 0} min={0} max={max} onChange={(v) => set("solana_usdc", { [key]: v })} /></label>
        ))}
      </div>
    </Sub>
  );
}

interface Simulation {
  current: Record<string, number>; proposed: Record<string, number>; total: number; rule_hits: Record<string, number>;
  changed: { id: string; merchant: string; items: { brand: string; model: string }[]; from: "AUTO" | "ASK" | "BLOCK"; to: "AUTO" | "ASK" | "BLOCK" }[];
}

export default function PolicyEditor() {
  const [view, setView] = useState<PolicyView | null>(null);
  const [draft, setDraft] = useState<Policy | null>(null);
  const [pin, setPin] = useState("");
  const [sim, setSim] = useState<Simulation | null>(null);
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  const load = async () => {
    const next = await me.get<PolicyView>("/api/operator/policy");
    setView(next);
    setDraft(next.policy);
  };
  useEffect(() => { run("load", load); }, []);
  if (!view || !draft) return <p className="empty">{error || "იტვირთება…"}</p>;

  const changed = JSON.stringify(draft) !== JSON.stringify(view.policy);
  const set = (patch: Partial<Policy>) => { setDraft({ ...draft, ...patch }); setSim(null); setNote(""); };
  const weight = (group: string, key: string, v: number) =>
    set({ weights: { ...draft.weights, [group]: { ...draft.weights[group], [key]: v } } });
  const threshold = (stakes: string, index: 0 | 1, v: number) => {
    const next = [...draft.thresholds[stakes]] as [number, number];
    next[index] = v;
    set({ thresholds: { ...draft.thresholds, [stakes]: next } });
  };
  const addRule = (template: Omit<Rule, "id" | "match">) => set({ rules: [...draft.rules, { ...structuredClone(template), id: newId(), match: "all" }] });

  return (
    <>
      <p className="lead">ბანკი აწესებს წესებს, Mandato AI მათ ყოველ გადახდაზე იყენებს. ვრცელდება ყველა მომხმარებელზე. მომხმარებელს შეუძლია მხოლოდ გაამკაცროს.</p>
      <Card title="ზღვრები მომხმარებლებისთვის">
        <div className="bounds">
          {([["max_per_purchase", "ერთი შესყიდვის მაქსიმუმი ₾"], ["max_monthly", "თვის მაქსიმუმი ₾"], ["max_auto_amount", "ამ თანხამდე შეიძლება ავტომატური გადახდა ₾"]] as const).map(([key, name]) => (
            <label key={key}>{name}
              <Num label={`bounds.${key}`} value={draft.bounds[key]} min={0} max={1000000} step={50} onChange={(v) => set({ bounds: { ...draft.bounds, [key]: v } })} />
            </label>
          ))}
        </div>
              </Card>

      <Card title="სიმკაცრე">
        <div className="modes presets">
          {PRESETS.map((p) => {
            const on = draft.cold_start_purchases === p.cold && Object.entries(p.thresholds).every(([k, v]) => draft.thresholds[k][0] === v[0] && draft.thresholds[k][1] === v[1]);
            return (
              <button key={p.name} className={on ? "on" : ""} aria-pressed={on} onClick={() => set({ thresholds: structuredClone(p.thresholds), cold_start_purchases: p.cold })}>
                <b className="ic"><p.icon size={16} aria-hidden />{p.name}</b><span>{p.help}</span>
              </button>
            );
          })}
        </div>
        <Slider />
      </Card>

      <TryIt draft={draft} />

      <More title="Advanced" className="advanced">
      <p className="summary-text">ყოველ შესყიდვას Mandato AI აძლევს Trust score-ს 0-დან 1-მდე: ეს არის ალბათობა, რომ მომხმარებელს სწორედ ეს უნდოდა.
        მაღალზე იხდის თავად, საშუალოზე თანხას აკავებს და მომხმარებელს ეკითხება, დაბალზე ბლოკავს. უსაფრთხოების წესები ყოველთვის რჩება.</p>

      <Sub title="როგორ ითვლება ქულა" summary={`საწყისი ${draft.base.toFixed(2)} + ${Object.keys(view.labels).length} ნიშანი`}
           changed={draft.base !== view.defaults.base}>
        <p className="formula">
          <span>საწყისი <b>{draft.base.toFixed(2)}</b></span> +
          {Object.entries(view.labels).map(([id, l]) => <span key={id}>{l.title}</span>)}
          = <b>Trust score 0-დან 1-მდე</b> → <Badge decision="AUTO" code /> <Badge decision="ASK" code /> <Badge decision="BLOCK" code />
        </p>
        <label className="inline">საწყისი ქულა <Num label="base" value={draft.base} min={0} max={1} onChange={(base) => set({ base })} /></label>
      </Sub>

      <ScoreCard title="Merchant score" cuts={MERCHANT_CUTS} penalties={MERCHANT_PENALTIES} value={draft.merchant_score} initial={view.defaults.merchant_score}
                 summary={`სანდო ≥ ${draft.merchant_score.trusted_from} · სტანდარტული ≥ ${draft.merchant_score.standard_from} · საწყისი ${draft.merchant_score.start_trusted} / ${draft.merchant_score.start_standard} / ${draft.merchant_score.start_low}`}
                 help="მაღაზიის ქულა 0–100: საწყისი რეესტრიდან, ჯარიმები ბოლო 90 დღის ფაქტებიდან."
                 onChange={(merchant_score) => set({ merchant_score })} />

      <ScoreCard title="Customer score" cuts={CUSTOMER_CUTS} penalties={CUSTOMER_PENALTIES} value={draft.customer_score} initial={view.defaults.customer_score}
                 summary={`საწყისი ${draft.customer_score.start} · სანდო ≥ ${draft.customer_score.trusted_from} · სტანდარტული ≥ ${draft.customer_score.standard_from} · ${draft.customer_score.window_days} დღე`}
                 help={`მომხმარებლის ქულა 0–100, მხოლოდ იმის მიხედვით, რაც თავად მომხმარებელმა გააკეთა. აგენტზე თავდასხმა მაღაზიას აკლებს Merchant score-ს, მომხმარებელს არა. ${draft.cold_start_purchases} შესყიდვამდე tier არის „ახალი“. რამდენს ცვლის Trust score-ს, წონებშია.`}
                 onChange={(customer_score) => set({ customer_score })} />

      <RailsCard rails={draft.rails} initial={view.defaults.rails} labels={view.rails} onChange={(rails) => set({ rails })} />

      <Sub title="წონები" summary="რომელი ნიშანი რამდენით ცვლის Trust score-ს"
           changed={JSON.stringify(draft.weights) !== JSON.stringify(view.defaults.weights)}>
      <div className="weights">
        {Object.entries(view.labels).map(([group, meta]) => (
          <details key={group} className="card weight-group">
            <summary><b>{meta.title}</b>
              <small>{Object.keys(meta.options).some((k) => draft.weights[group][k] !== view.defaults.weights[group][k]) ? "• შეცვლილი" : range(Object.keys(meta.options).map((k) => draft.weights[group][k]))}</small></summary>
            {meta.help && <p className="hint">{meta.help}</p>}
            {Object.entries(meta.options).map(([key, label]) => {
              const value = draft.weights[group][key];
              const edited = value !== view.defaults.weights[group][key];
              const width = Math.min(Math.abs(value) / 0.4, 1) * 50;
              return (
                <div className="weight" key={key}>
                  <span>{label}{edited && <em title={`საწყისი: ${view.defaults.weights[group][key]}`}> • შეცვლილი</em>}</span>
                  <span className="bar" aria-hidden>
                    <i className={value > 0 ? "up" : "down"} style={{ width: `${width}%`, left: value > 0 ? "50%" : `${50 - width}%` }} />
                  </span>
                  <Num label={`${group}.${key}`} value={value} min={view.ranges.weight[0]} max={view.ranges.weight[1]} onChange={(v) => weight(group, key, v)} />
                </div>
              );
            })}
          </details>
        ))}
      </div>
      </Sub>

      <Sub title="ზღვრები: რა ქულაზე რა ხდება" summary={Object.entries(STAKES).map(([id, name]) => `${name} ${draft.thresholds[id][0]} / ${draft.thresholds[id][1]}`).join(" · ")}
           changed={["thresholds", "low_stakes_max_gel", "high_stakes_min_gel", "margin_share", "cold_start_purchases", "ask_when_only_doubt"]
             .some((k) => JSON.stringify(draft[k as keyof Policy]) !== JSON.stringify(view.defaults[k as keyof Policy]))}>
          <table>
            <thead><tr><th>რისკი</th><th>ავტომატურად ≥</th><th>კითხვა ≥</th><th>ზოლი (0 → 1)</th></tr></thead>
            <tbody>{Object.entries(STAKES).map(([id, name]) => {
              const [auto, ask] = draft.thresholds[id];
              return (
                <tr key={id}>
                  <td>{name}</td>
                  <td><Num label={`${id} auto`} value={auto} min={0.6} max={1} onChange={(v) => threshold(id, 0, v)} /></td>
                  <td><Num label={`${id} ask`} value={ask} min={0.2} max={0.95} onChange={(v) => threshold(id, 1, v)} /></td>
                  <td className="band" aria-hidden><span><i className="BLOCK" style={{ width: `${ask * 100}%` }} /><i className="ASK" style={{ width: `${Math.max(auto - ask, 0) * 100}%` }} /><i className="AUTO" style={{ width: `${Math.max(1 - auto, 0) * 100}%` }} /></span></td>
                </tr>
              );
            })}</tbody>
          </table>
          <div className="editor">
            <label>მცირე რისკი: მდე ₾<Num label="low max" step={1} value={draft.low_stakes_max_gel} min={0} max={10000} onChange={(v) => set({ low_stakes_max_gel: v })} /></label>
            <label>მაღალი რისკი: ზემოთ ₾<Num label="high min" step={1} value={draft.high_stakes_min_gel} min={0} max={100000} onChange={(v) => set({ high_stakes_min_gel: v })} /></label>
            <label>„ლიმიტთან ახლოს“ (ბიუჯეტის წილი)<Num label="margin share" value={draft.margin_share} min={0.5} max={1} onChange={(v) => set({ margin_share: v })} /></label>
            <label>პირველი რამდენი შესყიდვა მკითხოს<Num label="cold start" step={1} value={draft.cold_start_purchases} min={0} max={20} onChange={(v) => set({ cold_start_purchases: Math.round(v) })} /></label>
            <label className="check wide-row"><input type="checkbox" checked={draft.ask_when_only_doubt} onChange={(e) => set({ ask_when_only_doubt: e.target.checked })} />
              მხოლოდ ეჭვის დროს მკითხოს და არ დაბლოკოს (საფრთხის ნიშნის გარეშე)</label>
          </div>
          <p className="hint">მაღალი რისკია ასევე ნებისმიერი დაუბრუნებადი ნივთი.</p>
      </Sub>

      <Sub title="ჩემი წესები" summary={draft.rules.length ? `${draft.rules.length} წესი` : "საკუთარი წესი არ არის"} changed={draft.rules.length > 0}>
          {draft.rules.map((rule, i) => (
            <RuleCard key={rule.id} rule={rule} view={view} hits={sim?.rule_hits[rule.id]}
                      change={(next) => set({ rules: draft.rules.map((x, j) => (j === i ? next : x)) })}
                      remove={() => set({ rules: draft.rules.filter((_, j) => j !== i) })} />
          ))}
          {!draft.rules.length && <p className="empty">საკუთარი წესი ჯერ არ გაქვთ. აირჩიეთ ნიმუში ან შექმენით ახალი.</p>}
          <div className="chips">
            {TEMPLATES.map((t) => <button key={t.name} onClick={() => addRule(t)}>+ {t.name}</button>)}
          </div>
          <button onClick={() => addRule({ name: "ახალი წესი", enabled: true, action: "ask", impact: 0, conditions: [{ field: "total_gel", op: ">", value: 100 }] })}>+ ცარიელი წესი</button>
      </Sub>
      </More>

      <More title="რასაც ვერ შეცვლით">
        <div className="columns">
          <div><h3>მკაცრი ლიმიტები — დარღვევა ყოველთვის ბლოკავს აგენტს</h3><ul>{view.fixed.hard_limits.map((x) => <li key={x} className="ic"><Lock size={14} aria-hidden />{x}</li>)}</ul></div>
          <div><h3>დამცავი კარიბჭეები</h3><ul>{view.fixed.gates.map((x) => <li key={x} className="ic"><Lock size={14} aria-hidden />{x}</li>)}</ul></div>
        </div>
      </More>

      {sim && (
        <Card title={`რა შეიცვლებოდა (${sim.total} წარსული გადაწყვეტილება)`}>
          <table><thead><tr><th /><th>ავტომატურად</th><th>კითხვა</th><th>დაბლოკილი</th></tr></thead><tbody>
            <tr><td>ახლა</td><td>{sim.current.AUTO}</td><td>{sim.current.ASK}</td><td>{sim.current.BLOCK}</td></tr>
            <tr><td><b>ახალი წესებით</b></td><td><b>{sim.proposed.AUTO}</b></td><td><b>{sim.proposed.ASK}</b></td><td><b>{sim.proposed.BLOCK}</b></td></tr>
          </tbody></table>
          {sim.changed.map((c) => (
            <p key={c.id} className="changed">{c.items.map((i) => productName(i.brand, i.model)).join(", ")} · {c.merchant}: <Badge decision={c.from} code /> → <Badge decision={c.to} code /></p>
          ))}
          {!sim.total && <p className="hint">ჯერ შეფასებული შესყიდვა არ არის. გაუშვით აგენტი და მერე შეამოწმეთ.</p>}
        </Card>
      )}

      <div className={`savebar ${changed ? "" : "idle"}`}>
        <span>{changed ? "● შეუნახავი ცვლილებები" : "ცვლილება არ არის"}{note && <b> {note}</b>}</span>
        <button disabled={!!busy} onClick={() => run("sim", async () => setSim(await me.post<Simulation>("/api/operator/policy/simulate", { policy: draft })))}>რა შეიცვლება?</button>
        <input type="password" inputMode="numeric" placeholder="ოპერატორის კოდი" aria-label="policy pin" value={pin} onChange={(e) => setPin(e.target.value)} />
        <button className="primary" disabled={!changed || !pin || !!busy} onClick={() => run("save", async () => {
          await me.put("/api/operator/policy", { pin, policy: draft });
          setPin(""); setSim(null); await load(); setNote("შენახულია");
        })}>შენახვა</button>
        <button className="quiet" disabled={!pin || !!busy} onClick={() => run("reset", async () => {
          await me.post("/api/operator/policy/reset", { pin });
          setPin(""); setSim(null); await load(); setNote("საწყისი წესები დაბრუნდა");
        })}>საწყისზე დაბრუნება</button>
        <ErrorLine text={error} />
      </div>
    </>
  );
}
