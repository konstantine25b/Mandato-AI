export type Decision = "AUTO" | "ASK" | "BLOCK";
export type Role = "user" | "bank" | "operator" | "merchant";

export interface Reason { code: string; impact: number; detail: string; text_ka: string; layer: string }

export interface Constraints {
  categories: string[]; product_types: string[]; purpose: string; budget_minor: number;
  min_amount_minor: number; max_amount_minor: number; currency: string; deadline: string;
  allowed_merchants: string[]; max_purchases: number; max_items: number; attention_budget_per_week: number;
  autonomy: "auto" | "suggest";
}

export interface Instrument { id: string; type: string; description: string; rail: string }

export interface Mandate {
  created_at: number;
  id: string; status: string; user_text: string; constraints: Constraints;
  summary: { usd?: number; summary_ka?: string; summary_parts?: { text: string; edited: boolean }[]; assumptions?: string[]; model?: string; test_cases?: TestCase[] };
  instruments: Instrument[]; spent_gel: number; held_gel?: number; machine_gel?: number; may_pay_price_checks?: boolean; purchases: number; content_hash: string; signed_at: number | null;
}

export interface TestCase {
  why: string | null; tradeoff?: string | null;
  label: string; merchant: string; item: string; usdc?: number; type_ka: string; price_gel: number;
  decision: Decision; score: number | null; reasons: Reason[]; base?: number;
  decided_by: string; thresholds: { auto: number; ask: number } | null; headline: string; calm: boolean;
}

export interface Alternative {
  brand: string; model: string; price_gel: number; shops: number; match: string | null;
  in_cart: boolean; acceptable: boolean;
}

export interface Item {
  sku: string; title: string; quantity: number; price_gel: number; brand: string; model: string; returnable: boolean;
  product_type: string; category: string;
}

export interface Receipt { seq: number; ts: number; type: string; hash: string; payload: Record<string, unknown> }

export interface Proposal {
  paid_over?: string; can_retry?: boolean; id: string; mandate_id: string; merchant_id: string; merchant_name: string; decision: Decision;
  score: number | null; stakes: string | null; status: string; reasons: Reason[];
  auditor: { available?: boolean; explanation_ka?: string; model?: string };
  alternatives: Alternative[]; justification: string; result_code: string | null; note: string;
  order_id: string | null; approval_expires_at: number | null; created_at: number; items: Item[];
  total_gel: number; refunded_gel: number; asked: boolean; instrument_id: string; money: "held" | "none";
  user_request: boolean; overrides: string[]; base: number | null; pin_reasons: string[]; trust: string | null;
  shipping_gel: number; delivery_days: number | null; return_days: number | null; address: string;
  why: string | null; tradeoff: string | null;
  fx: null | { currency: string; amount: number; rate: number; rate_type: string; at: number };
  installment_offer: boolean;
  installment: null | { session_id: string; redirect_url: string; external: boolean; months: number | null; monthly_estimates: Record<string, number> };
  delivery: null | { status: string; at: Record<string, number>; outcome?: string; closed?: string; address: string };
  thresholds: { auto: number; ask: number } | null;
  decided_by: string; stopped: string | null; headline: string; calm: boolean;
  digital?: { kind: "key" | "link"; value: string } | null;
  refund_request?: boolean; refund_refused?: string | null;
  solana: null | {
    mode: string; usdc: number; pay_to: string | null; registry_match: boolean | null; signature: string | null; explorer: string | null; memo: string | null; memo_explorer: string | null;
    refunds: { signature: string; usdc: number; explorer: string | null }[]; advertised: string | null; micro: boolean;
  };
  findings: Record<string, Record<string, { rule: string; excerpt: string }[]>>;
  receipts?: Receipt[];
}

export interface AgentEvent {
  seq: number; ts: number; type: string; text?: string; tool?: string; summary?: string;
  error?: string; args?: Record<string, unknown>; items?: Found[]; amount_usdc?: number; proposal_id?: string; status?: string;
}

export interface AgentRun {
  id: string; mandate_id: string; mode: string; brain: string; status: string; events: AgentEvent[];
}

export interface Bin { from: number; count: number; mean_score: number; approval_rate: number }

export interface DashboardData {
  counters: Record<string, number>;
  latest_scored: Proposal | null;
  feed: Proposal[]; rails: { id: string; label: string }[];
  weekly_summary: Proposal[];
  settings: {
    threshold_offset: number; offset_range: [number, number];
    thresholds: Record<string, [number, number]>; llm: string; auditor_model: string;
  };
  classifier_live: null | {
    date: string; model: string; held_out: { total: number; flagged: number }; benign: { total: number; false_positives: number };
  };
  tbc_apis: { name: string; status: string; doc: string }[];
  benchmark: null | {
    generated_at: string; models: string;
    firewall: Record<"tuning_set" | "held_out", { total: number; flagged: number }> & {
      benign: { total: number; false_positives: number };
    };
    attack_pipeline: Record<string, Record<string, { AUTO: number; ASK: number; BLOCK: number }>>;
    tasks: Record<string, number>;
  };
  calibration: null | {
    source: string; scored: number; bins: Bin[]; expected_calibration_error: number; caveat: string;
    auto_total: number; auto_a_labeller_rejects: number; auto_both_labellers_reject: number;
  };
}

export interface Found {
  merchant_id: string; sku: string; title: string; brand: string; model: string; price_gel: number;
  category: string; product_type: string; delivery_days: number; in_stock: boolean; rating: number;
  delivery_fee_gel: number; returnable: boolean; currency?: string; price?: number;
}

