/** The first screen: who stands where, who controls what, and four things to try. */
import { ArrowRight, CreditCard, ShieldAlert, ShieldQuestion, ShoppingBag, Wallet } from "lucide-react";
import { useEffect, useState } from "react";
import { token, useAction, usePoll } from "../api";
import { SCENARIOS, runScenario } from "../scenarios";
import mandatoMark from "../assets/mandato/mandato-logomark.svg";
import { BrandMark, logoUrl, type Brand } from "../brands";
import { ErrorLine, LoginGate, More } from "../ui";
import Connection from "./AgentSeat";

interface Summary { paid: number; asked: number; blocked: number }

function Node({ x, y, w = 200, href, title, lines, centre = false, brand }: {
  x: number; y: number; w?: number; href: string; title: string; lines: string[]; centre?: boolean; brand?: Brand;
}) {
  const h = 34 + lines.length * 18;
  return (
    <a href={href} className={`node ${centre ? "centre" : ""} ${brand ? "rail" : ""}`} aria-label={title}>
      <rect x={x - w / 2} y={y - h / 2} width={w} height={h} rx={12} />
      <text x={brand && logoUrl(brand) ? x + 11 : x} y={y - h / 2 + 24} className="title">{title}</text>
      {brand && logoUrl(brand) && <image href={logoUrl(brand)} x={x - w / 2 + 9} y={y - h / 2 + 11} width={16} height={16} />}
      {lines.map((line, i) => <text key={line} x={x} y={y - h / 2 + 44 + i * 18}>{line}</text>)}
    </a>
  );
}

function useNarrow() {
  const [query] = useState(() => window.matchMedia("(max-width: 700px)"));
  const [narrow, setNarrow] = useState(query.matches);
  useEffect(() => {
    const sync = () => setNarrow(query.matches);
    query.addEventListener("change", sync);
    return () => query.removeEventListener("change", sync);
  }, [query]);
  return narrow;
}

/** The same picture in two shapes, so the labels stay readable on a phone. Every arrow is straight:
 *  the agent comes up from the left, and one arrow goes down into the box that holds both payment rails. */
const WIDE = {
  box: "0 0 760 452", bank: [380, 66, 240], user: [83, 200, 164], shops: [677, 200, 164], core: [380, 200, 380],
  agent: [125, 390, 150], rails: [210, 322, 340, 118], tbc: [297, 398, 158], solana: [463, 398, 158],
  links: ["M380 100 V164", "M169 200 H186", "M591 200 H574", "M196 360 V236", "M380 232 V318"],
};
const TALL: typeof WIDE = {
  box: "0 0 400 566", bank: [200, 40, 230], user: [100, 150, 188], shops: [300, 150, 188], core: [200, 280, 300],
  agent: [80, 386, 130], rails: [10, 438, 380, 116], tbc: [105, 512, 174], solana: [295, 512, 174],
  links: ["M200 74 V244", "M100 180 V244", "M300 180 V244", "M100 356 V316", "M200 312 V434"],
};

function Diagram() {
  const at = useNarrow() ? TALL : WIDE;
  const place = ([x, y, w]: number[]) => ({ x, y, w });
  const [left, top, width, height] = at.rails;
  const [cx, cy, cw] = at.core;
  return (
    <svg className="diagram" viewBox={at.box} role="group" aria-label="ვინ რას აკეთებს">
      <defs><marker id="head" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 8 4 0 8z" /></marker></defs>
      <g className="links">
        {at.links.map((d, i) => <path key={d} d={d} markerEnd="url(#head)" markerStart={i === 1 || i === 2 ? "url(#head)" : undefined} />)}
      </g>
      <Node {...place(at.bank)} href="#/mandato/policy" title="ბანკი" lines={["წონები, ზღვრები, წესები"]} />
      <Node {...place(at.user)} href="#/customer/agent" title="მომხმარებელი" lines={["ლიმიტები, დასტური"]} />
      <Node {...place(at.shops)} href="#/merchant" title="მაღაზიები" lines={["Merchant score"]} />
      <a href="#/mandato/overview" className="node centre" aria-label="Mandato AI">
        <rect x={cx - cw / 2} y={cy - 32} width={cw} height={64} rx={12} />
        <image href={mandatoMark} x={cx - 80} y={cy - 29} width={40} height={40} data-testid="diagram-mark" />
        <text x={cx + 20} y={cy - 3} className="title">Mandato AI</text>
        <text x={cx} y={cy + 24}>გადაიხადა · გკითხათ · დაბლოკა</text>
      </a>
      <Node {...place(at.agent)} href="#/customer/agent" title="AI აგენტი" lines={["MCP-ით"]} />
      <g data-testid="rails">
        <rect className="rails-box" x={left} y={top} width={width} height={height} rx={12} />
        <text x={left + width / 2} y={top + 22} className="rails-label">Payment rails</text>
        <Node {...place(at.tbc)} href="#/customer/bank-app" title="TBC ბარათი" lines={["preAuth · refund"]} brand="tbc" />
        <Node {...place(at.solana)} href="#/customer/wallet" title="Solana USDC" lines={["x402 · devnet"]} brand="solana" />
      </g>
    </svg>
  );
}

