import { defineConfig } from "vite";

// Runs are published to ../runs (git-ignored). Serving that folder as the public dir
// makes runs/index.json and runs/<id>/results.json available at /index.json and /<id>/results.json.
export default defineConfig({
  publicDir: "../runs",
  server: { port: 5178 },
});
