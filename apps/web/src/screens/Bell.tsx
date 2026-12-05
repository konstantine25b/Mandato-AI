import { Bell as BellIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { api, token, usePoll } from "../api";
import type { Note } from "../types";

function Panel({ close }: { close: () => void }) {
  const notes = usePoll<{ items: Note[]; unseen: number }>("user", "/api/notifications", 2000);
  useEffect(() => { api("user").post("/api/notifications/seen").catch(() => undefined); }, []);
  return (
    <div className="notes" role="dialog" aria-label="შეტყობინებები">
      {notes.data?.items.map((n) => (
        <button key={n.id} className={`${n.tone} ${n.done ? "done" : ""}`} onClick={() => {
          localStorage.setItem("mandato.open", n.mandate_id);
          window.location.hash = "#/customer/agent";
          window.dispatchEvent(new Event("mandato-open"));
          close();
        }}>
          <span>{n.done ? <s>{n.text}</s> : n.text}</span><small>{new Date(n.ts * 1000).toLocaleTimeString("ka-GE", { hour: "2-digit", minute: "2-digit", hour12: false })}</small>
        </button>
      ))}
      {!notes.data?.items.length && <p className="empty">შეტყობინება არ არის.</p>}
    </div>
  );
}

function Counter({ open, toggle }: { open: boolean; toggle: () => void }) {
  const notes = usePoll<{ unseen: number }>("user", "/api/notifications", 2000);
  const unseen = open ? 0 : notes.data?.unseen ?? 0;
  return (
    <button className="bell" onClick={toggle} aria-label={`შეტყობინებები (${unseen} ახალი)`} aria-expanded={open}>
      <BellIcon size={16} aria-hidden />{unseen > 0 && <b>{unseen}</b>}
    </button>
  );
}

export default function Bell() {
  const [signedIn, setSignedIn] = useState(!!token("user"));
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const sync = () => setSignedIn(!!token("user"));
    window.addEventListener("mandato-auth", sync);
    return () => window.removeEventListener("mandato-auth", sync);
  }, []);
  if (!signedIn) return null;
  return (
    <span className="bell-wrap">
      <Counter open={open} toggle={() => setOpen(!open)} />
      {open && <Panel close={() => setOpen(false)} />}
    </span>
  );
}
