import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './index.css';

// The dashboard is a dark operator surface — the console's own, so the two apps
// read as one family. The shadcn base ships a light `:root` and a dark `.dark`,
// and its components pick the dark variants off the class on <html>; the app
// has no light mode, so the class is set here rather than in index.html.
document.documentElement.classList.add('dark');

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Agentation is the dev-only annotation toolbar (design D-6). The import sits behind
// import.meta.env.DEV, which Vite replaces with `false` for a production build, so Rollup
// drops the module — and every string inside it — from dist/, the way copyPublicDir: false
// drops ui/public/mock. It must never reach an exported bundle. See README § dev-only guard.
if (import.meta.env.DEV) {
  void import('./devtools');
}
