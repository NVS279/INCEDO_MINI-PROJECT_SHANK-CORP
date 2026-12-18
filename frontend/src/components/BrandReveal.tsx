import { useEffect, useRef, useState } from "react";

/** SHANK CORP signature reveal (Phase 11A).
 *
 * The wordmark is real text; the "O" of CORP is laid out but transparent, so the layout width never
 * changes. A brushed-titanium ring (three.js, loaded lazily) drops into the O's measured ink box,
 * bounces, receives a light sweep and crossfades into the typographic O. The WebGL canvas is a
 * pointer-events:none overlay that exists only for ~2.2 s and is fully disposed afterwards.
 *
 * Replays only when `playKey` changes (a new conversation). Reduced motion, missing WebGL or any
 * load error → the static wordmark, immediately. */
export function BrandReveal({ playKey, className = "" }: { playKey: number; className?: string }) {
  const wordRef = useRef<HTMLDivElement>(null);
  const oRef = useRef<HTMLSpanElement>(null);
  const baseRef = useRef<HTMLSpanElement>(null);
  const [oShown, setOShown] = useState(false);
  const [shake, setShake] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let cleanup: (() => void) | undefined;
    setOShown(false);
    setShake(false);
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    if (reduce || !webglAvailable()) { setOShown(true); return; }
    runReveal({
      word: () => wordRef.current, o: () => oRef.current, base: () => baseRef.current,
      onImpact: () => !cancelled && setShake(true),
      onCrossfade: () => !cancelled && setOShown(true),
      isCancelled: () => cancelled,
    }).then((c) => { if (cancelled) c(); else cleanup = c; }, () => !cancelled && setOShown(true));
    return () => { cancelled = true; cleanup?.(); };
  }, [playKey]);

  return (
    <div ref={wordRef} className={`wordmark select-none ${shake ? "anim-shake" : ""} ${className}`}
      role="img" aria-label="SHANK CORP" data-testid="brand-wordmark">
      <span aria-hidden="true">SHANK C</span>
      <span ref={oRef} aria-hidden="true" data-reveal-o={oShown ? "shown" : "hidden"}
        style={{ opacity: oShown ? 1 : 0, transition: oShown ? "opacity 380ms ease" : "none" }}>O</span>
      {/* Zero-size inline-block: its bottom edge sits exactly on the text baseline. */}
      <span ref={baseRef} aria-hidden="true" style={{ display: "inline-block", width: 0, height: 0 }} />
      <span aria-hidden="true">RP</span>
    </div>
  );
}

function webglAvailable(): boolean {
  if (typeof window === "undefined" || typeof window.WebGL2RenderingContext === "undefined") return false;
  try { return !!document.createElement("canvas").getContext("webgl2"); } catch { return false; }
}

interface Hooks {
  word: () => HTMLElement | null; o: () => HTMLElement | null; base: () => HTMLElement | null;
  onImpact: () => void; onCrossfade: () => void; isCancelled: () => boolean;
}

/** Ink box of the hidden O in viewport pixels (centre + radii), re-measured every frame so the
 * ring stays aligned through resizes and layout transitions. */
function measureO(h: Hooks): { cx: number; cy: number; rx: number; ry: number; stroke: number } | null {
  const o = h.o(); const base = h.base();
  if (!o || !base) return null;
  const r = o.getBoundingClientRect();
  const cs = getComputedStyle(o);
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return null;
  ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
  const m = ctx.measureText("O");
  const left = r.left - m.actualBoundingBoxLeft;
  const right = r.left + m.actualBoundingBoxRight;
  const baseline = base.getBoundingClientRect().bottom;
  const top = baseline - m.actualBoundingBoxAscent;
  const bottom = baseline + m.actualBoundingBoxDescent;
  const size = parseFloat(cs.fontSize);
  return { cx: (left + right) / 2, cy: (top + bottom) / 2, rx: (right - left) / 2, ry: (bottom - top) / 2, stroke: size * 0.13 };
}

const DROP_END = 0.75, SETTLE_END = 1.4, SWEEP_START = 1.25, SWEEP_END = 1.85, FADE_START = 1.8, TOTAL = 2.2;

