import type { FormEvent } from 'react';
import type { Preferences } from '../preferences';

type AdvancedGps = Preferences['advancedGps'];

interface GpsSettingsProps {
  status: string;
  enabled: boolean;
  onToggle: (enabled: boolean) => void;
  advanced: AdvancedGps;
  onSave: (parameters: AdvancedGps) => void;
  isMocking: boolean;
  onToggleMock: (enabled: boolean) => void;
}

const fields = [
  { name: 'lat', label: 'Latitude do destino', min: -90, max: 90, step: 'any' },
  { name: 'lng', label: 'Longitude do destino', min: -180, max: 180, step: 'any' },
  { name: 'interval', label: 'Intervalo da simulação (segundos)', min: 5, max: 86400, step: 1 },
  { name: 'initialDelay', label: 'Atraso inicial da simulação (segundos)', min: 0, max: 86400, step: 1 },
] as const;

export function GpsSettings({ status, enabled, onToggle, advanced, onSave, isMocking, onToggleMock }: GpsSettingsProps) {
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    onSave({
      lat: Number(form.get('lat')),
      lng: Number(form.get('lng')),
      interval: Number(form.get('interval')),
      initialDelay: Number(form.get('initialDelay')),
      custom: advanced.custom || Number(form.get('lat')) !== advanced.lat || Number(form.get('lng')) !== advanced.lng,
    });
  }

  return (
    <div className="screen-panel">
      <label className="settings-check">
        <input type="checkbox" checked={enabled} onChange={event => onToggle(event.currentTarget.checked)} />
        Usar minha localização por GPS
      </label>
      <p className="gps-status" role="status">{enabled ? status : 'Localização desativada.'}</p>

      <details className="gps-simulation">
        <summary>Localização e simulação avançadas</summary>
        <form className="screen-panel" onSubmit={save}>
          {fields.map(field => (
            <label key={field.name} className="settings-control">
              {field.label}
              <input name={field.name} type="number" defaultValue={advanced[field.name]}
                min={field.min} max={field.max} step={field.step} required />
            </label>
          ))}
          <button type="submit">Salvar parâmetros</button>
        </form>
        <label className="settings-check">
          <input type="checkbox" aria-describedby="gps-simulation-help" checked={isMocking} onChange={event => onToggleMock(event.currentTarget.checked)} />
          Simular viagem
        </label>
        <p id="gps-simulation-help" className="helper-text">Durante uma chamada, a simulação envia alertas de aproximação ao destino.</p>
      </details>
    </div>
  );
}
