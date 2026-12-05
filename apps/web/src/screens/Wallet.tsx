/** The customer's second rail, on one page: the balance, what happened on the chain, and the details folded away. */
import QRCode from "qrcode";
import { useEffect, useState } from "react";
import { usePoll } from "../api";
import { BrandMark } from "../brands";
import type { WalletView } from "../types";
import { ErrorLine, More, gel } from "../ui";
import { Address, ChainStatus, DevnetChip, ExplorerLink, Money, short } from "./SolanaBits";

const KIND = { paid: "გადახდა", refund: "დაბრუნება", checks: "ფასის შემოწმება" };
const SHORT = 5;
const when = (s: number) => new Date(s * 1000).toLocaleString("ka-GE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

function Qr({ value }: { value: string }) {
  const [src, setSrc] = useState("");
  useEffect(() => { QRCode.toDataURL(value, { margin: 1, width: 160 }).then(setSrc).catch(() => setSrc("")); }, [value]);
  return src ? <img className="qr" src={src} width={160} height={160} alt={`მისამართის QR კოდი: ${value}`} /> : null;
}

export default function Wallet() {
  const { data, error } = usePoll<WalletView>("user", "/api/wallet", 15000);
  const [all, setAll] = useState(false);
  if (!data) return <p className="empty">{error || "იტვირთება…"}</p>;
  if (data.mode === "off") return <p className="empty">Solana გადახდა გამორთულია.</p>;
  const live = data.mode === "devnet";
  const lari = (usdc: number) => (data.rate ? usdc * data.rate : null);
  const rows = all ? data.activity : data.activity.slice(0, SHORT);
  return (
    <div className="limits-page wallet-page">
      <h1>ჩემი კრიპტო საფულე</h1>
      <section className="card wallet" data-testid="wallet">
        <header><h2><BrandMark brand="solana" size={20} /> Solana საფულე</h2><span>{live ? <DevnetChip /> : <em>სიმულაცია</em>} <span className="devnet-chip">სატესტო თანხა</span></span></header>
        {data.address ? <p><Address value={data.address} /></p> : <p className="hint">{live ? "საფულე ამ წუთას არ პასუხობს." : "სიმულაცია: ნამდვილი მისამართი არ არის."}</p>}
        <div className="balances">
          <Money usdc={data.usdc ?? 0} gelValue={data.usdc != null ? lari(data.usdc) : null} big />
          {data.sol != null && <span className="money"><b>{data.sol.toFixed(2)} SOL</b><small>ქსელის საკომისიოსთვის</small></span>}
        </div>
      </section>
      <section className="card" data-testid="activity">
        <h2>ბოლო ოპერაციები ჯაჭვზე</h2>
        {rows.map((a) => a.kind === "checks" ? (
          <div key={`checks-${a.mandate_id}`} className="chain-row" data-testid="wallet-row">
            <span><b>ფასის შემოწმება ×{a.count}</b><small>{when(a.at)} · {a.task}</small></span>
            <Money usdc={a.usdc} gelValue={a.gel} />
            <span className="links">{live ? <DevnetChip /> : <em>სიმულაცია</em>}</span>
            {live && (
              <details className="checks"><summary>ტრანზაქციები</summary>
                {a.items!.map((i) => <p key={i.signature}><code title={i.signature}>{short(i.signature)}</code> <ExplorerLink href={i.explorer} /> {i.memo_explorer && <span className="memo-link"><ExplorerLink href={i.memo_explorer} label="ქვითარი" /></span>}</p>)}
              </details>
            )}
          </div>
        ) : (  // one row per payment: its receipt memo is part of it
          <div key={a.signature} className="chain-row" data-testid="wallet-row">
            <span><b>{KIND[a.kind]}</b> · {a.shop_name}<small>{when(a.at)} · <code title={a.signature}>{short(a.signature)}</code></small></span>
            <Money usdc={a.usdc} gelValue={a.gel} />
            <span className="links">{live && <DevnetChip />} {a.explorer ? <ExplorerLink href={a.explorer} /> : <em>სიმულაცია</em>}
              {a.memo_explorer && <> <span className="memo-link"><ExplorerLink href={a.memo_explorer} label="ქვითარი" /></span></>}</span>
            {a.kind === "paid" && <ChainStatus id={a.proposal_id} simulated={!live} compact />}
          </div>
        ))}
        {!data.activity.length && <p className="empty">ჯერ ოპერაცია არ არის.</p>}
        {data.activity.length > SHORT && <button className="quiet" onClick={() => setAll(!all)}>{all ? "ნაკლები" : `ყველა (${data.activity.length})`}</button>}
      </section>
      <More>
        <section className="card">
          <p>ფასის შემოწმებას აგენტი თავად იხდის, თუ: ავტომატურად ≤ {data.micro.max_payment_usd} USDC · დავალებაზე ≤ {data.micro.per_task_usd} · დღეში ≤ {data.micro.per_day_usd}. ამ წესს ბანკი ცვლის.</p>
          {live && <p>სატესტო თანხა: <a href="https://faucet.solana.com" target="_blank" rel="noreferrer">faucet.solana.com</a> (SOL), <a href="https://faucet.circle.com" target="_blank" rel="noreferrer">faucet.circle.com</a> (USDC, Solana Devnet).</p>}
          {data.address && <Qr value={data.address} />}
          {data.rate && <p className="hint">≈ ₾ ითვლება TBC კომერციული კურსით: 1 USDC = $1 ≈ {gel(data.rate)}.</p>}
        </section>
      </More>
      <ErrorLine text={error} />
    </div>
  );
}
