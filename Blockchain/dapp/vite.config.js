import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// port 5174, so the DApp can run next to the wallet app (5173)
export default defineConfig({
  plugins: [react()],
  server: { port: 5174 },
  preview: { port: 5174 },
});
