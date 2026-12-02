import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 本地开发：/api 代理到 FastAPI（默认 127.0.0.1:8000）。
// 容器内由 nginx 把 /api 代理到 backend:8000。
export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
});
