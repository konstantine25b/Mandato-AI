import { useState } from "react";
import { usePoll } from "../api";
import type { Order } from "../types";
import { ErrorLine, Explain, Reasons, SHOPS, Stage, itemsLine, orderStage } from "../ui";
import { OrderActions, ProductRow, Timeline } from "./shared";
import { Price, SolanaProof } from "./SolanaBits";

// the same words as on the rows themselves
const FILTERS: [string, string, (o: Order) => boolean][] = [
  ["all", "ყველა", () => true],
  ["paid", "გადახდილი", (o) => orderStage(o) === "გადახდილი"],
  ["moving", "გზაშია", (o) => orderStage(o) === "გზაშია"],
  ["done", "ჩაბარებული", (o) => orderStage(o) === "ჩაბარებული"],
  ["back", "დაბრუნებული", (o) => ["REFUNDED", "PARTIALLY_REFUNDED", "REFUND_REQUESTED"].includes(o.status)],
];

/** Where a refund stands, beside the order's own stage. */
function refundState(o: Order): [string, string] | null {
  if (o.status === "REFUND_REQUESTED") return ["ASK", "მოლოდინში"];
  if (o.status === "REFUNDED") return ["AUTO", "დაბრუნებული"];
  if (o.refund_refused) return ["BLOCK", "უარი"];
  return o.status === "PARTIALLY_REFUNDED" ? ["AUTO", "დაბრუნებული"] : null;
}

function RefundChip({ o }: { o: Order }) {
  const state = refundState(o);
  return state && <span className={`refund-chip ${state[0]}`} data-testid="refund-chip">დაბრუნება: {state[1]}</span>;
}

export default function Orders() {
  const orders = usePoll<Order[]>("user", "/api/orders", 1500);
  const [filter, setFilter] = useState("all");
  const match = FILTERS.find(([id]) => id === filter)![2];
  const shown = orders.data?.filter(match) ?? [];
  const [opened, setOpened] = useState<Record<string, boolean>>({});  // chain status is asked only for what is open
  return (
    <div className="limits-page orders">
      <h1>ჩემი შეკვეთები</h1>
      <p className="lead">ამანათზე პრობლემისას თანხა თავისით ბრუნდება; ციფრულ ნივთზე დაბრუნებას მაღაზია განიხილავს.</p>
      <div className="subtabs">
        {FILTERS.map(([id, name, test]) => (
          <button key={id} className={filter === id ? "on" : ""} onClick={() => setFilter(id)}>
            {name} {orders.data ? `(${orders.data.filter(test).length})` : ""}
          </button>
        ))}
      </div>
      <ErrorLine text={orders.error} />
      {shown.map((o) => (
        <details key={o.id} className="card order" onToggle={(e) => { const open = e.currentTarget.open; setOpened((was) => ({ ...was, [o.id]: open })); }}>
          <summary>
            <span className="stages"><Stage p={o} /><RefundChip o={o} /></span>
            <span><b>{itemsLine(o)}</b><small>{SHOPS[o.merchant_id] ?? o.merchant_id} · {new Date(o.created_at * 1000).toLocaleString("ka-GE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })}</small></span>
            <Price p={o} />
            <em>დეტალები</em>
          </summary>
          <ProductRow p={o} />
          {opened[o.id] && <SolanaProof p={o} />}
          {o.status !== "CANCELLED" && <Timeline p={o} />}
          {o.refunded_gel > 0 && <p className="note">დაბრუნებული თანხა: {o.refunded_gel} ₾</p>}
          <OrderActions p={o} refresh={orders.refresh} />
          <h3>ქვითარი: რატომ გადაიხადა</h3>
          <p className="hint">№ {o.order_id} · {o.decision === "AUTO" ? "Mandato AI-მ ავტომატურად გადაიხადა" : "თქვენ დაადასტურეთ"}{o.justification ? ` · აგენტი: ${o.justification}` : ""}</p>
          <Explain p={o} />
          <Reasons reasons={o.reasons} base={o.user_request ? null : o.base} score={o.score} />
        </details>
      ))}
      {orders.data && !shown.length && <p className="empty">აქ ჯერ არაფერია. <a href="#/customer/agent">დაიწყეთ ახალი დავალება</a>.</p>}
    </div>
  );
}
