import path from 'path';
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The fleet dashboard: the console's second React app (design D-2). console_server.py
// serves this bundle's dist/ beside ui/dist, so the build shape mirrors ui/vite.config.ts.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The console's service serves this bundle under `/dashboard/` (design D-2), so the
  // build's asset URLs must carry that prefix; the app still calls `/api/*` at the root,
  // which is the service it is served beside.
  base: '/dashboard/',
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8770' },
  },
  // No public/ sample ships: copyPublicDir is off for the same reason as ui/ — an
  // exported bundle must never carry dev-only material (agentation is guarded to match).
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, copyPublicDir: false },
});
