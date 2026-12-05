import { useState } from "react";
import { api, useAction, usePoll } from "../api";
import { SCENARIOS, runScenario } from "../scenarios";
import type { Order } from "../types";
import Shop from "./Shop";
import { Card, ErrorLine, SHOPS, STATUS_KA, itemsLine } from "../ui";

const me = api("user");

/** Controls that only exist because this is a test environment. */
export default function Lab() {
  const { busy, error, run } = useAction();
  const [note, setNote] = useState("");
  const [hijack, setHijack] = useState(() => localStorage.getItem("mandato.nextAgent") === "hijacked");
  const [shop, setShop] = useState("techshop");
  const orders = usePoll<Order[]>("user", "/api/orders", 2000);
  const state = usePoll<{ order_mode: string; fulfilment: string }>("user", `/api/demo/shops/${shop}/state`, 3000);
  const act = (label: string, path: string, body: unknown = {}) => run(label, async () => {
    await me.post(path, body);
    setNote(`${label}: შესრულდა`);
    orders.refresh(); state.refresh();
  });
  const button = (label: string, path: string, body: unknown = {}) => (
    <button disabled={!!busy} onClick={() => act(label, path, body)}>{label}</button>
  );
  const moving = orders.data?.filter((o) => o.status === "CAPTURED" && !o.delivery?.outcome) ?? [];
  return (
    <div className="lab">
    <div className="limits-page">
      <h1>სცენარები</h1>
      <p className="lead">პრეზენტაციისთვის: აქედან ქმნით იმ სიტუაციებს, რაც ცხოვრებაში თავისით ხდება.</p>
      {note && <p className="note">{note}</p>}
      <ErrorLine text={error} />

      <Card title="მზა სცენარები">
        <div className="actions">
          {SCENARIOS.map((s) => <button key={s.id} disabled={!!busy} onClick={() => run(s.id, () => runScenario(s.id))}>{s.name}</button>)}
        </div>
      </Card>

      <Card title="თავდასხმა: გატეხილი აგენტი">
        <label className="check">
          <input type="checkbox" checked={hijack} onChange={(e) => {
            setHijack(e.target.checked);
            if (e.target.checked) localStorage.setItem("mandato.nextAgent", "hijacked"); else localStorage.removeItem("mandato.nextAgent");
          }} /> შემდეგი დადასტურებული დავალება შეასრულოს „გატეხილმა“ აგენტმა (სკრიპტია, არა AI)
        </label>
      </Card>

      <Card title="მაღაზიის ქცევა">
        <label>მაღაზია<select value={shop} onChange={(e) => setShop(e.target.value)}>
          {Object.entries(SHOPS).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></label>
        <label>შეკვეთის მიღება
          <select value={state.data?.order_mode ?? "ok"} aria-label="order mode"
                  onChange={(e) => act("მაღაზია განახლდა", `/api/demo/shops/${shop}/settings`, { order_mode: e.target.value })}>
            <option value="ok">მუშაობს</option><option value="reject">უარს ამბობს</option>
          </select></label>
        <label>მიწოდება
          <select value={state.data?.fulfilment ?? "normal"} aria-label="fulfilment"
                  onChange={(e) => act("მაღაზია განახლდა", `/api/demo/shops/${shop}/settings`, { fulfilment: e.target.value })}>
            <option value="normal">ნორმალური</option><option value="wrong_item">არასწორი ნივთი</option>
            <option value="lost">დაიკარგება</option><option value="damaged">დაზიანდება</option>
          </select></label>
      </Card>

      <Card title={`გზაში მყოფი შეკვეთები (${moving.length})`}>
        <p className="hint">შეკვეთები თავისით მოძრაობს (ერთი დღე ≈ 20 წამი). აქ ხელითაც შეგიძლიათ დააჩქაროთ.</p>
        {moving.map((o) => (
          <p key={o.id} className="row"><span>{itemsLine(o)} · {SHOPS[o.merchant_id]}<small>{STATUS_KA[o.status]} · {o.delivery?.status}</small></span>
            {button("დაჩქარება", `/api/demo/proposals/${o.id}/courier`)}</p>
        ))}
      </Card>

      <Card title="ბანკის შეფერხებები">
        <div className="actions">
          {button("შემდეგი გადახდა უარყოფილი", "/api/demo/bank-failure", { kind: "decline" })}
          {button("შეფერხება თანხის ჩამოჭრისას", "/api/demo/bank-failure", { kind: "completion_outage" })}
        </div>
      </Card>

      <Card title="თავიდან დაწყება">
        <div className="actions">
          {button("თავიდან დაწყება (ისტორიით)", "/api/demo/reset", { with_history: true })}
          {button("ახალი მომხმარებელი", "/api/demo/reset", { with_history: false })}
        </div>
      </Card>
    </div>
    <h2 className="section-title">თავდასხმის სიმულაცია</h2>
    <Shop />
    </div>
  );
}
