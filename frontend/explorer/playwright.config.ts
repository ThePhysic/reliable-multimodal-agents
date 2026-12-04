import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";

const external = process.env.EVIDENCE_BASE_URL;
export default defineConfig({
  testDir: "..",
  testMatch: "explorer.spec.ts",
  workers: 1,
  use: {
    baseURL: external || "http://127.0.0.1:4180",
    channel: process.env.P8_BROWSER_CHANNEL || undefined,
  },
  webServer: external
    ? undefined
    : {
        command:
          "npx vite preview explorer --host 127.0.0.1 --port 4180 --strictPort",
        cwd: fileURLToPath(new URL("..", import.meta.url)),
        url: "http://127.0.0.1:4180/",
        reuseExistingServer: false,
      },
});
