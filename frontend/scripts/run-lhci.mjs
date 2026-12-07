import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const FRONTEND_DIR = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const lhciBin = resolve(FRONTEND_DIR, "node_modules", "@lhci", "cli", "src", "cli.js");

const env = { ...process.env };
if (!env.CHROME_PATH) {
  env.CHROME_PATH = chromium.executablePath();
}

execFileSync(process.execPath, [lhciBin, "autorun"], {
  cwd: FRONTEND_DIR,
  env,
  stdio: "inherit",
});
