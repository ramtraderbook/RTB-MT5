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
      //
      // The target tracks `rtb.api.__main__.DEFAULT_PORT`, which is 8010
      // and not 8000 because 8000 belongs permanently to a different
      // repository on this operator's machine. If that default moves
      // again this must move with it: this proxy is the ONLY way the
      // shell reaches the backend, so a mismatch silently sends every
      // request to whatever else is listening.
      "/api": {
        target: "http://127.0.0.1:8010",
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
