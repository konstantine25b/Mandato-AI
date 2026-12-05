/** A shop looks at itself. The score and tier are Mandato AI's; a USDC shop also runs its own console below them. */
import { useEffect, useRef, useState } from "react";
import { usePoll } from "../api";
import type { MerchantConnection, Reputation } from "../types";
import { Card, ErrorLine, More, SHOPS, TIER_KA, Trust, USDC_SHOPS, tierName } from "../ui";
import Console from "./Store";

const TOP = 3;

function Deltas({ list }: { list: Reputation["reasons"] }) {
  return (
    <ul className="deltas">
      {list.map((x) => <li key={x.code}><span>{x.text_ka}</span><b className={x.delta > 0 ? "up" : "down"}>{x.delta > 0 ? "+" : "−"}{Math.abs(x.delta)}</b></li>)}
    </ul>
  );
}

function Connection({ shop }: { shop: string }) {
  const { data, error } = usePoll<MerchantConnection>("merchant", `/api/merchant/${shop}/connection`, 15000);
  if (!data) return <ErrorLine text={error} />;
  return (
    <>
      <h3>კავშირი</h3>
      <dl className="facts" data-testid="connection">
        <dt>პროტოკოლები</dt><dd>{data.protocols.join(" / ")}</dd>
        <dt>MCP მისამართი</dt><dd><code>{data.mcp_url}</code></dd>
        <dt>UCP პროფილი</dt><dd><code>{data.ucp_url}</code></dd>
        <dt>გასაღების ანაბეჭდი</dt><dd><code>{data.key_fingerprint ?? "მაღაზია ახლა მიუწვდომელია"}</code></dd>
        <dt>ანგარიში (IBAN)</dt><dd><code>{data.iban}</code></dd>
      </dl>
    </>
  );
}

/** Above a console the reputation is one line; the same facts open from it. */
function Compact({ shop }: { shop: string }) {
  const { data, error } = usePoll<Reputation>("merchant", `/api/merchant/${shop}/reputation`, 3000);
  if (!data) return <ErrorLine text={error} />;
  const top = [...data.reasons].sort((x, y) => Math.abs(y.delta) - Math.abs(x.delta)).slice(0, 2);
  return (
    <details className="rep-line">
      <summary data-testid="reputation">Merchant score <b>{data.score} / 100</b> · <Trust value={data.blocked ? "block" : data.tier} />{data.new && <span className="trust">ახალი</span>} · <span className="link">დეტალები</span></summary>
      <section className="card">
        {data.override && <p className="note">{data.override === "block" ? "ბანკმა ეს მაღაზია დაბლოკა." : `ბანკმა tier ხელით დააყენა: ${tierName(data.override)}.`}</p>}
        {top.length > 0 && <Deltas list={top} />}
        <Facts shop={shop} data={data} />
      </section>
    </details>
  );
}

function Facts({ shop, data }: { shop: string; data: Reputation }) {
  return (
    <>
      {data.reasons.length > TOP && <><h3>ყველა მიზეზი</h3><Deltas list={data.reasons} /></>}
      <p className="hint">გამოთვლილი tier: {tierName(data.computed_tier)}. {TIER_KA.trusted} {data.cutoffs[0]}-დან, {TIER_KA.standard} {data.cutoffs[1]}–{data.cutoffs[0] - 1}, {TIER_KA.low} {data.cutoffs[1]}-ზე ქვემოთ. Tier-ს Mandato AI ადგენს, არა მაღაზია.</p>
      <h3>როგორ გავაუმჯობესო</h3>
      <ul>
        <li>მიაწოდეთ დროულად და ზუსტად.</li>
        <li>აღწერეთ ნივთი ზუსტად, რომ არ დაბრუნდეს.</li>
        <li>აღწერაში არ ჩაწეროთ აგენტისთვის განკუთვნილი ტექსტი ან ხელოვნური აჩქარება.</li>
      </ul>
      <Connection shop={shop} />
    </>
  );
}

function Standing({ shop }: { shop: string }) {
  const { data, error } = usePoll<Reputation>("merchant", `/api/merchant/${shop}/reputation`, 3000);
  if (!data) return <ErrorLine text={error} />;
  const top = [...data.reasons].sort((x, y) => Math.abs(y.delta) - Math.abs(x.delta)).slice(0, TOP);
  return (
    <>
      <Card title="ჩემი Merchant score">
        <div className="reputation" data-testid="reputation">
          <b className="score">{data.score}<small>/ 100</small></b>
          <div><Trust value={data.blocked ? "block" : data.tier} /> {data.new && <span className="trust">ახალი</span>}
            {data.override && <p className="note">{data.override === "block" ? "ბანკმა ეს მაღაზია დაბლოკა." : `ბანკმა tier ხელით დააყენა: ${tierName(data.override)}.`}</p>}
          </div>
        </div>
        {top.length ? <Deltas list={top} /> : <p className="hint" data-testid="score-source">ბაზისური შეფასება{data.new ? " · ისტორია ჯერ არ არის" : " · შეფასების შემცვლელი შემთხვევა არ ყოფილა"}</p>}
      </Card>
      <More>
        <Facts shop={shop} data={data} />
      </More>
    </>
  );
}

export default function Merchant() {
  const [shop, setShop] = useState(() => localStorage.getItem("mandato.shop") ?? "techshop");
  const pending = usePoll<Record<string, number>>("merchant", "/api/merchant/pending-requests", 4000);
  const opened = useRef(false);
  useEffect(() => {  // once, on opening: go where a customer is waiting
    if (opened.current || !pending.data) return;
    opened.current = true;
    const waiting = Object.keys(pending.data);
    if (waiting.length && !pending.data[shop]) setShop(waiting[0]);
  }, [pending.data]);
  const label = (id: string, name: string) => (pending.data?.[id] ? `${name} · ${pending.data[id]} მოთხოვნა` : name);
  return (
    <div className="limits-page">
      <label className="picker">მაღაზია
        <select value={shop} aria-label="shop" onChange={(e) => { opened.current = true; setShop(e.target.value); localStorage.setItem("mandato.shop", e.target.value); }}>
          {Object.entries(SHOPS).map(([id, name]) => <option key={id} value={id}>{label(id, name)}</option>)}
        </select>
      </label>
      {USDC_SHOPS.includes(shop) ? <><Compact key={shop} shop={shop} /><Console key={`console-${shop}`} shop={shop} /></> : <Standing key={shop} shop={shop} />}
    </div>
  );
}
