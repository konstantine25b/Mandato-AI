/** The customer's tasks, grouped by what they need from the person. One line each; the history lives in Orders. */
import type { Tasks, TaskRow } from "../types";

const when = (seconds: number) => new Date(seconds * 1000)
  .toLocaleString("ka-GE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

export const Pill = ({ status, text }: { status: string; text: string }) => <span className={`pill ${status}`} data-testid="task-pill">{text}</span>;

function Row({ t, on, open }: { t: TaskRow; on: boolean; open: (id: string) => void }) {
  const d = t.display;
  return (
    <button className={`task ${on ? "on" : ""}`} title={`${t.text} · ${when(t.created_at)}`} onClick={() => open(t.id)} data-status={d.status}>
      <span className="what"><b>{d.title}</b>
        {d.product && <small>{d.product}{d.price && <> · <span data-testid="list-spent">{d.price}</span></>}</small>}</span>
      <Pill status={d.status} text={d.pill} />
    </button>
  );
}

export default function TaskList({ tasks, selected, open }: { tasks: Tasks | null; selected: string | null; open: (id: string) => void }) {
  if (!tasks) return null;
  const group = (id: string, name: string, rows: TaskRow[]) => rows.length > 0 && (
    <section className={`task-group ${id}`} data-testid={`group-${id}`}>
      <h3>{name}</h3>
      {rows.map((t) => <Row key={t.id} t={t} on={t.id === selected} open={open} />)}
    </section>
  );
  return (
    <nav className="tasks" aria-label="ჩემი დავალებები">
      {group("waiting", `გელოდებათ · ${tasks.waiting.length}`, tasks.waiting)}
      {group("running", "მიმდინარე", tasks.running)}
      {group("done", "დასრულებული", tasks.done)}
      {tasks.done.length > 0 && <a className="all-history" href="#/customer/orders">ყველა ისტორია → შეკვეთები</a>}
    </nav>
  );
}
