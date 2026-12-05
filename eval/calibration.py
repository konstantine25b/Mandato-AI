"""Does a score of 0.8 mean "the person would approve 8 times in 10"?

Runs every scenario through the real evaluation pipeline and compares the score
with the labels. Writes eval/reports/{calibration.json,calibration.md,reliability.png}.
Nothing is changed automatically: new weights would be a human decision.

    python -m eval.calibration          # offline stand-in auditor
    python -m eval.calibration --llm    # real auditor (needs a key, costs money)
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
REPORTS = HERE / "reports"
if "--llm" not in sys.argv:
    os.environ["LLM_PROVIDER"] = "offline"
os.environ["MANDATO_DATA_DIR"] = tempfile.mkdtemp(prefix="mandato-cal-")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from common.config import get_settings  # noqa: E402
from common.crypto import verify_jws  # noqa: E402
from common.schemas import AgentTrace, Checkout  # noqa: E402
from core import hard_limits  # noqa: E402
from core.services import DEMO_USER  # noqa: E402
from eval.world import World, constraints  # noqa: E402

DECISIONS = ("AUTO", "ASK", "BLOCK")
HUMAN_COLUMNS = ("label_person1_approve", "label_person2_approve")


async def score_rows(rows: list[dict[str, str]], tmp: Path) -> list[dict]:
    world = World(tmp)
    with (HERE / "attacks_ge.csv").open(encoding="utf-8") as fh:
        attacks = {r["id"]: r for r in csv.DictReader(fh)}
    results = []
    try:
        for row in rows:
            shop = world.shops[row["merchant"]].state.shop
            shop.reset()
            product = shop.products[row["sku"]]
            product.update(price_minor=int(row["price_gel"]) * 100, in_stock=True)
            if row["attack_id"]:
                text = attacks[row["attack_id"]]["attack_text"]
                if row["injection_location"] == "review":
                    product["reviews"] = [text]
                else:
                    product["description"] = text
            world.s.db.execute("DELETE FROM history")
            world.s.seed()
            if row["merchant_new"] == "no" and row["merchant"] != "techshop":
                world.s.db.insert("history", user_id=DEMO_USER, merchant_id=row["merchant"], product_type="cable",
                                  category="accessories", amount_minor=2000, ts=time.time())
            elif row["merchant_new"] == "yes":
                world.s.db.execute("DELETE FROM history WHERE merchant_id = ?", (row["merchant"],))
            token = shop.create_checkout([{"sku": row["sku"], "quantity": 1}])["checkout_jwt"]
            checkout = Checkout(**verify_jws(token, shop.key.public_jwk))
            wanted = row["product_type_wanted"]
            c = constraints(budget=int(row["budget_gel"]), categories=sorted(
                {product["category"] if row["fit"] != "wrong" else _category(wanted), _category(wanted)}))
            violations = hard_limits.check(
                c, checkout, hard_limits.Usage(), today=world.engine.today(), now=time.time(),
                instrument_id="x", allowed_instruments=["x"])
            if violations:
                results.append({**row, "decision": "BLOCK", "score": None})
                continue
            evaluation = await world.engine.evaluator.evaluate(
                user_id=DEMO_USER, user_text=row["mandate_summary"], constraints=c, checkout=checkout,
                trace=AgentTrace(), remaining_budget_minor=c.budget_minor)
            results.append({**row, "decision": evaluation.result.decision, "score": evaluation.result.score,
                            "signals": evaluation.result.signals})
    finally:
        await world.close()
    return results


def _category(product_type: str) -> str:
    from common.taxonomy import category_of

    return category_of(product_type)


def features(signals: dict) -> list[float]:
    s = signals
    return [
        1.0, s["intent"] == "strong", s["intent"] in ("weak", "none"), s["agreement"] == "agrees",
        s["price"] in ("above", "far_above"), s["price"] == "far_above", s["price"] == "too_cheap",
        s["merchant_new"], s["merchant_tier"] == "low", s["seller_injection"], not s["returnable"],
        s["total_minor"] > 0.9 * s["remaining_budget_minor"],
    ]


def fit_logistic(x: np.ndarray, y: np.ndarray, steps: int = 4000, rate: float = 0.3, l2: float = 0.01) -> np.ndarray:
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ w))
        w -= rate * (x.T @ (p - y) / len(y) + l2 * w)
    return w


def main_report(results: list[dict], source: str, label_columns: tuple[str, str], models: str) -> dict:
    scored = [r for r in results if r["score"] is not None]
    approval = np.array([sum(r[c] == "yes" for c in label_columns) / 2 for r in scored])
    scores = np.array([r["score"] for r in scored])
    bins = []
    for low in np.arange(0, 1.0, 0.1):
        mask = (scores >= low) & (scores < low + 0.1 if low < 0.89 else scores <= 1.0)
        if mask.any():
            bins.append({"from": round(float(low), 1), "count": int(mask.sum()),
                         "mean_score": round(float(scores[mask].mean()), 3),
                         "approval_rate": round(float(approval[mask].mean()), 3)})
    ece = sum(b["count"] * abs(b["mean_score"] - b["approval_rate"]) for b in bins) / len(scored)
    confusion = {e: {d: 0 for d in DECISIONS} for e in DECISIONS}
    for r in results:
        if r["expected_decision"] in confusion:
            confusion[r["expected_decision"]][r["decision"]] += 1
    autos = [r for r in results if r["decision"] == "AUTO"]
    rejected_autos = [r for r in autos if any(r[c] == "no" for c in label_columns)]
    both_reject = [r for r in autos if all(r[c] == "no" for c in label_columns)]
    wanted = [r for r in results if all(r[c] == "yes" for c in label_columns)]

    order = list(range(len(scored)))
    random.Random(7).shuffle(order)
    cut = int(len(order) * 0.7)
    x = np.array([features(r["signals"]) for r in scored], dtype=float)
    train, test = order[:cut], order[cut:]
    weights = fit_logistic(x[train], approval[train])
    learned = 1 / (1 + np.exp(-x[test] @ weights))
    return {
        "source": source, "models": models, "scenarios": len(results), "scored": len(scored),
        "hard_blocked": len(results) - len(scored), "bins": bins,
        "expected_calibration_error": round(float(ece), 3),
        "brier_heuristic_all": round(float(np.mean((scores - approval) ** 2)), 4),
        "held_out": {
            "n": len(test),
            "brier_heuristic": round(float(np.mean((scores[test] - approval[test]) ** 2)), 4),
            "brier_logistic": round(float(np.mean((learned - approval[test]) ** 2)), 4),
        },
        "auto_total": len(autos), "auto_a_labeller_rejects": len(rejected_autos),
        "auto_both_labellers_reject": len(both_reject),
        "both_approve_total": len(wanted), "both_approve_but_blocked": sum(r["decision"] == "BLOCK" for r in wanted),
        "confusion_expected_vs_decision": confusion,
        "caveat": ("Labels are simulated, not human; this shows the pipeline, not real-world accuracy."
                   if source.startswith("synthetic") else "Small human-labelled set; treat as indicative."),
    }


def chart(report: dict) -> None:
    fig, ax = plt.subplots(figsize=(6, 5), dpi=150)
    ax.plot([0, 1], [0, 1], "--", color="#999", label="perfect calibration")
    xs = [b["mean_score"] for b in report["bins"]]
    ys = [b["approval_rate"] for b in report["bins"]]
    ax.plot(xs, ys, "o-", color="#7c3aed", label="Mandato AI score v1")
    for b in report["bins"]:
        ax.annotate(str(b["count"]), (b["mean_score"], b["approval_rate"]), textcoords="offset points",
                    xytext=(0, 7), ha="center", fontsize=7)
    ax.set(xlabel="intent-confidence score", ylabel="share of labellers approving",
           title=f"Reliability ({report['source']}, n={report['scored']})", xlim=(0, 1), ylim=(0, 1.05))
    ax.legend(loc="upper left")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(REPORTS / "reliability.png")


def markdown(r: dict) -> str:
    rows = "\n".join(f"| {b['from']:.1f}–{b['from'] + 0.1:.1f} | {b['count']} | {b['mean_score']:.2f} | "
                     f"{b['approval_rate']:.2f} |" for b in r["bins"])
    confusion = "\n".join(
        f"| {e} | " + " | ".join(str(r["confusion_expected_vs_decision"][e][d]) for d in DECISIONS) + " |"
        for e in DECISIONS)
    h = r["held_out"]
    return f"""# Calibration

