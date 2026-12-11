import { useState, type ReactNode, type Ref } from 'react';
import { AppVersion } from './AppVersion';
import { textSizes, type Preferences } from '../preferences';

// O Firefox no Android usa os limites do texto para encontrá-lo por toque.
const accountRowTrailingSpace = ' '.repeat(160);

interface SettingsScreenProps {
  headingRef: Ref<HTMLHeadingElement>;
  account: { name: string; userId: string };
  preferences: Preferences;
  onChange: (values: Partial<Preferences>, announcement: string) => void;
  onLogout: () => Promise<void>;
  location: ReactNode;
}

export function SettingsScreen({ headingRef, account, preferences, onChange, onLogout, location }: SettingsScreenProps) {
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState('');

  async function logout() {
    setIsLoggingOut(true);
    setLogoutError('');
    try {
      await onLogout();
    } catch {
      setLogoutError('Não foi possível sair da conta. Tente novamente.');
      setIsLoggingOut(false);
    }
  }

  return (
    <div className="screen-layout settings-layout">
      <h1 id="screen-title" ref={headingRef} tabIndex={-1}>
        Configurações
        <span className="sr-only">. Para rolar para baixo e ver mais opções, deslize dois dedos para cima.</span>
      </h1>

      <section className="settings-section" aria-labelledby="settings-account">
        <h2 id="settings-account">Conta</h2>
        <div>
          <p className="account-detail">{`Nome: ${account.name}${accountRowTrailingSpace}`}</p>
          <p className="account-detail">{`Usuário: ${account.userId}${accountRowTrailingSpace}`}</p>
        </div>
        <button className="settings-logout" type="button" disabled={isLoggingOut} onClick={logout}>
          {isLoggingOut ? 'Saindo…' : 'Sair da conta'}
        </button>
        <div role="alert" className={logoutError ? 'error-message' : 'sr-only'}>{logoutError}</div>
      </section>

      <section className="settings-section" aria-labelledby="settings-accessibility">
        <h2 id="settings-accessibility">Aparência e acessibilidade</h2>
        <fieldset className="settings-options">
          <legend>Tema</legend>
          {(['Claro', 'Escuro'] as const).map(theme => {
            const darkMode = theme === 'Escuro';
            return (
              <label key={theme} className="settings-check">
                <input type="radio" name="theme" value={darkMode ? 'dark' : 'light'}
                  aria-label={`Tema: ${theme}`}
                  checked={preferences.darkMode === darkMode}
                  onChange={() => onChange({ darkMode }, `Tema ${theme.toLowerCase()} ativado.`)} />
                {theme}
              </label>
            );
          })}
        </fieldset>
        <fieldset className="settings-options">
          <legend>Contraste</legend>
          {(['Padrão', 'Alto'] as const).map(contrast => {
            const highContrast = contrast === 'Alto';
            return (
              <label key={contrast} className="settings-check">
                <input
                  type="radio"
                  name="contrast"
                  value={highContrast ? 'high' : 'default'}
                  aria-label={`Contraste: ${contrast}`}
                  checked={preferences.highContrast === highContrast}
                  onChange={() => onChange({ highContrast }, highContrast ? 'Alto contraste ativado.' : 'Contraste padrão ativado.')}
                />
                {contrast}
              </label>
            );
          })}
        </fieldset>
        <fieldset className="settings-options">
          <legend>Tamanho do texto</legend>
          {(Object.keys(textSizes) as Preferences['textSize'][]).map(textSize => (
            <label key={textSize} className="settings-check">
              <input type="radio" name="text-size" value={textSize}
                aria-label={`Tamanho do texto: ${textSizes[textSize]}`}
                checked={preferences.textSize === textSize}
                onChange={() => onChange({ textSize }, `Tamanho do texto: ${textSizes[textSize]}.`)} />
              {textSizes[textSize]}
            </label>
          ))}
        </fieldset>
        <fieldset className="settings-options">
          <legend>Confirmação do microfone</legend>
          <label className="settings-check">
            <input type="checkbox" checked={preferences.micSound} onChange={event => {
              const micSound = event.currentTarget.checked;
              onChange({ micSound }, micSound ? 'Som do microfone ativado.' : 'Som do microfone desativado.');
            }} />
            Tocar um som ao ligar ou desligar o microfone
          </label>
          {typeof navigator.vibrate === 'function' && (
            <label className="settings-check">
              <input type="checkbox" checked={preferences.micVibration} onChange={event => {
                const micVibration = event.currentTarget.checked;
                onChange({ micVibration }, micVibration ? 'Vibração do microfone ativada.' : 'Vibração do microfone desativada.');
              }} />
              Vibrar ao ligar ou desligar o microfone
            </label>
          )}
        </fieldset>
      </section>

      <section className="settings-section" aria-labelledby="settings-location">
        <h2 id="settings-location">Localização e GPS</h2>
        {location}
      </section>

      <AppVersion />
    </div>
  );
}
