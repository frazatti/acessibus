import { SafeAreaView, StyleSheet, Text, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { API_BASE_URL } from './services/api';

/**
 * Scaffold inicial do AcessiBus em React Native + Expo (Android, iOS e Web).
 * A versão web provisória continua rodando em `prototipo-front/` até concluirmos o porte das telas.
 */
export default function App() {
  return (
    <SafeAreaView style={styles.root}>
      <StatusBar style="light" />
      <View style={styles.card} accessible accessibilityRole="summary">
        <Text style={styles.title} accessibilityRole="header">
          AcessiBus
        </Text>
        <Text style={styles.subtitle}>
          Assistente de voz para autonomia no transporte público (React Native + Web).
        </Text>
        <Text style={styles.meta}>Backend configurado: {API_BASE_URL}</Text>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: '#0f172a',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 24,
  },
  card: {
    width: '100%',
    maxWidth: 420,
    backgroundColor: '#1e293b',
    borderRadius: 16,
    borderWidth: 2,
    borderColor: '#38bdf8',
    padding: 24,
    gap: 12,
  },
  title: {
    color: '#f8fafc',
    fontSize: 28,
    fontWeight: '700',
  },
  subtitle: {
    color: '#e2e8f0',
    fontSize: 16,
    lineHeight: 24,
  },
  meta: {
    color: '#94a3b8',
    fontSize: 13,
    marginTop: 8,
  },
});
