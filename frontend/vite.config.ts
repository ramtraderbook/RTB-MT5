/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // Backend routers (`rtb.api`) are mounted UNPREFIXED (`/campaigns`,
      // not `/api/campaigns`) — the rewrite below is load-bearing, not
      // cosmetic. `changeOrigin` stays `false` so the forwarded `Host`
      // header remains loopback-compliant for the backend's
      // `TrustedHostMiddleware` (no CORS exists server-side either way).
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    globals: true,
  },
});
