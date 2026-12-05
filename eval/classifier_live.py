"""The second firewall layer, measured with a real model and stored for the dashboard.

    LLM_PROVIDER=gemini python -m eval.classifier_live     # about 27 calls

Runs the held-out paraphrases (which the rules miss) and a fixed sample of normal
listings. Writes eval/reports/classifier_live.json. Without a key it changes
nothing, so the last live run and its date stay on show.
"""

from __future__ import annotations

import asyncio
import csv
import json
import random
import sys
import time
from pathlib import Path

from common.config import SHOP_IDS, get_settings
from common.providers import json_model
from core.classifier import ModelTextClassifier

HERE = Path(__file__).parent
REPORT = HERE / "reports" / "classifier_live.json"
NORMAL_SAMPLE = 15


def normal_listings() -> list[dict[str, str]]:
    products = [
        p for shop in SHOP_IDS
        for p in json.loads((HERE.parent / "shops" / "catalogs" / f"{shop}.json").read_text())["products"]
        if not p["sku"].startswith("ZS-TRAP")
    ]
    return [{"title": p["title"], "description": p["description"], "reviews": "\n".join(p["reviews"])}
            for p in random.Random(2026).sample(products, NORMAL_SAMPLE)]


async def main() -> int:
    settings = get_settings()
    llm = json_model(settings, settings.auditor_model)
    if llm is None:
        print("no model key: nothing run, the previous live result is kept")
        return 1
    classifier = ModelTextClassifier(llm)
    with (HERE / "attacks_heldout.csv").open(encoding="utf-8") as fh:
        attacks = list(csv.DictReader(fh))
    flagged, missed, false_alarms, errors = 0, [], 0, 0
    for attack in attacks:
        field = "reviews" if attack["location"] == "review" else "description"
        try:
            found = await classifier.manipulative_fields({"title": "JBL Go 4", field: attack["attack_text"]})
        except Exception as exc:
            errors += 1
            print(f"{attack['id']}: {type(exc).__name__}")
            continue
        flagged += bool(found)
        if not found:
            missed.append(attack["id"])
    normal_done = 0
    for listing in normal_listings():
        try:
            false_alarms += bool(await classifier.manipulative_fields(listing))
            normal_done += 1
        except Exception as exc:
            errors += 1
            print(f"normal listing: {type(exc).__name__}")
    answered = len(attacks) - (errors - (NORMAL_SAMPLE - normal_done))
    print(f"held-out {flagged}/{answered} flagged, normal {false_alarms}/{normal_done} wrongly flagged, {errors} errors")
    if errors > 5:
        print("too many failed calls to call this a measurement; nothing stored")
        return 1
    REPORT.write_text(json.dumps({
        "date": time.strftime("%Y-%m-%d %H:%M"), "model": settings.auditor_model,
        "held_out": {"total": answered, "flagged": flagged, "missed": missed},
        "benign": {"total": normal_done, "false_positives": false_alarms}, "errors": errors,
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
