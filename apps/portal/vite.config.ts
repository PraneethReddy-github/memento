import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/** For development, forward to a running service: MEMENTO_PORTAL=http://192.168.0.5:8420 */
const service = process.env.MEMENTO_PORTAL ?? "http://127.0.0.1:8420";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Fonts and pictures stay separate files, because the security policy allows no data: fonts.
  build: { outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0, target: ["safari16.4", "chrome111", "firefox121"] },
  server: { port: 5274, proxy: { "/api": service, "/media": service } },
});
