import type { ReactNode } from 'react';
import { version } from '../../package.json';

export function AppVersion({ children }: { children?: ReactNode }) {
  return (
    <footer className="app-version">
      {children}
      Versão {version}
    </footer>
  );
}
