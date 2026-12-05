import { Check, Moon, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import mandatoMark from "./assets/mandato/mandato-logomark.svg";
import { hrefOf, resolve, SECTIONS, type Section } from "./routes";
import Bank from "./screens/Bank";
import Bell from "./screens/Bell";
import Dashboard from "./screens/Dashboard";
import Home from "./screens/Home";
import Lab from "./screens/Lab";
import Limits from "./screens/Limits";
import Merchant from "./screens/Merchant";
import Wallet from "./screens/Wallet";
import Orders from "./screens/Orders";
import User from "./screens/User";
import { LoginGate } from "./ui";

function Mark() {
  return <img className="mark" src={mandatoMark} width={32} height={32} alt="" />;
}

/** On a narrow screen the sub-tabs scroll: the one you are on is brought into view. */
function SubNav({ section, sub, subs, name }: { section: string; sub: string; subs: [string, string][]; name: string }) {
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = bar.current, on = box?.querySelector<HTMLElement>(".on");
    if (box && on) box.scrollLeft = on.offsetLeft - box.offsetLeft - (box.clientWidth - on.clientWidth) / 2;
  }, [section, sub]);
  return (
    <div className="subnav" role="navigation" aria-label={name} ref={bar}>
      {subs.map(([id, label]) => <a key={id} href={`#/${section}/${id}`} className={id === sub ? "on" : ""} aria-current={id === sub ? "page" : undefined}>{label}</a>)}
    </div>
  );
}

type Theme = "night" | "day";
const storedTheme = (): Theme => {
  try { return localStorage.getItem("mandato.theme") === "night" ? "night" : "day"; } catch { return "day"; }
};

function ThemeSwitch() {
  const [theme, setTheme] = useState<Theme>(storedTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("mandato.theme", theme); } catch { /* private window: the choice lasts this visit */ }
  }, [theme]);
  return (
    <button className="theme" onClick={() => setTheme(theme === "night" ? "day" : "night")}
            aria-label={theme === "night" ? "დღის თემა" : "ღამის თემა"}>{theme === "night" ? <Sun size={16} aria-hidden /> : <Moon size={16} aria-hidden />}</button>
  );
}

const current = () => {
  const route = resolve(window.location.hash);
  if (route.redirect) window.history.replaceState(null, "", route.redirect);
  return route;
};

export default function App() {
  const [route, setRoute] = useState(current);
  const [llm, setLlm] = useState("");
  const [model, setModel] = useState("");
  useEffect(() => {
    const sync = () => { setRoute(current()); window.scrollTo({ top: 0 }); };
    window.addEventListener("hashchange", sync);
    fetch("/health").then((r) => r.json()).then((h) => { setLlm(h.llm); setModel(h.agent_model); }).catch(() => setLlm("?"));
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const { section, sub } = route;
  const info = SECTIONS.find((s) => s.id === section);
  const screen = section === "home" ? <Home />
    : section === "lab" ? <Lab />
    : section === "customer" ? (sub === "bank-app" ? <LoginGate role="bank"><Bank /></LoginGate>
      : sub === "wallet" ? <Wallet /> : sub === "orders" ? <Orders /> : sub === "limits" ? <Limits /> : <User />)
    : section === "mandato" ? <Dashboard key={sub} tab={sub} />
    : <Merchant />;
  const gate = section === "lab" ? "user" : info?.login;
  return (
    <>
      <nav className="top">
        <a className="brand" href="#/">
          <Mark />
          <span><span className="word">Mandato AI</span> <small>3-D Secure AI აგენტებისთვის</small></span>
        </a>
        <div className="tabs" role="navigation" aria-label="როლები">
          {SECTIONS.map((s) => (
            <a key={s.id} href={hrefOf(s.id)} className={s.id === section ? "on" : ""} aria-current={s.id === section ? "page" : undefined}>
              {s.icon === "mark" ? <img src={mandatoMark} width={16} height={16} alt="" /> : <s.icon size={16} aria-hidden />} <em>{s.name}</em></a>
          ))}
        </div>
        <select className="role-select" aria-label="როლი" value={section === "lab" ? "" : section}
                onChange={(e) => { window.location.hash = hrefOf(e.target.value as Section); }}>
          {section === "lab" && <option value="">სცენარები</option>}
          {SECTIONS.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <span className="flags">
          <ThemeSwitch />
          <Bell />
          {llm === "offline" && <span className="flag warn" title="მოდელის გასაღები არ არის: მუშაობს მარტივი წესებით">AI გამორთულია</span>}
          {(llm === "gemini" || llm === "anthropic") && <span className="flag ai" title={model}>{llm === "gemini" ? "Gemini" : "Claude"} <Check size={13} aria-hidden /></span>}
        </span>
      </nav>
      {!!info?.subs.length && <SubNav section={section} sub={sub} subs={info.subs} name={info.name} />}
      <main className={`page-${section} page-${section}-${sub}`}>
        {gate ? <LoginGate key={gate} role={gate}>{screen}</LoginGate> : screen}
      </main>
    </>
  );
}
