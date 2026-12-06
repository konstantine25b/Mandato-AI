import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useAction, usePoll } from "../api";
import type { AgentRun, Mandate, ProfileView, Tasks } from "../types";
import { ErrorLine, gel } from "../ui";
import Review from "./Review";
import { me } from "./shared";
import Task from "./Task";
import TaskList from "./TaskList";
import { startAgent } from "./agent";

const EXAMPLES: [string, string][] = [
  ["საჩუქარი დისთვის", "დისთვის დაბადების დღის საჩუქარი მინდა, რამე ტექნიკა, 150 ლარამდე"],
  ["სპორტული ყურსასმენი", "სპორტული ყურსასმენი Soundcore Sport X20, 170 ლარამდე"],
  ["სათამაშო ძმისთვის", "ძმისთვის საჩუქარი 230 ლარამდე, რამე სათამაშო, ოღონდ ძვირიანი"],
];

interface Compiled { mandate: Mandate | null; questions: string[] }

const BUDGETS = [50, 100, 200, 500];
const KINDS: [string, string][] = [  // chip, and the words added to the request
  ["ტექნიკა", "ტექნიკა"], ["წიგნი", "წიგნი"], ["სათამაშო", "სათამაშო"], ["სპორტი", "სპორტული ინვენტარი"], ["სახლი", "სახლისთვის ნივთი"],
];
const AMOUNTS = /-?\d+(?:[.,]\d+)?\s*(?:ლარ\S*|₾|lar\S*|gel)/gi;

/** A question from the compiler, answered with one tap: the answer joins the request and it runs again. */
function Replies({ question, text, run, other }: { question: string; text: string; run: (next: string) => void; other: () => void }) {
  const money = /ბიუჯეტ|თანხა/.test(question);
  const kind = /რა ტიპის ნივთი/.test(question);
  if (!money && !kind) return null;
  // a question about an amount already there replaces it; a missing one is simply added
  const base = money && !question.startsWith("რა არის მაქსიმალური") ? text.replace(AMOUNTS, "").trim() : text.trim();
  return (
    <div className="chips" data-testid="replies">
      {money && BUDGETS.map((n) => <button type="button" key={n} onClick={() => run(`${base}, ${n} ლარამდე`)}>{n} ₾</button>)}
      {kind && KINDS.map(([name, words]) => <button type="button" key={name} onClick={() => run(`${base}, ${words}`)}>{name}</button>)}
      <button type="button" onClick={other}>სხვა…</button>
    </div>
  );
}

function NewTask({ profile, created, draft, open, drop }: {
  profile: ProfileView | null; created: (id: string) => Promise<void>;
  draft: Mandate | undefined; open: (id: string) => void; drop: (id: string) => void;
}) {
  const [text, setText] = useState(() => localStorage.getItem("mandato.request") ?? "");
  const [questions, setQuestions] = useState<string[]>([]);
  const box = useRef<HTMLTextAreaElement>(null);
  const { busy, error, run } = useAction();
  useEffect(() => localStorage.setItem("mandato.request", text), [text]);
  const p = profile?.profile;
  const compile = (request: string) => run("compile", async () => {
    setText(request);
    const out = await me.post<Compiled>("/api/mandates/compile", { user_text: request });
    setQuestions(out.mandate ? [] : out.questions);
    if (out.mandate) { setText(""); await created(out.mandate.id); }
  });
  return (
    <div className="home">
      <h2 className="ask-title">რა გიყიდოთ?</h2>
      <p className="lead">დაწერეთ ჩვეულებრივი სიტყვებით. აგენტი მოძებნის, თქვენ კი გადაწყვეტთ.</p>
      {draft && (
        <p className="continue" data-testid="continue-draft">
          <button className="quiet" onClick={() => open(draft.id)}>გაგრძელება: {draft.user_text}</button>
          <button className="drop" aria-label="მონახაზის წაშლა" onClick={() => drop(draft.id)}><X size={14} aria-hidden /></button>
        </p>
      )}
      <form className="card ask-box" onSubmit={(e) => { e.preventDefault(); compile(text); }}>
        <textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} rows={3} data-testid="request" autoFocus
                  placeholder="ვისთვის, რა, რამდენ ლარამდე, როდისთვის…" />
        <div className="chips">
          {EXAMPLES.map(([name, x], i) => <button type="button" key={x} aria-label={`მაგალითი ${i + 1}`} title={x} onClick={() => setText(x)}>{name}</button>)}
        </div>
        <button className="primary big wide" disabled={text.trim().length < 3 || !!busy}>
          {busy ? <><span className="spinner" /> ვეძებ…</> : "მოძებნე"}
        </button>
        {questions.length > 0 && (
          <div className="questions"><b>დამიზუსტეთ:</b>
            {questions.map((q) => (
              <div key={q}><p>{q}</p>
                <Replies question={q} text={text} run={compile} other={() => { setText(`${text.trim()}, `); box.current?.focus(); }} />
              </div>
            ))}
          </div>
        )}
        <ErrorLine text={error} />
      </form>
      {p && (
        <div className="standing">
          <span>თქვენი მუდმივი წესები:</span>
          <b>{p.autonomy === "suggest" ? "ჯერ შემომთავაზე" : "თავად იყიდე"}</b>
          <b>ერთ შესყიდვაზე ≤ {gel(p.per_purchase_limit_gel)}</b>
          <b>თვეში ≤ {gel(p.monthly_limit_gel)}</b>
          <b>PIN-ის გარეშე ≤ {gel(p.no_pin_limit_gel)}</b>
          <a href="#/customer/limits">შეცვლა</a>
        </div>
      )}
    </div>
  );
}

