import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the API runs on :8000 and Vite proxies /api (including the SSE stream) to it,
// so the browser talks to a single origin and no CORS configuration is needed.
const apiTarget = process.env.NEXUS_API_PROXY ?? "http://localhost:8000";
const proxy = {
  "/api": { target: apiTarget, changeOrigin: false },
  "/docs": { target: apiTarget, changeOrigin: false },
  "/openapi.json": { target: apiTarget, changeOrigin: false },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy },
  build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 900 },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    restoreMocks: true,
  },
});
