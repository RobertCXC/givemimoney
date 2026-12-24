import React from 'react';
import ReactDOM from 'react-dom/client';
import { ErrorBoundary } from './components/ErrorBoundary';
import './styles/index.css';

const isPagesMode = import.meta.env.VITE_PAGES_MODE === 'true';

async function bootstrap() {
  const Root = isPagesMode
    ? (await import('./PagesApp')).default
    : (await import('./App')).default;

  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
      <ErrorBoundary>
        <Root />
      </ErrorBoundary>
    </React.StrictMode>,
  );
}

bootstrap();
