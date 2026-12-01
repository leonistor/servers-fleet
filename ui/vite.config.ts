import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// In dev, /api goes to the console service on loopback. If it is not running,
// the proxy answers 500 and the interface falls back to /mock (labelled as such).
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8770' },
  },
  // public/mock is the sample for `bun run dev` only. It must not ship in dist/, or an
  // exported bundle would carry it and a fallback could show it as if it were the fleet.
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, copyPublicDir: false },
});