// the task this tab was looking at; forgotten on reload, so a fresh page follows the rule below
let lastViewed: string | null = null;

/** What opens by itself: the one asked for, else the newest that needs an answer, else the newest the agent is
 *  working on, else where the person just was. A finished task is never opened on a fresh page. */
async function opening(mandates: Mandate[]): Promise<string | null> {
  const known = (id: string | null) => mandates.find((m) => m.id === id)?.id ?? null;
  const asked = known(localStorage.getItem("mandato.open"));
  localStorage.removeItem("mandato.open");
  if (asked) return asked;
  const runs = await me.get<AgentRun[]>("/api/demo/agent/runs").catch(() => [] as AgentRun[]);
  const tasks = await me.get<Tasks>(tasksUrl(runs));
  return known(tasks.open) ?? known(lastViewed);
}

/** The task list, told which agents are working and which have run and stopped. */
function tasksUrl(runs: AgentRun[]) {
  const running = new Set(runs.filter((r) => r.status === "running").map((r) => r.mandate_id));
  const stopped = new Set(runs.map((r) => r.mandate_id).filter((id) => !running.has(id)));
  return `/api/tasks?searching=${[...running].join(",")}&finished=${[...stopped].join(",")}`;
}

/** The agent's own state in one line, with the way to stop it. */
function AgentLine({ profile, busy, pause }: { profile: ProfileView; busy: boolean; pause: () => void }) {
  const p = profile.profile;
  const held = profile.held_this_month_gel ?? 0;
  return (
    <p className={`agent-line ${p.paused ? "paused" : ""} ${held > 0 ? "has-held" : ""}`} data-testid="agent-line">
      <span className={`state ${p.paused ? "paused" : ""}`} aria-hidden />
      <span>{p.paused ? "აგენტი შეჩერებულია" : <>აგენტი ჩართულია<span className="amounts"><span className="sep"> · </span>{held > 0 && "დახარჯული "}<span data-testid="month-spent">{gel(profile.spent_this_month_gel)}</span>
        {held > 0 && <> · დაკავებული <span data-testid="month-held">{gel(held)}</span></>} / {gel(p.monthly_limit_gel)}</span></>}</span>
      {p.paused ? <a href="#/customer/limits">ჩართვა</a> : <button className="stop" disabled={busy} onClick={pause}>შეჩერება</button>}
    </p>
  );
}

