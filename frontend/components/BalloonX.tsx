"use client";

import { useEffect, useRef } from "react";
import {
  ACESFilmicToneMapping,
  CapsuleGeometry,
  Group,
  Mesh,
  MeshPhysicalMaterial,
  PerspectiveCamera,
  PMREMGenerator,
  Scene,
  WebGLRenderer,
} from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";

/**
 * A live, inflated, glossy 3D "X": two flattened capsules crossed like a balloon letter, in iridescent chrome.
 * It fills the slot of the X glyph it replaces (its parent element) and overflows it so the shape can turn freely.
 *  - inflates on load, then floats and "breathes"
 *  - tilts toward the pointer, spins with page scroll
 *  - renders only while on screen and the tab is visible; a single still frame under prefers-reduced-motion
 * Calls onReady after the first frame, so the plain text X can be hidden. If WebGL is unavailable it never does,
 * and the text X simply stays.
 */
export default function BalloonX({ tone, onReady }: { tone: "light" | "dark"; onReady: () => void }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = host.current;
    const slot = el?.parentElement;
    if (!el || !slot) return;

    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
    } catch {
      return; // no WebGL: keep the text glyph
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.toneMapping = ACESFilmicToneMapping;
    renderer.toneMappingExposure = tone === "dark" ? 1.05 : 1.2;
    renderer.domElement.style.cssText = "width:100%;height:100%;display:block";
    el.appendChild(renderer.domElement);

    const scene = new Scene();
    const pmrem = new PMREMGenerator(renderer);
    const env = pmrem.fromScene(new RoomEnvironment(), 0.035).texture;
    scene.environment = env;

    // On white paper: a dark, oil-slick chrome. On the black footer: bright silver chrome.
    const material = new MeshPhysicalMaterial({
      color: tone === "light" ? 0x2a2a2e : 0xf2f2f5,
      metalness: 1,
      roughness: 0.14,
      clearcoat: 1,
      clearcoatRoughness: 0.06,
      iridescence: 1,
      iridescenceIOR: 1.45,
      iridescenceThicknessRange: [280, 720],
    });

    const camera = new PerspectiveCamera(22, 1, 0.1, 100);
    const letter = new Group();
    scene.add(letter);
    let legs: Mesh[] = [];

    /** Build the X to the glyph's proportions. World unit = cap height. */
    const build = (aspect: number) => {
      legs.forEach((m) => {
        letter.remove(m);
        m.geometry.dispose();
      });
      const r = 0.25; // inflated stroke radius (a little fuller than the printed stroke, like a balloon)
      const w = Math.max(aspect - 2 * r * 0.72, 0.4); // centre-line span, inset so the rounded ends land on the glyph's corners
      const h = 1 - 2 * r * 0.72;
      const len = Math.hypot(w, h);
      const angle = Math.atan2(w, h);
      legs = [angle, -angle].map((a) => {
        const m = new Mesh(new CapsuleGeometry(r, len, 24, 48, 1), material);
        m.rotation.z = a;
        m.scale.z = 0.72; // slightly flattened, like an inflated foil letter
        letter.add(m);
        return m;
      });
    };

    let start = 0;
    let raf = 0;
    let running = false;
    let visible = true;
    let readySent = false;
    let capPx = 1;
    const resize = () => {
      const c = el.getBoundingClientRect();
      const s = slot.getBoundingClientRect();
      if (!c.width || !c.height) return;
      renderer.setSize(c.width, c.height, false);
      // Measured on Archivo 900 / 125%: the X glyph's ink is 0.93 of its line box tall and 1.03 of its advance wide.
      capPx = s.height * 0.93;
      build((s.width * 1.03) / capPx);
      const viewH = c.height / capPx; // visible world height at z = 0
      camera.aspect = c.width / c.height;
      camera.position.z = viewH / 2 / Math.tan((camera.fov * Math.PI) / 360);
      camera.updateProjectionMatrix();
      if (!running && readySent) renderer.render(scene, camera); // keep a paused / still frame sharp after a resize
    };

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
    // Scrolling spins the letter; when scrolling stops it settles on the nearest half turn, where an X faces forward.
    const spin = { v: 0, t: 0, lastY: window.scrollY, at: 0 };
    const onPointer = (e: PointerEvent) => {
      const c = el.getBoundingClientRect();
      pointer.tx = Math.max(-1, Math.min(1, (e.clientX - (c.left + c.width / 2)) / (window.innerWidth / 2)));
      pointer.ty = Math.max(-1, Math.min(1, (e.clientY - (c.top + c.height / 2)) / (window.innerHeight / 2)));
    };
    const onScroll = () => {
      spin.t += (window.scrollY - spin.lastY) * 0.005;
      spin.lastY = window.scrollY;
      spin.at = performance.now();
    };

    const elastic = (x: number) => (x >= 1 ? 1 : 1 - Math.pow(2, -9 * x) * Math.cos(x * 9.5));

    const frame = (now: number) => {
      if (!start) start = now;
      const t = (now - start) / 1000;
      pointer.x += (pointer.tx - pointer.x) * 0.06;
      pointer.y += (pointer.ty - pointer.y) * 0.06;
      if (now - spin.at > 160) spin.t = Math.round(spin.t / Math.PI) * Math.PI;
      spin.v += (spin.t - spin.v) * 0.08;
      const inflate = elastic(Math.min(1, t / 1.5));
      const breathe = 1 + Math.sin(t * 1.7) * 0.018;
      letter.scale.setScalar(Math.max(0.001, (0.25 + 0.75 * inflate) * breathe));
      letter.rotation.set(
        pointer.y * 0.35 + Math.sin(t * 0.8) * 0.07,
        pointer.x * 0.45 + Math.sin(t * 0.45) * 0.22 + spin.v + (1 - inflate) * -1.2,
        Math.sin(t * 0.6) * 0.04,
      );
      letter.position.y = Math.sin(t * 1.2) * 0.035;
      renderer.render(scene, camera);
      if (!readySent) {
        readySent = true;
        onReady();
      }
      raf = requestAnimationFrame(frame);
    };

    const play = () => {
      if (running || reduced || !visible || document.hidden) return;
      running = true;
      raf = requestAnimationFrame(frame);
    };
    const pause = () => {
      running = false;
      cancelAnimationFrame(raf);
    };

    resize();
    if (reduced) {
      letter.rotation.set(0.12, -0.38, 0);
      renderer.render(scene, camera);
      readySent = true;
      onReady();
    }

    const ro = new ResizeObserver(resize);
    ro.observe(slot);
    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) play();
      else pause();
    });
    io.observe(el);
    const onVisibility = () => (document.hidden ? pause() : play());
    document.addEventListener("visibilitychange", onVisibility);
    if (!reduced) {
      window.addEventListener("pointermove", onPointer, { passive: true });
      window.addEventListener("scroll", onScroll, { passive: true });
      play();
    }

    return () => {
      pause();
      ro.disconnect();
      io.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pointermove", onPointer);
      window.removeEventListener("scroll", onScroll);
      legs.forEach((m) => m.geometry.dispose());
      material.dispose();
      env.dispose();
      pmrem.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [tone, onReady]);

  return <div ref={host} aria-hidden className="pointer-events-none absolute -inset-x-[45%] -inset-y-[45%]" />;
}
