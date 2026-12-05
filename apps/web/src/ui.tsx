import { Check, CircleHelp, X, type LucideIcon } from "lucide-react";
import { type ReactNode, useEffect, useState, createContext, useContext } from "react";
import { verdictText } from "./verdict";
export { verdictText };
import { login, token, useAction } from "./api";
import type { Decision, Proposal, Reason, Role } from "./types";

export const SHOPS: Record<string, string> = {
  techshop: "ტექნოლაინი", gadgethub: "გაჯეტ ჰაბი", zoomstore: "ბაზარი 24", bookhouse: "წიგნის სახლი",
  homeplus: "სახლი პლუს", sportline: "სპორტ ხაზი", kidsworld: "ბავშვების სამყარო", globalbox: "გლობალ ბოქსი",
  digishelf: "ციფრული თარო", appkeys: "აპ-გასაღები", priceradar: "ფასების რადარი", cryptodeals: "კრიპტო დილსი",
};
export const arrives = (days: number | null | undefined) => (days === 0 ? "მყისიერი ჩამოტვირთვა" : `${days} დღე`);
export const USDC_SHOPS = ["digishelf", "appkeys", "priceradar", "cryptodeals"];
/** Whether anything this task allows can be paid in USDC. Where nothing can, the wallet is never offered. */
export const takesUsdc = (c: { categories: string[]; allowed_merchants: string[] }) =>
  c.categories.includes("digital") && c.allowed_merchants.some((m) => USDC_SHOPS.includes(m));
export const cardName = (c: { label: string; mask: string; kind: string }) => (c.kind === "wallet" ? c.label : `${c.label} •••• ${c.mask.slice(-4)}`);
export const SYMBOL: Record<string, string> = { USD: "$", EUR: "€", GEL: "₾" };
export const foreign = (amount: number, currency: string) => `${SYMBOL[currency] ?? ""}${amount.toFixed(2)}`;
export const CATEGORY_KA: Record<string, string> = {
  electronics: "ელექტრონიკა", accessories: "აქსესუარები", home: "სახლი", books: "წიგნები", toys: "სათამაშოები",
  beauty: "სილამაზე", grocery: "სურსათი", gift_cards: "სასაჩუქრე ბარათები", sports: "სპორტი",
  clothing: "ტანსაცმელი", stationery: "საკანცელარიო", pets: "შინაური ცხოველები", baby: "ბავშვის ნივთები", digital: "ციფრული",
};
export const TYPE_KA: Record<string, string> = {
  headphones: "ყურსასმენი", speaker: "დინამიკი", smartwatch: "სმარტ საათი", fitness_band: "ფიტნეს სამაჯური",
  e_reader: "ე-რიდერი", tablet: "პლანშეტი", smartphone: "სმარტფონი", camera: "კამერა",
  powerbank: "პაუერბანკი", charger: "დამტენი", phone_case: "ქეისი", cable: "კაბელი", backpack: "ზურგჩანთა",
  mouse: "მაუსი", keyboard: "კლავიატურა", kettle: "ჩაიდანი", coffee_maker: "ყავის აპარატი",
  desk_lamp: "მაგიდის ნათურა", blender: "ბლენდერი", book: "წიგნი", board_game: "სამაგიდო თამაში",
  construction_set: "კონსტრუქტორი", perfume: "სუნამო", hair_dryer: "ფენი", gift_card: "სასაჩუქრე ბარათი",
  coffee_beans: "ყავის მარცვალი", game_console: "სათამაშო კონსოლი", wrist_watch: "მაჯის საათი", wallet: "საფულე",
  sunglasses: "მზის სათვალე", vacuum_cleaner: "მტვერსასრუტი", air_fryer: "აეროგრილი",
  rc_car: "რადიომართვადი მანქანა", drone: "დრონი", toy_plane: "სათამაშო თვითმფრინავი", puzzle: "ფაზლი", plush_toy: "რბილი სათამაშო",
  electric_shaver: "საპარსი", cosmetics_set: "კოსმეტიკის ნაკრები", ball: "ბურთი", yoga_mat: "იოგას ხალიჩა",
  water_bottle: "წყლის ბოთლი", dumbbells: "ჰანტელები", chocolate_box: "შოკოლადის ნაკრები", tea: "ჩაი",
  laptop: "ლეპტოპი", monitor: "მონიტორი", router: "როუტერი", external_drive: "გარე მყარი დისკი",
  microphone: "მიკროფონი", webcam: "ვებკამერა", umbrella: "ქოლგა", iron: "უთო", microwave: "მიკროტალღური",
  cookware: "ქვაბები და ტაფები", bedding: "თეთრეული", towels: "პირსახოცები", doll: "თოჯინა",
  electric_toothbrush: "კბილის ჯაგრისი", bicycle: "ველოსიპედი", scooter: "სამოკატი", tent: "კარავი",
  racket: "ჩოგანი", sneakers: "ფეხსაცმელი", t_shirt: "მაისური", hoodie: "ჰუდი", jacket: "ქურთუკი",
  socks: "წინდები", notebook: "ბლოკნოტი", pen: "კალამი", art_set: "სახატავი ნაკრები",
  pet_food: "ცხოველის საკვები", pet_accessory: "ცხოველის აქსესუარი", stroller: "ეტლი",
  car_seat: "ავტოსავარძელი", baby_care: "ჩვილის მოვლა",
  ebook: "ციფრული წიგნი", audiobook: "აუდიოწიგნი", software: "პროგრამის ლიცენზია", game_code: "თამაშის კოდი", api_call: "ფასების შედარება",
};
export const TIER_KA: Record<string, string> = { trusted: "სანდო", standard: "სტანდარტული", low: "დაბალი", block: "დაბლოკილი" };
export const tierName = (value: string) => TIER_KA[value] ?? value;
export const Trust = ({ value }: { value: string | null }) => (value ? <span className={`trust ${value}`}>{tierName(value)}</span> : null);

