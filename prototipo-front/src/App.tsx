import { useState, useRef, useEffect } from 'react';
import { flushSync } from 'react-dom';
import ReactMarkdown from 'react-markdown';
import { markdownSpeech, normalizeSpeechText } from './markdownSpeech';
import './index.css';
import { AppNavigation, type AppScreen } from './components/AppNavigation';
import { SettingsScreen } from './components/SettingsScreen';
import { loadPreferences, savePreferences, type Preferences } from './preferences';
import { GpsSettings } from './components/GpsSettings';
import { LoginForm } from './components/LoginForm';
import { AcessiBusLogo } from './components/AcessiBusLogo';
import { AppVersion } from './components/AppVersion';

interface ChatMessage {
  sender: 'user' | 'agent';
  text: string;
}

function createConversationId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
}

export default function App() {
  const [screen, setScreen] = useState<AppScreen>('audio');
  const mainRef = useRef<HTMLElement>(null);
  const screenHeadingRef = useRef<HTMLHeadingElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const newChatBtnRef = useRef<HTMLButtonElement>(null);
  const confirmationRef = useRef<HTMLDialogElement>(null);

  // Áudio States
  const [isRecording, setIsRecording] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const isMutedRef = useRef(false);
  const [audioStatus, setAudioStatus] = useState("");
  const [microphoneError, setMicrophoneError] = useState("");

  useEffect(() => {
    isMutedRef.current = isMuted;
  }, [isMuted]);

  // Chat States
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const latestReply = messages[messages.length - 1];
  const latestQuestion = messages[messages.length - 2];
  const [chatInput, setChatInput] = useState("");
  const [isTyping, setIsTyping] = useState(false);
  const chatHistoryRef = useRef<HTMLDivElement>(null);

  const [preferences, setPreferences] = useState(loadPreferences);
  const [announcement, setAnnouncement] = useState('');
  const [checkingSession, setCheckingSession] = useState(true);
  const loginHeadingRef = useRef<HTMLHeadingElement>(null);
  const focusLoginRef = useRef(false);
  const conversationRef = useRef(new AbortController());
  const isDarkMode = preferences.darkMode;
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loginError, setLoginError] = useState("");
  const [isLoggingIn, setIsLoggingIn] = useState(false);
  const [loginFields, setLoginFields] = useState({ username: "", password: "" });

  const [credentials, setCredentials] = useState({
    userId: "",
    name: "",
    sessionId: ""
  });

  // GPS/Bússola Real States
  const isRealGpsEnabled = isAuthenticated && preferences.gps;
  const [hasGpsFix, setHasGpsFix] = useState(false);
  const [gpsStatus, setGpsStatus] = useState(() => "geolocation" in navigator
    ? "Obtendo localização GPS..."
    : "GPS não suportado neste navegador");
  const [currentPos, setCurrentPos] = useState<{ lat: number; lng: number; heading: number | null; accuracy: number | null }>({
    lat: 0, lng: 0, heading: null, accuracy: null
  });
  const currentPosRef = useRef<{ lat: number; lng: number; heading: number | null; gpsHeading: number | null; accuracy: number | null; updatedAt: number; hasFix: boolean }>({
    lat: 0, lng: 0, heading: null, gpsHeading: null, accuracy: null, updatedAt: 0, hasFix: false
  });
  const targetPos = preferences.advancedGps;
  const mockDelay = targetPos.interval;
  const mockStartDelay = targetPos.initialDelay;

  const targetPosRef = useRef({ lat: targetPos.lat, lng: targetPos.lng, custom: targetPos.custom });

  useEffect(() => {
    targetPosRef.current = { lat: targetPos.lat, lng: targetPos.lng, custom: targetPos.custom };
  }, [targetPos]);

  const [isMocking, setIsMocking] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const silenceSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const silenceFramesToSendRef = useRef(0);
  const lastVoiceActivityRef = useRef<number>(Date.now());
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const nextPlayTimeRef = useRef<number>(0);
  const pttPressStartRef = useRef<number | null>(null);
  const pttSuppressClickRef = useRef<boolean>(false);
  const pttSuppressTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const armSuppressClick = () => {
    pttSuppressClickRef.current = true;
    if (pttSuppressTimerRef.current) clearTimeout(pttSuppressTimerRef.current);
    // Garante que um pointerdown sintético do TalkBack sem click subsequente nunca trave o próximo toque
    pttSuppressTimerRef.current = setTimeout(() => {
      pttSuppressClickRef.current = false;
      pttSuppressTimerRef.current = null;
    }, 450);
  };

  const clearPlaybackQueue = () => {
    activeSourcesRef.current.forEach((src) => {
      try {
        src.stop();
        src.disconnect();
      } catch { /* ignore */ }
    });
    activeSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
  };

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', isDarkMode ? 'dark' : 'light');
    document.documentElement.dataset.textSize = preferences.textSize;
    document.documentElement.toggleAttribute('data-high-contrast', preferences.highContrast);
    savePreferences(preferences);
  }, [isDarkMode, preferences]);

  useEffect(() => {
    const controller = new AbortController();
    async function restoreSession() {
      try {
        const response = await fetch('/api/session', { signal: controller.signal });
        if (!response.ok) return;
        const { user } = await response.json();
        if (controller.signal.aborted || !user?.username) return;
        setCredentials({ userId: user.username, name: user.name, sessionId: createConversationId() });
        setIsAuthenticated(true);
      } catch {
        // The login form remains available when the server cannot restore a session.
      } finally {
        if (!controller.signal.aborted) setCheckingSession(false);
      }
    }
    void restoreSession();
    return () => controller.abort();
  }, []);

  function changePreferences(values: Partial<Preferences>, message: string) {
    setPreferences(current => ({ ...current, ...values }));
    setAnnouncement(message);
  }

  function toggleTheme() {
    changePreferences({ darkMode: !isDarkMode }, isDarkMode ? 'Tema claro ativado.' : 'Tema escuro ativado.');
  }

  // Acompanha as mensagens sem rolar a página que contém o chat.
  useEffect(() => {
    const history = chatHistoryRef.current;
    if (history) history.scrollTop = history.scrollHeight;
  }, [messages, isTyping, screen]);

  useEffect(() => {
    if (isAuthenticated) (chatInputRef.current ?? screenHeadingRef.current ?? mainRef.current)?.focus();
    else if (focusLoginRef.current) {
      loginHeadingRef.current?.focus();
      focusLoginRef.current = false;
    }
  }, [isAuthenticated, screen]);

  // Atalho de Teclado para o Mock (Shift + M)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (document.activeElement?.tagName === 'INPUT' || document.activeElement?.tagName === 'TEXTAREA') return;

      if (e.shiftKey && e.key.toLowerCase() === 'm') {
        e.preventDefault();
        setIsMocking(prev => {
          console.log(`Mock GPS ${!prev ? 'ATIVADO' : 'DESATIVADO'} via atalho.`);
          return !prev;
        });
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  // Sensor Tracking (GPS e Bússola)
  useEffect(() => {
    let watchId: number | undefined;
    let stopped = false;

    if (isRealGpsEnabled) {
      if ("geolocation" in navigator) {
        const onPositionSuccess = (pos: GeolocationPosition) => {
          if (stopped) return;
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          const accuracy = typeof pos.coords.accuracy === 'number' ? pos.coords.accuracy : null;
          const now = Date.now();
          const prev = currentPosRef.current;

          // Evita que uma leitura grosseira (rede/antena > 150m) sobrescreva um fix GPS preciso recente (<= 50m)
          if (
            prev.hasFix &&
            prev.accuracy !== null &&
            prev.accuracy <= 50 &&
            accuracy !== null &&
            accuracy > 150 &&
            now - prev.updatedAt < 15000
          ) {
            return;
          }

          const gpsHeading =
            typeof pos.coords.heading === 'number' &&
            !Number.isNaN(pos.coords.heading) &&
            typeof pos.coords.speed === 'number' &&
            pos.coords.speed >= 0.8
              ? pos.coords.heading
              : currentPosRef.current.gpsHeading;

          setHasGpsFix(true);
          setGpsStatus(
            accuracy !== null
              ? (accuracy > 50 ? `GPS com precisão baixa (±${Math.round(accuracy)} m)` : `GPS ativo (±${Math.round(accuracy)} m)`)
              : "GPS ativo"
          );
          setCurrentPos(curr => {
            const next = { ...curr, lat, lng, accuracy };
            currentPosRef.current = { ...next, gpsHeading, updatedAt: now, hasFix: true };
            return next;
          });

          // Envia atualização imediata de localização + bússola/trajetória se o WebSocket de voz estiver aberto
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({
              type: "LOCATION",
              lat,
              lng,
              heading: currentPosRef.current.heading,
              gpsHeading,
              accuracy,
            }));
          }
        };

        const onPositionError = (err: GeolocationPositionError) => {
          if (stopped) return;
          console.error("Erro GPS:", err);
          setGpsStatus("GPS indisponível (verifique a permissão de localização)");
        };

        navigator.geolocation.getCurrentPosition(onPositionSuccess, onPositionError, {
          enableHighAccuracy: true,
          timeout: 15000,
          maximumAge: 0
        });

        watchId = navigator.geolocation.watchPosition(
          onPositionSuccess,
          onPositionError,
          { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
        );
      }

      const handleOrientation = (e: DeviceOrientationEvent) => {
        const heading = (e as DeviceOrientationEvent & { webkitCompassHeading?: number }).webkitCompassHeading || (e.alpha ? 360 - e.alpha : null);
        setCurrentPos(prev => {
          const next = { ...prev, heading };
          currentPosRef.current = { ...currentPosRef.current, heading };
          return next;
        });
      };

      window.addEventListener('deviceorientation', handleOrientation);

      return () => {
        stopped = true;
        currentPosRef.current.hasFix = false;
        if (watchId !== undefined) navigator.geolocation.clearWatch(watchId);
        window.removeEventListener('deviceorientation', handleOrientation);
      };
    }
  }, [isRealGpsEnabled]);

  // Sincronização GPS com Backend (lê refs para não resetar o intervalo a cada movimento/bússola)
  useEffect(() => {
    if (!isRealGpsEnabled || !isRecording) return;

    const sendPosition = async () => {
      const pos = currentPosRef.current;
      if (!pos.hasFix) return;
      const target = targetPosRef.current;
      try {
        const body: Record<string, unknown> = {
          sessionID: credentials.sessionId,
          userID: credentials.userId,
          lat: pos.lat,
          lng: pos.lng,
          heading: pos.heading,
          gpsHeading: pos.gpsHeading,
          accuracy: pos.accuracy,
        };
        if (target.custom) {
          body.targetLat = target.lat;
          body.targetLng = target.lng;
        }
        await fetch("/api/update-position", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        });
      } catch (e) {
        console.error("Erro ao enviar posição real:", e);
      }
    };

    const interval = setInterval(sendPosition, 5000);
    return () => clearInterval(interval);
  }, [isRealGpsEnabled, isRecording, credentials.sessionId, credentials.userId]);


  // Loop do Mock de Viagem (Dispara a injeção a cada X segundos se ativado)
  useEffect(() => {
    let interval: ReturnType<typeof setInterval> | undefined;
    let startTimeout: ReturnType<typeof setTimeout> | undefined;

    if (isMocking && isRecording) {
      startTimeout = setTimeout(() => {
        console.log(`Iniciando Mock GPS após ${mockStartDelay}s de delay inicial...`);

        interval = setInterval(async () => {
          try {
            await fetch("/api/mock-gps", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                sessionID: credentials.sessionId,
                message: `Sistema reporta aproximação. O ônibus está cada vez mais perto do destino.`
              })
            });
            console.log("Mock GPS Event Sent!");
          } catch (e) {
            console.error("Erro no envio do mock GPS: ", e);
          }
        }, mockDelay * 1000);

      }, mockStartDelay * 1000);
    }

    return () => {
      if (interval) clearInterval(interval);
      if (startTimeout) clearTimeout(startTimeout);
    };
  }, [isMocking, mockDelay, mockStartDelay, isRecording, credentials.sessionId]);


  // ===================== ÁUDIO LOGIC =====================
  const downsampleTo16kPcm = (input: Float32Array, inputSampleRate: number): Int16Array => {
    const targetRate = 16000;
    if (inputSampleRate === targetRate) {
      const pcm = new Int16Array(input.length);
      for (let i = 0; i < input.length; i++) {
        const s = Math.max(-1, Math.min(1, input[i]));
        pcm[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
      }
      return pcm;
    }
    const ratio = inputSampleRate / targetRate;
    const outLen = Math.max(1, Math.round(input.length / ratio));
    const pcm = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(input.length, Math.floor((i + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j++) {
        sum += input[j];
        count++;
      }
      const avg = count > 0 ? sum / count : input[Math.min(start, input.length - 1)];
      const s = Math.max(-1, Math.min(1, avg));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
    }
    return pcm;
  };

  const startRecording = async () => {
    if (audioContextRef.current) return;
    setMicrophoneError("");
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setMicrophoneError("O microfone está indisponível. Você pode usar a aba Chat.");
      return;
    }
    let startingContext: AudioContext | undefined;
    try {
      const AudioCtx = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) throw new Error("AudioContext não suportado");
      // Usa taxa nativa do dispositivo (44.1/48 kHz no celular) para evitar áudio picotado por resampling
      const audioContext = new AudioCtx();
      startingContext = audioContext;
      audioContextRef.current = audioContext;
      nextPlayTimeRef.current = 0;
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }

      if (audioContextRef.current !== audioContext) return;

      // Keep-alive de silêncio para evitar auto-suspend no iOS/Safari
      try {
        const silenceBuffer = audioContext.createBuffer(1, 1, audioContext.sampleRate);
        const silenceSource = audioContext.createBufferSource();
        silenceSource.buffer = silenceBuffer;
        silenceSource.loop = true;
        silenceSource.connect(audioContext.destination);
        silenceSource.start(0);
        silenceSourceRef.current = silenceSource;
      } catch (e) {
        console.warn("Não foi possível iniciar o loop de silêncio para keep-alive:", e);
      }

      setAudioStatus("Acessando microfone...");
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        }
      });

      if (audioContext.state === 'suspended') {
        try {
          await audioContext.resume();
        } catch (e) {
          console.error("Erro ao resumir AudioContext após getUserMedia:", e);
        }
      }

      if (audioContextRef.current !== audioContext) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      setAudioStatus("Conectando ao assistente...");
      streamRef.current = stream;
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsHost = window.location.host;

      const pos = currentPosRef.current;
      const accParam = pos.accuracy !== null ? `&accuracy=${encodeURIComponent(Math.round(pos.accuracy))}` : '';
      const gpsQuery = pos.hasFix ? `?lat=${encodeURIComponent(pos.lat)}&lng=${encodeURIComponent(pos.lng)}${accParam}` : '';
      const socket = new WebSocket(`${protocol}//${wsHost}/ws/chat/${credentials.userId}/${credentials.sessionId}${gpsQuery}`);
      // binaryType='arraybuffer' garante entrega síncrona na ordem exata (evita chunks fora de ordem/picotados)
      socket.binaryType = 'arraybuffer';

      wsRef.current = socket;
      socket.onopen = async () => {
        if (audioContext.state === 'suspended') {
          try {
            await audioContext.resume();
          } catch (e) {
            console.error("Erro ao resumir AudioContext no onopen:", e);
          }
        }

        if (wsRef.current !== socket || socket.readyState !== WebSocket.OPEN) return;
        if (currentPosRef.current.hasFix) {
          socket.send(JSON.stringify({
            type: "LOCATION",
            lat: currentPosRef.current.lat,
            lng: currentPosRef.current.lng,
            heading: currentPosRef.current.heading,
            gpsHeading: currentPosRef.current.gpsHeading,
            accuracy: currentPosRef.current.accuracy
          }));
        }

        setIsRecording(true);
        setIsMuted(false);
        isMutedRef.current = false;
        lastVoiceActivityRef.current = Date.now();
        silenceFramesToSendRef.current = 6;
        confirmMicrophone(true);
        setAudioStatus("Ouvindo");
        socket.send("START");

        const source = audioContext.createMediaStreamSource(stream);
        // Filtro de faixa vocal (120 Hz – 3800 Hz): corta ronco grave do motor de ônibus e chiado de vento
        const highpass = audioContext.createBiquadFilter();
        highpass.type = 'highpass';
        highpass.frequency.value = 120;
        const lowpass = audioContext.createBiquadFilter();
        lowpass.type = 'lowpass';
        lowpass.frequency.value = 3800;

        const processor = audioContext.createScriptProcessor(4096, 1, 1);

        processor.onaudioprocess = (e) => {
          const outputData = e.outputBuffer.getChannelData(0);
          outputData.fill(0);

          if (wsRef.current !== socket || socket.readyState !== WebSocket.OPEN) return;
          const inputData = e.inputBuffer.getChannelData(0);

          // Anti-eco no celular: enquanto o assistente fala no alto-falante, não reenvia eco para o microfone
          const isAssistantSpeaking = audioContext.currentTime < nextPlayTimeRef.current - 0.02;

          if (isMutedRef.current || isAssistantSpeaking) {
            if (isMutedRef.current && silenceFramesToSendRef.current > 0) {
              silenceFramesToSendRef.current--;
              const silentLen = Math.max(1, Math.round(inputData.length / (audioContext.sampleRate / 16000)));
              socket.send(new Int16Array(silentLen).buffer);
            }
            return;
          }

          silenceFramesToSendRef.current = 6;

          // Gate de ruído de fundo (evita ruído ambiente/ônibus disparando áudio sujo)
          let energy = 0;
          for (let i = 0; i < inputData.length; i++) {
            energy += inputData[i] * inputData[i];
          }
          const rms = Math.sqrt(energy / inputData.length);
          const pcmData = rms < 0.008
            ? new Int16Array(Math.max(1, Math.round(inputData.length / (audioContext.sampleRate / 16000))))
            : downsampleTo16kPcm(inputData, audioContext.sampleRate);

          if (rms >= 0.008) {
            lastVoiceActivityRef.current = Date.now();
          }
          socket.send(pcmData.buffer as ArrayBuffer);
        };

        source.connect(highpass);
        highpass.connect(lowpass);
        lowpass.connect(processor);
        processor.connect(audioContext.destination);
      };

      socket.onmessage = (event) => {
        try {
          if (wsRef.current !== socket) return;

          // Mensagens de controle JSON (ex: interrupção de fala pelo servidor)
          if (typeof event.data === 'string') {
            try {
              const ctrl = JSON.parse(event.data);
              if (ctrl?.type === 'INTERRUPTED') {
                clearPlaybackQueue();
              }
            } catch { /* ignore */ }
            return;
          }

          if (!(event.data instanceof ArrayBuffer) || event.data.byteLength < 2) return;

          // Half-duplex: assim que o assistente começa a responder, muta o microfone automaticamente
          if (!isMutedRef.current) {
            isMutedRef.current = true;
            setIsMuted(true);
            setAudioStatus("Assistente respondendo... Toque ou segure o microfone para falar");
          }

          if (audioContext.state === 'suspended') {
            void audioContext.resume();
          }

          const int16Data = new Int16Array(event.data);
          const audioBuf = audioContext.createBuffer(1, int16Data.length, 24000);
          const channel = audioBuf.getChannelData(0);

          for (let i = 0; i < int16Data.length; i++) {
            channel[i] = int16Data[i] / 32768.0;
          }

          const source = audioContext.createBufferSource();
          source.buffer = audioBuf;
          source.connect(audioContext.destination);

          const currentTime = audioContext.currentTime;
          // Jitter buffer de 120ms ao iniciar/retomar fila evita picotes na rede móvel
          if (nextPlayTimeRef.current < currentTime + 0.02) {
            nextPlayTimeRef.current = currentTime + 0.12;
          }

          activeSourcesRef.current.add(source);
          source.onended = () => {
            activeSourcesRef.current.delete(source);
          };

          lastVoiceActivityRef.current = Date.now();
          source.start(nextPlayTimeRef.current);
          nextPlayTimeRef.current += audioBuf.duration;

        } catch (e) {
          console.error("Erro ao processar chunk de áudio via WebSocket:", e);
        }
      };

      socket.onerror = () => {
        stopRecording();
        setMicrophoneError("Erro na conexão com o assistente.");
      };

      socket.onclose = () => {
        stopRecording();
      };

    } catch (err) {
      console.error(err);
      if (!startingContext || audioContextRef.current === startingContext) {
        stopRecording();
        setMicrophoneError("Não foi possível iniciar a voz. Confira a permissão do microfone ou use a aba Chat.");
      }
    }
  };

  const stopRecording = () => {
    setIsRecording(false);
    setIsMuted(false);
    setIsMocking(false);
    setAudioStatus("");
    clearPlaybackQueue();

    if (silenceSourceRef.current) {
      try {
        silenceSourceRef.current.stop();
      } catch { /* ignore */ }
      silenceSourceRef.current = null;
    }

    if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
      void audioContextRef.current.close();
    }
    audioContextRef.current = null;
    streamRef.current?.getTracks().forEach(track => track.stop());
    streamRef.current = null;
    const socket = wsRef.current;
    wsRef.current = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
      socket.close();
    }
  };

  function resetConversation() {
    stopRecording();
    conversationRef.current.abort();
    conversationRef.current = new AbortController();
    setMessages([]);
    setChatInput('');
    setIsTyping(false);
    setCredentials(current => ({ ...current, sessionId: createConversationId() }));
  }

  const hasConversationToConfirm = messages.length > 0 || chatInput.trim().length > 0 || isRecording;

  function startNewConversation() {
    resetConversation();
    setAnnouncement('');
    requestAnimationFrame(() => {
      setAnnouncement('Nova conversa pronta.');
      chatInputRef.current?.focus();
    });
  }

  function handleNewConversationClick() {
    if (hasConversationToConfirm) {
      newChatBtnRef.current?.focus();
      confirmationRef.current?.showModal();
    } else {
      startNewConversation();
    }
  }

  async function logout() {
    stopRecording();
    const response = await fetch('/api/logout', { method: 'POST' });
    if (!response.ok) throw new Error('Logout failed');
    resetConversation();
    setCredentials({ userId: '', name: '', sessionId: '' });
    setLoginFields({ username: '', password: '' });
    setScreen('audio');
    setAnnouncement('');
    focusLoginRef.current = true;
    setIsAuthenticated(false);
  }

  function confirmMicrophone(listening: boolean) {
    if (preferences.micVibration) navigator.vibrate?.(listening ? 35 : [25, 35, 25]);
    const context = audioContextRef.current;
    if (!preferences.micSound || !context || context.state !== 'running') return;
    const tone = context.createOscillator();
    const volume = context.createGain();
    tone.frequency.value = listening ? 660 : 440;
    const end = context.currentTime + 0.09;
    volume.gain.setValueAtTime(0.08, context.currentTime);
    volume.gain.exponentialRampToValueAtTime(0.001, end);
    tone.connect(volume).connect(context.destination);
    tone.onended = () => { tone.disconnect(); volume.disconnect(); };
    tone.start();
    tone.stop(end);
  }

  // Alterna a fala pelo botão e oferece Push-to-Talk opcional.
  const beginSpeakingTurn = () => {
    clearPlaybackQueue();
    isMutedRef.current = false;
    setIsMuted(false);
    confirmMicrophone(true);
    lastVoiceActivityRef.current = Date.now();
    silenceFramesToSendRef.current = 6;
    setAudioStatus("Ouvindo");
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send("START");
    }
  };

  const endSpeakingTurn = () => {
    isMutedRef.current = true;
    setIsMuted(true);
    confirmMicrophone(false);
    lastVoiceActivityRef.current = Date.now();
    silenceFramesToSendRef.current = 6;
    setAudioStatus("Microfone pausado");
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send("END");
    }
  };

  const handleMicPointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    pttPressStartRef.current = Date.now();
    pttSuppressClickRef.current = false;

    if (isRecording && isMutedRef.current) {
      beginSpeakingTurn();
      armSuppressClick();
    }
  };

  const handleMicPointerUp = () => {
    const startedAt = pttPressStartRef.current;
    pttPressStartRef.current = null;
    if (!startedAt) return;

    const heldMs = Date.now() - startedAt;
    if (heldMs >= 350 && isRecording && !isMutedRef.current) {
      endSpeakingTurn();
      armSuppressClick();
    }
  };

  const handleMicToggle = () => {
    if (pttSuppressClickRef.current) {
      pttSuppressClickRef.current = false;
      if (pttSuppressTimerRef.current) {
        clearTimeout(pttSuppressTimerRef.current);
        pttSuppressTimerRef.current = null;
      }
      return;
    }

    // No iOS/Safari, solicita permissão da bússola dentro do gesto do usuário
    const DeviceOrientationWithPerm = window.DeviceOrientationEvent as unknown as {
      requestPermission?: () => Promise<string>;
    };
    if (typeof DeviceOrientationWithPerm?.requestPermission === 'function') {
      DeviceOrientationWithPerm.requestPermission().catch(() => {});
    }

    if (audioContextRef.current && audioContextRef.current.state === 'suspended') {
      audioContextRef.current.resume().catch(e => console.error("Erro ao resumir AudioContext:", e));
    }

    if (!isRecording) {
      startRecording();
    } else if (isMuted) {
      beginSpeakingTurn();
    } else {
      endSpeakingTurn();
    }
  };

  const handleMicToggleRef = useRef(handleMicToggle);
  handleMicToggleRef.current = handleMicToggle;

  // Mantém a tela acordada durante a chamada de voz / viagem ativa (evita o celular pausar GPS e WebSocket)
  useEffect(() => {
    if (!isRecording) return;
    type WakeLockSentinelLike = { release: () => Promise<void> };
    const nav = navigator as Navigator & {
      wakeLock?: { request: (type: 'screen') => Promise<WakeLockSentinelLike> };
    };
    if (!nav.wakeLock?.request) return;

    let sentinel: WakeLockSentinelLike | null = null;
    let cancelled = false;

    const acquire = async () => {
      try {
        const s = await nav.wakeLock!.request('screen');
        if (cancelled) {
          await s.release().catch(() => {});
        } else {
          sentinel = s;
        }
      } catch {
        // Ignorado se o navegador negar por economia de bateria
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible' && !cancelled) {
        void acquire();
      }
    };

    void acquire();
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', handleVisibility);
      if (sentinel) {
        void sentinel.release().catch(() => {});
      }
    };
  }, [isRecording]);

  // Encerra sessão Live ociosa após 5 minutos sem atividade (economiza cota da API)
  const stopRecordingRef = useRef(stopRecording);
  stopRecordingRef.current = stopRecording;

  useEffect(() => {
    if (!isRecording) return;
    const IDLE_MS = 5 * 60 * 1000;
    const timer = setInterval(() => {
      if (isMutedRef.current && Date.now() - lastVoiceActivityRef.current >= IDLE_MS) {
        stopRecordingRef.current();
        setAudioStatus("Chamada encerrada por inatividade.");
      }
    }, 30000);
    return () => clearInterval(timer);
  }, [isRecording]);

  // Atalho de Teclado para alternar microfone (Espaço, quando não está em input/botão)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'BUTTON') return;
      if (e.code === 'Space' && isAuthenticated && screen === 'audio' && !e.repeat) {
        e.preventDefault();
        handleMicToggleRef.current();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isAuthenticated, screen]);


  // ===================== TEXT CHAT LOGIC =====================
  const sendMessage = async (e?: React.SyntheticEvent, returnToInput = false) => {
    if (e) e.preventDefault();
    if (!chatInput.trim() || isTyping) return;
    const { signal } = conversationRef.current;

    const userMessage = chatInput.trim();
    const input = chatInputRef.current;
    if (returnToInput && input && document.activeElement !== input) {
      flushSync(() => setChatInput(""));
      input.focus({ preventScroll: true });
    } else {
      setChatInput("");
    }
    setMessages(prev => [...prev, { sender: 'user', text: userMessage }]);
    setIsTyping(true);

    try {
      const pos = currentPosRef.current;
      const bodyPayload: Record<string, unknown> = {
        userID: credentials.userId,
        name: credentials.name,
        sessionID: credentials.sessionId,
        message: userMessage
      };
      if (pos.hasFix) {
        bodyPayload.lat = pos.lat;
        bodyPayload.lng = pos.lng;
        if (pos.accuracy !== null) {
          bodyPayload.accuracy = pos.accuracy;
        }
      }

      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal,
        body: JSON.stringify(bodyPayload)
      });

      if (!response.ok) throw new Error("Erro da API Textual");
      const data = await response.json();

      if (!signal.aborted) setMessages(prev => [...prev, { sender: 'agent', text: data.response }]);
    } catch (error) {
      if (signal.aborted) return;
      console.error(error);
      setMessages(prev => [...prev, { sender: 'agent', text: "Erro ao comunicar com a rede." }]);
    } finally {
      if (!signal.aborted) setIsTyping(false);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError("");
    setIsLoggingIn(true);

    try {
      let response: Response;
      try {
        response = await fetch("/api/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: loginFields.username,
            password: loginFields.password
          })
        });
      } catch {
        throw new Error("Sem conexão com o servidor. Verifique sua rede ou se o backend está em execução.");
      }

      const rawBody = await response.text();
      let data: { detail?: string; user?: { username: string; name: string } } | null = null;
      if (rawBody) {
        try {
          data = JSON.parse(rawBody);
        } catch {
          data = null;
        }
      }

      if (!response.ok) {
        if (data?.detail) {
          throw new Error(data.detail);
        }
        if (response.status === 401 || response.status === 403) {
          throw new Error("Usuário ou senha incorretos.");
        }
        if (response.status >= 500) {
          throw new Error("Servidor indisponível no momento. Verifique se o backend está rodando e tente novamente.");
        }
        throw new Error(`Não foi possível concluir o acesso (código ${response.status}).`);
      }

      if (!data?.user) {
        throw new Error("Resposta inválida do servidor. Verifique a conexão com a API.");
      }

      setCredentials({
        userId: data.user.username,
        name: data.user.name,
        sessionId: createConversationId()
      });
      setLoginFields({ username: "", password: "" });
      setIsAuthenticated(true);
    } catch (err: unknown) {
      setLoginError(err instanceof Error ? err.message : "Não foi possível realizar o login. Tente novamente.");
    } finally {
      setIsLoggingIn(false);
    }
  };


  if (checkingSession) {
    return <main className="screen-content"><p role="status">Verificando sessão…</p></main>;
  }

  if (!isAuthenticated) {
    // Alturas orgânicas estáticas para o espectro de voz (puramente decorativas, aria-hidden)
    const etherealBars = [
      22, 34, 48, 30, 62, 84, 54, 96, 70, 44, 78, 108, 66, 90,
      52, 74, 98, 60, 40, 82, 58, 36, 64, 46, 30, 50, 28, 20
    ];

    const description = 'Consulte linhas, acompanhe seu trajeto em tempo real e receba alertas sonoros de proximidade com autonomia.';

    return (
      <div className="auth-shell">
        <a href="#login-username" className="skip-link">Ir para o login</a>

        <main id="login-main" className="auth-form-side">
          <LoginForm
            headingRef={loginHeadingRef}
            fields={loginFields}
            onFieldsChange={setLoginFields}
            onSubmit={handleLogin}
            loginError={loginError}
            isLoggingIn={isLoggingIn}
          />
        </main>

        {/* Ondas/barras de voz estáticas integrando o fundo das duas colunas */}
        <aside className="auth-brand" aria-label="Apresentação institucional do AcessiBus">
          <div className="auth-brand-copy">
            <div className="auth-brand-logo-wrap">
              <AcessiBusLogo alt="" />
            </div>

            <h2 className="auth-headline" tabIndex={-1}>
              <span>Transporte público guiado por voz.</span>
            </h2>
          </div>

          {/* Composição gráfica editorial estática: espectro de voz em 3 tons de azul */}
          <div className="auth-voice-sculpture" aria-hidden="true">
            <div className="sculpture-bars">
              {etherealBars.slice(0, 22).map((h, idx) => {
                const tone = h >= 78 ? 'tone-1' : h >= 50 ? 'tone-2' : 'tone-3';
                return (
                  <span
                    key={idx}
                    className={`sculpture-bar ${tone}`}
                    style={{ '--bar-h': `${Math.round(h * 1.22)}px` } as React.CSSProperties}
                  />
                );
              })}
            </div>
          </div>
          <p className="auth-brand-description">{description}</p>
        </aside>

        <AppVersion>
          <p className="auth-footer-description">{description}</p>
        </AppVersion>
      </div>
    );
  }

  const isListening = isRecording && !isMuted;
  const micAriaLabel = isRecording
    ? "Microfone"
    : "Iniciar conversa por voz com o AcessiBus";

  return (
    <div className={screen === 'settings' ? 'app-container settings-container' : 'app-container'}>
      <a href={screen === 'settings' ? '#screen-title' : '#main-content'} className="skip-link">
        Pular para o conteúdo principal
      </a>
      {/* Header */}
      <header className="header">
        <AcessiBusLogo className="header-logo" alt="" />

        <div className="header-actions">
          <button
            type="button"
            className="icon-btn theme-btn"
            onClick={toggleTheme}
            aria-label={isDarkMode ? "Mudar para tema claro" : "Mudar para tema escuro"}
            aria-pressed={isDarkMode}
          >
            {isDarkMode ? (
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 7c-2.76 0-5 2.24-5 5s2.24 5 5 5 5-2.24 5-5-2.24-5-5-5zM2 13h2c.55 0 1-.45 1-1s-.45-1-1-1H2c-.55 0-1 .45-1 1s.45 1 1 1zm18 0h2c.55 0 1-.45 1-1s-.45-1-1-1h-2c-.55 0-1 .45-1 1s.45 1 1 1zM11 2v2c0 .55.45 1 1 1s1-.45 1-1V2c0-.55-.45-1-1-1s-1 .45-1 1zm0 18v2c0 .55.45 1 1 1s1-.45 1-1v-2c0-.55-.45-1-1-1s-1 .45-1 1zM5.99 4.58c-.39-.39-1.03-.39-1.41 0-.39.39-.39 1.03 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0s.39-1.03 0-1.41L5.99 4.58zm12.37 12.37c-.39-.39-1.03-.39-1.41 0-.39.39-.39 1.03 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0 .39-.39.39-1.03 0-1.41l-1.06-1.06zm1.06-10.96c.39-.39.39-1.03 0-1.41-.39-.39-1.03-.39-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06zM7.05 18.36c.39-.39.39-1.03 0-1.41-.39-.39-1.03-.39-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06z" /></svg>
            ) : (
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3c-4.97 0-9 4.03-9 9s4.03 9 9 9 9-4.03 9-9c0-.46-.04-.92-.1-1.36-.98 1.37-2.58 2.26-4.4 2.26-3.03 0-5.5-2.47-5.5-5.5 0-1.82.89-3.42 2.26-4.4C12.92 3.04 12.46 3 12 3z" /></svg>
            )}
          </button>

        </div>
      </header>

      <main
        key={screen}
        ref={mainRef}
        id="main-content"
        tabIndex={screen === 'settings' ? undefined : -1}
        aria-label={screen === 'text' ? "Página de conversa por chat" : undefined}
        aria-labelledby={screen === 'settings' ? undefined : 'screen-title'}
        className={screen === 'audio' ? 'main-content' : screen === 'text' ? 'chat-container' : 'screen-content'}
      >
        {screen === 'audio' && (
          <>
            <div className="voice-intro">
              <h1 ref={screenHeadingRef} id="screen-title" className="voice-title" tabIndex={-1}>
                <span className="sr-only">Página inicial. </span>
                Assistente por voz
              </h1>
              <p>Toque no microfone e diga para onde quer ir.</p>
                <div role="status" aria-live="polite">
                  {isRealGpsEnabled && hasGpsFix && currentPos.accuracy !== null && currentPos.accuracy > 50 ? gpsStatus : null}
                </div>
            </div>
            <button
              type="button"
              className={`mic-button ${isListening ? 'recording' : ''} ${isRecording && isMuted ? 'muted' : ''}`}
              onClick={handleMicToggle}
              onPointerDown={handleMicPointerDown}
              onPointerUp={handleMicPointerUp}
              onPointerCancel={handleMicPointerUp}
              aria-label={micAriaLabel}
              aria-pressed={isListening}
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm5-3c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z" />
              </svg>
            </button>

            <div className={`visualizer ${isListening ? 'active' : ''}`} aria-hidden="true">
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
              <div className="bar"></div>
            </div>

            {isRecording && (
              <button
                type="button"
                className="end-call-btn"
                onClick={stopRecording}
                aria-label="Encerrar chamada de voz com o AcessiBus"
              >
                Encerrar chamada
              </button>
            )}

            <p className={microphoneError ? "status-text" : "sr-only"} role="alert">
              {microphoneError}
            </p>
            <p className={audioStatus ? "status-text" : "sr-only"}>
              {audioStatus}
            </p>
          </>
        )}
        {screen === 'text' && (
          <>
            <h1 id="screen-title" className="sr-only">Chat com o AcessiBus</h1>
            <div className="chat-messages" ref={chatHistoryRef}>
              {messages.length === 0 ? (
                <p className="chat-empty-text">
                  Envie uma mensagem para iniciar o chat textual com o AcessiBus.
                </p>
              ) : (
                <div className="chat-log" role="log" aria-live="off" aria-label="Histórico de mensagens">
                  {messages.map((msg, idx) => {
                    const userSpeechText = msg.sender === 'user' ? normalizeSpeechText(msg.text) : msg.text;
                    const useSpokenText = userSpeechText !== msg.text;
                    return (
                      <div
                        key={idx}
                        className={`chat-bubble ${msg.sender} ${msg.sender === 'agent' ? 'markdown-body' : ''}`}
                      >
                        <span className="sr-only">
                          {msg.sender === 'user' ? 'Você disse: ' : 'AcessiBus respondeu: '}
                          {useSpokenText && userSpeechText}
                        </span>
                        {msg.sender === 'agent' ? (
                          <ReactMarkdown rehypePlugins={[markdownSpeech]}>{msg.text}</ReactMarkdown>
                        ) : useSpokenText ? (
                          <span aria-hidden="true">{msg.text}</span>
                        ) : (
                          msg.text
                        )}
                      </div>
                    );
                  })}
                  {isTyping && (
                    <div className="chat-bubble agent" aria-hidden="true">
                      <div className="typing-indicator" aria-hidden="true">
                        <div className="typing-dot"></div>
                        <div className="typing-dot"></div>
                        <div className="typing-dot"></div>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="sr-only chat-reply-announcement" role="status" aria-live="polite" aria-atomic="true">
              {latestQuestion?.sender === 'user' && latestReply?.sender === 'agent' && (
                <>
                  <p>Você disse: {normalizeSpeechText(latestQuestion.text)}</p>
                  <p>AcessiBus respondeu:</p>
                  <ReactMarkdown
                    allowedElements={['p', 'br', 'ul', 'ol', 'li']}
                    components={{ ul: 'div', ol: 'div', li: 'div' }}
                    unwrapDisallowed
                  >
                    {normalizeSpeechText(latestReply.text)}
                  </ReactMarkdown>
                </>
              )}
            </div>

            <form className="chat-input-area" onSubmit={sendMessage}>
              <label htmlFor="chat-input" className="sr-only">Mensagem</label>
              <button
                ref={newChatBtnRef}
                type="button"
                className="chat-new-btn"
                aria-label="Iniciar nova conversa"
                aria-haspopup={hasConversationToConfirm ? "dialog" : undefined}
                title="Iniciar nova conversa"
                onClick={handleNewConversationClick}
              >
                <svg viewBox="0 0 24 24" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                  <path d="M12 7v6M9 10h6" />
                </svg>
              </button>
              <input
                ref={chatInputRef}
                id="chat-input"
                type="text"
                className="chat-input"
                placeholder="Escreva sua mensagem"
                autoComplete="off"
                enterKeyHint="send"
                value={chatInput}
                onChange={e => setChatInput(e.target.value)}
                onKeyDown={event => {
                  if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void sendMessage();
                  }
                }}
              />
              <button
                type="submit"
                className="chat-send-btn"
                aria-label="Enviar mensagem"
                onClick={event => void sendMessage(event, true)}
                onPointerDown={event => {
                  if (document.activeElement === chatInputRef.current) event.preventDefault();
                }}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z" />
                </svg>
              </button>
            </form>

            <dialog
              ref={confirmationRef}
              className="conversation-confirmation"
              aria-labelledby="conversation-confirmation-title"
              aria-describedby="conversation-confirmation-warning"
            >
              <h2 id="conversation-confirmation-title">Iniciar nova conversa?</h2>
              <p id="conversation-confirmation-warning">
                As mensagens e o rascunho da conversa atual serão apagados. Se houver uma chamada ativa, ela será encerrada.
              </p>
              <form method="dialog" className="conversation-confirmation-actions">
                <button type="submit" className="confirmation-cancel-btn">
                  Cancelar
                </button>
                <button
                  type="button"
                  className="confirmation-confirm-btn"
                  onClick={() => {
                    confirmationRef.current?.close();
                    startNewConversation();
                  }}
                >
                  Confirmar
                </button>
              </form>
            </dialog>
          </>
        )}
        {screen === 'settings' && (
          <SettingsScreen
            headingRef={screenHeadingRef}
            account={credentials}
            preferences={preferences}
            onChange={changePreferences}
            onLogout={logout}
            location={(
              <GpsSettings
                status={gpsStatus}
                enabled={preferences.gps}
                onToggle={gps => {
                  setHasGpsFix(false);
                  if (gps && "geolocation" in navigator) setGpsStatus('Obtendo localização GPS...');
                  changePreferences({ gps }, gps ? 'Localização ativada.' : 'Localização desativada.');
                }}
                advanced={preferences.advancedGps}
                onSave={advancedGps => changePreferences({ advancedGps }, 'Parâmetros de GPS salvos.')}
                isMocking={isMocking}
                onToggleMock={setIsMocking}
              />
            )}
          />
        )}
      </main>
      <p className="sr-only" role="status" aria-live="polite">{announcement}</p>
      <AppNavigation
        screen={screen}
        onNavigate={setScreen}
      />
    </div>
  );
}
