import { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Linking, ScrollView, View } from 'react-native';
import { Button, Card, Copy, Field, ScreenTitle, styles } from './ui';
import { ApiError, request, type AuthUser } from './services/api';
import { lastPosition } from './services/position';
import { parseReply } from './speech';

type Message = { sender: 'Você' | 'AcessiBus'; text: string; links?: ReturnType<typeof parseReply>['links'] };

export function Chat({ session, sessionID, active, useGps, newConversation }: {
  session: { user: AuthUser; token: string }; sessionID: string; active: boolean; useGps: boolean; newConversation(): void;
}) {
  const [draft, setDraft] = useState('');
  const [history, setHistory] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState('');
  const pending = useRef<AbortController | null>(null);
  const list = useRef<ScrollView>(null);
  const isActive = useRef(active);
  isActive.current = active;
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (!active || !history.length) return;
    let cancelled = false;
    void AccessibilityInfo.isScreenReaderEnabled().then(enabled => {
      if (!enabled && !cancelled) list.current?.scrollToEnd({ animated: false });
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [active, history.length]);

  async function send() {
    const message = draft.trim();
    if (!message || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setFailure('');
    setDraft('');
    setHistory(previous => [...previous, { sender: 'Você', text: message }]);
    try {
      const result = await request<{ response: string }>('/chat', {
        method: 'POST', signal: controller.signal,
        body: JSON.stringify({ userID: session.user.username, name: session.user.name, sessionID, message,
          ...(useGps ? await lastPosition() : null) }),
      }, session.token);
      if (controller.signal.aborted) return;
      const reply = parseReply(result.response);
      setHistory(previous => [...previous, { sender: 'AcessiBus', ...reply }]);
      if (isActive.current && reply.text) AccessibilityInfo.announceForAccessibility(reply.text);
    } catch (error) {
      if (!controller.signal.aborted) {
        setFailure(error instanceof ApiError ? error.message : 'Falha de conexão. Tente enviar novamente.');
        setDraft(value => value || message);
      }
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null;
        setBusy(false);
      }
    }
  }

  return <View style={{ flex: 1 }}>
    <ScrollView ref={list} keyboardShouldPersistTaps="handled" contentContainerStyle={styles.page}>
      <ScreenTitle active={active}>Chat</ScreenTitle>
      <Button quiet label="Iniciar nova conversa" onPress={newConversation} />
      {history.map(({ sender, text, links }, index) => <Card key={index}>
        <View accessible accessibilityLabel={sender + ': ' + text}>
          <Copy bold importantForAccessibility="no">{sender}</Copy>
          <Copy importantForAccessibility="no">{text}</Copy>
        </View>
        {links?.map(({ url, label }) => <Button key={url} role="link" quiet label={label}
          onPress={() => { void Linking.openURL(url).catch(() => setFailure('Não foi possível abrir o link.')); }} />)}
      </Card>)}
      {busy && <Copy>Preparando resposta…</Copy>}
      {failure ? <Copy accessibilityLiveRegion="polite">{failure}</Copy> : null}
    </ScrollView>
    <View style={{ gap: 8, padding: 12 }}>
      <Field label="Mensagem" accessibilityLabel="Digite sua mensagem" multiline value={draft} onChangeText={setDraft} />
      <Button label="Enviar mensagem" onPress={() => void send()} disabled={busy || !draft.trim()} />
    </View>
  </View>;
}
