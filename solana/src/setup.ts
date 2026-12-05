/** Called by scripts/solana_setup.py: keys, a devnet check, an airdrop attempt, token accounts, balances. */
import { address, lamports } from "@solana/kit";
import { balances, createAtaInstruction, rpc, send, signerFrom, confirmed, ataOf } from "./chain.js";
import { addressOf, loadOrCreateKey, shopAddress, USDC_SHOPS } from "./config.js";
import { assertDevnet } from "./guard.js";

const report: Record<string, unknown> = {};
const say = (line: string) => process.stderr.write(`${line}\n`);

const mandato = await signerFrom(loadOrCreateKey("mandato"));
const facilitator = addressOf(loadOrCreateKey("facilitator"));
const shops = Object.fromEntries(USDC_SHOPS.map((s) => [s, shopAddress(s)]));
Object.assign(report, { mandato: mandato.address, facilitator, shops });
await assertDevnet();
say("devnet: confirmed by genesis hash");

let sol = (await balances(mandato.address)).sol;
if (sol < 0.05) {
  try {
    const sig = await rpc().requestAirdrop(address(mandato.address), lamports(1_000_000_000n)).send();
    await confirmed(sig, 45_000);
    sol = (await balances(mandato.address)).sol;
  } catch (error) {
    report.airdrop_error = String((error as Error).message).slice(0, 200);
  }
}
report.airdrop_needed = sol < 0.02;

const missing: string[] = [];
for (const owner of [mandato.address, ...Object.values(shops) as string[]]) {
  try { await rpc().getTokenAccountBalance(await ataOf(owner)).send(); } catch { missing.push(owner); }
}
if (missing.length && sol >= 0.02) {
  const instructions = [];
  for (const owner of missing) instructions.push(await createAtaInstruction(mandato, owner));
  report.ata_transaction = await send(mandato, instructions);
  report.atas_missing = [];
} else report.atas_missing = missing;
report.balances = await balances(mandato.address);
process.stdout.write(`${JSON.stringify(report)}\n`);
