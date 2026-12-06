import { Play, RotateCw, TriangleAlert } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useAction, usePoll } from "../api";
import type { AgentRun, Found, Mandate, Proposal, TaskRow } from "../types";
import { ErrorLine, More, SHOPS, VerdictHead, foreign, gel, arrives, USDC_SHOPS, productName, tierName } from "../ui";
import { Money } from "./SolanaBits";
import { Pill } from "./TaskList";
import { ProductIcon } from "../icons";
import { startAgent } from "./agent";
import { BuyAnyway, Decide, Declined, OrderActions, PAID, ProductRow, Purchase, Timeline, Why, me } from "./shared";
import Trace from "./Trace";

const SHOWN = 3;
const BEST = 2;
interface Checked { flagged: string[]; trust: Record<string, string>; blocked: string[] }

/** What else the agent saw: the two best alternatives as rows. The page's one "დეტალები" is inside this card,
 *  holding the whole grid and ``rest``; with nothing to list, ``alone`` is shown instead. */
function Options({ run, mandate, refresh, shown, rest, alone, live }: {
  run: AgentRun; mandate: Mandate; refresh: () => void; shown: string; rest: ReactNode; alone: ReactNode; live?: boolean;
}) {
  const [all, setAll] = useState(false);
  const [over, setOver] = useState(false);
  const [checked, setChecked] = useState<Checked>({ flagged: [], trust: {}, blocked: [] });
  const { busy, error, run: act } = useAction();
  const c = mandate.constraints;
  const seen = new Map<string, Found>();
  run.events.forEach((e) => e.items?.forEach((i) => seen.set(`${i.merchant_id}/${i.sku}`, i)));
  const keys = [...seen.keys()].sort().join(",");
  useEffect(() => {
    if (!keys) return;
    me.post<Checked>("/api/listings/check", { items: [...seen.values()].slice(0, 200).map((i) => ({ merchant_id: i.merchant_id, sku: i.sku })) })
      .then(setChecked).catch(() => undefined);
  }, [keys]);
  const usable = [...seen.values()].filter((i) => i.in_stock && c.categories.includes(i.category) && !checked.blocked.includes(i.merchant_id));
  const ofType = usable.filter((i) => c.product_types.includes(i.product_type));
  const products = new Map<string, Found[]>();
  (ofType.length ? ofType : usable).forEach((i) => {
    const name = productName(i.brand, i.model);
    products.set(name, [...(products.get(name) ?? []), i]);
  });
  if (!products.size) return <>{alone}</>;
  const budget = c.budget_minor / 100;
  const flagged = (i: Found) => checked.flagged.includes(`${i.merchant_id}/${i.sku}`);
  const affordable = (offers: Found[]) => offers.some((o) => o.price_gel + o.delivery_fee_gel <= budget);
  // Fit to the request: nothing suspicious, the kinds asked for first, sold by a trusted shop,
  // comparable across shops, then rating and price.
  const low = (i: Found) => checked.trust[i.merchant_id] === "low";
  const rank = (offers: Found[]) => [
    offers.every(flagged) ? 1 : 0, offers.every(low) ? 1 : 0, c.categories.indexOf(offers[0].category),
    offers.some((o) => !flagged(o) && checked.trust[o.merchant_id] === "trusted") ? 0 : 1,
    offers.length > 1 ? 0 : 1, -Math.max(...offers.map((o) => o.rating)), Math.min(...offers.map((o) => o.price_gel)),
  ];
  const sorted = [...products.entries()].sort(([, x], [, y]) => {
    const [a, b] = [rank(x), rank(y)];
    const at = a.findIndex((v, i) => v !== b[i]);
    return at < 0 ? 0 : a[at] - b[at];
  });
  const within = sorted.filter(([, offers]) => affordable(offers));
  const beyond = sorted.length - within.length;
  const list = over ? sorted : within;
  const buy = (i: Found) => act(i.sku, async () => {
    await me.post(`/api/mandates/${mandate.id}/buy`, { merchant_id: i.merchant_id, items: [{ sku: i.sku, quantity: 1 }] });
    refresh();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  const cheapest = (offers: Found[]) => [...offers].filter((o) => !flagged(o)).sort((x, y) => Number(low(x)) - Number(low(y)) || x.price_gel - y.price_gel)[0];
  const best = within.filter(([name]) => name !== shown).map(([name, offers]) => [name, cheapest(offers)] as const).filter(([, o]) => o)
    .sort(([, x], [, y]) => Number(low(x)) - Number(low(y))).slice(0, BEST);
  return (
    <section className="card found">
      <header><h2>სხვა ვარიანტები</h2></header>
      {best.map(([name, i]) => (
        <button key={name} className="alternative" disabled={!!busy || mandate.status !== "active"} onClick={() => buy(i)}>
          <ProductIcon type={i.product_type} size={18} />
          <span><b>{name}</b><small><ShopName id={i.merchant_id} tier={checked.trust[i.merchant_id]} /> · {i.delivery_days === 0 ? arrives(0) : <>{i.delivery_fee_gel ? `+ ${gel(i.delivery_fee_gel)} მიწოდება` : "უფასო მიწოდება"}, {arrives(i.delivery_days)}</>}</small></span>
          {usdcPrice(i) != null ? <Money usdc={usdcPrice(i)!} gelValue={i.price_gel} /> : <strong>{gel(i.price_gel)}</strong>}
        </button>
      ))}
      {!best.length && <p className="empty">ბიუჯეტში სხვა ვარიანტი არ მოიძებნა.</p>}
      <More className="task-details" open={live || undefined}>
        {beyond > 0 && <label className="check"><input type="checkbox" checked={over} onChange={(e) => setOver(e.target.checked)} /> ბიუჯეტზე ძვირებიც ({beyond})</label>}
        <div className="grid">
          {(all ? list : list.slice(0, SHOWN)).map(([name, offers]) => (
            <article key={name} className={`product ${offers.every(flagged) ? "suspicious" : ""}`}>
              <ProductIcon type={offers[0].product_type} size={22} />
              <b>{name}</b>
              <small>რეიტინგი {offers[0].rating}{!affordable(offers) && <em className="over"> · ბიუჯეტზე ძვირია</em>}</small>
              <div className="offers">
                {[...offers].sort((x, y) => Number(flagged(x)) - Number(flagged(y)) || Number(low(x)) - Number(low(y)) || x.price_gel - y.price_gel).map((i) => (
                  <button key={i.merchant_id} disabled={!!busy || mandate.status !== "active" || flagged(i)}
                          title={flagged(i) ? "ამ განცხადებაში აგენტისთვის დაწერილი ტექსტია" : i.delivery_days ? `მიწოდება ${i.delivery_days} დღეში` : arrives(0)}
                          onClick={() => buy(i)}>
                    <span><ShopName id={i.merchant_id} tier={checked.trust[i.merchant_id]} />
                      <small>{flagged(i) ? <em className="warn-chip"><TriangleAlert size={12} aria-hidden /> საეჭვო განცხადება</em> : i.delivery_days === 0 ? arrives(0) : `${i.delivery_fee_gel ? `+ ${gel(i.delivery_fee_gel)} მიწოდება` : "უფასო მიწოდება"} · ${arrives(i.delivery_days)}`}</small></span>
                    {usdcPrice(i) != null ? <Money usdc={usdcPrice(i)!} gelValue={i.price_gel} /> : <b>{gel(i.price_gel)}{i.currency && i.price != null && <small>{foreign(i.price, i.currency)}</small>}</b>}
                  </button>
                ))}
              </div>
            </article>
          ))}
        </div>
        {list.length > SHOWN && <button className="quiet" onClick={() => setAll(!all)}>{all ? "ნაკლების ჩვენება" : `ყველას ჩვენება (${list.length})`}</button>}
        {rest}
      </More>
      <ErrorLine text={error} />
    </section>
  );
}

/** The shop's name with its rating beside it, only where that says something: a warning, or trusted. */
function ShopName({ id, tier }: { id: string; tier?: string }) {
  return (
    <span className="shop-name">
      {SHOPS[id]}
      {tier === "low" && <em className="warn-chip" data-testid="shop-tier"><TriangleAlert size={12} aria-hidden /> დაბალი Merchant score</em>}
      {tier === "trusted" && <span className="trust trusted" data-testid="shop-tier">{tierName(tier)}</span>}
    </span>
  );
}

/** A USDC shop quotes dollars, which are paid as that many USDC. */
const usdcPrice = (i: Found) => (USDC_SHOPS.includes(i.merchant_id) && i.price != null ? i.price : null);

export default function Task({ m, refresh, row }: { m: Mandate; refresh: () => Promise<void>; row?: TaskRow }) {
  const proposals = usePoll<Proposal[]>("user", `/api/proposals?mandate_id=${m.id}`, 1200);
  const runs = usePoll<AgentRun[]>("user", "/api/demo/agent/runs", 1000);
  const { busy, error, run } = useAction();
  const latest = runs.data?.find((r) => r.mandate_id === m.id);
  const running = latest?.status === "running";
  const waiting = proposals.data?.find((p) => p.status === "AWAITING_APPROVAL");
  // a one-cent API call the agent made on the way is not "what was bought"; it stays in the history
  // a purchase stays on its card while the shop is deciding about a refund: no money has moved yet
  const bought = proposals.data?.filter((p) => (PAID.includes(p.status) || p.status === "REFUND_REQUESTED") && !p.solana?.micro) ?? [];
  const final = latest?.events.filter((e) => e.type === "final").at(-1)?.text;
  const fellBack = latest?.events.some((e) => e.type === "warning" && e.text?.includes("წესებზე"));
  const newest = [...(proposals.data ?? [])].sort((a, b) => b.created_at - a.created_at)[0];
  const stopped = newest?.status === "CANCELLED" || newest?.status === "FAILED" ? newest.stopped : null;
  const reload = () => { proposals.refresh(); runs.refresh(); refresh(); };
  const start = (mode?: string) => run("start", async () => {
    await startAgent(m.id, mode);
    await runs.refresh();
  });
  const active = m.status === "active";
  const earlier = proposals.data?.filter((p) => p.id !== waiting?.id) ?? [];
  const refused = !waiting && !bought.length && active ? proposals.data?.find((p) => p.status === "DECLINED" && !p.installment) : undefined;
  const blocked = !waiting && !running && !refused && !bought.length && newest?.status === "BLOCKED" && newest.items.length ? newest : undefined;
  const onCard = waiting ?? refused ?? blocked ?? bought[0];
  // a budget in dollars that nothing fits: say so, with the cheapest price and a way to raise it
  const floor = usePoll<{ usd: number; cheapest_usdc: number } | null>("user", m.summary.usd && active ? `/api/mandates/${m.id}/dollar-floor` : null, 20000).data;
  const tooLow = !!floor && !!latest && !running && !waiting && !refused && !bought.length;
  const shown = onCard?.items[0] ? productName(onCard.items[0].brand, onCard.items[0].model) : "";
  const behind = (earlier.length > 0 || latest) && (  // everything behind the result, in one place
    <>
      {earlier.length > 0 && (  // what the decision card already shows is not listed twice
        <div className="history">
          <h3>Mandato AI-ის სხვა გადაწყვეტილებები ({earlier.length})</h3>
          <section className="card">{earlier.map((p) => <Purchase key={p.id} p={p} mandate={m} refresh={reload} />)}</section>
        </div>
      )}
      {latest && <div className="agent-log"><h3>აგენტი როგორ მუშაობდა</h3><Trace run={latest} proposals={proposals.data ?? []} /></div>}
    </>
  );
  const fold = behind ? <details className="fold task-details" open={running && !waiting}><summary>დეტალები</summary>{behind}</details> : null;
  return (
    <>
      <section className="task-head">
        <div>
          <h1>{m.user_text}</h1>
          <p>{row && <><Pill status={row.display.status} text={row.display.pill} /> · </>}{!!m.held_gel && <span data-testid="task-held">{m.spent_gel > 0 && "დახარჯული "}{m.spent_gel > 0 && <span data-testid="task-spent">{gel(m.spent_gel)}</span>}{m.spent_gel > 0 && " · "}დაკავებული {gel(m.held_gel)}</span>}
            {!m.held_gel && <span data-testid="task-spent">{gel(m.spent_gel)}</span>} / {gel(m.constraints.budget_minor / 100)}{!!m.machine_gel && <small> · ფასის შემოწმება {gel(m.machine_gel)}</small>}</p>
        </div>
        {active && <button className="quiet" disabled={!!busy} onClick={() => run("revoke", async () => {
          await me.post(`/api/mandates/${m.id}/revoke`); await refresh();
        })}>ნებართვის გაუქმება</button>}
      </section>

      {fellBack && <p className="note">AI მოდელი ამ დროს მიუწვდომელი იყო (გადატვირთვა ან ლიმიტი), ამიტომ ეს ძებნა მარტივმა წესებზე დაფუძნებულმა აგენტმა შეასრულა.</p>}

      {stopped && <p className="note" role="alert"><b>{newest?.status === "FAILED" ? "გადახდა არ შესრულდა:" : "გადახდა გაუქმდა:"}</b> {stopped}</p>}

      {waiting && <Decide key={waiting.id} p={waiting} done={reload} />}

      {refused && <Declined key={refused.id} p={refused} mandate={m} done={reload} />}

      {!waiting && running && (
        <section className="card progress"><span className="spinner" /><div><b>აგენტი მუშაობს…</b><small>ეძებს, ადარებს ფასებს და ამოწმებს მაღაზიებს</small></div></section>
      )}

      {!waiting && !running && bought.map((p, at) => (
        <section key={p.id} className="card decide bought" aria-label="paid">
          <VerdictHead tone="AUTO" sentence={p.user_request ? "თქვენი არჩევანი" : p.decision === "AUTO" ? "ავტომატურად, წესებში ჯდებოდა" : "თქვენი დასტურით"}
                       layer={p.decided_by} money={p.installment ? "ნაყიდია განვადებით" : undefined} />
          <ProductRow p={p} />
          <Timeline p={p} />
          <Why p={p} brief />
          <OrderActions p={p} refresh={reload} />
          <p className="all-orders"><a href="#/customer/orders">ყველა შეკვეთა</a></p>
        </section>
      ))}

      {tooLow && (
        <section className="card idle" data-testid="dollar-floor">
          <p><b>{floor!.usd} $-მდე ვერ ვიპოვე. ყველაზე იაფი: {floor!.cheapest_usdc.toFixed(2)} USDC</b></p>
          <button className="primary big" disabled={!!busy} onClick={() => run("raise", async () => {
            const out = await me.post<{ mandate: { id: string } | null }>(`/api/mandates/${m.id}/raise-budget`);
            if (out.mandate) { localStorage.setItem("mandato.open", out.mandate.id); window.dispatchEvent(new Event("mandato-open")); }
          })}>ბიუჯეტის გაზრდა</button>
        </section>
      )}

      {blocked && !tooLow && (
        <section className="card decide" aria-label="blocked">
          <VerdictHead tone="BLOCK" sentence={blocked.headline} layer={blocked.decided_by} />
          <ProductRow p={blocked} />
          <BuyAnyway p={blocked} mandate={m} refresh={reload} />
          <Why p={blocked} />
        </section>
      )}

      {!waiting && !refused && !blocked && !running && !bought.length && active && !tooLow && (
        <section className="card idle">
          {/* after a refund the agent's old "I bought it" would no longer be true */}
          <p>{newest?.status === "REFUNDED" ? "ნივთი დაბრუნდა, თანხა უკან მოვიდა."
            : newest?.status === "REFUND_REQUESTED" ? "დაბრუნების მოთხოვნა გაგზავნილია." : final ?? "მზად ვარ ძებნის დასაწყებად."}</p>
          <button className="primary big" disabled={!!busy} onClick={() => start()}>
            {latest ? <><RotateCw size={16} aria-hidden /> თავიდან ძებნა</> : <><Play size={16} aria-hidden /> ძებნის დაწყება</>}
          </button>
        </section>
      )}
      {!active && !bought.length && !blocked && !waiting && <section className="card idle"><p>ეს დავალება დასრულებულია. შექმენით ახალი.</p></section>}
      <ErrorLine text={error || runs.error || proposals.error} />

      {latest && !tooLow && (waiting || (!bought.length && !blocked)) ? <Options run={latest} mandate={m} refresh={reload} shown={shown} rest={behind} alone={fold} live={running && !waiting} /> : fold}

    </>
  );
}