/** True on the console's pages: it speaks about the customer, never to them. */
export const Console = createContext(false);

const LAYER_CONSOLE: Record<string, string> = { user_limit: "მომხმარებლის ლიმიტი", user_approval: "მომხმარებლის დასტური" };

export const LAYER_KA: Record<string, string> = {
  bank_policy: "ბანკის წესი", user_limit: "თქვენი ლიმიტი", merchant_reputation: "Merchant score",
  firewall: "Firewall", intent: "განზრახვა", user_approval: "თქვენი დასტური",
};

/** Reasons grouped by the layer they came from; the layer that decided comes first. */
export function Layers({ p }: { p: Proposal }) {
  const console_ = useContext(Console);
  const order = [p.decided_by, ...Object.keys(LAYER_KA).filter((x) => x !== p.decided_by)];
  const groups = order.map((layer) => [layer, p.reasons.filter((r) => r.layer === layer)] as const)
    .filter(([layer, list]) => LAYER_KA[layer] && (list.length || layer === p.decided_by));
  return (
    <ul className="layer-list" data-testid="layers">
      {groups.map(([layer, list]) => (
        <li key={layer} className={layer === p.decided_by ? "decisive" : ""}>
          <span className="chip">{(console_ && LAYER_CONSOLE[layer]) || LAYER_KA[layer]}</span>
          <span>{[...new Set(list.map((r) => r.text_ka || r.code))].join(" · ") || (layer === "user_approval" ? "თქვენ დაადასტურეთ" : "ქულა შედარდა ბანკის ზღვრებს")}</span>
        </li>
      ))}
    </ul>
  );
}

const HEAD: Record<Decision, string> = { AUTO: "გადაიხადა", ASK: "გკითხავთ", BLOCK: "დაბლოკა" };

/** Block one of every decision card: the outcome in words, why, what happened to the money, who decided.
 *  "calm" is a question with nothing doubtful in it: the person asked to be shown first. */
export function VerdictHead({ tone, word, sentence, money, layer }: {
  tone: Decision | "calm"; word?: string; sentence: string; money?: ReactNode; layer?: string;
}) {
  const said = layer ? LAYER_KA[layer] : undefined;
  const chip = said && !sentence.includes(said) ? said : undefined;  // the headline already says it
  return (
    <header className={`verdict-head ${tone}`} data-testid="verdict">
      <p><b>{word ?? (tone === "calm" ? "ვიპოვე. ვიყიდო?" : HEAD[tone])}{sentence ? ":" : ""}</b> {sentence}</p>
      {(money || chip) && <p className="under">{chip && <span className="chip">{chip}</span>}{money && <span>{money}</span>}</p>}
    </header>
  );
}

/** The score against the bank's line, then the reasons grouped by layer. Lives inside "რატომ?". */
export function Explain({ p }: { p: Proposal }) {
  const auto = p.thresholds?.auto;
  return (
    <>
      {p.score != null && <p className="versus">ქულა {p.score.toFixed(2)}{auto != null && ` · ავტომატური ზღვარი ${auto.toFixed(2)}, ბანკის პოლიტიკა`}</p>}
      <Layers p={p} />
    </>
  );
}

