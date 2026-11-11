// Vite runs the website while developing (http://localhost:5173) and builds it for production.
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Requests to /api are passed on to the FastAPI backend, so the browser sees one address for both.
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true, // the backend only accepts this exact address (allowed_origins)
    proxy: { "/api": { target: backend } },
  },
});
