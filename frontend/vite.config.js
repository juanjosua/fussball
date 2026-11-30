import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built into the Python app's static folder; FastAPI serves index.html for every page a browser opens.
export default defineConfig({
  plugins: [react()],
  base: "/static/app/",
  build: { outDir: "../world/static/app", emptyOutDir: true },
  server: { proxy: { "^/(?!static/app|@|src|node_modules).*": "http://127.0.0.1:8011" } },
});
