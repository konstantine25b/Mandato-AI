import { me } from "./shared";

/** Start the shopping agent. The test panel can ask for the next run to be the hijacked one. */
/** "hijacked" from the lab applies to whatever starts next; "hijacked:<task>" from a ready-made situation only to its task. */
export const willBeHijacked = (mandateId: string) => {
  const next = localStorage.getItem("mandato.nextAgent");
  return next === "hijacked" || next === `hijacked:${mandateId}`;
};

export async function startAgent(mandateId: string, mode?: string) {
  const chosen = mode ?? (willBeHijacked(mandateId) ? "hijacked" : "shopper");
  if (!mode) localStorage.removeItem("mandato.nextAgent");
  await me.post("/api/demo/agent/runs", { mandate_id: mandateId, mode: chosen });
}
