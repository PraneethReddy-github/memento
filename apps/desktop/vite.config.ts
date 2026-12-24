import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  root: import.meta.dirname + "/renderer",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../dist/renderer",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    // The desktop app brings its own Chromium. The same pages also open in the host's browser.
    target: ["safari16.4", "chrome111", "firefox121"],
    chunkSizeWarningLimit: 1500,
  },
  // The page itself is loaded from memento://app, which forwards to this server.
  server: { host: "127.0.0.1", port: 5273, strictPort: true, hmr: { protocol: "ws", host: "127.0.0.1", port: 5273 } },
});
