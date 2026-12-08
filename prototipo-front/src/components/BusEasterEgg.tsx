import { useEffect, useRef, useState } from 'react';

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface Shard {
  x: number;
  y: number;
  vx: number;
  vy: number;
  rot: number;
  vrot: number;
  pts: Array<{ x: number; y: number }>;
  alpha: number;
  tint: string;
}

interface CrackLine {
  pts: Array<{ x: number; y: number }>;
}

interface StrokePoint {
  x: number;
  y: number;
}

interface StrokeMeta {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
  ts: number;
}

function playBusHorn(ctx: AudioContext, startOffset: number, duration: number) {
  const now = ctx.currentTime + startOffset;
  const master = ctx.createGain();
  master.gain.setValueAtTime(0.001, now);
  master.gain.exponentialRampToValueAtTime(0.28, now + 0.03);
  master.gain.setValueAtTime(0.26, now + Math.max(0.04, duration - 0.06));
  master.gain.exponentialRampToValueAtTime(0.001, now + duration);

  const filter = ctx.createBiquadFilter();
  filter.type = 'lowpass';
  filter.frequency.setValueAtTime(980, now);
  filter.Q.setValueAtTime(2.2, now);

  // Buzina dupla de ônibus urbano (dois tons graves levemente dissonantes)
  const freqs = [233.08, 293.66, 466.16];
  const types: OscillatorType[] = ['sawtooth', 'sawtooth', 'triangle'];
  const gains = [0.5, 0.45, 0.18];

  freqs.forEach((f, idx) => {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = types[idx];
    osc.frequency.setValueAtTime(f, now);
    g.gain.setValueAtTime(gains[idx], now);
    osc.connect(g);
    g.connect(filter);
    osc.start(now);
    osc.stop(now + duration + 0.02);
  });

  filter.connect(master);
  master.connect(ctx.destination);
}

function playGlassCrash(ctx: AudioContext) {
  const now = ctx.currentTime;
  const duration = 0.42;
  const bufferSize = Math.floor(ctx.sampleRate * duration);
  const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < bufferSize; i++) {
    const env = Math.pow(1 - i / bufferSize, 2.2);
    data[i] = (Math.random() * 2 - 1) * env;
  }

  const noise = ctx.createBufferSource();
  noise.buffer = buffer;

  const hp = ctx.createBiquadFilter();
  hp.type = 'bandpass';
  hp.frequency.setValueAtTime(2600, now);
  hp.Q.setValueAtTime(0.8, now);

  const gain = ctx.createGain();
  gain.gain.setValueAtTime(0.32, now);
  gain.gain.exponentialRampToValueAtTime(0.001, now + duration);

  noise.connect(hp);
  hp.connect(gain);
  gain.connect(ctx.destination);
  noise.start(now);

  // Grave do impacto (thud)
  const thud = ctx.createOscillator();
  const thudGain = ctx.createGain();
  thud.type = 'sine';
  thud.frequency.setValueAtTime(110, now);
  thud.frequency.exponentialRampToValueAtTime(34, now + 0.22);
  thudGain.gain.setValueAtTime(0.38, now);
  thudGain.gain.exponentialRampToValueAtTime(0.001, now + 0.24);
  thud.connect(thudGain);
  thudGain.connect(ctx.destination);
  thud.start(now);
  thud.stop(now + 0.25);
}

function isStrokeOne(pts: StrokePoint[]): StrokeMeta | null {
  if (pts.length < 4) return null;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of pts) {
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  const h = maxY - minY;
  const w = maxX - minX;
  const dy = pts[pts.length - 1].y - pts[0].y;
  if (h < 50 || dy < 40) return null;
  if (w > h * 0.72) return null;
  return { minX, maxX, minY, maxY, ts: Date.now() };
}

