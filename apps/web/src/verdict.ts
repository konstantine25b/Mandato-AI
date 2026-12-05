/** A decision as the console words it, in the third person. It never claims money moved, or that the
 *  customer said yes, when that did not happen. Plain logic: the tests run it as it is. */
export function verdictText(decision: string, status: string, who?: string | null, approved?: boolean): string {
  const WHO: Record<string, string> = { mandato: "Mandato AI", customer: "მომხმარებლის ლიმიტი", user_limit: "მომხმარებლის ლიმიტი",
    bank_policy: "ბანკის წესი", firewall: "Firewall" };
  const PAID = ["CAPTURED", "REFUNDED", "PARTIALLY_REFUNDED", "REFUND_REQUESTED"];
  const UNPAID: Record<string, string> = { DECLINED: "ბანკმა უარი თქვა", MERCHANT_FAILED: "მაღაზიამ ვერ მიიღო", CANCELLED: "გაუქმდა",
    FAILED: "შეცდომა", EXPIRED: "ვადა გავიდა", RELEASE_PENDING: "ბლოკი იხსნება", REJECTED: "გაუქმდა" };
  if (decision === "BLOCK") return `დაბლოკა · ${WHO[who ?? ""] ?? "Mandato AI"}`;
  const paid = PAID.includes(status);
  if (decision === "AUTO") {
    if (paid) return "გადაიხადა · Mandato AI";
    return UNPAID[status] ? `არ გადაიხადა · ${UNPAID[status]}` : "მოწმდება · Mandato AI";
  }
  const yes = paid || (approved ?? who === "user_approval");
  if (status === "REJECTED") return "ჰკითხა · უარყო მომხმარებელმა";
  if (status === "AWAITING_APPROVAL") return "ჰკითხა · ელოდება პასუხს";
  if (status === "EXPIRED") return "ჰკითხა · პასუხი არ მოსულა";
  if (yes) return "ჰკითხა · დაადასტურა მომხმარებელმა";
  return UNPAID[status] ? `არ გადაიხადა · ${UNPAID[status]}` : "ჰკითხა";
}
