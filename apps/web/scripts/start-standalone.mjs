// Runs the production build produced by `output: "standalone"` (what the Docker image runs).
import { cpSync, existsSync } from "node:fs";
import { spawn } from "node:child_process";

const out = ".next/standalone";
if (!existsSync(`${out}/server.js`)) {
  console.error("No standalone build found. Run `npm run build` first.");
  process.exit(1);
}
cpSync(".next/static", `${out}/.next/static`, { recursive: true });
if (existsSync("public")) cpSync("public", `${out}/public`, { recursive: true });
spawn(process.execPath, ["server.js"], { cwd: out, stdio: "inherit", env: { PORT: "3000", ...process.env } })
  .on("exit", (code) => process.exit(code ?? 0));
