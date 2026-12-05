import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const core = process.env.CORE_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": core, "/health": core } },
});
