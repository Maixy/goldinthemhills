import { defineConfig } from "vite";

// Runs are published to ../runs/<mode>/ (git-ignored). Serving ../runs as the public dir makes
// runs/goldpanning/index.json available at /goldpanning/index.json, and so on. Page routes
// (/goldpanning, /rockhounding) fall through to index.html, which reads the mode from the path.
export default defineConfig({
  publicDir: "../runs",
  server: { port: 5178 },
});
