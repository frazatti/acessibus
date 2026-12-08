export type AppScreen = 'audio' | 'text' | 'settings';

const destinations = [
  {
    screen: 'audio',
    label: 'Voz',
    path: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3ZM19 10v2a7 7 0 0 1-14 0v-2m7 9v3',
  },
  {
    screen: 'text',
    label: 'Chat',
    path: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  },
  {
    screen: 'settings',
    label: 'Configurações',
    path: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.4-2.5a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1.08-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1.08 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1.5Z',
  },
] as const;

interface AppNavigationProps {
  screen: AppScreen;
  onNavigate: (screen: AppScreen) => void;
}

export function AppNavigation({ screen, onNavigate }: AppNavigationProps) {
  return (
    <nav className="bottom-nav" aria-label="Navegação principal">
      {destinations.map(destination => (
        <button
          key={destination.screen}
          type="button"
          className="nav-item"
          aria-current={screen === destination.screen ? 'page' : undefined}
          onClick={() => onNavigate(destination.screen)}
        >
          <svg viewBox="0 0 24 24" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
            <path d={destination.path} />
          </svg>
          <span className="nav-label">{destination.label}</span>
        </button>
      ))}
    </nav>
  );
}
