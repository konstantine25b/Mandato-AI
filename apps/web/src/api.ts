import { useCallback, useEffect, useRef, useState } from "react";
import { inGeorgian } from "./errors";
import type { Role } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

// Logins are shared by all tabs and survive reloads (they expire after 12 hours).
const key = (role: Role) => `mandato.token.${role}`;
window.addEventListener("storage", () => window.dispatchEvent(new Event("mandato-auth")));
const secondsLeft = (value: string) => Number(value.split(".")[1]) - Date.now() / 1000;  // role.expiry.signature
/** An expired session counts as none, so a stale one never stands in the way of a new one. */
export const token = (role: Role) => {
  const value = localStorage.getItem(key(role));
  if (value && !(secondsLeft(value) > 0)) { localStorage.removeItem(key(role)); return null; }
  return value;
};
export const logout = (role: Role) => {
  localStorage.removeItem(key(role));
  window.dispatchEvent(new Event("mandato-auth"));
};

/** A PIN that was just accepted also opens the bank app for ten minutes. Paying there still asks for it. */
export async function rememberPin(pin: string) {
  const open = token("bank");
  if (!pin || (open && secondsLeft(open) > 600)) return;  // a normal bank login lasts longer than this one would
  try {
    const out = await request<{ token: string }>("POST", "/api/auth/login", { role: "bank", secret: pin, short: true }, "bank", false);
    localStorage.setItem(key("bank"), out.token);
    window.dispatchEvent(new Event("mandato-auth"));
  } catch { /* the bank app will simply ask */ }
}

export async function login(role: Role, secret: string) {
  const out = await request<{ token: string }>("POST", "/api/auth/login", { role, secret }, role, false);
  localStorage.setItem(key(role), out.token);
  window.dispatchEvent(new Event("mandato-auth"));
}

async function request<T>(method: string, path: string, body: unknown, role: Role, withToken = true): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["content-type"] = "application/json";
  const current = token(role);
  if (withToken && current) headers.authorization = `Bearer ${current}`;
  let response: Response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "სერვერთან კავშირი ვერ მოხერხდა");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && withToken && /session|login/.test(String(data.detail))) logout(role);
    const detail = typeof data.detail === "string" ? data.detail
      : Array.isArray(data.detail) ? data.detail.map((d: { msg: string }) => d.msg.replace("Value error, ", "")).join("; ")
      : String(response.statusText);
    throw new ApiError(response.status, inGeorgian(detail));
  }
  return data as T;
}

export const api = (role: Role) => ({
  get: <T,>(path: string) => request<T>("GET", path, undefined, role),
  post: <T,>(path: string, body: unknown = {}) => request<T>("POST", path, body, role),
  put: <T,>(path: string, body: unknown) => request<T>("PUT", path, body, role),
  patch: <T,>(path: string, body: unknown) => request<T>("PATCH", path, body, role),
  delete: <T,>(path: string) => request<T>("DELETE", path, undefined, role),
});

/** Poll a GET endpoint; keeps the last good value while reporting errors. */
export function usePoll<T>(role: Role, path: string | null, interval = 1500) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const refresh = useCallback(async () => {
    if (!path) return;
    const mine = ++generation.current;
    try {
      const next = await api(role).get<T>(path);
      if (mine === generation.current) { setData(next); setError(""); }
    } catch (e) {
      if (mine === generation.current) setError((e as Error).message);
    }
  }, [role, path]);
  useEffect(() => {
    setData(null);
    refresh();
    const timer = setInterval(refresh, interval);
    return () => clearInterval(timer);
  }, [refresh, interval]);
  return { data, error, refresh };
}

/** Run a button action with a busy flag and a visible error. */
export function useAction() {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const run = async (name: string, work: () => Promise<unknown>) => {
    setBusy(name);
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(""); }
  };
  return { busy, error, run };
}
