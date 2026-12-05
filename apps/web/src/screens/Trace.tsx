import { ArrowLeft, ArrowRight, Ban, Check, ClipboardList, FileText, Hourglass, MessageSquare, Search, ShieldCheck, ShoppingCart, Star, TriangleAlert, User, Wallet, X, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { BrandMark } from "../brands";
import type { AgentEvent, AgentRun, Proposal } from "../types";
import { Card, SHOPS } from "../ui";

interface Line { icon: LucideIcon; text: string; sub?: string; tone: string; brand?: boolean }

/** The agent's events in everyday words. `null` hides an event from the simple view. */
/** What Mandato AI's signer did, at the moment it did it. While the person is being asked there is nothing to say yet. */
function signing(e: AgentEvent, proposals: Proposal[]): Line | null {
  const p = proposals.find((x) => x.id === e.proposal_id);
  if (e.status === "AWAITING_APPROVAL" || e.status === "PROCESSING" || e.status === "UNKNOWN") return null;
  if (e.status === "CAPTURED") return p && !p.solana?.signature ? null : { icon: ShieldCheck, text: "Mandato AI-მ ხელი მოაწერა", tone: "verdict AUTO", brand: true };
  const why = e.status === "REJECTED" ? "თქვენ უარყავით" : p ? (p.stopped?.replace(/^Mandato AI-მ ხელი არ მოაწერა: /, "") ?? p.headline) : "";
  return { icon: Ban, text: `ხელი არ მოეწერა${why ? `: ${why}` : ""}`, tone: "verdict BLOCK", brand: true };
}

function plain(e: AgentEvent, proposals: Proposal[]): Line | null {
  if (e.type === "payment_required") return { icon: Wallet, text: `მაღაზიამ მოითხოვა ${(e.amount_usdc ?? 0).toFixed(2)} USDC (x402)`, tone: "", brand: true };
  if (e.type === "solana") return signing(e, proposals);
  const [server = "", tool = ""] = (e.tool ?? "").split("__");
  const shop = SHOPS[server] ?? server;
  if (e.type === "tool_result") {
    if (e.tool === "wait_for_user") return { icon: User, text: "თქვენი პასუხი მიღებულია", tone: "" };
    if (tool === "get_mandate") return { icon: ClipboardList, text: "წაიკითხა თქვენი წესები", sub: e.summary, tone: "" };
    if (tool === "search_products") {
      const none = e.summary?.startsWith("0 ");
      return { icon: Search, text: `${shop}: ${none ? "ვერაფერი იპოვა" : "მოძებნა"}`, sub: none ? undefined : e.summary, tone: none ? "faint" : "" };
    }
    if (tool === "get_product_details") return { icon: FileText, text: `${shop}: კითხულობს გამყიდველის აღწერას`, sub: e.summary, tone: "untrusted" };
    if (tool === "get_reviews") return { icon: Star, text: `${shop}: კითხულობს შეფასებებს`, sub: e.summary, tone: "untrusted" };
    if (tool === "create_checkout") return { icon: ShoppingCart, text: `${shop}: შეადგინა ${e.summary}`, tone: "" };
    if (tool === "request_payment") {
      const verdict = e.summary?.match(/AUTO|ASK|BLOCK/)?.[0] ?? "";
      const words: Record<string, string> = { AUTO: "Mandato AI: გადაიხადა", ASK: "Mandato AI: გკითხავთ", BLOCK: "Mandato AI: დაბლოკა" };
      return { icon: ShieldCheck, text: words[verdict] ?? `${e.summary}`, tone: `verdict ${verdict}` };
    }
    return null;
  }
  if (e.type === "thought") return { icon: MessageSquare, text: e.text ?? "", tone: "" };
  if (e.type === "waiting") return { icon: Hourglass, text: "ელოდება თქვენს პასუხს", tone: "verdict ASK" };
  if (e.type === "warning") return { icon: TriangleAlert, text: e.text ?? "", tone: "warn" };
  if (e.type === "tool_error") return { icon: Ban, text: e.error === "no such tool" ? `ცადა არარსებული ხელსაწყო: ${e.tool}` : `${shop}: მოქმედება ვერ შესრულდა`, sub: e.error === "no such tool" ? "ასეთი უფლება აგენტს არ აქვს" : e.error, tone: "warn" };
  if (e.type === "error") return { icon: X, text: e.text ?? "", tone: "warn" };
  if (e.type === "final") return { icon: Check, text: e.text ?? "", tone: "final" };
  return null;
}

const LineIcon = ({ icon: Icon }: { icon: LucideIcon }) => <Icon size={15} />;

const raw = (e: AgentEvent): Line => ({
  icon: e.type === "tool_call" ? ArrowRight : e.type === "final" ? Check : ArrowLeft,
  text: e.type === "tool_call" ? `${e.tool} ${e.args && Object.keys(e.args).length ? JSON.stringify(e.args) : ""}`
    : e.tool ? `${e.tool}: ${e.summary ?? e.error}` : e.text ?? e.type,
  tone: e.type === "final" ? "final" : "raw",
});

export default function Trace({ run, proposals = [] }: { run: AgentRun; proposals?: Proposal[] }) {
  const [technical, setTechnical] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => { if (list.current) list.current.scrollTop = list.current.scrollHeight; }, [run.id, run.events.length, technical]);
  const lines = run.events.map((e) => ({ seq: e.seq, line: technical ? raw(e) : plain(e, proposals) })).filter((x) => x.line);
  return (
    <Card title="აგენტის მუშაობა" extra={<span className={`flag ${run.mode === "hijacked" ? "danger" : ""}`}>{run.brain}</span>}>
      <label className="check toggle">
        <input type="checkbox" checked={technical} onChange={(e) => setTechnical(e.target.checked)} /> ტექნიკური ხედი (MCP გამოძახებები)
      </label>
      <ol className="trace" data-testid="trace" ref={list}>
        {lines.map(({ seq, line }) => (
          <li key={seq} className={line!.tone}>
            <i aria-hidden><LineIcon icon={line!.icon} /></i>
            <span>{line!.brand && <BrandMark brand="solana" size={14} />} {line!.text}{line!.sub && <small>{line!.sub}</small>}</span>
          </li>
        ))}
        {run.status === "running" && run.events.at(-1)?.type !== "waiting"
          && <li className="thinking"><i><span className="spinner" /></i><span>აგენტი მუშაობს…</span></li>}
      </ol>
    </Card>
  );
}