export default function User() {
  const mandates = usePoll<Mandate[]>("user", "/api/mandates", 2000);
  const profile = usePoll<ProfileView>("user", "/api/user/profile", 3000);
  const runs = usePoll<AgentRun[]>("user", "/api/demo/agent/runs", 1500);
  const tasks = usePoll<Tasks>("user", tasksUrl(runs.data ?? []), 1500);
  const [selected, setSelected] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [sheet, setSheet] = useState(false);
  const { busy, error, run } = useAction();
  const started = useRef(false);
  useEffect(() => {
    if (!mandates.data || started.current) return;
    started.current = true;
    // the default only fills an empty choice: a task the person already tapped is not taken away
    opening(mandates.data).then((id) => setSelected((now) => now ?? id)).catch(() => undefined).finally(() => setReady(true));
  }, [mandates.data]);
  useEffect(() => { if (ready) lastViewed = selected; }, [ready, selected]);
  useEffect(() => {  // a notification or a ready-made situation asked to open its task
    const open = () => {
      const id = localStorage.getItem("mandato.open");
      if (id) { localStorage.removeItem("mandato.open"); setSelected(id); mandates.refresh(); }
    };
    window.addEventListener("mandato-open", open);
    return () => window.removeEventListener("mandato-open", open);
  }, [mandates.refresh]);
  useEffect(() => { window.scrollTo({ top: 0 }); }, [selected]);
  useEffect(() => {  // while the sheet is up, the page under its overlay stays still
    document.body.style.overflow = sheet ? "hidden" : "";
    return () => { document.body.style.overflow = ""; };
  }, [sheet]);
  const current = mandates.data?.find((m) => m.id === selected) ?? null;
  const refresh = async () => { await mandates.refresh(); await profile.refresh(); await tasks.refresh(); };
  const draft = current && ["draft", "pending_signature"].includes(current.status);
  const unfinished = mandates.data?.find((m) => m.status === "draft");
  const row = [...(tasks.data?.waiting ?? []), ...(tasks.data?.running ?? []), ...(tasks.data?.done ?? [])].find((t) => t.id === selected);
  const open = (id: string | null) => { setSelected(id); setSheet(false); };
  const drop = (id: string) => run("drop", async () => {
    await me.delete(`/api/mandates/${id}`);
    if (selected === id) setSelected(null);
    await mandates.refresh();
  });
  const pause = () => run("pause", async () => { await me.post("/api/user/profile/pause"); await refresh(); });
  const waiting = tasks.data?.waiting.length ?? 0;
  const agentLine = profile.data && <AgentLine profile={profile.data} busy={!!busy} pause={pause} />;
  return (
    <>
    <header className="agent-head"><h1>ჩემი აგენტი</h1></header>
    <div className="phone-tasks">
      {current && <button className="primary wide new-on-phone" onClick={() => open(null)}>+ ახალი დავალება</button>}
      <button className="wide tasks-button" onClick={() => setSheet(true)}>დავალებები{waiting > 0 && ` · ${waiting} გელოდებათ`}</button>
      {agentLine}
    </div>
    {sheet && (
      <div className="sheet tasks-overlay" role="dialog" aria-label="ჩემი დავალებები">
        <div className="task-sheet">
          <header><b>დავალებები</b><button className="icon" aria-label="დახურვა" onClick={() => setSheet(false)}><X size={16} aria-hidden /></button></header>
          <button className="primary wide" onClick={() => open(null)}>+ ახალი დავალება</button>
          <TaskList tasks={tasks.data} selected={selected} open={open} />
        </div>
      </div>
    )}
    <div className="app">
      <aside>
        {current && <button className="primary wide new-in-list" onClick={() => open(null)}>+ ახალი დავალება</button>}
        <TaskList tasks={tasks.data} selected={selected} open={open} />
        {agentLine}
        <ErrorLine text={error || mandates.error} />
      </aside>
      <div className="stage">
        {!ready ? <p className="empty">იტვირთება…</p> : !current
          ? <NewTask profile={profile.data} draft={unfinished} open={open} drop={drop} created={async (id) => { await refresh(); setSelected(id); }} />
          : draft ? <Review key={current.id} m={current} refresh={refresh}
                            start={() => startAgent(current.id)} />
          : <Task key={current.id} m={current} refresh={refresh} row={row} />}
      </div>
    </div>
    </>
  );
}
