import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const target = port => ({ target: "http://127.0.0.1:" + port, changeOrigin: false });

export default defineConfig({
  root: "admin",
  cacheDir: "../node_modules/.vite-admin",
  plugins: [react()],
  build: { outDir: "../dist-admin", emptyOutDir: true },
  server: {
    host: "127.0.0.1", port: 7343, strictPort: true,
    proxy: {
      "^/api/admin/analytics/": target(process.env.TRUPIC_REPORT_PORT || 7344),
      "/api": target(process.env.TRUPIC_STAFF_PORT || 7346),
    },
  },
});