async function runReveal(h: Hooks): Promise<() => void> {
  const THREE = await import("three");
  const { RoomEnvironment } = await import("three/examples/jsm/environments/RoomEnvironment.js");
  if (h.isCancelled()) return () => undefined;

  const canvas = document.createElement("canvas");
  Object.assign(canvas.style, { position: "fixed", inset: "0", width: "100vw", height: "100vh", pointerEvents: "none", zIndex: "20", transition: "opacity 400ms ease" });
  canvas.setAttribute("aria-hidden", "true");
  document.body.appendChild(canvas);
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTex = pmrem.fromScene(new RoomEnvironment(), 0.035).texture;
  scene.environment = envTex;
  const camera = new THREE.OrthographicCamera(0, 1, 0, -1, -2000, 2000);

  // Procedural brushed metal: fine streaks along the ring's circumference (u), varied across v.
  const tex = document.createElement("canvas"); tex.width = 512; tex.height = 64;
  const tc = tex.getContext("2d")!;
  for (let y = 0; y < tex.height; y++) {
    const g = 150 + Math.random() * 70;
    tc.fillStyle = `rgb(${g},${g},${g})`; tc.fillRect(0, y, tex.width, 1);
    for (let k = 0; k < 6; k++) { // short streak breaks, like machining marks
      const v = g + (Math.random() - 0.5) * 60;
      tc.fillStyle = `rgb(${v},${v},${v})`; tc.fillRect(Math.random() * tex.width, y, 20 + Math.random() * 80, 1);
    }
  }
  const brushed = new THREE.CanvasTexture(tex);
  brushed.wrapS = brushed.wrapT = THREE.RepeatWrapping; brushed.repeat.set(6, 1);

  const material = new THREE.MeshPhysicalMaterial({
    color: 0xc4c8cf, metalness: 0.95, roughness: 0.2, roughnessMap: brushed, bumpMap: brushed, bumpScale: 0.6,
    clearcoat: 0.35, clearcoatRoughness: 0.18, envMapIntensity: 1.15,
  });
  // Unit ring (outer radius 1); scaled to the O's ink box each frame.
  const geometry = new THREE.TorusGeometry(0.82, 0.18, 48, 192);
  const ring = new THREE.Mesh(geometry, material);
  scene.add(ring);
  // Machined bevel line: a very thin darker inner groove for subtle detail.
  const grooveGeo = new THREE.TorusGeometry(0.82, 0.186, 8, 192, Math.PI * 2);
  const grooveMat = new THREE.MeshStandardMaterial({ color: 0x55585e, metalness: 1, roughness: 0.35, wireframe: true, transparent: true, opacity: 0.06 });
  const groove = new THREE.Mesh(grooveGeo, grooveMat);
  ring.add(groove);

  const rim = new THREE.DirectionalLight(0xeef6ff, 2.2); rim.position.set(-0.4, 1, -0.6); scene.add(rim);
  const key = new THREE.DirectionalLight(0xffffff, 1.2); key.position.set(0.5, 0.6, 1); scene.add(key);
  const cyan = new THREE.PointLight(0x5cc8e8, 0, 0, 0); scene.add(cyan);
  const sheen = new THREE.PointLight(0xffffff, 0, 0, 0); scene.add(sheen);
  scene.add(rim.target, key.target);

  let raf = 0; let disposed = false; let impacted = false; let faded = false;
  const t0 = performance.now();
  const resize = () => {
    const w = window.innerWidth, hgt = window.innerHeight;
    renderer.setSize(w, hgt, false);
    camera.left = 0; camera.right = w; camera.top = 0; camera.bottom = -hgt; camera.updateProjectionMatrix();
  };
  resize();
  window.addEventListener("resize", resize);

  const dispose = () => {
    if (disposed) return; disposed = true;
    cancelAnimationFrame(raf);
    window.removeEventListener("resize", resize);
    geometry.dispose(); grooveGeo.dispose(); material.dispose(); grooveMat.dispose(); brushed.dispose();
    envTex.dispose(); pmrem.dispose(); renderer.dispose(); renderer.forceContextLoss();
    canvas.remove();
  };

  const easeIn = (x: number) => x * x * x;
  const frame = (now: number) => {
    if (disposed) return;
    const t = (now - t0) / 1000;
    const m = measureO(h);
    if (!m || t >= TOTAL || h.isCancelled()) { h.onCrossfade(); dispose(); return; }
    let y = m.cy, rotX = 0, rotY = 0;
    if (t < DROP_END) {
      const p = easeIn(t / DROP_END);
      y = m.cy - (1 - p) * (m.cy + m.ry * 3);       // from above the viewport top
      rotX = (1 - p) * 1.15; rotY = (1 - p) * -0.9;  // tumbles slightly while falling
    } else if (t < SETTLE_END) {
      if (!impacted) { impacted = true; h.onImpact(); }
      const s = t - DROP_END;
      y = m.cy - m.ry * 0.32 * Math.exp(-7 * s) * Math.abs(Math.sin(13 * s)); // heavy, damped bounce
      rotX = 0.22 * Math.exp(-6 * s) * Math.cos(11 * s);
      rotY = -0.12 * Math.exp(-6 * s) * Math.sin(9 * s);
    }
    ring.position.set(m.cx, -y, 0);
    ring.rotation.set(rotX, rotY, 0);
    ring.scale.set(m.rx, m.ry, m.rx);
    cyan.position.set(m.cx + m.rx * 2, -(m.cy + m.ry * 2), m.rx * 3);
    cyan.intensity = 0.9;
    // Light sweep: a strong point light passes close in front of the ring, left → right.
    if (t >= SWEEP_START && t <= SWEEP_END) {
      const p = (t - SWEEP_START) / (SWEEP_END - SWEEP_START);
      sheen.position.set(m.cx - m.rx * 3 + p * m.rx * 6, -(m.cy - m.ry * 0.6), m.rx * 1.6);
      sheen.intensity = Math.sin(Math.PI * p) * 6;
    } else sheen.intensity = 0;
    if (t >= FADE_START && !faded) { faded = true; canvas.style.opacity = "0"; h.onCrossfade(); }
    renderer.render(scene, camera);
    raf = requestAnimationFrame(frame);
  };
  raf = requestAnimationFrame(frame);
  return dispose;
}
