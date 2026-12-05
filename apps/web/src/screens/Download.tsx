/** MOCK digital goods: a download that is only a test link, or a made-up licence key. The raw link is never shown. */
import { Check, Copy, Download as Arrow } from "lucide-react";
import { useState } from "react";

export default function Download({ digital, short = false }: { digital: { kind: "key" | "link" | string; value: string }; short?: boolean }) {
  const [copied, setCopied] = useState(false);
  if (digital.kind !== "key") {
    return <button type="button" className={short ? "get short" : "get"} disabled title="სატესტო ბმული"><Arrow size={14} aria-hidden /> ჩამოტვირთვა</button>;
  }
  return (
    <span className="licence">
      <code title={digital.value}>{short ? `${digital.value.slice(0, 9)}…` : digital.value}</code>
      <button type="button" className="icon" aria-label="გასაღების კოპირება" onClick={() => {
        navigator.clipboard.writeText(digital.value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => undefined);
      }}>{copied ? <Check size={13} aria-hidden /> : <Copy size={13} aria-hidden />}</button>
    </span>
  );
}
