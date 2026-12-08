import { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import './index.css';

interface ChatMessage {
  sender: 'user' | 'agent';
  text: string;
}

export default function App() {
  const [mode, setMode] = useState<'audio' | 'text'>('audio');

  // Áudio States
  const [isRecording, setIsRecording] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const isMutedRef = useRef(false);
  const [audioStatus, setAudioStatus] = useState("Toque no botão de microfone para falar");

  useEffect(() => {
    isMutedRef.current = isMuted;
  }, [isMuted]);

  // Chat States
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [isTyping, setIsTyping] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const [isDarkMode, setIsDarkMode] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [loginError, setLoginError] = useState("");
  const [isLoggingIn, setIsLoggingIn] = useState(false);
  const [loginFields, setLoginFields] = useState({ username: "", password: "" });

  const [credentials, setCredentials] = useState({
    userId: "admin",
    name: "Administrador",
    sessionId: "sessao_123"
  });

  // GPS/Bússola Real States
  const [isRealGpsEnabled, setIsRealGpsEnabled] = useState(true);
  const [hasGpsFix, setHasGpsFix] = useState(false);
  const [gpsStatus, setGpsStatus] = useState("Obtendo localização GPS...");
  const [currentPos, setCurrentPos] = useState<{ lat: number; lng: number; heading: number | null; accuracy: number | null }>({
    lat: 0, lng: 0, heading: null, accuracy: null
  });
  const currentPosRef = useRef<{ lat: number; lng: number; heading: number | null; gpsHeading: number | null; accuracy: number | null; updatedAt: number; hasFix: boolean }>({
    lat: 0, lng: 0, heading: null, gpsHeading: null, accuracy: null, updatedAt: 0, hasFix: false
  });
  const [hasCustomTarget, setHasCustomTarget] = useState(false);
  const [targetPos, setTargetPos] = useState({
    lat: -23.48152, // Uniso Sorocaba (usado apenas se editado manualmente no DevTools)
    lng: -47.40052
  });
  const targetPosRef = useRef({ lat: -23.48152, lng: -47.40052, custom: false });

  useEffect(() => {
    targetPosRef.current = { ...targetPos, custom: hasCustomTarget };
  }, [targetPos, hasCustomTarget]);

  // Mock Developer Mode States
  const [isMocking, setIsMocking] = useState(false);
  const [mockDelay, setMockDelay] = useState(8); // Segundos
  const [mockStartDelay, setMockStartDelay] = useState(30); // Delay inicial em segundos

  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const silenceSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const silenceFramesToSendRef = useRef(0);
  const lastVoiceActivityRef = useRef<number>(Date.now());

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', isDarkMode ? 'dark' : 'light');
  }, [isDarkMode]);

  // Rola o chat para o fim quando tem nova mensagem
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isTyping]);

  // Fecha o modal com Escape
  useEffect(() => {
    if (!isModalOpen) return;
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsModalOpen(false);
    };
    window.addEventListener('keydown', handleEsc);
    return () => window.removeEventListener('keydown', handleEsc);
  }, [isModalOpen]);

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
  const startRecording = async () => {
    try {
      const AudioCtx = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) throw new Error("AudioContext não suportado");
      const audioContext = new AudioCtx({ sampleRate: 16000 });
      audioContextRef.current = audioContext;
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }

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

      setAudioStatus("Conectando ao assistente...");
      streamRef.current = stream;
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsHost = window.location.host;

      const pos = currentPosRef.current;
      const accParam = pos.accuracy !== null ? `&accuracy=${encodeURIComponent(Math.round(pos.accuracy))}` : '';
      const gpsQuery = pos.hasFix ? `?lat=${encodeURIComponent(pos.lat)}&lng=${encodeURIComponent(pos.lng)}${accParam}` : '';
      wsRef.current = new WebSocket(`${protocol}//${wsHost}/ws/chat/${credentials.userId}/${credentials.sessionId}${gpsQuery}`);

      wsRef.current.onopen = async () => {
        if (audioContextRef.current && audioContextRef.current.state === 'suspended') {
          try {
            await audioContextRef.current.resume();
          } catch (e) {
            console.error("Erro ao resumir AudioContext no onopen:", e);
          }
        }

        if (currentPosRef.current.hasFix) {
          wsRef.current?.send(JSON.stringify({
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
        lastVoiceActivityRef.current = Date.now();
        silenceFramesToSendRef.current = 6;
        setAudioStatus("Ouvindo... Toque novamente no microfone para enviar");
        wsRef.current?.send("START");

        const source = audioContext.createMediaStreamSource(stream);
        const processor = audioContext.createScriptProcessor(4096, 1, 1);

        processor.onaudioprocess = (e) => {
          if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
          const inputData = e.inputBuffer.getChannelData(0);
          const pcmData = new Int16Array(inputData.length);

          if (isMutedRef.current) {
            if (silenceFramesToSendRef.current > 0) {
              silenceFramesToSendRef.current--;
              const silentPcm = new Int16Array(inputData.length);
              wsRef.current.send(silentPcm.buffer);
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
            wsRef.current.send(pcmData.buffer);
          }

          const outputData = e.outputBuffer.getChannelData(0);
          outputData.fill(0);
        };

        source.connect(processor);
        processor.connect(audioContext.destination);
      };

      let nextPlayTime = 0;

      wsRef.current.onmessage = async (event) => {
        try {
          if (!audioContextRef.current) return;

          if (audioContextRef.current.state === 'suspended') {
            await audioContextRef.current.resume();
          }

          const buffer = await event.data.arrayBuffer();
          const int16Data = new Int16Array(buffer);

          const audioBuf = audioContextRef.current.createBuffer(1, int16Data.length, 24000);
          const channel = audioBuf.getChannelData(0);

          for (let i = 0; i < int16Data.length; i++) {
            channel[i] = int16Data[i] / 32768.0;
          }

          const source = audioContextRef.current.createBufferSource();
          source.buffer = audioBuf;
          source.connect(audioContextRef.current.destination);

          const currentTime = audioContextRef.current.currentTime;
          if (nextPlayTime < currentTime) nextPlayTime = currentTime;

          lastVoiceActivityRef.current = Date.now();
          source.start(nextPlayTime);
          nextPlayTime += audioBuf.duration;

        } catch (e) {
          console.error("Ignorando mensagem de texto via WebSocket...", e);
        }
      };

      wsRef.current.onerror = () => {
        setAudioStatus("Erro na conexão com o assistente");
        stopRecording();
      };

      wsRef.current.onclose = () => {
        stopRecording();
      };

    } catch (err) {
      console.error(err);
      setAudioStatus("Erro ao acessar o microfone. Verifique as permissões.");
    }
  };

  const stopRecording = () => {
    setIsRecording(false);
    setIsMuted(false);
    setIsMocking(false);
    setAudioStatus("Toque no botão de microfone para falar");

    if (silenceSourceRef.current) {
      try {
        silenceSourceRef.current.stop();
      } catch { /* ignore */ }
      silenceSourceRef.current = null;
    }

    if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
      audioContextRef.current.close();
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop());
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
  };

  // Alterna fala por toque/clique simples (100% compatível com TalkBack e VoiceOver)
  const handleMicToggle = () => {
    // No iOS/Safari, solicita permissão da bússola dentro do gesto do usuário
    const DeviceOrientationWithPerm = DeviceOrientationEvent as unknown as {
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
      setIsMuted(false);
      lastVoiceActivityRef.current = Date.now();
      silenceFramesToSendRef.current = 6;
      setAudioStatus("Ouvindo... Toque novamente no microfone para enviar");
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send("START");
      }
    } else {
      setIsMuted(true);
      lastVoiceActivityRef.current = Date.now();
      silenceFramesToSendRef.current = 6;
      setAudioStatus("Microfone pausado. Aguardando resposta ou toque para falar novamente");
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send("END");
      }
    }
  };

  const handleMicToggleRef = useRef(handleMicToggle);
  handleMicToggleRef.current = handleMicToggle;

  // Encerra sessão Live ociosa após 5 minutos sem atividade (economiza cota da API)
  const stopRecordingRef = useRef(stopRecording);
  stopRecordingRef.current = stopRecording;

  useEffect(() => {
    if (!isRecording) return;
    const IDLE_MS = 5 * 60 * 1000;
    const timer = setInterval(() => {
      if (isMutedRef.current && Date.now() - lastVoiceActivityRef.current >= IDLE_MS) {
        stopRecordingRef.current();
        setAudioStatus("Chamada encerrada por inatividade. Toque no microfone para falar.");
      }
    }, 30000);
    return () => clearInterval(timer);
  }, [isRecording]);

  // Atalho de Teclado para alternar microfone (Espaço, quando não está em input/botão)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'BUTTON') return;
      if (e.code === 'Space' && mode === 'audio' && !e.repeat) {
        e.preventDefault();
        handleMicToggleRef.current();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [mode]);


  // ===================== TEXT CHAT LOGIC =====================
  const sendMessage = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!chatInput.trim()) return;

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
        if (pos.accuracy !== null) {
          bodyPayload.accuracy = pos.accuracy;
        }
      }

      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(bodyPayload)
      });

      if (!response.ok) throw new Error("Erro da API Textual");
      const data = await response.json();

      setMessages(prev => [...prev, { sender: 'agent', text: data.response }]);
    } catch (error) {
      console.error(error);
      setMessages(prev => [...prev, { sender: 'agent', text: "Erro ao comunicar com a rede." }]);
    } finally {
      setIsTyping(false);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoginError("");
    setIsLoggingIn(true);

    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: loginFields.username,
          password: loginFields.password
        })
      });

      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail || "Falha na autenticação");
      }

      const data = await response.json();
      setCredentials({
        userId: data.user.username,
        name: data.user.name,
        sessionId: `sessao_${Math.random().toString(36).substr(2, 9)}`
      });
      setIsAuthenticated(true);
    } catch (err: unknown) {
      setLoginError(err instanceof Error ? err.message : "Falha na autenticação");
    } finally {
      setIsLoggingIn(false);
    }
  };


  if (!isAuthenticated) {
    return (
      <div className="app-container">
        <main className="login-container" aria-label="Tela de acesso ao AcessiBus">
          <div className="login-card">
            <div className="login-header">
              <div className="logo-container" style={{ transform: 'scale(1.35)', marginBottom: '0.75rem' }} aria-hidden="true">
                <svg className="logo-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M4 16c0 .88.39 1.67 1 2.22V20c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1h8v1c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1.78c.61-.55 1-1.34 1-2.22V6c0-3.5-3.58-4-8-4s-8 .5-8 4v10zm3.5 1c-.83 0-1.5-.67-1.5-1.5S6.67 14 7.5 14s1.5.67 1.5 1.5S8.33 17 7.5 17zm9 0c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm1.5-6H6V6h12v5z" />
                </svg>
                <span className="logo-text">AcessiBus</span>
              </div>
              <h1>AcessiBus</h1>
              <p>Entre com suas credenciais de acesso</p>
            </div>

            <form className="login-form" onSubmit={handleLogin}>
              <div className="input-group">
                <label htmlFor="login-username">Usuário</label>
                <input
                  id="login-username"
                  type="text"
                  autoComplete="username"
                  placeholder="Digite seu usuário"
                  value={loginFields.username}
                  onChange={e => setLoginFields({ ...loginFields, username: e.target.value })}
                  required
                />
              </div>

              <div className="input-group">
                <label htmlFor="login-password">Senha</label>
                <input
                  id="login-password"
                  type="password"
                  autoComplete="current-password"
                  placeholder="Digite sua senha"
                  value={loginFields.password}
                  onChange={e => setLoginFields({ ...loginFields, password: e.target.value })}
                  required
                />
              </div>

              {loginError && (
                <div className="error-message" role="alert" aria-live="assertive">
                  {loginError}
                </div>
              )}

              <button className="login-btn" type="submit" disabled={isLoggingIn}>
                {isLoggingIn ? "Autenticando..." : "Entrar"}
              </button>
            </form>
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
      {/* Modal Overlay Config */}
      {isModalOpen && (
        <div
          className="modal-overlay"
          role="dialog"
          aria-modal="true"
          aria-labelledby="modal-title"
        >
          <div className="modal-content">
            <h2 id="modal-title">Configurações e Localização</h2>

            <div className="input-group">
              <label htmlFor="cred-userid">ID do Usuário</label>
              <input
                id="cred-userid"
                value={credentials.userId}
                onChange={e => setCredentials({ ...credentials, userId: e.target.value })}
              />
            </div>

            <div className="input-group">
              <label htmlFor="cred-sessionid">ID da Sessão</label>
              <input
                id="cred-sessionid"
                value={credentials.sessionId}
                onChange={e => setCredentials({ ...credentials, sessionId: e.target.value })}
              />
            </div>

            {/* Dev Tools Section */}
            <div className="dev-tools-section">
              <h3>Ferramentas de GPS e Simulação</h3>

              <div className="toggle-group">
                <label htmlFor="toggle-real-gps">GPS Real</label>
                <button
                  id="toggle-real-gps"
                  type="button"
                  aria-pressed={isRealGpsEnabled}
                  className={`mock-btn ${isRealGpsEnabled ? 'active' : ''}`}
                  onClick={() => setIsRealGpsEnabled(!isRealGpsEnabled)}
                >
                  {isRealGpsEnabled ? 'Ativado' : 'Desativado'}
                </button>
              </div>

              {isRealGpsEnabled && (
                <div className="dev-tools-section" style={{ border: 'none', padding: 0, marginTop: 0 }}>
                  <div className="gps-readout" role="status" aria-live="polite">
                    Status: {gpsStatus}<br />
                    {hasGpsFix && (
                      <>
                        Lat: {currentPos.lat.toFixed(5)} | Lng: {currentPos.lng.toFixed(5)}<br />
                        Direção: {currentPos.heading?.toFixed(0) ?? 'N/A'}°
                      </>
                    )}
                  </div>
                  <div className="input-group">
                    <label htmlFor="target-lat">Latitude do Destino</label>
                    <input
                      id="target-lat"
                      type="number"
                      step="0.00001"
                      value={targetPos.lat}
                      onChange={e => {
                        setHasCustomTarget(true);
                        setTargetPos({ ...targetPos, lat: Number(e.target.value) });
                      }}
                    />
                  </div>
                  <div className="input-group">
                    <label htmlFor="target-lng">Longitude do Destino</label>
                    <input
                      id="target-lng"
                      type="number"
                      step="0.00001"
                      value={targetPos.lng}
                      onChange={e => {
                        setHasCustomTarget(true);
                        setTargetPos({ ...targetPos, lng: Number(e.target.value) });
                      }}
                    />
                  </div>
                </div>
              )}

              <div className="input-group">
                <label htmlFor="mock-delay">Intervalo do Mock GPS (segundos)</label>
                <input
                  id="mock-delay"
                  type="number"
                  min="5"
                  value={mockDelay}
                  onChange={e => setMockDelay(Number(e.target.value))}
                />
              </div>

              <div className="input-group">
                <label htmlFor="mock-start-delay">Atraso Inicial do Mock (segundos)</label>
                <input
                  id="mock-start-delay"
                  type="number"
                  min="0"
                  value={mockStartDelay}
                  onChange={e => setMockStartDelay(Number(e.target.value))}
                />
              </div>

              <div className="toggle-group">
                <label htmlFor="toggle-mock-gps">Simulação de Viagem (Mock)</label>
                <button
                  id="toggle-mock-gps"
                  type="button"
                  aria-pressed={isMocking}
                  className={`mock-btn ${isMocking ? 'active' : ''}`}
                  onClick={() => setIsMocking(!isMocking)}
                >
                  {isMocking ? 'Ativado' : 'Desativado'}
                </button>
              </div>
              <small className="helper-text">
                Quando ativado durante uma chamada de voz, envia alertas simulados de aproximação ao destino.
              </small>
            </div>

            <button
              type="button"
              className="modal-close-btn"
              onClick={() => setIsModalOpen(false)}
            >
              Fechar configurações
            </button>
          </div>
        </div>
      )}

      {/* Header */}
      <header className="header">
        <div className="logo-container">
          <svg className="logo-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M4 16c0 .88.39 1.67 1 2.22V20c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1h8v1c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1.78c.61-.55 1-1.34 1-2.22V6c0-3.5-3.58-4-8-4s-8 .5-8 4v10zm3.5 1c-.83 0-1.5-.67-1.5-1.5S6.67 14 7.5 14s1.5.67 1.5 1.5S8.33 17 7.5 17zm9 0c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm1.5-6H6V6h12v5z" />
          </svg>
          <h1 className="logo-text">AcessiBus</h1>
        </div>

        <div className="header-greeting">
          Olá, <strong>{credentials.name}</strong>
          <span
            className={`gps-badge ${hasGpsFix && currentPos.accuracy !== null && currentPos.accuracy > 50 ? 'warning' : ''}`}
            role="status"
            aria-live="polite"
          >
            {!hasGpsFix
              ? "Sem sinal GPS"
              : (currentPos.accuracy !== null && currentPos.accuracy > 50
                ? "GPS com precisão baixa"
                : "GPS ativo")}
          </span>
        </div>

        <div className="header-actions">
          <button
            type="button"
            className="icon-btn theme-btn"
            onClick={() => setIsDarkMode(!isDarkMode)}
            aria-label={isDarkMode ? "Mudar para tema claro" : "Mudar para tema escuro"}
            aria-pressed={isDarkMode}
          >
            {isDarkMode ? (
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 7c-2.76 0-5 2.24-5 5s2.24 5 5 5 5-2.24 5-5-2.24-5-5-5zM2 13h2c.55 0 1-.45 1-1s-.45-1-1-1H2c-.55 0-1 .45-1 1s.45 1 1 1zm18 0h2c.55 0 1-.45 1-1s-.45-1-1-1h-2c-.55 0-1 .45-1 1s.45 1 1 1zM11 2v2c0 .55.45 1 1 1s1-.45 1-1V2c0-.55-.45-1-1-1s-1 .45-1 1zm0 18v2c0 .55.45 1 1 1s1-.45 1-1v-2c0-.55-.45-1-1-1s-1 .45-1 1zM5.99 4.58c-.39-.39-1.03-.39-1.41 0-.39.39-.39 1.03 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0s.39-1.03 0-1.41L5.99 4.58zm12.37 12.37c-.39-.39-1.03-.39-1.41 0-.39.39-.39 1.03 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0 .39-.39.39-1.03 0-1.41l-1.06-1.06zm1.06-10.96c.39-.39.39-1.03 0-1.41-.39-.39-1.03-.39-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06zM7.05 18.36c.39-.39.39-1.03 0-1.41-.39-.39-1.03-.39-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06z" /></svg>
            ) : (
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3c-4.97 0-9 4.03-9 9s4.03 9 9 9 9-4.03 9-9c0-.46-.04-.92-.1-1.36-.98 1.37-2.58 2.26-4.4 2.26-3.03 0-5.5-2.47-5.5-5.5 0-1.82.89-3.42 2.26-4.4C12.92 3.04 12.46 3 12 3z" /></svg>
            )}
          </button>

          <button
            type="button"
            className="icon-btn"
            onClick={() => setIsModalOpen(true)}
            aria-label="Abrir configurações e ferramentas de localização"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.06-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.73 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.06.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .43-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.49-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z" /></svg>
          </button>
        </div>
      </header>

      {/* Main Content Area based on Mode */}
      {mode === 'audio' ? (
        <main className="main-content" aria-label="Assistente por voz">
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

          <p className="status-text" role="status" aria-live="polite" aria-atomic="true">
            {audioStatus}
          </p>
        </main>
      ) : (
        <main className="chat-container" aria-label="Assistente por texto">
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
        </main>
      )}

      {/* Bottom Navigation */}
      <nav className="bottom-nav" aria-label="Navegação principal">
        <button
          type="button"
          className="nav-item home"
          onClick={() => setMode('audio')}
          aria-label="Início"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z" />
          </svg>
          <span className="nav-label">Início</span>
        </button>

        <button
          type="button"
          className={`nav-item ${mode === 'audio' ? 'active' : ''}`}
          onClick={() => setMode('audio')}
          aria-label="Modo de voz"
          aria-current={mode === 'audio' ? 'page' : undefined}
        >
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
            <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"></path><path d="M19 10v2a7 7 0 0 1-14 0v-2"></path><line x1="12" y1="19" x2="12" y2="22"></line>
          </svg>
          <span className="nav-label">Voz</span>
        </button>

        <button
          type="button"
          className={`nav-item ${mode === 'text' ? 'active' : ''}`}
          onClick={() => setMode('text')}
          aria-label="Modo de chat em texto"
          aria-current={mode === 'text' ? 'page' : undefined}
        >
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
          </svg>
          <span className="nav-label">Chat</span>
        </button>

        <button
          type="button"
          className="nav-item heart"
          onClick={() => setIsModalOpen(true)}
          aria-label="Configurações de localização"
        >
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
            <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"></path>
          </svg>
          <span className="nav-label">GPS</span>
        </button>
      </nav>
    </div>
  );
}
