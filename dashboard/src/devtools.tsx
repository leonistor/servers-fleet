// Dev-only. Imported solely from the `import.meta.env.DEV` branch in main.tsx, so this
// module is never part of a production bundle. It mounts the Agentation toolbar for the
// build → run → annotate → edit loop (design D-6); there is no <Agentation /> in the app tree.
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Agentation } from 'agentation';

const host = document.createElement('div');
host.id = 'agentation-dev-root';
document.body.appendChild(host);

createRoot(host).render(
  <StrictMode>
    <Agentation />
  </StrictMode>,
);