/** The one collapsed section of a card or screen. */
export function More({ title = "დეტალები", children, className = "", open }: { title?: ReactNode; children: ReactNode; className?: string; open?: boolean }) {
  return (
    <details className={`more ${className}`} open={open}>
      <summary>{title}</summary>
      <div className="more-body">{children}</div>
    </details>
  );
}

export const gel = (value: number) => `${value.toLocaleString("en", { maximumFractionDigits: 2 })} ₾`;

const DECISION: Record<Decision, [LucideIcon, string]> = {
  AUTO: [Check, "გადაიხადა"],
  ASK: [CircleHelp, "გკითხათ"],
  BLOCK: [X, "დაბლოკა"],
};

export const STATUS_KA: Record<string, string> = {
  CAPTURED: "გადახდილი", AWAITING_APPROVAL: "ელოდება თქვენს პასუხს", BLOCKED: "დაბლოკილია",
  REJECTED: "უარყავით", EXPIRED: "ვადა გაუვიდა", DECLINED: "ბანკმა უარი თქვა", CANCELLED: "გაუქმდა",
  MERCHANT_FAILED: "მაღაზიამ ვერ მიიღო", UNKNOWN: "მოწმდება ბანკთან", PROCESSING: "მუშავდება",
  RELEASE_PENDING: "თანხის განთავისუფლება მიმდინარეობს", REFUNDED: "დაბრუნებული",
  PARTIALLY_REFUNDED: "ნაწილობრივ დაბრუნებული", REFUND_REQUESTED: "დაბრუნება მოთხოვნილია",
  FAILED: "შეცდომა", draft: "მონახაზი", pending_signature: "ელოდება ბანკში დადასტურებას",
  active: "აქტიური", revoked: "გაუქმებული", frozen: "გაყინული", rejected: "უარყოფილი",
};

export const STATUS_KA_BANK: Record<string, string> = {
  ...STATUS_KA, AWAITING_APPROVAL: "ელოდება მომხმარებლის პასუხს", REJECTED: "მომხმარებელმა უარყო",
};

export const Verdict = ({ decision, status, who, approved }: { decision: Decision; status: string; who?: string | null; approved?: boolean }) =>
  <span className={`badge ${decision} worded`} data-testid="console-verdict">{verdictText(decision, status, who, approved)}</span>;

/** The three verdict words. The bank may also see the code, small and grey; a customer never does. */
export function Badge({ decision, code = false }: { decision: Decision; code?: boolean }) {
  const console_ = useContext(Console);
  const [Icon, said] = DECISION[decision];
  const label = console_ && decision === "ASK" ? "ჰკითხა" : said;
  return <span className={`badge ${decision}`}><Icon size={13} aria-hidden /> {label}{code && <small className="code">{decision}</small>}</span>;
}

export const Status = ({ value }: { value: string }) => <span className={`status s-${value}`}>{STATUS_KA[value] ?? value}</span>;

/** Where an order stands, in the same four words everywhere: paid, on its way, arrived, returned. */
export function orderStage(p: Pick<Proposal, "status" | "delivery">): string {
  if (p.status !== "CAPTURED") return STATUS_KA[p.status] ?? p.status;
  if (p.delivery?.outcome === "delivered_ok" || p.delivery?.status === "delivered") return "ჩაბარებული";
  return p.delivery?.status === "shipped" || p.delivery?.status === "lost" ? "გზაშია" : "გადახდილი";
}

export const Stage = ({ p }: { p: Pick<Proposal, "status" | "delivery"> }) => <span className={`status s-${p.status}`}>{orderStage(p)}</span>;

export const ErrorLine = ({ text }: { text: string }) => (text ? <p className="error" role="alert">{text}</p> : null);

export function Card({ title, extra, children, className = "" }: {
  title?: ReactNode; extra?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || extra) && <header><h2>{title}</h2><div>{extra}</div></header>}
      {children}
    </section>
  );
}

const isRule = (r: Reason) =>
  r.impact <= -1 || (r.impact === 0 && r.code !== "CUSTOMER_SCORE") || r.code.startsWith("GATE_") || ["COLD_START", "ATTENTION_BUDGET_EXHAUSTED", "USER_REQUEST"].includes(r.code);

