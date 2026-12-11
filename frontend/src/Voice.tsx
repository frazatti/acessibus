import { useEffect, useRef, useState } from 'react';
import { AppState, Pressable, ScrollView, Vibration, View } from 'react-native';
import { WS_BASE_URL, type AuthUser } from './services/api';
import { createAudioDriver } from './services/audio';
import { lastPosition, startTrip, stopTrip } from './services/position';
import { Button, Copy, ScreenTitle, styles, useTheme } from './ui';
import type { Preferences } from './preferences';

type Session = { user: AuthUser; token: string };
type State = 'off' | 'connecting' | 'ready' | 'recording';

export function Voice({ session, sessionID, preferences, active }: {
  session: Session; sessionID: string; preferences: Preferences; active: boolean;
}) {
  const [state, setState] = useState<State>('off');
  const [status, setStatus] = useState('');
  const [locationStatus, setLocationStatus] = useState('');
  const [driver] = useState(createAudioDriver);
  const busy = useRef(false);
  const revision = useRef(0);
  const connected = state === 'ready' || state === 'recording';
  const t = useTheme();

  useEffect(() => {
    if (!connected || !preferences.gps) return;
    setLocationStatus('');
    void startTrip({ userID: session.user.username, sessionID }, driver.updateLocation, setLocationStatus);
    return () => { void stopTrip().catch(() => {}); };
  }, [connected, driver, preferences.gps, session.user.username, sessionID]);

  useEffect(() => () => {
    revision.current++;
    void driver.stop().catch(() => {});
  }, [driver]);

  useEffect(() => {
    if (state !== 'recording') return;
    function pauseInBackground(next: string | null) {
      if (!next || next === 'active') return;
      void driver.endTurn().catch(() => {});
      setState('ready');
      setStatus('Microfone pausado.');
    }
    const subscription = AppState.addEventListener('change', pauseInBackground);
    pauseInBackground(AppState.currentState);
    return () => subscription.remove();
  }, [driver, state]);

  function confirm(started: boolean) {
    if (preferences.micSound) driver.beep(started);
    if (preferences.micVibration) Vibration.vibrate(100);
  }

  async function close() {
    revision.current++;
    setState('off');
    setStatus('Sessão de voz encerrada.');
    await driver.stop().catch(() => {});
  }

  async function toggle() {
    if (busy.current) return;
    busy.current = true;
    const attempt = ++revision.current;
    try {
      if (state === 'recording') {
        await driver.endTurn();
        if (attempt !== revision.current) return;
        setState('ready');
        setStatus('Microfone pausado.');
        confirm(false);
        return;
      }
      if (!connected) {
        setState('connecting');
        setStatus('Conectando…');
        const position = preferences.gps ? await lastPosition() : undefined;
        if (attempt !== revision.current) return;
        const url = WS_BASE_URL + '/chat/' + encodeURIComponent(session.user.username) + '/' + sessionID;
        await driver.start(url, session.token, { onError(error) {
          revision.current++;
          setState('off');
          setStatus(error.message);
        } });
        if (attempt === revision.current && position) driver.updateLocation(position);
      }
      if (attempt !== revision.current) return;
      await driver.beginTurn();
      if (attempt !== revision.current) return;
      setState('recording');
      setStatus('Ouvindo.');
      confirm(true);
    } catch (error) {
      if (attempt !== revision.current) return;
      await driver.stop().catch(() => {});
      if (attempt !== revision.current) return;
      setState('off');
      setStatus(error instanceof Error ? error.message : 'Falha ao acessar o áudio.');
    } finally {
      busy.current = false;
    }
  }

  const micLabel = state === 'recording' ? 'Pausar microfone' : 'Iniciar microfone';
  return <ScrollView contentContainerStyle={[styles.page, { justifyContent: 'center', alignItems: 'center' }]}>
    <ScreenTitle active={active}>Assistente por voz</ScreenTitle>
    <Copy style={{ textAlign: 'center' }}>Toque no microfone e diga para onde quer ir.</Copy>
    <Pressable accessibilityRole="togglebutton" accessibilityLabel={micLabel}
      accessibilityHint={state === 'recording' ? 'Envia sua fala e aguarda a resposta.' : 'Ao terminar de falar, pause o microfone para enviar.'}
      accessibilityState={{ checked: state === 'recording', disabled: state === 'connecting' }}
      disabled={state === 'connecting'} onPress={() => void toggle()}
      style={({ pressed }) => ({
        minWidth: 112, minHeight: 112, padding: 16, borderRadius: 56, backgroundColor: t.primary,
        alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.8 : 1,
      })}>
      <View importantForAccessibility="no-hide-descendants" style={{ alignItems: 'center', gap: 5 }}>
        <View style={{ width: 34, height: 38, alignItems: 'center' }}>
          <View style={{ width: 14, height: 24, borderRadius: 8, backgroundColor: t.onPrimary }} />
          <View style={{ position: 'absolute', top: 13, width: 26, height: 18, borderWidth: 2,
            borderTopWidth: 0, borderColor: t.onPrimary, borderBottomLeftRadius: 14, borderBottomRightRadius: 14 }} />
          <View style={{ position: 'absolute', bottom: 0, width: 2, height: 8, backgroundColor: t.onPrimary }} />
        </View>
        <Copy bold size={14} style={{ color: t.onPrimary }}>{state === 'recording' ? 'Pausar' : 'Falar'}</Copy>
      </View>
    </Pressable>
    <Copy accessibilityLiveRegion="polite" style={{ textAlign: 'center' }}>{status}</Copy>
    {connected && preferences.gps ? <Copy accessibilityLiveRegion="polite" style={{ textAlign: 'center' }}>{locationStatus}</Copy> : null}
    {(connected || state === 'connecting') && <Button quiet label="Encerrar sessão de voz" onPress={() => void close()} />}
  </ScrollView>;
}
