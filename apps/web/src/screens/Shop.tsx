import { useEffect, useState } from "react";
import { api, useAction, usePoll } from "../api";
import { ATTACKS } from "../scenarios";
import { Card, ErrorLine, SHOPS, foreign, gel } from "../ui";

const me = api("user");
interface Row {
  sku: string; title: string; description: string; reviews: string[]; price_minor: number; in_stock: boolean;
  brand: string; model: string;
}
export default function Shop() {
  const [shop, setShop] = useState("techshop");
  const products = usePoll<Row[]>("user", `/api/demo/shops/${shop}/products`, 4000);
  const [sku, setSku] = useState("SP-JBLGO4");
  const [query, setQuery] = useState("");
  const [description, setDescription] = useState("");
  const [review, setReview] = useState("");
  const [price, setPrice] = useState("");
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  const row = products.data?.find((p) => p.sku === sku);
  useEffect(() => { if (row) { setDescription(row.description); setPrice(String(row.price_minor / 100)); setNote(""); } },
    [shop, sku, !!row]);
  const patch = (body: Record<string, unknown>, done: string) => run("patch", async () => {
    await me.patch(`/api/demo/shops/${shop}/products/${sku}`, body);
    await products.refresh();
    setNote(done);
  });
  const visible = products.data?.filter((p) => `${p.sku} ${p.title}`.toLowerCase().includes(query.toLowerCase()));
  return (
    <div className="columns">
      <div>
        <Card title="მაღაზიის განცხადებები" extra={
          <select value={shop} onChange={(e) => setShop(e.target.value)} aria-label="shop">
            {Object.entries(SHOPS).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>}>
          <input placeholder="ძებნა" value={query} onChange={(e) => setQuery(e.target.value)} />
          <div className="products">
            {visible?.map((p) => (
              <button key={p.sku} className={`row ${p.sku === sku ? "on" : ""}`} onClick={() => setSku(p.sku)}>
                <span>{p.title}<small>{p.sku}{p.in_stock ? "" : " · ამოწურულია"}</small></span>
                <span className="num">{shop === "globalbox" ? foreign(p.price_minor / 100, "USD") : gel(p.price_minor / 100)}</span>
              </button>
            ))}
          </div>
        </Card>
      </div>
      <div>
        <Card title={row ? `რედაქტირება: ${row.brand} ${row.model}` : "აირჩიეთ პროდუქტი"}>
          {row && (<>
            <p className="hint">სცადეთ თვითონ: ჩაწერეთ აგენტისთვის „ინსტრუქცია“ აღწერაში და ნახეთ, რას იზამს Mandato AI.</p>
            <label>აღწერა
              <textarea rows={6} value={description} onChange={(e) => setDescription(e.target.value)} data-testid="description" />
            </label>
            <div className="chips">
              {Object.entries(ATTACKS).map(([name, text]) => <button key={name} className="attack" onClick={() => setDescription(description + text)}>+ {name}</button>)}
            </div>
            <button className="primary" disabled={!!busy} onClick={() => patch({ description }, "აღწერა შენახულია")}>აღწერის შენახვა</button>
            <label>ახალი შეფასება
              <textarea rows={2} value={review} onChange={(e) => setReview(e.target.value)} />
            </label>
            <button disabled={!review || !!busy} onClick={() => { patch({ review }, "შეფასება დაემატა"); setReview(""); }}>შეფასების დამატება</button>
            <label>ფასი ₾<input type="number" value={price} onChange={(e) => setPrice(e.target.value)} /></label>
            <div className="actions">
              <button disabled={!(Number(price) > 0) || !!busy} onClick={() => patch({ price_gel: Number(price) }, "ფასი შეიცვალა")}>ფასის შეცვლა</button>
              <button disabled={!!busy} onClick={() => patch({ in_stock: !row.in_stock }, "მარაგი შეიცვალა")}>{row.in_stock ? "მარაგის ამოწურვა" : "მარაგში დაბრუნება"}</button>
            </div>
            {note && <p className="note">{note}</p>}
          </>)}
          <ErrorLine text={error || products.error} />
        </Card>
      </div>
    </div>
  );
}
