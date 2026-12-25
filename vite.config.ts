import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const host = process.env.TAURI_DEV_HOST;

/** Browser mode only: hands this page the token that the engine wrote at startup. */
const junoToken: Plugin = {
  name: "juno-token",
  configureServer(server) {
    server.middlewares.use("/__juno-token", (req, res) => {
      const site = req.headers["sec-fetch-site"];
      if (site && site !== "same-origin") return void res.writeHead(403).end();
      try {
        res.end(readFileSync(join(homedir(), ".juno", "agent", "token"), "utf8"));
      } catch {
        res.writeHead(503).end();
      }
    });
  },
};

export default defineConfig({
  plugins: [react(), tailwindcss(), junoToken],
  clearScreen: false,
  server: {
    port: 5173,
    strictPort: true,
    host: host || false,
    hmr: host
      ? {
          protocol: "ws",
          host,
          port: 1421,
        }
      : undefined,
    watch: {
      ignored: ["**/src-tauri/**", "**/.venv/**", "**/backups/**", "**/build/**", "**/*.log"],
    },
  },
  envPrefix: ["VITE_", "TAURI_"],
  build: {
    target: "es2022",
    minify: !process.env.TAURI_DEBUG ? "esbuild" : false,
    sourcemap: !!process.env.TAURI_DEBUG,
  },
});
