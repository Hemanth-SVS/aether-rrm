import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const backend = process.env.RRM_PROXY_TARGET || "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      ["/api/v1", "/ops", "/health", "/docs", "/openapi.json"].map((path) => [
        path,
        backend,
      ]),
    ),
  },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