function isStrokeThree(pts: StrokePoint[], s1: StrokeMeta): boolean {
  if (pts.length < 10) return false;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of pts) {
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  const h = maxY - minY;
  const w = maxX - minX;
  const dy = pts[pts.length - 1].y - pts[0].y;
  const centerX = (minX + maxX) / 2;

  // Deve estar à direita do "1" e ter altura/largura compatíveis
  if (centerX < s1.minX + 10) return false;
  if (h < 45 || w < 18 || dy < 30) return false;

  // Conta inversões horizontais significativas (curva de cima + curva de baixo do "3")
  const threshold = Math.max(8, w * 0.14);
  let dir = 0; // 1 = direita, -1 = esquerda
  let anchorX = pts[0].x;
  let reversals = 0;

  for (let i = 1; i < pts.length; i++) {
    const dx = pts[i].x - anchorX;
    if (dir === 0) {
      if (Math.abs(dx) >= threshold) {
        dir = dx > 0 ? 1 : -1;
        anchorX = pts[i].x;
      }
    } else if (dir === 1) {
      if (pts[i].x > anchorX) {
        anchorX = pts[i].x;
      } else if (anchorX - pts[i].x >= threshold) {
        reversals++;
        dir = -1;
        anchorX = pts[i].x;
      }
    } else {
      if (pts[i].x < anchorX) {
        anchorX = pts[i].x;
      } else if (pts[i].x - anchorX >= threshold) {
        reversals++;
        dir = 1;
        anchorX = pts[i].x;
      }
    }
  }

  return reversals >= 2;
}

