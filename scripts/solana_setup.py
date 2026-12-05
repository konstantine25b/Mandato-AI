"""Prepares the Solana devnet side of the demo. Safe to run again. TEST FUNDS ONLY.

    python scripts/solana_setup.py

1. creates the devnet keypairs that are missing (solana/keys/, never committed),
2. refuses to continue unless the RPC is devnet (genesis hash),
3. asks the devnet faucet for SOL, and creates the USDC token accounts,
4. writes the public addresses to .env.solana, from which the shop registry reads them,
5. says what the owner still has to do by hand, and shows the balances.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOLANA = ROOT / "solana"
NEEDED_USDC, NEEDED_SOL = 10.0, 0.02


def main() -> None:
    if shutil.which("npm") is None:
        raise SystemExit("Node.js is needed: brew install node")
    if not (SOLANA / "node_modules").exists():
        subprocess.run(["npm", "install", "--no-fund", "--no-audit"], cwd=SOLANA, check=True)
    done = subprocess.run(["npx", "tsx", "src/setup.ts"], cwd=SOLANA, capture_output=True, text=True, timeout=300)
    sys.stderr.write(done.stderr)
    if done.returncode:
        raise SystemExit("setup failed (see above)")
    report = json.loads(done.stdout.strip().splitlines()[-1])
    lines = ["# Public devnet addresses written by scripts/solana_setup.py. No secrets here.",
             f"SOLANA_ADDRESS_MANDATO={report['mandato']}", f"SOLANA_ADDRESS_FACILITATOR={report['facilitator']}",
             *(f"SOLANA_ADDRESS_{shop.upper()}={address}" for shop, address in report["shops"].items())]
    (ROOT / ".env.solana").write_text("\n".join(lines) + "\n")

    sol = report["balances"]["sol"]
    usdc = int(report["balances"]["usdc_units"]) / 1_000_000
    print("\nSolana devnet (test funds only)")
    print(f"  Mandato AI wallet   {report['mandato']}")
    for shop, address in report["shops"].items():
        print(f"  shop {shop:<14} {address}")
    print(f"  fallback facilitator {report['facilitator']} (only if x402.org is down)")
    print(f"\nMandato AI balance: {sol:.4f} SOL, {usdc:.2f} test USDC")
    if report.get("atas_missing"):
        print(f"Token accounts still to create (needs SOL first): {len(report['atas_missing'])}")
    elif report.get("ata_transaction"):
        print(f"Token accounts created: https://explorer.solana.com/tx/{report['ata_transaction']}?cluster=devnet")
    todo = []
    if sol < NEEDED_SOL:
        note = " (the automatic airdrop was refused)" if report.get("airdrop_error") else ""
        todo.append(f"SOL{note}: open https://faucet.solana.com, choose Devnet, paste\n      {report['mandato']}")
    if usdc < NEEDED_USDC:
        todo.append("test USDC (at least 10): open https://faucet.circle.com, choose USDC and Solana Devnet, paste\n"
                    f"      {report['mandato']}")
    if todo:
        print("\nTO DO BY HAND, then run this script again:")
        for number, line in enumerate(todo, start=1):
            print(f"  {number}. {line}")
    else:
        print("\nFunded. Next: python scripts/solana_check.py")


if __name__ == "__main__":
    main()
