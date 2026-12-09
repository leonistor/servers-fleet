import { cp, mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

// The logo is the one folder in public/ that ships: the favicon set the page
// names and the mark the header draws. Vite's public copy is off, so the mock
// sample cannot leak into a bundle, and this places the logo by hand — the
// copies stay byte-identical to the design folder's.
function copyLogo(): Plugin {
  return {
    name: 'copy-logo',
    async closeBundle() {
      const from = fileURLToPath(new URL('./public/logo', import.meta.url));
      const to = fileURLToPath(new URL('./dist/logo', import.meta.url));
      await mkdir(to, { recursive: true });
      await cp(from, to, { recursive: true });
    },
  };
}

// In dev, /api goes to the console service on loopback. If it is not running,
// the proxy answers 500 and the interface falls back to /mock (labelled as such).
export default defineConfig({
  plugins: [react(), copyLogo()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8770' },
  },
  // public/mock is the sample for `bun run dev` only. It must not ship in dist/, or an
  // exported bundle would carry it and a fallback could show it as if it were the fleet.
  build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, copyPublicDir: false },
});
