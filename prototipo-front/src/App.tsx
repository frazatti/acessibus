import { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import './index.css';
import { AppNavigation, type AppScreen } from './components/AppNavigation';
import { SettingsScreen } from './components/SettingsScreen';
import { loadPreferences, savePreferences, type Preferences } from './preferences';
import { GpsSettings } from './components/GpsSettings';
import { LoginForm } from './components/LoginForm';
import { AcessiBusLogo } from './components/AcessiBusLogo';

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

  // Áudio States
  const [isRecording, setIsRecording] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const isMutedRef = useRef(false);
  const [audioStatus, setAudioStatus] = useState("");

  useEffect(() => {
    isMutedRef.current = isMuted;
  }, [isMuted]);

  // Chat States
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [isTyping, setIsTyping] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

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
  const [gpsStatus, setGpsStatus] = useState("Obtendo localização GPS...");
  const [currentPos, setCurrentPos] = useState<{ lat: number; lng: number; heading: number | null }>({
    lat: 0, lng: 0, heading: null
  });
  const currentPosRef = useRef<{ lat: number; lng: number; heading: number | null; hasFix: boolean }>({
    lat: 0, lng: 0, heading: null, hasFix: false
  });
  const targetPos = preferences.advancedGps;
  const mockDelay = targetPos.interval;
  const mockStartDelay = targetPos.initialDelay;
  const [isMocking, setIsMocking] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const silenceSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const silenceFramesToSendRef = useRef(0);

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

  // Rola o chat para o fim quando tem nova mensagem
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isTyping, screen]);

  useEffect(() => {
    if (isAuthenticated) mainRef.current?.focus();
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

    if (isRealGpsEnabled) {
      if ("geolocation" in navigator) {
        const onPositionSuccess = (pos: GeolocationPosition) => {
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          setHasGpsFix(true);
          setGpsStatus("GPS ativo");
          setCurrentPos(prev => {
            const next = { ...prev, lat, lng };
            currentPosRef.current = { ...next, hasFix: true };
            return next;
          });

          // Envia atualização imediata de localização se o WebSocket de voz estiver aberto
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: "LOCATION", lat, lng }));
          }
        };

        const onPositionError = (err: GeolocationPositionError) => {
          console.error("Erro GPS:", err);
          setGpsStatus("GPS indisponível (verifique a permissão de localização)");
        };

        navigator.geolocation.getCurrentPosition(onPositionSuccess, onPositionError, {
          enableHighAccuracy: true,
          timeout: 10000,
          maximumAge: 30000
        });

        watchId = navigator.geolocation.watchPosition(
          onPositionSuccess,
          onPositionError,
          { enableHighAccuracy: true, maximumAge: 10000 }
        );
      } else {
        setGpsStatus("GPS não suportado neste navegador");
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
        if (watchId !== undefined) navigator.geolocation.clearWatch(watchId);
        window.removeEventListener('deviceorientation', handleOrientation);
      };
    } else {
      setGpsStatus("GPS desativado");
    }
  }, [isRealGpsEnabled]);

  // Sincronização GPS com Backend
  useEffect(() => {
    let interval: ReturnType<typeof setInterval> | undefined;
    if (isRealGpsEnabled && isRecording && hasGpsFix) {
      interval = setInterval(async () => {
        try {
          await fetch("/api/update-position", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              sessionID: credentials.sessionId,
              lat: currentPos.lat,
              lng: currentPos.lng,
              heading: currentPos.heading,
              targetLat: targetPos.lat,
              targetLng: targetPos.lng
            })
          });
        } catch (e) {
          console.error("Erro ao enviar posição real:", e);
        }
      }, 5000); // Sincroniza a cada 5 segundos
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [isRealGpsEnabled, isRecording, hasGpsFix, currentPos, targetPos, credentials.sessionId]);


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
  const startRecording = async () => {
    if (audioContextRef.current) return;
    let startingContext: AudioContext | undefined;
    try {
      const AudioCtx = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) throw new Error("AudioContext não suportado");
      const audioContext = new AudioCtx({ sampleRate: 16000 });
      startingContext = audioContext;
      audioContextRef.current = audioContext;
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }

      if (audioContextRef.current !== audioContext) return;

      // Keep-alive de silêncio para evitar auto-suspend no iOS/Safari
      try {
        const silenceBuffer = audioContext.createBuffer(1, 1, 22050);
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
        audio: { channelCount: 1, sampleRate: 16000 }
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
      const gpsQuery = pos.hasFix ? `?lat=${encodeURIComponent(pos.lat)}&lng=${encodeURIComponent(pos.lng)}` : '';
      const socket = new WebSocket(`${protocol}//${wsHost}/ws/chat/${credentials.userId}/${credentials.sessionId}${gpsQuery}`);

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
            lng: currentPosRef.current.lng
          }));
        }

        setIsRecording(true);
        setIsMuted(false);
        silenceFramesToSendRef.current = 6;
        confirmMicrophone(true);
        setAudioStatus("Ouvindo... Toque novamente no microfone para enviar");
        socket.send("START");

        const source = audioContext.createMediaStreamSource(stream);
        const processor = audioContext.createScriptProcessor(4096, 1, 1);

        processor.onaudioprocess = (e) => {
          if (wsRef.current !== socket || socket.readyState !== WebSocket.OPEN) return;
          const inputData = e.inputBuffer.getChannelData(0);
          const pcmData = new Int16Array(inputData.length);

          if (isMutedRef.current) {
            if (silenceFramesToSendRef.current > 0) {
              silenceFramesToSendRef.current--;
              const silentPcm = new Int16Array(inputData.length);
              socket.send(silentPcm.buffer);
            } else {
              const outputData = e.outputBuffer.getChannelData(0);
              outputData.fill(0);
              return;
            }
          } else {
            silenceFramesToSendRef.current = 6;
          }

          if (!isMutedRef.current) {
            for (let i = 0; i < inputData.length; i++) {
              const s = Math.max(-1, Math.min(1, inputData[i]));
              pcmData[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
            }
            socket.send(pcmData.buffer);
          }

          const outputData = e.outputBuffer.getChannelData(0);
          outputData.fill(0);
        };

        source.connect(processor);
        processor.connect(audioContext.destination);
      };

      let nextPlayTime = 0;

      socket.onmessage = async (event) => {
        try {
          if (wsRef.current !== socket) return;

          if (audioContext.state === 'suspended') {
            await audioContext.resume();
          }

          const buffer = await event.data.arrayBuffer();
          if (wsRef.current !== socket) return;
          const int16Data = new Int16Array(buffer);

          const audioBuf = audioContext.createBuffer(1, int16Data.length, 24000);
          const channel = audioBuf.getChannelData(0);

          for (let i = 0; i < int16Data.length; i++) {
            channel[i] = int16Data[i] / 32768.0;
          }

          const source = audioContext.createBufferSource();
          source.buffer = audioBuf;
          source.connect(audioContext.destination);

          const currentTime = audioContext.currentTime;
          if (nextPlayTime < currentTime) nextPlayTime = currentTime;

          source.start(nextPlayTime);
          nextPlayTime += audioBuf.duration;

        } catch (e) {
          console.error("Ignorando mensagem de texto via WebSocket...", e);
        }
      };

      socket.onerror = () => {
        setAudioStatus("Erro na conexão com o assistente");
        stopRecording();
      };

      socket.onclose = () => {
        stopRecording();
      };

    } catch (err) {
      console.error(err);
      if (!startingContext || audioContextRef.current === startingContext) {
        stopRecording();
        setAudioStatus("Erro ao acessar o microfone. Verifique as permissões.");
      }
    }
  };

  const stopRecording = () => {
    setIsRecording(false);
    setIsMuted(false);
    setIsMocking(false);
    setAudioStatus("");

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

  // Alterna fala por toque/clique simples (100% compatível com TalkBack e VoiceOver)
  const handleMicToggle = () => {
    if (audioContextRef.current && audioContextRef.current.state === 'suspended') {
      audioContextRef.current.resume().catch(e => console.error("Erro ao resumir AudioContext:", e));
    }

    if (!isRecording) {
      startRecording();
    } else if (isMuted) {
      setIsMuted(false);
      confirmMicrophone(true);
      silenceFramesToSendRef.current = 6;
      setAudioStatus("Ouvindo... Toque novamente no microfone para enviar");
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send("START");
      }
    } else {
      setIsMuted(true);
      confirmMicrophone(false);
      silenceFramesToSendRef.current = 6;
      setAudioStatus("Microfone pausado. Aguardando resposta ou toque para falar novamente");
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send("END");
      }
    }
  };

  const handleMicToggleRef = useRef(handleMicToggle);
  handleMicToggleRef.current = handleMicToggle;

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
  const sendMessage = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!chatInput.trim() || isTyping) return;
    const { signal } = conversationRef.current;

    const userMessage = chatInput.trim();
    setMessages(prev => [...prev, { sender: 'user', text: userMessage }]);
    setChatInput("");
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

    return (
      <div className="auth-shell">
        <a href="#login-username" className="skip-link">Ir para o login</a>

        {/* Ondas/barras de voz estáticas integrando o fundo das duas colunas */}
        <aside className="auth-brand" aria-label="Apresentação institucional do AcessiBus">
          <div className="auth-brand-copy">
            <div className="auth-brand-logo-wrap">
              <AcessiBusLogo />
            </div>

            <h2 className="auth-headline">
              Transporte público guiado por voz.
            </h2>

            <p className="auth-lead">
              Consulte linhas, acompanhe seu trajeto em tempo real e receba alertas sonoros de proximidade com autonomia.
            </p>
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
        </aside>

        <main id="login-main" className="auth-form-side" aria-labelledby="login-form-title">
          <LoginForm
            headingRef={loginHeadingRef}
            fields={loginFields}
            onFieldsChange={setLoginFields}
            onSubmit={handleLogin}
            loginError={loginError}
            isLoggingIn={isLoggingIn}
          />

          <div className="auth-utility-bar" role="region" aria-label="Preferências de exibição">
            <button
              type="button"
              className="utility-btn"
              onClick={toggleTheme}
              aria-label={isDarkMode ? "Mudar para tema claro" : "Mudar para tema escuro"}
              aria-pressed={isDarkMode}
              title={isDarkMode ? "Mudar para tema claro" : "Mudar para tema escuro"}
            >
              {isDarkMode ? (
                <>
                  <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 7c-2.76 0-5 2.24-5 5s2.24 5 5 5 5-2.24 5-5-2.24-5-5-5zM2 13h2c.55 0 1-.45 1-1s-.45-1-1-1H2c-.55 0-1 .45-1 1s.45 1 1 1zm18 0h2c.55 0 1-.45 1-1s-.45-1-1-1h-2c-.55 0-1 .45-1 1s.45 1 1 1zM11 2v2c0 .55.45 1 1 1s1-.45 1-1V2c0-.55-.45-1-1-1s-1 .45-1 1zm0 18v2c0 .55.45 1 1 1s1-.45 1-1v-2c0-.55-.45-1-1-1s-1 .45-1 1z" /></svg>
                  <span className="utility-btn-label">Claro</span>
                </>
              ) : (
                <>
                  <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3c-4.97 0-9 4.03-9 9s4.03 9 9 9 9-4.03 9-9c0-.46-.04-.92-.1-1.36-.98 1.37-2.58 2.26-4.4 2.26-3.03 0-5.5-2.47-5.5-5.5 0-1.82.89-3.42 2.26-4.4C12.92 3.04 12.46 3 12 3z" /></svg>
                  <span className="utility-btn-label">Escuro</span>
                </>
              )}
            </button>
          </div>
        </main>
      </div>
    );
  }

  const isListening = isRecording && !isMuted;
  const micAriaLabel = !isRecording
    ? "Iniciar conversa por voz com o AcessiBus"
    : isMuted
      ? "Voltar a falar com o AcessiBus"
      : "Parar de falar e enviar ao AcessiBus";

  return (
    <div className="app-container">
      <a href="#main-content" className="skip-link">Pular para o conteúdo principal</a>
      {/* Header */}
      <header className="header">
        <AcessiBusLogo className="header-logo" />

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
        tabIndex={-1}
        aria-labelledby="screen-title"
        className={screen === 'audio' ? 'main-content' : screen === 'text' ? 'chat-container' : 'screen-content'}
      >
        {screen === 'audio' && (
          <>
            <div className="voice-intro">
              <h1 id="screen-title" className="voice-title">Assistente por voz</h1>
              <p>Toque no microfone e pergunte, por exemplo: “Quando passa o próximo ônibus?”</p>
            </div>
            <button
              type="button"
              className={`mic-button ${isListening ? 'recording' : ''} ${isRecording && isMuted ? 'muted' : ''}`}
              onClick={handleMicToggle}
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

            <p className={audioStatus ? "status-text" : "sr-only"} role="status">
              {audioStatus}
            </p>
          </>
        )}
        {screen === 'text' && (
          <>
            <h1 id="screen-title" className="sr-only">Chat com o AcessiBus</h1>
            <div
              className="chat-messages"
              role="log"
              aria-live="polite"
              aria-relevant="additions"
              aria-label="Histórico de mensagens"
            >
              {messages.length === 0 && (
                <p className="chat-empty-text">
                  Envie uma mensagem para iniciar o chat textual com o AcessiBus.
                </p>
              )}
              {messages.map((msg, idx) => (
                <div
                  key={idx}
                  className={`chat-bubble ${msg.sender} ${msg.sender === 'agent' ? 'markdown-body' : ''}`}
                >
                  <span className="sr-only">
                    {msg.sender === 'user' ? 'Você disse: ' : 'AcessiBus respondeu: '}
                  </span>
                  {msg.sender === 'agent' ? (
                    <ReactMarkdown>{msg.text}</ReactMarkdown>
                  ) : (
                    msg.text
                  )}
                </div>
              ))}
              {isTyping && (
                <div className="chat-bubble agent" role="status" aria-label="AcessiBus está digitando">
                  <div className="typing-indicator" aria-hidden="true">
                    <div className="typing-dot"></div>
                    <div className="typing-dot"></div>
                    <div className="typing-dot"></div>
                  </div>
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            <form className="chat-input-area" onSubmit={sendMessage}>
              <label htmlFor="chat-input" className="sr-only">
                Digite sua mensagem para o AcessiBus
              </label>
              <input
                id="chat-input"
                type="text"
                className="chat-input"
                placeholder="Escreva sua mensagem..."
                value={chatInput}
                onChange={e => setChatInput(e.target.value)}
              />
              <button
                type="submit"
                className="chat-send-btn"
                aria-label="Enviar mensagem"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z" />
                </svg>
              </button>
            </form>
          </>
        )}
        {screen === 'settings' && (
          <SettingsScreen
            account={credentials}
            preferences={preferences}
            onChange={changePreferences}
            onNewConversation={() => {
              resetConversation();
              setAnnouncement('Nova conversa pronta.');
              setScreen('audio');
            }}
            onLogout={logout}
            location={(
              <GpsSettings
                status={gpsStatus}
                enabled={preferences.gps}
                onToggle={gps => changePreferences({ gps }, gps ? 'Localização ativada.' : 'Localização desativada.')}
                advanced={preferences.advancedGps}
                onSave={advancedGps => changePreferences({ advancedGps }, 'Parâmetros de GPS salvos.')}
                isMocking={isMocking}
                onToggleMock={setIsMocking}
              />
            )}
          />
        )}
      </main>
      <p className="sr-only" role="status">{announcement}</p>
      <AppNavigation screen={screen} onNavigate={setScreen} />
    </div>
  );
}
