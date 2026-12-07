import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const ROOT = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": resolve(ROOT, "src"),
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: [resolve(ROOT, "src/test/setup.ts")],
    include: ["src/**/__tests__/**/*.test.{ts,tsx}"],
  },
});
