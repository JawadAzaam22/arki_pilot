import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const API = process.env.VITE_API_TARGET || "http://localhost:8000";
const proxy = Object.fromEntries(["/farms", "/ml", "/sensors", "/health"].map((p) => [p, { target: API, changeOrigin: true }]));

export default defineConfig({ plugins: [react()], server: { port: 5173, proxy } });
