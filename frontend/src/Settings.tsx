import { useState } from 'react';
import { Pressable, ScrollView, View } from 'react-native';
import { Button, Card, Copy, ScreenTitle, styles, useTheme } from './ui';
import { sizes, type Preferences } from './preferences';
import type { AuthUser } from './services/api';
import { enableBackgroundLocation } from './services/position';

function Row({ label, name, checked, radio, onPress }: {
  label: string; name: string; checked: boolean; radio?: boolean; onPress: () => void;
}) {
  const t = useTheme();
  return <Pressable accessible accessibilityLabel={name} accessibilityRole={radio ? 'radio' : 'checkbox'}
    accessibilityState={{ checked }} onPress={onPress}
    style={({ pressed }) => ({
      width: '100%', minHeight: 48, padding: 8, alignItems: 'center', flexDirection: 'row', gap: 12,
      backgroundColor: pressed ? t.background : t.surface, borderRadius: 8,
    })}>
    <View importantForAccessibility="no" style={{
      width: 20, height: 20, borderRadius: radio ? 10 : 4, borderWidth: checked ? 5 : 2, borderColor: t.border,
    }} />
    <Copy importantForAccessibility="no">{label}</Copy>
  </Pressable>;
}

function AccountLine({ value }: { value: string }) {
  return <View accessible accessibilityLabel={value} style={{ width: '100%', minHeight: 48, justifyContent: 'center' }}>
    <Copy importantForAccessibility="no">{value}</Copy>
  </View>;
}

export function Settings({ user, preferences: p, update, logout }: {
  user: AuthUser; preferences: Preferences; update: (patch: Partial<Preferences>) => void; logout: () => void;
}) {
  const [permissionStatus, setPermissionStatus] = useState('');
  const [requesting, setRequesting] = useState(false);
  async function requestBackground() {
    setRequesting(true);
    try {
      setPermissionStatus(await enableBackgroundLocation());
    } catch {
      setPermissionStatus('Não foi possível verificar a permissão. Abra as configurações do Android.');
    } finally {
      setRequesting(false);
    }
  }
  return <ScrollView contentContainerStyle={styles.page}>
    <ScreenTitle>Configurações</ScreenTitle>
    <Card>
      <Copy accessibilityRole="header" bold>Conta</Copy>
      <AccountLine value={'Nome: ' + user.name} />
      <AccountLine value={'Usuário: ' + user.username} />
      <Button label="Sair da conta" onPress={logout} quiet />
    </Card>
    <Card>
      <Copy accessibilityRole="header" bold>Aparência e acessibilidade</Copy>
      <Copy bold>Tema</Copy>
      <Row radio label="Claro" name="Tema claro" checked={!p.dark} onPress={() => update({ dark: false })} />
      <Row radio label="Escuro" name="Tema escuro" checked={p.dark} onPress={() => update({ dark: true })} />
      <Copy bold>Contraste</Copy>
      <Row radio label="Padrão" name="Contraste padrão" checked={!p.contrast} onPress={() => update({ contrast: false })} />
      <Row radio label="Alto" name="Contraste alto" checked={p.contrast} onPress={() => update({ contrast: true })} />
      <Copy bold>Tamanho do texto</Copy>
      {(Object.keys(sizes) as Array<keyof typeof sizes>).map(size =>
        <Row key={size} radio label={sizes[size]} name={'Tamanho do texto: ' + sizes[size]}
          checked={p.size === size} onPress={() => update({ size })} />)}
      <Copy bold>Confirmação do microfone</Copy>
      <Row label="Som" name="Som ao iniciar ou pausar o microfone" checked={p.micSound}
        onPress={() => update({ micSound: !p.micSound })} />
      <Row label="Vibração" name="Vibração ao iniciar ou pausar o microfone" checked={p.micVibration}
        onPress={() => update({ micVibration: !p.micVibration })} />
    </Card>
    <Card>
      <Copy accessibilityRole="header" bold>Localização e GPS</Copy>
      <Row label="Usar GPS" name="Usar minha localização nas rotas" checked={p.gps}
        onPress={() => update({ gps: !p.gps })} />
      {p.gps ? <Button label="Autorizar localização com a tela bloqueada" quiet
        disabled={requesting} onPress={() => void requestBackground()} /> : null}
      {permissionStatus ? <Copy accessibilityLiveRegion="polite">{permissionStatus}</Copy> : null}
    </Card>
  </ScrollView>;
}
