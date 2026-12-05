/** Fallback facilitator on this machine, for when x402.org is unavailable. Devnet only. */
import { x402Facilitator } from "@x402/core/facilitator";
import { toFacilitatorSvmSigner } from "@x402/svm";
import { registerExactSvmScheme } from "@x402/svm/exact/facilitator";
import express from "express";
import type { KeyPairSigner } from "@solana/kit";
import { DEVNET_CAIP2, rpcUrl } from "./config.js";

export function createFacilitatorApp(feePayer: KeyPairSigner) {
  const facilitator = new x402Facilitator();
  registerExactSvmScheme(facilitator, { signer: toFacilitatorSvmSigner(feePayer, { defaultRpcUrl: rpcUrl() }), networks: DEVNET_CAIP2 });
  const app = express();
  app.use(express.json({ limit: "256kb" }));
  app.get("/health", (_req, res) => { res.json({ service: "devnet-facilitator" }); });
  app.get("/supported", (_req, res) => { res.json(facilitator.getSupported()); });
  for (const action of ["verify", "settle"] as const) {
    app.post(`/${action}`, async (req, res) => {
      try {
        const { paymentPayload, paymentRequirements } = req.body;
        res.json(await facilitator[action](paymentPayload, paymentRequirements));
      } catch (error) {
        res.status(400).json({ error: String((error as Error).message) });
      }
    });
  }
  return app;
}