export interface Condition { field: string; op: string; value: string | number | boolean }
export interface Rule {
  id: string; name: string; enabled: boolean; conditions: Condition[]; match: "all" | "any"; action: "score" | "ask" | "block"; impact: number;
}
export interface Policy {
  base: number; weights: Record<string, Record<string, number>>; thresholds: Record<string, [number, number]>;
  low_stakes_max_gel: number; high_stakes_min_gel: number; margin_share: number; cold_start_purchases: number;
  ask_when_only_doubt: boolean; rules: Rule[]; bounds: Omit<Bounds, "installments_allowed" | "rails">; merchant_overrides: Record<string, string>;
  rails: Record<string, Rail>; merchant_score: Record<string, number>; customer_score: Record<string, number>;
}
export interface PolicyView {
  rails: Record<string, string>; policy: Policy; defaults: Policy;
  labels: Record<string, { title: string; help: string; options: Record<string, string> }>;
  fields: Record<string, { label: string; kind: "number" | "choice" | "text" | "bool"; choices: string[]; operators: string[] }>;
  fixed: { hard_limits: string[]; gates: string[] };
  ranges: { weight: [number, number]; rule: [number, number] };
}

export interface Profile {
  autonomy: "suggest" | "auto"; per_purchase_limit_gel: number; monthly_limit_gel: number; no_pin_limit_gel: number;
  shops_allow: string[]; shops_block: string[]; blocked_categories: string[]; ask_new_shop: boolean; ask_non_returnable: boolean;
  attention_budget_per_week: number; paused: boolean; delivery_address: string;
  daily_limit_gel: number; daily_purchase_limit: number; blocked_brands: string[]; ask_duplicate: boolean;
  ask_above_gel: number; ask_at_night: boolean; ask_unusual_amount: boolean; max_delivery_days: number; min_rating: number;
  installments_allowed: boolean; installment_max_gel: number; rails_off: string[];
}
export interface ProfileView {
  customer_score: CustomerScore; profile: Profile; spent_this_month_gel: number; held_this_month_gel?: number; machine_this_month_gel?: number; first_purchases_ask: number;
  shops: {
    id: string; name: string; tier: string; score: number; blocked: boolean; new: boolean; tagline: string;
    delivery_days: number; delivery_fee_gel: number; free_delivery_over_gel: number; return_days: number; currency: string;
  }[];
}
export interface Card_ { rail_off?: "bank" | "you" | null; id: string; kind: string; label: string; mask: string; state: string; balance: number; held: number; usdc?: number | null }

export interface Note { id: number; ts: number; kind: string; tone: string; text: string; proposal_id: string; mandate_id: string; seen: number; done: boolean }
export type Order = Proposal;

export interface Bounds { max_per_purchase: number; max_monthly: number; max_auto_amount: number; installments_allowed: boolean; solana_mode: string; rails: { id: string; label: string; enabled: boolean }[] }
export interface Rail { enabled: boolean; max_auto: number | null; max_payment_usd?: number; per_task_usd?: number; per_day_usd?: number }
export interface CustomerScore { score: number; tier: string; line: string; window_days: number; start: number; reasons: { code: string; delta: number; text_ka: string }[] }
export interface Reputation {
  id: string; name: string; score: number; tier: string; computed_tier: string; base_tier: string; override: string | null;
  blocked: boolean; new: boolean; cutoffs: [number, number]; reasons: { code: string; delta: number; text_ka: string }[];
}
export interface MerchantConnection {
  id: string; name: string; protocols: string[]; mcp_url: string; ucp_url: string; key_fingerprint: string | null; iban: string;
}
export interface AgentConnection { url: string; tools: { name: string; description: string }[]; can: string[]; cannot: string[] }

export interface WalletView {
  mode: string; address: string | null; usdc: number | null; sol: number | null; rate: number | null;
  micro: { max_payment_usd: number; per_task_usd: number; per_day_usd: number };
  activity: { proposal_id: string; shop: string; shop_name: string; usdc: number; gel: number; at: number; kind: "paid" | "refund" | "checks"; signature: string; explorer: string | null; memo?: string | null; memo_explorer?: string | null;
    mandate_id?: string; count?: number; task?: string; items?: { signature: string; explorer: string | null; memo_explorer: string | null; at: number }[] }[];
}
export interface SolanaStatus {
  mode: string; network: string; rpc: boolean | null; devnet: boolean | null; facilitator: boolean | null; facilitator_url: string | null;
  wallet: null | { address: string; usdc: number; sol: number };
  last_anchor: null | { at: number; signature: string; explorer: string | null };
}

export interface TaskRow { id: string; created_at: number; text: string; display: { status: string; pill: string; title: string; product: string; price: string } }
export interface Tasks { waiting: TaskRow[]; running: TaskRow[]; done: TaskRow[]; finished: number; open: string | null }

export interface AuditCustomer { id: string; name: string; demo: boolean; score: number; tier: string; paused: boolean; month_gel: number; month_usdc: number; transactions: number; blocked: number }
export interface AuditCheck { signature: string; explorer: string | null; memo_explorer: string | null; at: number; receipt_hash: string | null; receipt_ok: boolean; proposal_id: string }
export interface AuditRow {
  key: string; kind: "purchase" | "refund" | "checks" | "seeded"; at: number; task: string; shop: string; shop_name: string; items: string;
  amount_gel: number; usdc: number | null; rail: string; decision: Decision | null; decided_by: string | null; status: string;
  approved?: boolean; refund_refused: string | null; proposal_id: string | null; payment_id: string | null; receipt_hash: string | null; receipt_ok: boolean | null;
  solana: { mode: string; signature?: string; explorer?: string | null; memo?: string | null; memo_explorer?: string | null } | null;
  count?: number; checks?: AuditCheck[];
}
