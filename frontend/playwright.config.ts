import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const work = (process.env.RRM_E2E_DIR ??= mkdtempSync(
  join(tmpdir(), "rrm-e2e-"),
).replaceAll("\\", "/"));
const python =
  process.env.RRM_TEST_PYTHON ??
  (process.platform === "win32"
    ? join(".venv", "Scripts", "python.exe")
    : "python");
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 90000,
  expect: { timeout: 15000 },
  use: { baseURL: "http://127.0.0.1:5186", reducedMotion: "reduce" },
  webServer: [
    {
      command:
        python + " -m uvicorn src.api.main:app --port 8016 --log-level warning",
      cwd: "..",
      url: "http://127.0.0.1:8016/health/ready",
      timeout: 90000,
      env: {
        RRM_LOG_LEVEL: "WARNING",
        DATABASE_URL: "sqlite:///" + work + "/test.db",
        RRM_REPLAY_DIR: work,
        RRM_DISABLE_BACKGROUND_SIM: "false",
        RRM_ENV: "development",
        RRM_DEV_AUTH_BYPASS: "true",
        SIMULATOR_INTERVAL_SECONDS: "3",
        NUMBER_OF_APS: "3",
      },
    },
    {
      command: "npm run dev -- --port 5186 --strictPort --host 127.0.0.1",
      url: "http://127.0.0.1:5186",
      env: { RRM_PROXY_TARGET: "http://127.0.0.1:8016" },
    },
  ],
});
