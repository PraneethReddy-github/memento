// Development: Vite dev server, main process bundle and Electron with the backend from backend/.venv.
import { spawn } from "node:child_process";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const server = await createServer({ root: `${root}apps/desktop`, configFile: `${root}apps/desktop/vite.config.ts` });
await server.listen();
await import("./build-main.mjs");
const { default: electron } = await import("electron");
const child = spawn(electron, [`${root}apps/desktop`, ...process.argv.slice(2)], {
  stdio: "inherit",
  env: { ...process.env, MEMENTO_DEV_SERVER: server.resolvedUrls.local[0].replace(/\/$/, "") },
});
child.on("close", async (code) => {
  await server.close();
  process.exit(code ?? 0);
});
