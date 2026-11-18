import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  // the Flask server serves the built app at /app/, the dev server uses the same path
  base: "/app/",
  server: {
    port: 5173,
    // Send API and gateway calls to Flask, so there are no CORS problems.
    // changeOrigin: false keeps the Host header (localhost:5173), so the links
    // Flask builds (checkout page, back to the dashboard) point to this dev server.
    proxy: Object.fromEntries(
      ["/api", "/gateway", "/mock-gateway", "/docs", "/openapi.yaml"].map((path) => [
        path,
        { target: backend, changeOrigin: false },
      ])
    ),
  },
});
