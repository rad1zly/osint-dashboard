import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Proxy /api ke backend FastAPI lokal. Target bisa dioverride:
//   VITE_API_TARGET=http://localhost:8001 npm run dev -- --port 5175
// Default: uvicorn app.main:app --port 8000
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  // `vite preview` (menyajikan dist/ hasil build) memakai konfigurasi ini —
  // dipakai oleh service launchd id.osint.dashboard.frontend
  preview: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
});
