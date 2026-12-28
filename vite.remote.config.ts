import { readFileSync } from "node:fs";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const theme: Plugin = {
  name: "theme",
  generateBundle() { this.emitFile({ type: "asset", fileName: "theme.js", source: readFileSync("public/theme.js", "utf8") }); },
};

/** The page for the owner's other devices. sidecar/remote.py serves it. */
export default defineConfig({
  plugins: [react(), tailwindcss(), theme],
  publicDir: "src/remote/public",
  build: { target: "es2022", outDir: "build/remote", emptyOutDir: true, modulePreload: { polyfill: false }, assetsInlineLimit: 0, rolldownOptions: { input: "remote.html" } },
});
