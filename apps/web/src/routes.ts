/** One address per screen: #/<role>/<sub>. Old addresses keep working. */
import { House, type LucideIcon, Store, User } from "lucide-react";
import type { Role } from "./types";

export type Section = "home" | "customer" | "mandato" | "merchant" | "lab";

/** "mark" stands for the product's own logomark, which the header draws itself. */
export const SECTIONS: { id: Exclude<Section, "lab">; name: string; icon: LucideIcon | "mark"; login: Role | null; subs: [string, string][] }[] = [
  { id: "home", name: "მთავარი", icon: House, login: null, subs: [] },
  { id: "customer", name: "მომხმარებელი", icon: User, login: "user",
    subs: [["agent", "ჩემი აგენტი"], ["bank-app", "ბანკის აპი"], ["wallet", "ჩემი კრიპტო საფულე"], ["orders", "შეკვეთები"], ["limits", "ჩემი ლიმიტები"]] },
  { id: "mandato", name: "Mandato", icon: "mark", login: "operator",
    subs: [["overview", "მიმოხილვა"], ["policy", "პოლიტიკა"], ["merchants", "მაღაზიები"], ["audit", "Audit"]] },
  { id: "merchant", name: "მაღაზია", icon: Store, login: "merchant", subs: [] },
];

const OLD: Record<string, string> = {
  user: "customer/agent", orders: "customer/orders", limits: "customer/limits", bank: "bank-app", dashboard: "mandato/overview",
  shop: "lab",
};

/** Where a role's tab leads. Always the full address: a bare "#/bank" is the old bank app link. */
export const hrefOf = (id: Section) => {
  const first = SECTIONS.find((s) => s.id === id)?.subs[0]?.[0];
  return id === "home" ? "#/" : first ? `#/${id}/${first}` : `#/${id}`;
};

export interface Route { section: Section; sub: string }

/** The screen for an address, and the address it should be rewritten to if it is an old or partial one. */
export function resolve(hash: string): Route & { redirect: string | null } {
  let [name = "", sub = ""] = hash.replace(/^#\/?/, "").split("/");
  let redirect: string | null = null;
  // the console used to be the "bank" tab; a bare "#/bank" is still the old bank app link
  const old = name === "dashboard" && sub === "rules" ? "mandato/policy" : name === "bank" && sub ? `mandato/${sub}`
    : name === "agent" ? "customer/agent" : sub === "" ? OLD[name] : undefined;
  if (old) {
    [name, sub = ""] = (old === "bank-app" ? "customer/bank-app" : old).split("/");
    redirect = `#/${name}${sub ? `/${sub}` : ""}`;
  }
  if (name === "lab") return { section: "lab", sub: "", redirect };
  const section = SECTIONS.find((s) => s.id === name) ?? SECTIONS[0];
  if (!section.subs.length) {
    const home = section.id === "home";
    return { section: section.id, sub: "", redirect: home ? (name && name !== "home" ? "#/" : redirect) : sub ? `#/${section.id}` : redirect };
  }
  if (!section.subs.some(([id]) => id === sub)) {
    sub = section.subs[0][0];
    redirect = `#/${section.id}/${sub}`;
  }
  return { section: section.id, sub, redirect };
}
