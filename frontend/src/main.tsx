import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';
import Showcase from './Showcase';

// Production is a standalone portfolio. Local development retains the live app.
const showLocalApp = import.meta.env.DEV && new URLSearchParams(location.search).get('view') !== 'showcase';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {showLocalApp ? <App /> : <Showcase />}
  </StrictMode>
);
