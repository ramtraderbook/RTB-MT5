/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // 5183, NOT vite's 5173 default, and pinned for the same reason the
    // backend sits on 8010 rather than 8000: this operator's machine
    // runs more than one checkout, and RTB-Flow-v1.0's own dev server
    // already holds 5173. Left on the default, vite silently
    // auto-increments to whatever is free, so "our" port was whatever
    // happened to be spare at the time — and a script that reports a URL,
    // or an operator with a bookmark, was reading a number nobody chose.
    //
    // `strictPort` makes a collision FAIL instead of moving, which is the
    // same discipline `rtb.api` applies to 8010: a port that quietly
    // relocates is worse than one that refuses, because everything
    // pointing at it keeps pointing at the old number.
    port: 5183,
    strictPort: true,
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
    exclude: ["e2e/**", "node_modules/**", "dist/**", "test-results/**"],
    maxWorkers: 1,
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    globals: true,
  },
});