const ICONS = { auto: ShoppingBag, ask: ShieldQuestion, attack: ShieldAlert, declined: CreditCard, solana: Wallet };

function Demo() {
  const { busy, error, run } = useAction();
  const [pending, setPending] = useState<string | null>(null);
  const [signedIn, setSignedIn] = useState(!!token("user"));
  useEffect(() => {
    const sync = () => setSignedIn(!!token("user"));
    window.addEventListener("mandato-auth", sync);
    return () => window.removeEventListener("mandato-auth", sync);
  }, []);
  const start = (id: string) => run(id, () => runScenario(id));
  const waiting = SCENARIOS.find((s) => s.id === busy);
  return (
    <section className="card demo">
      <h2>სცადეთ</h2>
      <p className="hint">აგენტს მუშაობის უფლებას თქვენ აძლევთ, ერთი PIN-ით.</p>
      <div className="demo-buttons">
        {SCENARIOS.map((s) => {
          const Icon = ICONS[s.id];
          const mark = s.id === "solana" && logoUrl("solana");
          return (
            <button key={s.id} disabled={!!busy} onClick={() => (signedIn ? start(s.id) : setPending(s.id))}>
              {busy === s.id ? <span className="spinner" /> : mark ? <BrandMark brand="solana" /> : <Icon size={18} aria-hidden />}<span>{s.name}</span><ArrowRight size={16} aria-hidden />
            </button>
          );
        })}
      </div>
      <p className="reset-hint" data-testid="reset-hint">დემოს თავიდან დასაწყებად: <code>python scripts/run_all.py --reset</code> · ან <a href="#/lab">სცენარების გვერდზე</a></p>
      {pending && !signedIn && <LoginGate role="user"><button className="primary" onClick={() => start(pending)}>გაგრძელება</button></LoginGate>}
      {waiting && <p className="hint" role="status" data-testid="preparing">ვამზადებ დავალებას: „{waiting.text}“. AI მოდელთან ამას რამდენიმე წამი სჭირდება.</p>}
      <ErrorLine text={error} />
    </section>
  );
}

/** Nothing to count, nothing shown. */
function Counters() {
  const { data } = usePoll<Summary>("user", "/api/public/summary", 4000);
  if (!data || !(data.paid + data.asked + data.blocked)) return null;
  return (
    <div className="tiles counters" data-testid="counters">
      <div className="tile"><span>გადაიხადა</span><b>{data.paid}</b></div>
      <div className="tile"><span>გკითხათ</span><b>{data.asked}</b></div>
      <div className="tile"><span>დაბლოკა</span><b>{data.blocked}</b></div>
    </div>
  );
}

export default function Home() {
  return (
    <div className="landing">
      <h1>Mandato AI წყვეტს, გადაიხადოს AI აგენტმა, გკითხოთ თუ დაბლოკოს.</h1>
      <Diagram />
      <More title="როგორ უკავშირდება აგენტი" className="connection"><LoginGate role="user"><Connection /></LoginGate></More>
      <p className="one-line">ბანკი ადგენს ჩარჩოს · თქვენ ამკაცრებთ · მაღაზიებს Mandato AI აფასებს · აგენტი მხოლოდ ითხოვს</p>
      <Demo />
      <Counters />
    </div>
  );
}
