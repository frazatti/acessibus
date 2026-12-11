import { useEffect, useRef, useState } from 'react';
import { Alert, Image, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { randomUUID } from 'expo-crypto';
import { ApiError, login, request, type AuthUser } from './services/api';
import { readToken, writeToken } from './services/session';
import { defaults, readPreferences, writePreferences, type Preferences } from './preferences';
import { Button, Card, Copy, Field, palette, styles, Theme } from './ui';
import { Settings } from './Settings';
import { Chat } from './Chat';
import { Voice } from './Voice';

type Session = { user: AuthUser; token: string };
const tabs = ['Voz', 'Chat', 'Configurações'] as const;

function Login({ onLogin, error }: { onLogin: (s: Session) => Promise<void>; error: string }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [visible, setVisible] = useState(false);
  const [failure, setFailure] = useState('');
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  async function submit() {
    if (pending.current) return;
    if (!username.trim() || !password) {
      setFailure('Preencha o usuário e a senha.');
      return;
    }
    pending.current = true;
    setBusy(true);
    setFailure('');
    try {
      await onLogin(await login(username.trim(), password));
    } catch (e) {
      setFailure(e instanceof ApiError ? e.message : 'Não foi possível conectar. Verifique a internet e tente novamente.');
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={[styles.page, { justifyContent: 'center' }]}>
    <Copy size={32} bold accessibilityRole="header">Transporte público guiado por voz.</Copy>
    <Card>
      <Copy size={24} bold accessibilityRole="header">Entrar no AcessiBus</Copy>
      <Field label="Usuário" accessibilityLabel="Digite seu usuário" value={username} onChangeText={setUsername}
        autoComplete="username" autoCapitalize="none" autoCorrect={false} editable={!busy} />
      <Field label="Senha" accessibilityLabel="Digite sua senha" value={password} onChangeText={setPassword}
        autoComplete="current-password" autoCapitalize="none" autoCorrect={false} secureTextEntry={!visible}
        editable={!busy} returnKeyType="go" onSubmitEditing={() => void submit()} />
      <Button label={visible ? 'Ocultar senha' : 'Mostrar senha'} quiet onPress={() => setVisible(v => !v)} />
      <Button label={busy ? 'Entrando…' : 'Entrar'} disabled={busy} onPress={() => void submit()} />
      {(failure || error) ? <Copy accessibilityLiveRegion="polite">{failure || error}</Copy> : null}
    </Card>
    <Copy>Consulte linhas, acompanhe seu trajeto em tempo real e receba alertas sonoros de proximidade com autonomia.</Copy>
  </ScrollView>;
}

function Workspace({ session, preferences, update, logout }: {
  session: Session; preferences: Preferences; update: (patch: Partial<Preferences>) => void; logout: () => void;
}) {
  const [tab, setTab] = useState<typeof tabs[number]>('Voz');
  const [sessionID, setSessionID] = useState(randomUUID);
  const t = palette(preferences);
  function newConversation() {
    Alert.alert('Iniciar nova conversa?', 'As mensagens e o rascunho serão apagados. Uma sessão de voz ativa será encerrada.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Iniciar nova conversa', onPress: () => setSessionID(randomUUID()) },
    ]);
  }
  return <>
    <View style={{ flex: 1, display: tab === 'Voz' ? 'flex' : 'none' }} importantForAccessibility={tab === 'Voz' ? 'auto' : 'no-hide-descendants'}>
      <Voice key={sessionID} session={session} sessionID={sessionID} preferences={preferences} active={tab === 'Voz'} />
    </View>
    <View style={{ flex: 1, display: tab === 'Chat' ? 'flex' : 'none' }} importantForAccessibility={tab === 'Chat' ? 'auto' : 'no-hide-descendants'}>
      <Chat key={sessionID} session={session} sessionID={sessionID} active={tab === 'Chat'} useGps={preferences.gps}
        newConversation={newConversation} />
    </View>
    {tab === 'Configurações' && <Settings user={session.user} preferences={preferences} update={update} logout={logout} />}
    <View accessibilityRole="tablist" style={{
      flexDirection: 'row', flexWrap: 'wrap', gap: 6, padding: 8, borderTopWidth: 1,
      borderColor: t.border, backgroundColor: t.surface, justifyContent: 'center',
    }}>
      {tabs.map(name => <Button key={name} label={name} quiet selected={name === tab} onPress={() => setTab(name)} />)}
    </View>
  </>;
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [preferences, setPreferences] = useState(defaults);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const savedPreferences = useRef(defaults);
  const writes = useRef(Promise.resolve());
  useEffect(() => {
    const controller = new AbortController();
    async function restore() {
      try {
        const token = await readToken();
        if (token) {
          const result = await request<{ user: AuthUser }>('/auth/me', { signal: controller.signal }, token);
          if (!controller.signal.aborted) setSession({ token, user: result.user });
        }
      } catch (e) {
        if (controller.signal.aborted) return;
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) await writeToken(null).catch(() => {});
        else setError('Não foi possível verificar a sessão. Tente entrar novamente.');
      }
    }
    void Promise.all([restore(), readPreferences().then(value => {
      if (!controller.signal.aborted) {
        savedPreferences.current = value;
        setPreferences(value);
      }
    }).catch(() => {})]).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, []);

  function update(patch: Partial<Preferences>) {
    const value = { ...savedPreferences.current, ...patch };
    savedPreferences.current = value;
    setPreferences(value);
    writes.current = writes.current.then(() => writePreferences(value)).catch(() => {});
  }

  async function logout() {
    try {
      await writeToken(null);
      setSession(null);
      setError('');
      void request('/logout', { method: 'POST' }).catch(() => {});
    } catch {
      setError('Não foi possível sair da conta. Tente novamente.');
    }
  }

  const t = palette(preferences);
  return <SafeAreaProvider>
    <Theme.Provider value={t}>
      <SafeAreaView style={{ flex: 1, backgroundColor: t.background }}>
        <StatusBar style={preferences.dark ? 'light' : 'dark'} />
        <View importantForAccessibility="no-hide-descendants" style={{
          backgroundColor: '#0B2D59', paddingHorizontal: 18, paddingVertical: 8,
          flexDirection: 'row', alignItems: 'center', gap: 8,
        }}>
          <Image source={require('../assets/icon.png')} accessible={false} importantForAccessibility="no"
            resizeMode="contain" style={{ width: 40, height: 40 }} />
          <Copy bold size={19} style={{ color: '#FFFFFF' }}>AcessiBus</Copy>
        </View>
        <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          {loading ? <Copy accessibilityLiveRegion="polite" style={{ padding: 20 }}>Verificando sessão…</Copy>
            : session ? <Workspace session={session} preferences={preferences} update={update} logout={() => void logout()} />
              : <Login error={error} onLogin={async value => {
                await writeToken(value.token);
                setError('');
                setSession(value);
              }} />}
          {session && error ? <Copy accessibilityLiveRegion="polite">{error}</Copy> : null}
        </KeyboardAvoidingView>
      </SafeAreaView>
    </Theme.Provider>
  </SafeAreaProvider>;
}
