/** What an agent is plugged into, what it may do and what it never can. */
import { Check, X } from "lucide-react";
import { usePoll } from "../api";
import type { AgentConnection } from "../types";
import { ErrorLine } from "../ui";

export default function Connection() {
  const { data, error } = usePoll<AgentConnection>("user", "/api/agent/connection", 15000);
  if (!data) return <ErrorLine text={error} />;
  return (
    <>
      <p>ნებისმიერი აგენტი, რომელიც MCP-ს იცნობს, აქ უკავშირდება: <code data-testid="gateway">{data.url}</code></p>
      <table className="tools"><thead><tr><th>ხელსაწყო</th><th>რას აკეთებს</th></tr></thead>
        <tbody>{data.tools.map((t) => <tr key={t.name}><td><code>{t.name}</code></td><td>{t.description}</td></tr>)}</tbody></table>
      <div className="can">
        <div><h3>შეუძლია</h3><ul>{data.can.map((x) => <li key={x} className="yes"><Check size={16} aria-hidden />{x}</li>)}</ul></div>
        <div><h3>არ შეუძლია</h3><ul>{data.cannot.map((x) => <li key={x} className="no"><X size={16} aria-hidden />{x}</li>)}</ul></div>
      </div>
    </>
  );
}
