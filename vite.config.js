import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 7341,
    proxy: { "/api": { target: "http://127.0.0.1:7342", changeOrigin: false } },
  },
});
