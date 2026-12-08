import { useEffect, useRef, useState } from 'react';

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface DebrisChunk {
  x: number;
  y: number;
  vx: number;
  vy: number;
  rot: number;
  vrot: number;
  pts: Array<{ x: number; y: number }>;
  alpha: number;
  fill: string;
  stroke: string;
}

interface FlyingElement {
  el: HTMLElement;
  origTransform: string;
  origOpacity: string;
  origTransition: string;
  origWillChange: string;
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
  rx: number;
  ry: number;
  rz: number;
  vrx: number;
  vry: number;
  vrz: number;
}

interface SavedContainer {
  el: HTMLElement;
  origBg: string;
  origBorder: string;
  origShadow: string;
  origTransition: string;
}

const LOGO_SELECTOR = '.auth-logo-horizontal, .header-logo, .auth-brand-logo-wrap, .logo-container';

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

function playTabletSmash(ctx: AudioContext) {
  const now = ctx.currentTime;
  const duration = 0.48;
  const bufferSize = Math.floor(ctx.sampleRate * duration);
  const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < bufferSize; i++) {
    const env = Math.pow(1 - i / bufferSize, 1.9);
    data[i] = (Math.random() * 2 - 1) * env;
  }

  const noise = ctx.createBufferSource();
  noise.buffer = buffer;

  const bp = ctx.createBiquadFilter();
  bp.type = 'bandpass';
  bp.frequency.setValueAtTime(1150, now);
  bp.Q.setValueAtTime(0.7, now);

  const gain = ctx.createGain();
  gain.gain.setValueAtTime(0.36, now);
  gain.gain.exponentialRampToValueAtTime(0.001, now + duration);

  noise.connect(bp);
  bp.connect(gain);
  gain.connect(ctx.destination);
  noise.start(now);

  const thud = ctx.createOscillator();
  const thudGain = ctx.createGain();
  thud.type = 'sine';
  thud.frequency.setValueAtTime(125, now);
  thud.frequency.exponentialRampToValueAtTime(30, now + 0.28);
  thudGain.gain.setValueAtTime(0.45, now);
  thudGain.gain.exponentialRampToValueAtTime(0.001, now + 0.30);
  thud.connect(thudGain);
  thudGain.connect(ctx.destination);
  thud.start(now);
  thud.stop(now + 0.32);
}

function collectShatterTargets(): { elements: HTMLElement[]; containers: HTMLElement[] } {
  const root = document.querySelector('.app-container, .auth-shell');
  if (!root) return { elements: [], containers: [] };

  const selectors = [
    '.auth-brand-copy > *',
    '.login-header > *',
    '.login-form > *',
    '.auth-card > *',
    '.header > *',
    '.voice-intro > *',
    '.mic-button',
    '.visualizer',
    '.end-call-btn',
    '.status-text',
    '.bottom-nav > *',
    '.chat-messages > *',
    '.chat-input-form > *',
    '.app-version',
  ];

  const found: HTMLElement[] = [];
  for (const sel of selectors) {
    root.querySelectorAll<HTMLElement>(sel).forEach((el) => {
      if (!found.includes(el)) found.push(el);
    });
  }

  const nonNested = found.filter((el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) return false;
    return !found.some((other) => other !== el && other.contains(el));
  });

  if (nonNested.length === 0) {
    root.querySelectorAll<HTMLElement>(':scope > *').forEach((el) => nonNested.push(el));
  }

  const containers: HTMLElement[] = [];
  root.querySelectorAll<HTMLElement>('.login-card, .auth-card, .header, .bottom-nav').forEach((c) => {
    if (!nonNested.includes(c)) containers.push(c);
  });

  return { elements: nonNested, containers };
}

