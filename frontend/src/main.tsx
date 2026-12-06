import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';
import Showcase from './Showcase';
import BackendConnection from './components/BackendConnection';

// The interactive workspace is the default; the portfolio remains accessible.
const showLocalApp = new URLSearchParams(location.search).get('view') !== 'showcase';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {showLocalApp ? <BackendConnection><App /></BackendConnection> : <Showcase />}
  </StrictMode>
);
