import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// During development the browser talks to Vite only; /api goes to the FastAPI server.
const apiServerUrl = process.env.API_SERVER_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: apiServerUrl, changeOrigin: true },
    },
  },
  test: {
    environment: "jsdom",
  },
});
