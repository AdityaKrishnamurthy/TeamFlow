import { execFileSync } from "node:child_process";
import { mkdirSync, unlinkSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const FRONTEND_DIR = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const BACKEND_DIR = resolve(FRONTEND_DIR, "..", "backend");
const OPENAPI_PATH = resolve(FRONTEND_DIR, "openapi.json");
const SCHEMA_OUT_DIR = resolve(FRONTEND_DIR, "src", "lib", "api");

const schemaJson = execFileSync(
  "uv",
  ["run", "--project", BACKEND_DIR, "python", "scripts/export_openapi.py"],
  { cwd: BACKEND_DIR, encoding: "utf-8" },
);

mkdirSync(SCHEMA_OUT_DIR, { recursive: true });
writeFileSync(OPENAPI_PATH, schemaJson, "utf-8");

const cliBin = resolve(FRONTEND_DIR, "node_modules", "openapi-typescript", "bin", "cli.js");
try {
  execFileSync(
    process.execPath,
    [cliBin, "openapi.json", "-o", "src/lib/api/schema.d.ts"],
    { cwd: FRONTEND_DIR, stdio: "inherit" },
  );
} finally {
  try {
    unlinkSync(OPENAPI_PATH);
  } catch {
    // Ignore cleanup failures
  }
}
