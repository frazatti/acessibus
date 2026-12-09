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
    path: 'M10.2 4.7 10.3 2.2 13.7 2.2 13.8 4.7 15.9 5.6 17.7 3.8 20.2 6.3 18.4 8.1 19.3 10.2 21.8 10.3 21.8 13.7 19.3 13.8 18.4 15.9 20.2 17.7 17.7 20.2 15.9 18.4 13.8 19.3 13.7 21.8 10.3 21.8 10.2 19.3 8.1 18.4 6.3 20.2 3.8 17.7 5.6 15.9 4.7 13.8 2.2 13.7 2.2 10.3 4.7 10.2 5.6 8.1 3.8 6.3 6.3 3.8 8.1 5.6Z M15 12a3 3 0 1 0-6 0 3 3 0 1 0 6 0Z',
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