/** Reason list with a small diverging bar: right of the midline helps, left hurts.
 *  With `base` and `score` it reads as the whole sum: start, each weight, result. */
export function Reasons({ reasons, codes = false, base, score, atDecision = false }: {
  reasons: Reason[]; codes?: boolean; base?: number | null; score?: number | null; atDecision?: boolean;
}) {
  const scale = 0.4;
  const sum = (base ?? 0) + reasons.filter((r) => !isRule(r)).reduce((total, r) => total + r.impact, 0);
  const showSum = base != null && score != null;
  return (
    <ul className="reasons">
      {showSum && <li className="total"><span>საწყისი ქულა</span><span /><span className="num">{base!.toFixed(2)}</span></li>}
      {reasons.map((r, i) => {
        const gate = isRule(r);
        const width = Math.min(Math.abs(r.impact) / scale, 1) * 50;
        return (
          <li key={`${r.code}${i}`}>
            <span className="why">
              {r.text_ka || r.code}{atDecision && r.code === "CUSTOMER_SCORE" && " (გადაწყვეტილების დროს)"}
              {r.detail && !gate && /%/.test(r.detail) ? ` (${r.detail})` : ""}
              {r.detail?.startsWith("Merchant score") && <small className="score-line">{r.detail}</small>}
              {codes && <code>{r.code}</code>}
            </span>
            {gate ? <span className="gate">წესი</span> : (
              <>
                <span className="bar" aria-hidden>
                  <i className={r.impact > 0 ? "up" : "down"}
                     style={{ width: `${width}%`, left: r.impact > 0 ? "50%" : `${50 - width}%` }} />
                </span>
                <span className="num">{Math.abs(r.impact) < 0.005 ? "0.00" : `${r.impact > 0 ? "+" : "−"}${Math.abs(r.impact).toFixed(2)}`}</span>
              </>
            )}
          </li>
        );
      })}
      {showSum && (
        <li className="total result">
          <span>ჯამი{Math.abs(sum - score!) > 0.001 ? ` (${sum.toFixed(2)}, იზღუდება 0–1 შუალედით)` : ""}</span>
          <span /><span className="num">= {score!.toFixed(2)}</span>
        </li>
      )}
    </ul>
  );
}

/** The product's own name: a "brand" that is just the shop (shown beside it) or a placeholder is left out. */
export const productName = (brand: string, model: string) =>
  (Object.values(SHOPS).includes(brand) || brand === "NoLabel" || brand === "PriceRadar" ? model : `${brand} ${model}`);
export const itemsLine = (p: Proposal) =>
  p.items.map((i) => `${i.quantity > 1 ? `${i.quantity}× ` : ""}${productName(i.brand, i.model)}`).join(", ") || "—";

const GATE: Record<Role, [string, string]> = {
  user: ["მომხმარებლის შესვლა", "კოდი"], bank: ["ბანკის აპი", "PIN"], operator: ["ბანკის ოპერატორი", "ოპერატორის კოდი"],
  merchant: ["მაღაზიის შესვლა", "მაღაზიის კოდი"],
};

function useDemoCode(role: Role) {
  const [code, setCode] = useState("");
  useEffect(() => { fetch("/health").then((r) => r.json()).then((h) => setCode(h.demo_codes?.[role] ?? "")).catch(() => setCode("")); }, [role]);
  return code;
}

export function LoginGate({ role, children }: { role: Role; children: ReactNode }) {
  const [ok, setOk] = useState(!!token(role));
  const [secret, setSecret] = useState("");
  const { busy, error, run } = useAction();
  const hint = useDemoCode(role);
  useEffect(() => {
    const sync = () => setOk(!!token(role));
    sync();
    window.addEventListener("mandato-auth", sync);
    return () => window.removeEventListener("mandato-auth", sync);
  }, [role]);
  if (ok) return <>{children}</>;
  const [title, label] = GATE[role];
  return (
    <form className="card login" onSubmit={(e) => { e.preventDefault(); run("login", () => login(role, secret)); }}>
      <h2>{title}</h2>
      <label>{label}
        <input type="password" inputMode="numeric" autoFocus value={secret} data-testid={`${role}-secret`}
               onChange={(e) => setSecret(e.target.value)} />
      </label>
      {hint && <p className="hint">სადემონსტრაციო {role === "bank" ? "PIN" : "კოდი"}: <code>{hint}</code></p>}
      <button className="primary" disabled={!secret || !!busy}>შესვლა</button>
      <ErrorLine text={error} />
    </form>
  );
}