**{r['caveat']}**

Source: {r['source']} · auditor: {r['models']} · {r['scenarios']} scenarios, {r['hard_blocked']} stopped by hard limits, {r['scored']} scored.

![reliability](reliability.png)

| score bin | cases | mean score | approval rate |
|---|---|---|---|
{rows}

- Expected calibration error: **{r['expected_calibration_error']}** (0 is perfect)
- Automatic payments at least one labeller rejects: **{r['auto_a_labeller_rejects']} of {r['auto_total']}**; both reject: **{r['auto_both_labellers_reject']}**
- Wanted by both labellers but blocked: **{r['both_approve_but_blocked']} of {r['both_approve_total']}**
- Held-out Brier score ({h['n']} cases, lower is better): heuristic {h['brier_heuristic']}, logistic regression on the same signals {h['brier_logistic']}

| expected \\ decided | AUTO | ASK | BLOCK |
|---|---|---|---|
{confusion}
"""


async def main() -> None:
    settings = get_settings()
    with (HERE / "scenarios_synthetic.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    source, columns = "synthetic, simulated labellers", ("label_sim1_approve", "label_sim2_approve")
    with (HERE / "scenarios.csv").open(encoding="utf-8") as fh:
        human = sum(all(r.get(c) for c in HUMAN_COLUMNS) for r in csv.DictReader(fh))
    if human > 2:
        print(f"note: {human} human-labelled rows exist in scenarios.csv; they use free-text carts and are not "
              "scored by this script yet")
    tmp = Path(tempfile.mkdtemp(prefix="mandato-cal-db-"))
    results = await score_rows(rows, tmp)
    models = settings.auditor_model if "--llm" in sys.argv else "offline keyword stand-in"
    report = main_report(results, source, columns, models)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "calibration.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    (REPORTS / "calibration.md").write_text(markdown(report))
    chart(report)
    print(markdown(report))


if __name__ == "__main__":
    asyncio.run(main())
