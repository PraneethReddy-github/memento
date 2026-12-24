// Bundles the Electron main process and the sandboxed preload script.
import { build } from "esbuild";
import { fileURLToPath } from "node:url";

const desktop = fileURLToPath(new URL("../apps/desktop/", import.meta.url));
const common = {
  bundle: true,
  platform: "node",
  target: "node24",
  external: ["electron"],
  sourcemap: false,
  logLevel: "info",
};
await Promise.all([
  build({
    ...common,
    format: "esm",
    entryPoints: [`${desktop}electron/main.ts`],
    outfile: `${desktop}dist/main/main.js`,
  }),
  build({
    ...common,
    format: "cjs",
    entryPoints: [`${desktop}electron/preload.ts`],
    outfile: `${desktop}dist/main/preload.cjs`,
  }),
]);
