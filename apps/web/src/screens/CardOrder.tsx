const ORDINAL = ["1-ლი", "მე-2", "მე-3", "მე-4", "მე-5", "მე-6"];

/** Which card is tried first. With a single card there is no order to show. */
export function Order({ chosen, id }: { chosen: string[]; id: string }) {
  const at = chosen.indexOf(id);
  return at < 0 || chosen.length < 2 ? null : <span className="order-badge">{ORDINAL[at] ?? at + 1}</span>;
}