export default function BusEasterEgg() {
  const [active, setActive] = useState(false);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const activeRef = useRef(false);
  const overLogoRef = useRef(false);
  const keyBufRef = useRef('');
  const lastKeyTsRef = useRef(0);
  const logoTapCountRef = useRef(0);
  const lastLogoTapTsRef = useRef(0);

  useEffect(() => {
    activeRef.current = active;
  }, [active]);

  // Gatilhos:
  // - Desktop: mouse sobre a logo + digitar "1313"
  // - Mobile (e Desktop): 13 toques seguidos na logo AcessiBus (intervalo máx. 1,2 s entre toques)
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

    const isInsideLogo = (target: EventTarget | null): boolean => {
      return target instanceof Element && Boolean(target.closest(LOGO_SELECTOR));
    };

    const handlePointerMove = (e: PointerEvent) => {
      overLogoRef.current = isInsideLogo(e.target);
    };

    const handlePointerDown = (e: PointerEvent) => {
      if (!isInsideLogo(e.target)) return;
      overLogoRef.current = true;
      const now = Date.now();
      if (now - lastLogoTapTsRef.current > 1200) {
        logoTapCountRef.current = 0;
      }
      lastLogoTapTsRef.current = now;
      logoTapCountRef.current += 1;
      if (logoTapCountRef.current >= 13) {
        logoTapCountRef.current = 0;
        trigger();
      }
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

    window.addEventListener('pointermove', handlePointerMove, { passive: true });
    window.addEventListener('pointerdown', handlePointerDown, { passive: true });
    window.addEventListener('keydown', handleKeyDown);

    return () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  // Animação 3D Canvas + Explosão física dos elementos reais da interface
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

    const IMPACT_T = 1.12;
    const HONK1_T = 1.85;
    const HONK2_T = 2.42;
    const EXIT_T = 3.15;
    const REASSEMBLE_T = 4.35;
    const END_T = 5.25;

    let impacted = false;
    let honk1Played = false;
    let honk2Played = false;
    let reassembling = false;
    const debris: DebrisChunk[] = [];
    const flyingEls: FlyingElement[] = [];
    const savedContainers: SavedContainer[] = [];
    const rootEl = document.getElementById('root');
    const prevBodyOverflow = document.body.style.overflow;

    const restoreAllDom = () => {
      document.body.style.overflow = prevBodyOverflow;
      if (rootEl) rootEl.style.transform = '';
      for (const f of flyingEls) {
        f.el.style.transition = f.origTransition;
        f.el.style.transform = f.origTransform;
        f.el.style.opacity = f.origOpacity;
        f.el.style.willChange = f.origWillChange;
      }
      for (const c of savedContainers) {
        c.el.style.transition = c.origTransition;
        c.el.style.background = c.origBg;
        c.el.style.borderColor = c.origBorder;
        c.el.style.boxShadow = c.origShadow;
      }
    };

    const explodeInterface = (cx: number, cy: number) => {
      document.body.style.overflow = 'hidden';
      const { elements, containers } = collectShatterTargets();

      for (const c of containers) {
        const cs = window.getComputedStyle(c);
        const rect = c.getBoundingClientRect();
        const cardFill = cs.backgroundColor && cs.backgroundColor !== 'rgba(0, 0, 0, 0)'
          ? cs.backgroundColor
          : '#1e293b';
        const cardBorder = cs.borderColor || '#38bdf8';

        savedContainers.push({
          el: c,
          origBg: c.style.background,
          origBorder: c.style.borderColor,
          origShadow: c.style.boxShadow,
          origTransition: c.style.transition,
        });
        c.style.transition = 'none';
        c.style.background = 'transparent';
        c.style.borderColor = 'transparent';
        c.style.boxShadow = 'none';

        const pieces = 24;
        for (let i = 0; i < pieces; i++) {
          const sx = rect.left + Math.random() * rect.width;
          const sy = rect.top + Math.random() * rect.height;
          const dx = sx - cx;
          const dy = sy - cy;
          const dist = Math.max(20, Math.hypot(dx, dy));
          const ux = dx / dist;
          const uy = dy / dist;
          const size = 18 + Math.random() * 40;
          const sides = 4 + Math.floor(Math.random() * 2);
          const poly: Array<{ x: number; y: number }> = [];
          for (let s = 0; s < sides; s++) {
            const pa = (s / sides) * Math.PI * 2 + (Math.random() - 0.5) * 0.5;
            const pr = size * (0.55 + Math.random() * 0.55);
            poly.push({ x: Math.cos(pa) * pr, y: Math.sin(pa) * pr });
          }
          const blast = 360 + Math.random() * 680;
          debris.push({
            x: sx,
            y: sy,
            vx: ux * blast + (Math.random() - 0.5) * 260,
            vy: uy * blast - 260 - Math.random() * 260,
            rot: Math.random() * Math.PI * 2,
            vrot: (Math.random() - 0.5) * 14,
            pts: poly,
            alpha: 1,
            fill: cardFill,
            stroke: cardBorder,
          });
        }
      }

      for (const el of elements) {
        const rect = el.getBoundingClientRect();
        const ex = rect.left + rect.width * 0.5;
        const ey = rect.top + rect.height * 0.5;
        let dx = ex - cx;
        let dy = ey - cy;
        if (Math.hypot(dx, dy) < 25) {
          const randAng = Math.random() * Math.PI * 2;
          dx = Math.cos(randAng) * 50;
          dy = Math.sin(randAng) * 50;
        }
        const dist = Math.hypot(dx, dy);
        const ux = dx / dist;
        const uy = dy / dist;
        const speed = 520 + Math.random() * 640;

        flyingEls.push({
          el,
          origTransform: el.style.transform,
          origOpacity: el.style.opacity,
          origTransition: el.style.transition,
          origWillChange: el.style.willChange,
          x: 0,
          y: 0,
          z: 0,
          vx: ux * speed + (Math.random() - 0.5) * 260,
          vy: uy * speed - 280 - Math.random() * 240,
          vz: 120 + Math.random() * 280,
          rx: 0,
          ry: 0,
          rz: 0,
          vrx: (Math.random() - 0.5) * 520,
          vry: (Math.random() - 0.5) * 520,
          vrz: (Math.random() - 0.5) * 440,
        });
        el.style.transition = 'none';
        el.style.willChange = 'transform, opacity';
      }
    };

    const startReassembly = () => {
      for (const f of flyingEls) {
        f.el.style.transition = 'transform 0.78s cubic-bezier(0.22, 1.28, 0.36, 1), opacity 0.55s ease-out';
        f.el.style.transform = f.origTransform || 'none';
        f.el.style.opacity = f.origOpacity || '1';
      }
      for (const c of savedContainers) {
        c.el.style.transition = 'background 0.6s ease, border-color 0.6s ease, box-shadow 0.6s ease';
        c.el.style.background = c.origBg;
        c.el.style.borderColor = c.origBorder;
        c.el.style.boxShadow = c.origShadow;
      }
    };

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
      const cp = Math.cos(pitch);
      const sp = Math.sin(pitch);
      const y1 = p.y * cp - p.z * sp;
      const z1 = p.y * sp + p.z * cp;
      const cy = Math.cos(yaw);
      const sy = Math.sin(yaw);
      const x2 = p.x * cy + z1 * sy;
      const z2 = -p.x * sy + z1 * cy;
      return { x: x2 + pos.x, y: y1 + pos.y, z: z2 + pos.z };
    };

    const drawBus3D = (pos: Vec3, yaw: number, pitch: number, honking: boolean) => {
      const fov = Math.min(W, H) * 1.05;
      const bw = 1.35;
      const bh = 1.48;
      const bl = 3.1;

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

      // Frente
      addQuad(
        { x: -bw, y: -bh, z: -bl },
        { x: bw, y: -bh, z: -bl },
        { x: bw, y: bh, z: -bl },
        { x: -bw, y: bh, z: -bl },
        '#1d4ed8',
        '#0f172a'
      );
      addQuad(
        { x: -bw, y: -0.45, z: -bl - 0.01 },
        { x: bw, y: -0.45, z: -bl - 0.01 },
        { x: bw, y: -0.18, z: -bl - 0.01 },
        { x: -bw, y: -0.18, z: -bl - 0.01 },
        '#facc15'
      );
      addQuad(
        { x: -bw - 0.04, y: -bh - 0.05, z: -bl - 0.06 },
        { x: bw + 0.04, y: -bh - 0.05, z: -bl - 0.06 },
        { x: bw + 0.04, y: -bh + 0.36, z: -bl - 0.06 },
        { x: -bw - 0.04, y: -bh + 0.36, z: -bl - 0.06 },
        '#1e293b',
        '#0f172a'
      );
      addQuad(
        { x: -bw + 0.14, y: -0.05, z: -bl - 0.02 },
        { x: bw - 0.14, y: -0.05, z: -bl - 0.02 },
        { x: bw - 0.18, y: bh - 0.42, z: -bl - 0.02 },
        { x: -bw + 0.18, y: bh - 0.42, z: -bl - 0.02 },
        '#0f172a',
        '#38bdf8'
      );
      addQuad(
        { x: -bw + 0.25, y: 0.05, z: -bl - 0.025 },
        { x: -bw + 0.65, y: 0.05, z: -bl - 0.025 },
        { x: 0.15, y: bh - 0.48, z: -bl - 0.025 },
        { x: -0.25, y: bh - 0.48, z: -bl - 0.025 },
        'rgba(186, 230, 253, 0.25)'
      );
      addQuad(
        { x: -0.82, y: bh - 0.36, z: -bl - 0.025 },
        { x: 0.82, y: bh - 0.36, z: -bl - 0.025 },
        { x: 0.82, y: bh - 0.09, z: -bl - 0.025 },
        { x: -0.82, y: bh - 0.09, z: -bl - 0.025 },
        '#020617',
        '#334155'
      );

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

      // Lateral esquerda
      addQuad(
        { x: -bw, y: -bh, z: bl },
        { x: -bw, y: -bh, z: -bl },
        { x: -bw, y: bh, z: -bl },
        { x: -bw, y: bh, z: bl },
        '#1e40af',
        '#0f172a'
      );
      addQuad(
        { x: -bw - 0.01, y: 0.0, z: bl - 0.35 },
        { x: -bw - 0.01, y: 0.0, z: -bl + 0.35 },
        { x: -bw - 0.01, y: bh - 0.32, z: -bl + 0.35 },
        { x: -bw - 0.01, y: bh - 0.32, z: bl - 0.35 },
        '#0f172a',
        '#38bdf8'
      );
      addQuad(
        { x: -bw - 0.01, y: -0.45, z: bl },
        { x: -bw - 0.01, y: -0.45, z: -bl },
        { x: -bw - 0.01, y: -0.18, z: -bl },
        { x: -bw - 0.01, y: -0.18, z: bl },
        '#eab308'
      );

      // Lateral direita
      addQuad(
        { x: bw, y: -bh, z: -bl },
        { x: bw, y: -bh, z: bl },
        { x: bw, y: bh, z: bl },
        { x: bw, y: bh, z: -bl },
        '#2563eb',
        '#0f172a'
      );
      addQuad(
        { x: bw + 0.01, y: 0.0, z: -bl + 0.35 },
        { x: bw + 0.01, y: 0.0, z: bl - 0.35 },
        { x: bw + 0.01, y: bh - 0.32, z: bl - 0.35 },
        { x: bw + 0.01, y: bh - 0.32, z: -bl + 0.35 },
        '#0f172a',
        '#38bdf8'
      );
      addQuad(
        { x: bw + 0.01, y: -0.45, z: -bl },
        { x: bw + 0.01, y: -0.45, z: bl },
        { x: bw + 0.01, y: -0.18, z: bl },
        { x: bw + 0.01, y: -0.18, z: -bl },
        '#facc15'
      );

      // Teto + ar-condicionado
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

      // Retrovisores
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

      // Rodas frontais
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

      faces.sort((f1, f2) => {
        const z1 = (f1.pts[0].z + f1.pts[1].z + f1.pts[2].z + f1.pts[3].z) * 0.25;
        const z2 = (f2.pts[0].z + f2.pts[1].z + f2.pts[2].z + f2.pts[3].z) * 0.25;
        return z2 - z1;
      });

      const shadowCenter = project(transformPt({ x: 0, y: -bh - 0.35, z: 0 }, pos, yaw, 0), fov);
      if (shadowCenter) {
        ctx2d.save();
        ctx2d.fillStyle = 'rgba(0, 0, 0, 0.38)';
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

      let pos: Vec3 = { x: 0, y: 0, z: 34 };
      let yaw = -0.14;
      let pitch = 0;

      if (t < IMPACT_T) {
        const p = t / IMPACT_T;
        const eased = p * p * p;
        pos = {
          x: -2.2 * (1 - eased),
          y: Math.sin(t * 26) * 0.04,
          z: 36 - eased * 30.2,
        };
        yaw = -0.16 * (1 - eased);
        pitch = -0.02;
      } else if (t < EXIT_T) {
        const sinceImpact = t - IMPACT_T;
        if (!impacted) {
          impacted = true;
          explodeInterface(W * 0.5, H * 0.5);
          if (audioCtx) playTabletSmash(audioCtx);
        }
        if (t >= HONK1_T && !honk1Played) {
          honk1Played = true;
          if (audioCtx) playBusHorn(audioCtx, 0, 0.34);
        }
        if (t >= HONK2_T && !honk2Played) {
          honk2Played = true;
          if (audioCtx) playBusHorn(audioCtx, 0, 0.42);
        }

        const recoil = Math.exp(-sinceImpact * 5.2) * Math.sin(sinceImpact * 18);
        pos = {
          x: 0,
          y: Math.abs(recoil) * 0.06,
          z: 5.8 + Math.min(0.6, sinceImpact * 0.35),
        };
        yaw = 0;
        pitch = recoil * 0.09;

        if (rootEl) {
          if (sinceImpact < 0.35) {
            const amp = (1 - sinceImpact / 0.35) * 14;
            const sx = (Math.random() - 0.5) * amp * 2;
            const sy = (Math.random() - 0.5) * amp * 2;
            rootEl.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
          } else {
            rootEl.style.transform = '';
          }
        }
      } else {
        if (rootEl) rootEl.style.transform = '';
        if (t >= REASSEMBLE_T && !reassembling) {
          reassembling = true;
          startReassembly();
        }
        const p = Math.min(1, (t - EXIT_T) / (REASSEMBLE_T - EXIT_T + 0.35));
        const eased = p * p;
        pos = {
          x: eased * 26,
          y: Math.sin(t * 22) * 0.03,
          z: 6.5 + eased * 18,
        };
        yaw = Math.min(1.08, p * 1.45);
        pitch = -0.02 * Math.sin(p * Math.PI);
      }

      if (impacted && !reassembling) {
        const sinceImpact = t - IMPACT_T;
        for (const f of flyingEls) {
          f.vy += 1550 * dt;
          f.x += f.vx * dt;
          f.y += f.vy * dt;
          f.z += f.vz * dt;
          f.rx += f.vrx * dt;
          f.ry += f.vry * dt;
          f.rz += f.vrz * dt;
          const fade = Math.max(0, 1 - Math.max(0, sinceImpact - 0.75) * 1.1);
          f.el.style.transform = `perspective(900px) translate3d(${f.x.toFixed(1)}px, ${f.y.toFixed(1)}px, ${f.z.toFixed(1)}px) rotateX(${f.rx.toFixed(1)}deg) rotateY(${f.ry.toFixed(1)}deg) rotateZ(${f.rz.toFixed(1)}deg)`;
          f.el.style.opacity = fade.toFixed(2);
        }
      }

      const honking =
        (t >= HONK1_T && t <= HONK1_T + 0.36) ||
        (t >= HONK2_T && t <= HONK2_T + 0.44);

      if (impacted) {
        const sinceImpact = t - IMPACT_T;
        if (sinceImpact < 0.14) {
          ctx2d.save();
          ctx2d.fillStyle = `rgba(255, 255, 255, ${(1 - sinceImpact / 0.14) * 0.65})`;
          ctx2d.fillRect(0, 0, W, H);
          ctx2d.restore();
        }

        for (const d of debris) {
          d.vy += 1450 * dt;
          d.x += d.vx * dt;
          d.y += d.vy * dt;
          d.rot += d.vrot * dt;
          d.alpha = Math.max(0, d.alpha - dt * 0.45);
          if (d.alpha <= 0.01) continue;

          ctx2d.save();
          ctx2d.globalAlpha = d.alpha;
          ctx2d.translate(d.x, d.y);
          ctx2d.rotate(d.rot);
          ctx2d.beginPath();
          ctx2d.moveTo(d.pts[0].x, d.pts[0].y);
          for (let i = 1; i < d.pts.length; i++) ctx2d.lineTo(d.pts[i].x, d.pts[i].y);
          ctx2d.closePath();
          ctx2d.fillStyle = d.fill;
          ctx2d.fill();
          ctx2d.strokeStyle = d.stroke;
          ctx2d.lineWidth = 2;
          ctx2d.stroke();
          ctx2d.restore();
        }
      }

      if (t < REASSEMBLE_T + 0.4) {
        drawBus3D(pos, yaw, pitch, honking);
      }

      if (t < END_T) {
        rafId = requestAnimationFrame(frame);
      } else {
        restoreAllDom();
        setActive(false);
      }
    };

    rafId = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      restoreAllDom();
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
