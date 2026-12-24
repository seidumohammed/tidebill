import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5670,
    strictPort: true,
    // The interface and the API share one address, as they do on a live server, so cookies just work.
    // The short form of this setting rewrites the Host header, and Django's CSRF check then refuses sign-in.
    proxy: { "/api": { target: "http://127.0.0.1:8030", changeOrigin: false } },
  },
});
