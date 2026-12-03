import { defineConfig } from "@playwright/test";

const external = process.env.P8_BASE_URL;
export default defineConfig({
  testMatch: "workspace.spec.ts",
  timeout: 45_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: external || "http://127.0.0.1:4178",
    channel: process.env.P8_BROWSER_CHANNEL || undefined,
    viewport: { width: 1320, height: 880 },
  },
  webServer: external
    ? undefined
    : {
        command: "npm run preview -- --host 127.0.0.1 --port 4178 --strictPort",
        url: "http://127.0.0.1:4178",
        reuseExistingServer: false,
      },
});
