import { signerFrom } from "./chain.js";
import { facilitatorPort, loadOrCreateKey } from "./config.js";
import { createFacilitatorApp } from "./facilitator.js";
import { assertDevnet } from "./guard.js";

await assertDevnet();
createFacilitatorApp(await signerFrom(loadOrCreateKey("facilitator"))).listen(facilitatorPort(), "127.0.0.1",
  () => console.log(`devnet facilitator on :${facilitatorPort()}`));
