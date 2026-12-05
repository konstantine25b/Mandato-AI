/** Mainnet is refused, always: by the cluster's genesis hash and by the network named in a payment. */
import { DEVNET_CAIP2, DEVNET_GENESIS, rpcUrl } from "./config.js";

export async function genesisOf(url: string): Promise<string> {
  const response = await fetch(url, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "getGenesisHash" }), signal: AbortSignal.timeout(15_000),
  });
  return ((await response.json()) as { result?: string }).result ?? "";
}

export async function assertDevnet(url = rpcUrl(), read: (url: string) => Promise<string> = genesisOf): Promise<string> {
  const genesis = await read(url);
  if (genesis !== DEVNET_GENESIS) throw new Error(`refusing to run: the RPC is not Solana devnet (genesis ${genesis || "unknown"})`);
  return genesis;
}

export function assertNetwork(network: string): void {
  if (network !== DEVNET_CAIP2) throw new Error(`refusing network ${network}: only Solana devnet is allowed`);
}