export default function BusEasterEgg() {
  const [active, setActive] = useState(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const activeRef = useRef(false);
  const overLogoRef = useRef(false);
  const keyBufRef = useRef('');
  const lastKeyTsRef = useRef(0);
  const strokePtsRef = useRef<StrokePoint[]>([]);
  const firstStrokeRef = useRef<StrokeMeta | null>(null);

  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  // Gatilhos: Desktop (hover na logo + 1313) e Celular (desenhar "13" passivamente)
  useEffect(() => {
    const trigger = () => {
      if (activeRef.current) return;
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      if (reduced) {
        try {
          const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
          const ctx = new AudioCtx();
          playBusHorn(ctx, 0.05, 0.32);
          playBusHorn(ctx, 0.5, 0.38);
          setTimeout(() => ctx.close().catch(() => {}), 1400);
        } catch {
          // ignore
        }
        return;
      }
      setActive(true);
    };

    const handlePointerMove = (e: PointerEvent) => {
      const target = e.target as HTMLElement | null;
      overLogoRef.current = Boolean(target && target.closest('.logo-container'));
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (!overLogoRef.current) return;
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA') return;
      if (!/^[0-9]$/.test(e.key)) return;

      const now = Date.now();
      if (now - lastKeyTsRef.current > 2500) {
        keyBufRef.current = '';
      }
      lastKeyTsRef.current = now;
      keyBufRef.current = (keyBufRef.current + e.key).slice(-4);
      if (keyBufRef.current === '1313') {
        keyBufRef.current = '';
        trigger();
      }
    };

    const handleTouchStart = (e: TouchEvent) => {
      if (e.touches.length !== 1) {
        strokePtsRef.current = [];
        return;
      }
      const t = e.touches[0];
      strokePtsRef.current = [{ x: t.clientX, y: t.clientY }];
    };

    const handleTouchMove = (e: TouchEvent) => {
      if (e.touches.length !== 1 || strokePtsRef.current.length === 0) return;
      const t = e.touches[0];
      const last = strokePtsRef.current[strokePtsRef.current.length - 1];
      if (Math.hypot(t.clientX - last.x, t.clientY - last.y) >= 4) {
        strokePtsRef.current.push({ x: t.clientX, y: t.clientY });
      }
    };

    const handleTouchEnd = () => {
      const pts = strokePtsRef.current;
      strokePtsRef.current = [];
      if (pts.length < 4) return;

      const now = Date.now();
      const prev = firstStrokeRef.current;

      if (prev && now - prev.ts <= 3200 && isStrokeThree(pts, prev)) {
        firstStrokeRef.current = null;
        trigger();
        return;
      }

      const s1 = isStrokeOne(pts);
      if (s1) {
        firstStrokeRef.current = s1;
      } else if (prev && now - prev.ts > 3200) {
        firstStrokeRef.current = null;
      }
    };

    window.addEventListener('pointermove', handlePointerMove, { passive: true });
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('touchstart', handleTouchStart, { passive: true });
    window.addEventListener('touchmove', handleTouchMove, { passive: true });
    window.addEventListener('touchend', handleTouchEnd, { passive: true });

    return () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('touchstart', handleTouchStart);
      window.removeEventListener('touchmove', handleTouchMove);
      window.removeEventListener('touchend', handleTouchEnd);
    };
  }, []);

  // Animação 3D Canvas (ônibus acelerando -> impacto + tela despedaçando -> 2 buzinadas -> saída de cena)
  useEffect(() => {
    if (!active) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx2d = canvas.getContext('2d');
    if (!ctx2d) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let W = window.innerWidth;
    let H = window.innerHeight;
    const resize = () => {
      W = window.innerWidth;
      H = window.innerHeight;
      canvas.width = Math.floor(W * dpr);
      canvas.height = Math.floor(H * dpr);
      ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener('resize', resize);

    let audioCtx: AudioContext | null = null;
    try {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      audioCtx = new AudioCtx();
    } catch {
      audioCtx = null;
    }

    const IMPACT_T = 1.15;
    const HONK1_T = 1.82;
    const HONK2_T = 2.40;
    const EXIT_T = 3.15;
    const END_T = 5.05;

    let impacted = false;
    let honk1Played = false;
    let honk2Played = false;
    const shards: Shard[] = [];
    const cracks: CrackLine[] = [];
    const rootEl = document.getElementById('root');

    const spawnShatter = (cx: number, cy: number) => {
      // Teia radial de rachaduras no vidro
      const rays = 16;
      for (let i = 0; i < rays; i++) {
        const baseAngle = (i / rays) * Math.PI * 2 + (Math.random() - 0.5) * 0.2;
        const pts: Array<{ x: number; y: number }> = [{ x: cx, y: cy }];
        let r = 0;
        let a = baseAngle;
        const maxR = Math.hypot(W, H) * (0.45 + Math.random() * 0.35);
        while (r < maxR) {
          r += 35 + Math.random() * 65;
          a += (Math.random() - 0.5) * 0.22;
          pts.push({ x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r });
        }
        cracks.push({ pts });
      }

      // Cacos de vidro poligonais que estilhaçam e caem com gravidade
      for (let i = 0; i < 58; i++) {
        const ang = Math.random() * Math.PI * 2;
        const dist = Math.random() * Math.min(W, H) * 0.38;
        const sx = cx + Math.cos(ang) * dist;
        const sy = cy + Math.sin(ang) * dist;
        const size = 14 + Math.random() * 34;
        const sides = Math.random() > 0.45 ? 3 : 4;
        const poly: Array<{ x: number; y: number }> = [];
        for (let s = 0; s < sides; s++) {
          const pa = (s / sides) * Math.PI * 2 + Math.random() * 0.6;
          const pr = size * (0.55 + Math.random() * 0.6);
          poly.push({ x: Math.cos(pa) * pr, y: Math.sin(pa) * pr });
        }
        const speed = 120 + Math.random() * 440;
        shards.push({
          x: sx,
          y: sy,
          vx: Math.cos(ang) * speed + (Math.random() - 0.5) * 140,
          vy: Math.sin(ang) * speed - 180 - Math.random() * 180,
          rot: Math.random() * Math.PI * 2,
          vrot: (Math.random() - 0.5) * 11,
          pts: poly,
          alpha: 0.78 + Math.random() * 0.22,
          tint: Math.random() > 0.4 ? 'rgba(215, 240, 255,' : 'rgba(255, 255, 255,',
        });
      }
    };

    // Projeção 3D em perspectiva (eixos: +X direita, +Y cima, +Z profundidade)
    const project = (p: Vec3, fov: number): { x: number; y: number; scale: number } | null => {
      if (p.z <= 0.3) return null;
      const scale = fov / p.z;
      return {
        x: W * 0.5 + p.x * scale,
        y: H * 0.54 - p.y * scale,
        scale,
      };
    };

    const transformPt = (p: Vec3, pos: Vec3, yaw: number, pitch: number): Vec3 => {
      // Rotação em X (pitch)
      const cp = Math.cos(pitch);
      const sp = Math.sin(pitch);
      const y1 = p.y * cp - p.z * sp;
      const z1 = p.y * sp + p.z * cp;
      // Rotação em Y (yaw)
      const cy = Math.cos(yaw);
      const sy = Math.sin(yaw);
      const x2 = p.x * cy + z1 * sy;
      const z2 = -p.x * sy + z1 * cy;
      return { x: x2 + pos.x, y: y1 + pos.y, z: z2 + pos.z };
    };

    const drawBus3D = (pos: Vec3, yaw: number, pitch: number, honking: boolean) => {
      const fov = Math.min(W, H) * 1.05;
      const bw = 1.35; // meia largura
      const bh = 1.48; // meia altura
      const bl = 3.1;  // meio comprimento

      const faces: Array<{ pts: Vec3[]; color: string; stroke?: string; glow?: boolean }> = [];

      const addQuad = (a: Vec3, b: Vec3, c: Vec3, d: Vec3, color: string, stroke?: string, glow?: boolean) => {
        faces.push({
          pts: [
            transformPt(a, pos, yaw, pitch),
            transformPt(b, pos, yaw, pitch),
            transformPt(c, pos, yaw, pitch),
            transformPt(d, pos, yaw, pitch),
          ],
          color,
          stroke,
          glow,
        });
      };

      // Corpo principal do ônibus (azul AcessiBus + teto branco)
      // Frente (z = -bl, virada para a câmera)
      addQuad(
        { x: -bw, y: -bh, z: -bl },
        { x: bw, y: -bh, z: -bl },
        { x: bw, y: bh, z: -bl },
        { x: -bw, y: bh, z: -bl },
        '#1d4ed8',
        '#0f172a'
      );
      // Faixa amarela frontal (acessibilidade / ônibus urbano)
      addQuad(
        { x: -bw, y: -0.45, z: -bl - 0.01 },
        { x: bw, y: -0.45, z: -bl - 0.01 },
        { x: bw, y: -0.18, z: -bl - 0.01 },
        { x: -bw, y: -0.18, z: -bl - 0.01 },
        '#facc15'
      );
      // Para-choque frontal escuro
      addQuad(
        { x: -bw - 0.04, y: -bh - 0.05, z: -bl - 0.06 },
        { x: bw + 0.04, y: -bh - 0.05, z: -bl - 0.06 },
        { x: bw + 0.04, y: -bh + 0.36, z: -bl - 0.06 },
        { x: -bw - 0.04, y: -bh + 0.36, z: -bl - 0.06 },
        '#1e293b',
        '#0f172a'
      );
      // Para-brisa panorâmico escuro com reflexo
      addQuad(
        { x: -bw + 0.14, y: -0.05, z: -bl - 0.02 },
        { x: bw - 0.14, y: -0.05, z: -bl - 0.02 },
        { x: bw - 0.18, y: bh - 0.42, z: -bl - 0.02 },
        { x: -bw + 0.18, y: bh - 0.42, z: -bl - 0.02 },
        '#0f172a',
        '#38bdf8'
      );
      // Reflexo diagonal no para-brisa
      addQuad(
        { x: -bw + 0.25, y: 0.05, z: -bl - 0.025 },
        { x: -bw + 0.65, y: 0.05, z: -bl - 0.025 },
        { x: 0.15, y: bh - 0.48, z: -bl - 0.025 },
        { x: -0.25, y: bh - 0.48, z: -bl - 0.025 },
        'rgba(186, 230, 253, 0.25)'
      );
      // Letreiro digital LED "1313" no topo frontal
      addQuad(
        { x: -0.82, y: bh - 0.36, z: -bl - 0.025 },
        { x: 0.82, y: bh - 0.36, z: -bl - 0.025 },
        { x: 0.82, y: bh - 0.09, z: -bl - 0.025 },
        { x: -0.82, y: bh - 0.09, z: -bl - 0.025 },
        '#020617',
        '#334155'
      );

      // Faróis frontais (brilham forte quando buzina!)
      const hlColor = honking ? '#fef08a' : '#fde047';
      addQuad(
        { x: -bw + 0.15, y: -bh + 0.44, z: -bl - 0.03 },
        { x: -bw + 0.56, y: -bh + 0.44, z: -bl - 0.03 },
        { x: -bw + 0.56, y: -bh + 0.72, z: -bl - 0.03 },
        { x: -bw + 0.15, y: -bh + 0.72, z: -bl - 0.03 },
        hlColor,
        '#ffffff',
        true
      );
      addQuad(
        { x: bw - 0.56, y: -bh + 0.44, z: -bl - 0.03 },
        { x: bw - 0.15, y: -bh + 0.44, z: -bl - 0.03 },
        { x: bw - 0.15, y: -bh + 0.72, z: -bl - 0.03 },
        { x: bw - 0.56, y: -bh + 0.72, z: -bl - 0.03 },
        hlColor,
        '#ffffff',
        true
      );

      // Lateral esquerda (x = -bw)
      addQuad(
        { x: -bw, y: -bh, z: bl },
        { x: -bw, y: -bh, z: -bl },
        { x: -bw, y: bh, z: -bl },
        { x: -bw, y: bh, z: bl },
        '#1e40af',
        '#0f172a'
      );
      // Janelas laterais esquerda
      addQuad(
        { x: -bw - 0.01, y: 0.0, z: bl - 0.35 },
        { x: -bw - 0.01, y: 0.0, z: -bl + 0.35 },
        { x: -bw - 0.01, y: bh - 0.32, z: -bl + 0.35 },
        { x: -bw - 0.01, y: bh - 0.32, z: bl - 0.35 },
        '#0f172a',
        '#38bdf8'
      );
      // Faixa amarela lateral esquerda
      addQuad(
        { x: -bw - 0.01, y: -0.45, z: bl },
        { x: -bw - 0.01, y: -0.45, z: -bl },
        { x: -bw - 0.01, y: -0.18, z: -bl },
        { x: -bw - 0.01, y: -0.18, z: bl },
        '#eab308'
      );

      // Lateral direita (x = +bw)
      addQuad(
        { x: bw, y: -bh, z: -bl },
        { x: bw, y: -bh, z: bl },
        { x: bw, y: bh, z: bl },
        { x: bw, y: bh, z: -bl },
        '#2563eb',
        '#0f172a'
      );
      // Janelas laterais direita
      addQuad(
        { x: bw + 0.01, y: 0.0, z: -bl + 0.35 },
        { x: bw + 0.01, y: 0.0, z: bl - 0.35 },
        { x: bw + 0.01, y: bh - 0.32, z: bl - 0.35 },
        { x: bw + 0.01, y: bh - 0.32, z: -bl + 0.35 },
        '#0f172a',
        '#38bdf8'
      );
      // Faixa amarela lateral direita
      addQuad(
        { x: bw + 0.01, y: -0.45, z: -bl },
        { x: bw + 0.01, y: -0.45, z: bl },
        { x: bw + 0.01, y: -0.18, z: bl },
        { x: bw + 0.01, y: -0.18, z: -bl },
        '#facc15'
      );

      // Teto branco + unidade de ar-condicionado
      addQuad(
        { x: -bw, y: bh, z: -bl },
        { x: bw, y: bh, z: -bl },
        { x: bw, y: bh, z: bl },
        { x: -bw, y: bh, z: bl },
        '#e2e8f0',
        '#94a3b8'
      );
      addQuad(
        { x: -0.75, y: bh + 0.2, z: -1.1 },
        { x: 0.75, y: bh + 0.2, z: -1.1 },
        { x: 0.75, y: bh + 0.2, z: 1.4 },
        { x: -0.75, y: bh + 0.2, z: 1.4 },
        '#f8fafc',
        '#cbd5e1'
      );

      // Retrovisores laterais
      addQuad(
        { x: -bw - 0.32, y: 0.35, z: -bl - 0.1 },
        { x: -bw - 0.08, y: 0.35, z: -bl - 0.1 },
        { x: -bw - 0.08, y: 0.82, z: -bl - 0.1 },
        { x: -bw - 0.32, y: 0.82, z: -bl - 0.1 },
        '#0f172a',
        '#64748b'
      );
      addQuad(
        { x: bw + 0.08, y: 0.35, z: -bl - 0.1 },
        { x: bw + 0.32, y: 0.35, z: -bl - 0.1 },
        { x: bw + 0.32, y: 0.82, z: -bl - 0.1 },
        { x: bw + 0.08, y: 0.82, z: -bl - 0.1 },
        '#0f172a',
        '#64748b'
      );

      // Rodas frontais (escuro abaixo do chassi)
      for (const side of [-1, 1]) {
        const rx = side * (bw - 0.16);
        addQuad(
          { x: rx - 0.22, y: -bh - 0.35, z: -bl + 0.45 },
          { x: rx + 0.22, y: -bh - 0.35, z: -bl + 0.45 },
          { x: rx + 0.22, y: -bh + 0.05, z: -bl + 0.45 },
          { x: rx - 0.22, y: -bh + 0.05, z: -bl + 0.45 },
          '#09090b'
        );
      }

      // Painter's algorithm: ordena polígonos de trás para frente pelo Z médio
      faces.sort((f1, f2) => {
        const z1 = (f1.pts[0].z + f1.pts[1].z + f1.pts[2].z + f1.pts[3].z) * 0.25;
        const z2 = (f2.pts[0].z + f2.pts[1].z + f2.pts[2].z + f2.pts[3].z) * 0.25;
        return z2 - z1;
      });

      // Sombra no chão
      const shadowCenter = project(transformPt({ x: 0, y: -bh - 0.35, z: 0 }, pos, yaw, 0), fov);
      if (shadowCenter) {
        ctx2d.save();
        ctx2d.fillStyle = 'rgba(0, 0, 0, 0.36)';
        ctx2d.beginPath();
        ctx2d.ellipse(
          shadowCenter.x,
          shadowCenter.y,
          Math.max(20, 1.9 * shadowCenter.scale),
          Math.max(8, 0.42 * shadowCenter.scale),
          0,
          0,
          Math.PI * 2
        );
        ctx2d.fill();
        ctx2d.restore();
      }

      for (const face of faces) {
        const proj = face.pts.map(p => project(p, fov));
        if (proj.some(p => !p)) continue;
        const p2 = proj as Array<{ x: number; y: number; scale: number }>;

        ctx2d.save();
        if (face.glow) {
          ctx2d.shadowColor = honking ? '#fef08a' : '#facc15';
          ctx2d.shadowBlur = honking ? 46 : 22;
        }
        ctx2d.beginPath();
        ctx2d.moveTo(p2[0].x, p2[0].y);
        for (let i = 1; i < p2.length; i++) ctx2d.lineTo(p2[i].x, p2[i].y);
        ctx2d.closePath();
        ctx2d.fillStyle = face.color;
        ctx2d.fill();
        if (face.stroke) {
          ctx2d.strokeStyle = face.stroke;
          ctx2d.lineWidth = 1.5;
          ctx2d.stroke();
        }
        ctx2d.restore();
      }

      // Texto LED "1313 ACESSIBUS" projetado no letreiro frontal
      const ledCenter = project(transformPt({ x: 0, y: bh - 0.22, z: -bl - 0.04 }, pos, yaw, pitch), fov);
      if (ledCenter && ledCenter.scale > 18) {
        ctx2d.save();
        ctx2d.font = `bold ${Math.max(10, Math.round(ledCenter.scale * 0.18))}px monospace`;
        ctx2d.fillStyle = '#fbbf24';
        ctx2d.shadowColor = '#f59e0b';
        ctx2d.shadowBlur = 10;
        ctx2d.textAlign = 'center';
        ctx2d.textBaseline = 'middle';
        ctx2d.fillText('1313 ACESSIBUS', ledCenter.x, ledCenter.y);
        ctx2d.restore();
      }

      // Ondas sonoras visuais durante as buzinadas
      if (honking) {
        const hornOrigin = project(transformPt({ x: 0, y: -0.35, z: -bl - 0.1 }, pos, yaw, pitch), fov);
        if (hornOrigin) {
          ctx2d.save();
          ctx2d.strokeStyle = 'rgba(250, 204, 21, 0.85)';
          ctx2d.lineWidth = 4;
          const pulse = (performance.now() % 280) / 280;
          for (let k = 0; k < 2; k++) {
            const r = (pulse + k * 0.5) % 1;
            ctx2d.globalAlpha = 1 - r;
            ctx2d.beginPath();
            ctx2d.arc(hornOrigin.x, hornOrigin.y, 40 + r * 170, 0, Math.PI * 2);
            ctx2d.stroke();
          }
          ctx2d.restore();
        }
      }
    };

    const startTs = performance.now();
    let lastTs = startTs;
    let rafId = 0;

    const frame = (now: number) => {
      const t = (now - startTs) / 1000;
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;

      ctx2d.clearRect(0, 0, W, H);

      // Calcula posição/rotação 3D do ônibus por fase
      let pos: Vec3 = { x: 0, y: 0, z: 34 };
      let yaw = -0.14;
      let pitch = 0;

      if (t < IMPACT_T) {
        // Fase 1: Aproximação acelerada vindo do fundo
        const p = t / IMPACT_T;
        const eased = p * p * p; // aceleração dramática
        pos = {
          x: -2.2 * (1 - eased),
          y: Math.sin(t * 26) * 0.04,
          z: 36 - eased * 30.2, // termina em z = 5.8 (frente do ônibus em z = 2.7)
        };
        yaw = -0.16 * (1 - eased);
        pitch = -0.02;
      } else if (t < EXIT_T) {
        // Fase 2 & 3: Impacto + freada + 2 buzinadas
        const sinceImpact = t - IMPACT_T;
        if (!impacted) {
          impacted = true;
          spawnShatter(W * 0.5, H * 0.52);
          if (audioCtx) playGlassCrash(audioCtx);
        }
        if (t >= HONK1_T && !honk1Played) {
          honk1Played = true;
          if (audioCtx) playBusHorn(audioCtx, 0, 0.34);
        }
        if (t >= HONK2_T && !honk2Played) {
          honk2Played = true;
          if (audioCtx) playBusHorn(audioCtx, 0, 0.42);
        }

        // Oscilação amortecida da suspensão após a freada brusca
        const recoil = Math.exp(-sinceImpact * 5.2) * Math.sin(sinceImpact * 18);
        pos = {
          x: 0,
          y: Math.abs(recoil) * 0.06,
          z: 5.8 + Math.min(0.6, sinceImpact * 0.35),
        };
        yaw = 0;
        pitch = recoil * 0.09;

        // Screen shake no #root nos primeiros 0.42s após o impacto
        if (rootEl) {
          if (sinceImpact < 0.42) {
            const amp = (1 - sinceImpact / 0.42) * 14;
            const sx = (Math.random() - 0.5) * amp * 2;
            const sy = (Math.random() - 0.5) * amp * 2;
            rootEl.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
          } else {
            rootEl.style.transform = '';
          }
        }
      } else {
        // Fase 4: Ré leve + vira e sai acelerando para a direita
        if (rootEl) rootEl.style.transform = '';
        const p = Math.min(1, (t - EXIT_T) / (END_T - EXIT_T));
        const eased = p * p;
        pos = {
          x: eased * 24,
          y: Math.sin(t * 22) * 0.03,
          z: 6.5 + eased * 18,
        };
        yaw = Math.min(1.05, p * 1.4);
        pitch = -0.02 * Math.sin(p * Math.PI);
      }

      const honking =
        (t >= HONK1_T && t <= HONK1_T + 0.36) ||
        (t >= HONK2_T && t <= HONK2_T + 0.44);

      // Desenha o ônibus 3D
      drawBus3D(pos, yaw, pitch, honking);

      // Desenha rachaduras no vidro + cacos despedaçando
      if (impacted) {
        const sinceImpact = t - IMPACT_T;
        const crackAlpha = t < EXIT_T ? 0.85 : Math.max(0, 0.85 * (1 - (t - EXIT_T) / 1.4));

        // Flash branco imediato do impacto
        if (sinceImpact < 0.16) {
          ctx2d.save();
          ctx2d.fillStyle = `rgba(255, 255, 255, ${(1 - sinceImpact / 0.16) * 0.72})`;
          ctx2d.fillRect(0, 0, W, H);
          ctx2d.restore();
        }

        // Rachaduras radiais
        if (crackAlpha > 0.01) {
          ctx2d.save();
          ctx2d.strokeStyle = `rgba(226, 244, 255, ${crackAlpha})`;
          ctx2d.shadowColor = 'rgba(15, 23, 42, 0.8)';
          ctx2d.shadowBlur = 4;
          ctx2d.lineWidth = 2;
          for (const line of cracks) {
            ctx2d.beginPath();
            ctx2d.moveTo(line.pts[0].x, line.pts[0].y);
            for (let i = 1; i < line.pts.length; i++) {
              ctx2d.lineTo(line.pts[i].x, line.pts[i].y);
            }
            ctx2d.stroke();
          }
          ctx2d.restore();
        }

        // Cacos caindo com gravidade
        for (const s of shards) {
          s.vy += 980 * dt;
          s.x += s.vx * dt;
          s.y += s.vy * dt;
          s.rot += s.vrot * dt;
          s.alpha = Math.max(0, s.alpha - dt * 0.34);
          if (s.alpha <= 0.01) continue;

          ctx2d.save();
          ctx2d.translate(s.x, s.y);
          ctx2d.rotate(s.rot);
          ctx2d.beginPath();
          ctx2d.moveTo(s.pts[0].x, s.pts[0].y);
          for (let i = 1; i < s.pts.length; i++) ctx2d.lineTo(s.pts[i].x, s.pts[i].y);
          ctx2d.closePath();
          ctx2d.fillStyle = `${s.tint}${(s.alpha * 0.55).toFixed(2)})`;
          ctx2d.fill();
          ctx2d.strokeStyle = `rgba(255, 255, 255, ${(s.alpha * 0.9).toFixed(2)})`;
          ctx2d.lineWidth = 1.4;
          ctx2d.stroke();
          ctx2d.restore();
        }
      }

      if (t < END_T) {
        rafId = requestAnimationFrame(frame);
      } else {
        if (rootEl) rootEl.style.transform = '';
        setActive(false);
      }
    };

    rafId = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      if (rootEl) rootEl.style.transform = '';
      if (audioCtx) audioCtx.close().catch(() => {});
    };
  }, [active]);

  if (!active) return null;

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      style={{
        position: 'fixed',
        inset: 0,
        width: '100vw',
        height: '100vh',
        pointerEvents: 'none',
        zIndex: 9999,
      }}
    />
  );
}
