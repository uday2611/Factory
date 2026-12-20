import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

const projectRoot = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, projectRoot, "");
  return {
    plugins: [react()],
    envDir: projectRoot,
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    build: {
      rollupOptions: {
        output: { manualChunks: { charts: ["recharts"] } },
      },
    },
    optimizeDeps: { include: ["cytoscape"] },
    server: {
      host: "127.0.0.1",
      port: Number(env.FRONTEND_PORT || "5173"),
      strictPort: true,
      proxy: {
        "/api": {
          target: env.VITE_PROXY_TARGET || `http://127.0.0.1:${env.BACKEND_PORT || "8000"}`,
        },
      },
    },
  };
});
