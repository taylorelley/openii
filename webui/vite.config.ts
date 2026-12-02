import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

// Built into the Python package so running the UI needs no Node:
//   npm ci && npm run build   ->   ../openii/webui/static
// Fixed file names (no content hashes) keep rebuilds diff-friendly; CI checks
// that the committed bundle matches the sources.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "/",
  build: {
    outDir: "../openii/webui/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 2000,
    rollupOptions: {
      output: {
        entryFileNames: "assets/app.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: "assets/[name][extname]",
      },
    },
  },
  server: {
    // `npm run dev` with `bin/webui` running on :8765
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
});
