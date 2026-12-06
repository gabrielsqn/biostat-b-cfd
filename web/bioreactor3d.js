/* Visualização 3D do biorreator (Three.js).
 *
 * Responsabilidades: desenhar o equipamento a partir do estado de configuração, selecionar componentes e animar o fluido de forma ILUSTRATIVA.
 * Não calcula nada de engenharia: recebe dimensões e o nível de líquido já resolvidos (HL vem da API) e apenas as posiciona.
 * A animação (ondas, bolhas, traçadores de circulação) NÃO é CFD: é uma pré-visualização procedural.
 *
 *   const v = await Bioreactor3D.mount(el, { onSelect(part), onHover(part) });
 *   v.setState({ p, HL, rpm, vvm, status })   status: { parte: "invalid" }
 *   v.select(part) · v.setTheme("light"|"dark") · v.setOptions({ circulation }) · v.resetCamera() · v.snapshot() · v.destroy()
 */
import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { RoomEnvironment } from "./vendor/RoomEnvironment.js";

const MM = 0.1;                                 // 1 mm = 0.1 unidade de cena (Dt = 130 mm -> 13)
const PARTS = ["vessel", "liquid", "impeller", "shaft", "baffles", "sparger", "feed"];
const SELECTABLE_PRIORITY = ["impeller", "shaft", "baffles", "sparger", "feed", "liquid", "vessel"];
const THEME = {
  light: { steel: 0xc9cfcd, glass: 0xdfe9e6, liquid: 0xc9b37a, accent: 0x527c78, danger: 0xb94f48, ground: 0xe3e5df, env: 1.0 },
  dark: { steel: 0xaeb7b4, glass: 0xbfd2cc, liquid: 0xb89d62, accent: 0x83aaa0, danger: 0xe17d72, ground: 0x2a3433, env: 0.55 },
};
const DIM_KEYS = ["Dt", "Di", "C1", "C2", "H_vessel_mm", "n_impellers", "impeller_type", "n_blades", "n_baffles", "blade_length_mm", "blade_height_mm",
  "blade_thickness_mm", "shaft_diameter_mm", "disc_diameter_mm", "disc_thickness_mm", "baffle_width_mm", "baffle_thickness_mm", "sparger_diameter_mm",
  "sparger_height_mm", "feed_point", "physics_mode"];

const reducedMotion = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const webglAvailable = () => { try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; } };

const BUBBLE_VERT = `
  attribute vec3 seed; uniform float uTime, uLevel, uR0, uY0, uPx, uSpeed; varying float vA;
  void main() {
    float rise = fract(seed.z + uTime * uSpeed * (0.55 + 0.9 * seed.y));
    float y = uY0 + rise * max(uLevel - uY0, 0.01);
    float a = seed.x * 6.2831 + uTime * 0.6 * (seed.y - 0.5);
    float spread = 0.25 + rise * 1.6 * seed.y;
    vec3 pos = vec3(cos(a) * (uR0 + spread * 0.5 * sin(seed.x * 40.0 + uTime)), y, sin(a) * (uR0 + spread * 0.5 * cos(seed.y * 30.0 + uTime)));
    vec4 mv = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = uPx * (0.55 + seed.y * 0.9) / -mv.z;
    gl_Position = projectionMatrix * mv; vA = 0.35 + 0.35 * seed.y;
  }`;
const POINT_FRAG = `
  uniform vec3 uColor; varying float vA;
  void main() { vec2 d = gl_PointCoord - 0.5; float r = length(d); if (r > 0.5) discard; float edge = smoothstep(0.5, 0.35, r); gl_FragColor = vec4(uColor, vA * edge); }`;
const TRACER_VERT = `
  attribute vec3 seed; uniform float uTime, uSpeed, uR, uYc, uSpan, uPx; varying float vA;
  void main() {
    float t = fract(seed.z + uTime * uSpeed * (0.8 + 0.4 * seed.y)) * 6.2831853;
    float sgn = seed.y > 0.5 ? 1.0 : -1.0;                       // laco superior e inferior (jato radial + retorno pela parede)
    float rc = uR * 0.55, ra = uR * 0.38, h = uSpan;
    float rr = rc + ra * sin(t);
    float yy = uYc + sgn * 0.5 * h * (1.0 - cos(t));
    float th = seed.x * 6.2831853 + uTime * uSpeed * 0.9;
    vec4 mv = modelViewMatrix * vec4(cos(th) * rr, yy, sin(th) * rr, 1.0);
    gl_PointSize = uPx / -mv.z; gl_Position = projectionMatrix * mv; vA = 0.22 + 0.2 * seed.x;
  }`;

export const mount = async (el, handlers = {}) => {
  if (!webglAvailable()) return null;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance", preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;
  renderer.domElement.setAttribute("aria-hidden", "true");
  el.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  const camera = new THREE.PerspectiveCamera(30, 1, 0.5, 200);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true; controls.dampingFactor = 0.08; controls.enablePan = false;
  controls.minPolarAngle = 0.25; controls.maxPolarAngle = Math.PI * 0.62;

  const key = new THREE.DirectionalLight(0xffffff, 1.4); key.position.set(6, 10, 7); scene.add(key);
  const fill = new THREE.DirectionalLight(0xffffff, 0.35); fill.position.set(-7, 4, -5); scene.add(fill);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a9490, 0.35));

  const root = new THREE.Group(); scene.add(root);
  const ground = new THREE.Mesh(new THREE.CircleGeometry(14, 64), new THREE.MeshStandardMaterial({ color: 0xe3e5df, roughness: 0.95, metalness: 0, transparent: true, opacity: 0.0 }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = -0.02; scene.add(ground);

  const st = { p: null, HL: 0, rpm: 0, vvm: 0, status: {}, theme: "light", selected: null, hovered: null, opts: { circulation: true }, level: 0, levelTarget: 0, rot: 0, t: 0, dimsKey: "" };
  const group = {};                                  // parte -> THREE.Group
  const mats = {};                                   // parte -> [materiais]
  let impellers = [], surface = null, liquidBody = null, bubbles = null, tracers = [], visible = true, raf = 0, last = performance.now(), dirty = true, disposed = false;

  const mat = (name, m) => { (mats[name] ||= []).push(m); return m; };
  const steelM = name => mat(name, new THREE.MeshStandardMaterial({ color: THEME[st.theme].steel, metalness: 1, roughness: 0.3, emissive: 0x000000 }));
  const glassM = () => mat("vessel", new THREE.MeshPhysicalMaterial({ color: THEME[st.theme].glass, metalness: 0, roughness: 0.04, transparent: true, opacity: 0.16, clearcoat: 1, clearcoatRoughness: 0.05,
    side: THREE.DoubleSide, depthWrite: false, emissive: 0x000000, envMapIntensity: 1.2 }));
  const liquidM = () => mat("liquid", new THREE.MeshPhysicalMaterial({ color: THEME[st.theme].liquid, metalness: 0, roughness: 0.12, transparent: true, opacity: 0.5, side: THREE.DoubleSide,
    depthWrite: false, emissive: 0x000000, clearcoat: 0.6 }));
  const tag = (obj, part) => { obj.traverse(o => { o.userData.part = part; }); return obj; };
  const cyl = (rt, rb, h, seg = 48, open = false) => new THREE.CylinderGeometry(rt, rb, h, seg, 1, open);

  const disposeGroup = g => g.traverse(o => { if (o.geometry) o.geometry.dispose(); });
  const clearParts = () => {
    PARTS.forEach(n => { if (group[n]) { root.remove(group[n]); disposeGroup(group[n]); } group[n] = null; mats[n] = []; });
    impellers = []; tracers.forEach(t => { t.geometry.dispose(); t.material.dispose(); }); tracers = []; bubbles = null; surface = null; liquidBody = null;
  };

  const build = p => {
    clearParts();
    const R = p.Dt * 1e3 * MM / 2, Hv = p.H_vessel_mm * MM, Di = p.Di * 1e3 * MM, rs = p.shaft_diameter_mm * MM / 2;
    const zs = (+p.n_impellers === 2 ? [p.C1, p.C2] : [p.C1]).map(c => c * 1e3 * MM);

    // ---- vaso: vidro + base e cabeça em aço
    const vessel = new THREE.Group();
    const wall = new THREE.Mesh(cyl(R, R, Hv, 72, true), glassM()); wall.position.y = Hv / 2; vessel.add(wall);
    const base = new THREE.Mesh(cyl(R * 1.12, R * 1.16, 0.55, 72), steelM("vessel")); base.position.y = -0.275; vessel.add(base);
    const head = new THREE.Mesh(cyl(R * 1.12, R * 1.12, 0.45, 72), steelM("vessel")); head.position.y = Hv + 0.225; vessel.add(head);
    [-1, 1].forEach(s => { const rim = new THREE.Mesh(new THREE.TorusGeometry(R, 0.05, 12, 72), steelM("vessel")); rim.rotation.x = Math.PI / 2; rim.position.y = s < 0 ? 0 : Hv; vessel.add(rim); });
    [[0.62, 0.3], [-0.55, 0.45], [0.05, -0.72]].forEach(([a, b]) => { const port = new THREE.Mesh(cyl(0.16, 0.16, 0.34, 20), steelM("vessel")); port.position.set(a * R, Hv + 0.6, b * R); vessel.add(port); });
    group.vessel = tag(vessel, "vessel"); root.add(vessel);

    // ---- líquido (a altura é aplicada por escala no quadro)
    const liquid = new THREE.Group();
    liquidBody = new THREE.Mesh(cyl(R * 0.985, R * 0.985, 1, 72, true), liquidM()); liquidBody.position.y = 0.5; liquid.add(liquidBody);
    const floor = new THREE.Mesh(new THREE.CircleGeometry(R * 0.985, 72), liquidM()); floor.rotation.x = -Math.PI / 2; floor.position.y = 0.02; liquid.add(floor);
    const sg = new THREE.CircleGeometry(R * 0.985, 72, 0, Math.PI * 2); sg.rotateX(-Math.PI / 2);
    const ringsN = 28, angN = 72;                    // malha polar para as ondas
    const pos = []; const idx = [];
    for (let i = 0; i <= ringsN; i++) for (let j = 0; j <= angN; j++) { const r = (i / ringsN) * R * 0.985, a = (j / angN) * Math.PI * 2; pos.push(Math.cos(a) * r, 0, Math.sin(a) * r); }
    for (let i = 0; i < ringsN; i++) for (let j = 0; j < angN; j++) { const a = i * (angN + 1) + j, b = a + angN + 1; idx.push(a, b, a + 1, b, b + 1, a + 1); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
    surface = new THREE.Mesh(g, mat("liquid", new THREE.MeshPhysicalMaterial({ color: THEME[st.theme].liquid, metalness: 0, roughness: 0.05, transparent: true, opacity: 0.62, side: THREE.DoubleSide,
      depthWrite: false, emissive: 0x000000, clearcoat: 1, clearcoatRoughness: 0.03 })));
    surface.userData.base = Float32Array.from(pos); liquid.add(surface);
    group.liquid = tag(liquid, "liquid"); root.add(liquid);

    // ---- eixo e acoplamento
    const shaft = new THREE.Group();
    const low = Math.min(...zs) - p.blade_height_mm * MM / 2;
    const sh = new THREE.Mesh(cyl(rs, rs, Hv + 1.4 - low, 24), steelM("shaft")); sh.position.y = low + (Hv + 1.4 - low) / 2; shaft.add(sh);
    const cup = new THREE.Mesh(cyl(rs * 2.1, rs * 2.1, 0.7, 28), steelM("shaft")); cup.position.y = Hv + 1.2; shaft.add(cup);
    group.shaft = tag(shaft, "shaft"); root.add(shaft);

    // ---- impelidores (giram no quadro)
    const imp = new THREE.Group();
    zs.forEach(z => {
      const g1 = new THREE.Group(); g1.position.y = z;
      const bl = p.blade_length_mm * MM, bh = p.blade_height_mm * MM, bt = Math.max(p.blade_thickness_mm * MM, 0.04), n = +p.n_blades;
      if (p.impeller_type === "rushton") {
        const disc = new THREE.Mesh(cyl(p.disc_diameter_mm * MM / 2, p.disc_diameter_mm * MM / 2, Math.max(p.disc_thickness_mm * MM, 0.04), 40), steelM("impeller")); g1.add(disc);
        for (let k = 0; k < n; k++) { const b = new THREE.Mesh(new THREE.BoxGeometry(bl, bh, bt), steelM("impeller")); const a = k / n * Math.PI * 2;
          b.position.set(Math.cos(a) * (Di / 2 - bl / 2), 0, Math.sin(a) * (Di / 2 - bl / 2)); b.rotation.y = -a; g1.add(b); }
      } else {
        const hub = new THREE.Mesh(cyl(rs * 1.8, rs * 1.8, bh * 0.9, 28), steelM("impeller")); g1.add(hub);
        for (let k = 0; k < n; k++) { const a = k / n * Math.PI * 2, arm = new THREE.Group(); const b = new THREE.Mesh(new THREE.BoxGeometry(bl * 1.3, bh * 1.25, bt), steelM("impeller"));
          b.position.x = rs * 1.6 + bl * 0.65; b.rotation.z = Math.PI / 4; arm.add(b); arm.rotation.y = -a; g1.add(arm); }
      }
      imp.add(g1); impellers.push(g1);
    });
    group.impeller = tag(imp, "impeller"); root.add(imp);

    // ---- chicanas
    const baf = new THREE.Group(), nb = +p.n_baffles;
    for (let k = 0; k < nb; k++) {
      const a = ((nb === 4 ? 45 : 30) + 360 / nb * k) * Math.PI / 180, w = p.baffle_width_mm * MM, t = Math.max(p.baffle_thickness_mm * MM, 0.05);
      const b = new THREE.Mesh(new THREE.BoxGeometry(w, Hv - 0.1, t), steelM("baffles")); const rc = R - w / 2 - 0.02;
      b.position.set(Math.cos(a) * rc, Hv / 2, Math.sin(a) * rc); b.rotation.y = -a; baf.add(b);
    }
    group.baffles = tag(baf, "baffles"); root.add(baf);

    // ---- aspersor (anel + tubo de gás)
    const sp = new THREE.Group(), r0 = p.sparger_diameter_mm * MM / 2, zt = p.sparger_height_mm * MM, tube = Math.max(0.05 * p.Dt * 1e3 * MM / 2, 0.08);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(r0, tube, 14, 56), steelM("sparger")); ring.rotation.x = Math.PI / 2; ring.position.y = zt - tube; sp.add(ring);
    const feedTube = new THREE.Mesh(cyl(tube * 0.7, tube * 0.7, Hv + 1 - (zt - tube), 14), steelM("sparger")); feedTube.position.set(r0, (zt - tube) + (Hv + 1 - (zt - tube)) / 2, 0); sp.add(feedTube);
    group.sparger = tag(sp, "sparger"); root.add(sp);

    // ---- entrada de alimentação (tubo de imersão)
    const fd = new THREE.Group(), fx = R * 0.55, ytop = Hv + 1, ybot = p.feed_point === "impeller_discharge" ? zs[0] + Di * 0.55 : Hv * 0.82;
    const dip = new THREE.Mesh(cyl(0.07, 0.07, ytop - ybot, 14), steelM("feed")); dip.position.set(0, (ytop + ybot) / 2, 0); fd.add(dip);
    const tip = new THREE.Mesh(new THREE.ConeGeometry(0.1, 0.18, 14), steelM("feed")); tip.rotation.x = Math.PI; tip.position.set(0, ybot - 0.09, 0); fd.add(tip);
    fd.position.set(fx * Math.cos(2.5), 0, fx * Math.sin(2.5));
    group.feed = tag(fd, "feed"); root.add(fd);

    // ---- bolhas e traçadores ilustrativos
    const nBub = 2200, seedB = new Float32Array(nBub * 3); for (let i = 0; i < nBub * 3; i++) seedB[i] = Math.random();
    const bg = new THREE.BufferGeometry(); bg.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(nBub * 3), 3)); bg.setAttribute("seed", new THREE.BufferAttribute(seedB, 3));
    const bm = new THREE.ShaderMaterial({ vertexShader: BUBBLE_VERT, fragmentShader: POINT_FRAG, transparent: true, depthWrite: false,
      uniforms: { uTime: { value: 0 }, uLevel: { value: 1 }, uR0: { value: r0 }, uY0: { value: zt }, uPx: { value: 110 * (renderer.getPixelRatio()) }, uSpeed: { value: 0.35 }, uColor: { value: new THREE.Color(0xffffff) } } });
    bubbles = new THREE.Points(bg, bm); bubbles.frustumCulled = false; bubbles.userData.noPick = true; root.add(bubbles);
    const nTr = 420;
    zs.forEach((z, i) => {
      const seed = new Float32Array(nTr * 3); for (let k = 0; k < nTr * 3; k++) seed[k] = Math.random();
      const tg = new THREE.BufferGeometry(); tg.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(nTr * 3), 3)); tg.setAttribute("seed", new THREE.BufferAttribute(seed, 3));
      const span = zs.length === 2 ? (zs[1] - zs[0]) * 0.45 : Math.min(Hv * 0.28, 4.0);
      const tm = new THREE.ShaderMaterial({ vertexShader: TRACER_VERT, fragmentShader: POINT_FRAG, transparent: true, depthWrite: false,
        uniforms: { uTime: { value: 0 }, uSpeed: { value: 0.1 }, uR: { value: R }, uYc: { value: z }, uSpan: { value: span }, uPx: { value: 70 * renderer.getPixelRatio() }, uColor: { value: new THREE.Color(THEME[st.theme].accent) } } });
      const pts = new THREE.Points(tg, tm); pts.frustumCulled = false; pts.userData.noPick = true; root.add(pts); tracers.push(pts);
    });
    st.dimsKey = DIM_KEYS.map(k => p[k]).join("|");
    camera.userData.R = R; camera.userData.Hv = Hv;
    applyThemeColors(); applyHighlight(); dirty = true;
  };

  const applyThemeColors = () => {
    const th = THEME[st.theme];
    (mats.vessel || []).forEach(m => { if (m.isMeshPhysicalMaterial) m.color.setHex(th.glass); else m.color.setHex(th.steel); });
    ["shaft", "impeller", "baffles", "sparger", "feed"].forEach(n => (mats[n] || []).forEach(m => m.color.setHex(th.steel)));
    (mats.liquid || []).forEach(m => m.color.setHex(th.liquid));
    tracers.forEach(t => t.material.uniforms.uColor.value.setHex(th.accent));
    scene.environmentIntensity = th.env; ground.material.color.setHex(th.ground);
    key.intensity = st.theme === "dark" ? 0.9 : 1.4;
  };

  const applyHighlight = () => {
    const th = THEME[st.theme];
    PARTS.forEach(n => (mats[n] || []).forEach(m => {
      const invalid = st.status[n] === "invalid", sel = st.selected === n, hov = st.hovered === n;
      m.emissive.setHex(invalid ? th.danger : th.accent);
      m.emissiveIntensity = invalid ? 0.7 : sel ? 0.95 : hov ? 0.4 : 0;
      if (m.isMeshPhysicalMaterial && n === "vessel") m.opacity = sel ? 0.3 : hov ? 0.22 : 0.16;
    }));
    dirty = true;
  };

  const frameCamera = (animate) => {
    const R = camera.userData.R || 6.5, Hv = camera.userData.Hv || 22;
    const h = Hv + 3, d = Math.max(h / (2 * Math.tan(camera.fov * Math.PI / 360)) * 1.5, R * 6.5);
    controls.target.set(0, Hv * 0.5, 0);
    camera.position.set(d * 0.62, Hv * 0.62 + h * 0.12, d * 0.78);
    controls.minDistance = d * 0.5; controls.maxDistance = d * 1.8; controls.update(); dirty = true;
  };

  // ---- laço de animação (ilustrativo)
  const frame = now => {
    raf = 0; if (disposed) return;
    const dt = Math.min((now - last) / 1000, 0.05); last = now;
    const rm = reducedMotion();
    if (!rm) st.t += dt;
    // nível: transição suave até o valor resolvido pela API
    const dl = st.levelTarget - st.level; let moving = Math.abs(dl) > 1e-4;
    st.level = moving ? st.level + dl * (1 - Math.exp(-dt * 7)) : st.levelTarget;
    const lv = Math.max(st.level, 0.001);
    if (group.liquid && liquidBody) { liquidBody.scale.y = lv; liquidBody.position.y = lv / 2; }
    if (surface) {
      surface.position.y = lv;
      if (!rm && st.rpm > 0) {                       // ondas e vórtice: amplitude cresce com a rotação (efeito visual, não é solução do escoamento)
        const base = surface.userData.base, arr = surface.geometry.attributes.position.array, R = camera.userData.R || 6.5;
        const k = Math.min(st.rpm / 800, 1.6), A = 0.022 * k * Math.min(lv, 8) * 0.35, baffled = +(st.p?.n_baffles || 0) > 0;
        const dip = Math.min(0.14 * lv, 0.0035 * k * k * lv * (baffled ? 0.35 : 1.0) * 6), rv = R * 0.34;
        for (let i = 0; i < arr.length; i += 3) {
          const x = base[i], z = base[i + 2], r = Math.hypot(x, z), a = Math.atan2(z, x), e = 1 - Math.exp(-((r / rv) ** 2));
          arr[i + 1] = A * (Math.sin(r * 2.4 - st.t * (1.4 + k * 2)) + 0.6 * Math.sin(a * 3 + st.t * (1.1 + k)) * (r / R)) - dip * (1 - e);
        }
        surface.geometry.attributes.position.needsUpdate = true; moving = true;
      }
    }
    // impelidores: velocidade ANGULAR VISUAL escalonada (a real causaria aliasing)
    if (!rm && st.rpm > 0) { const w = Math.min(st.rpm / 60 * Math.PI * 2 * 0.11, 9); st.rot += w * dt; impellers.forEach(g => { g.rotation.y = st.rot; }); moving = true; }
    if (bubbles) {
      const on = st.vvm > 0 && st.p?.physics_mode !== "none";
      bubbles.visible = on;
      if (on) { const u = bubbles.material.uniforms; u.uTime.value = st.t; u.uLevel.value = lv; bubbles.geometry.setDrawRange(0, Math.min(2200, Math.round(180 + st.vvm * 900))); if (!rm) moving = true; }
    }
    tracers.forEach(t => { t.visible = st.opts.circulation && st.rpm > 0; if (t.visible) { t.material.uniforms.uTime.value = st.t; t.material.uniforms.uSpeed.value = Math.min(0.04 + st.rpm / 800 * 0.09, 0.2); if (!rm) moving = true; } });
    controls.update();
    renderer.render(scene, camera); dirty = false;
    if (visible && !document.hidden && (!rm ? true : moving || dirty)) schedule();
    else if (moving || dirty) schedule();
  };
  const schedule = () => { if (!raf && !disposed) raf = requestAnimationFrame(frame); };
  controls.addEventListener("change", () => { dirty = true; schedule(); });

  const resize = () => {
    const w = Math.max(el.clientWidth, 10), h = Math.max(el.clientHeight, 10);
    renderer.setSize(w, h, false); renderer.domElement.style.width = "100%"; renderer.domElement.style.height = "100%";
    camera.aspect = w / h;
    camera.setViewOffset(w, h, 0, Math.round(h * 0.13), w, h);   // sobe o vaso: a faixa inferior fica livre para os controles
    camera.updateProjectionMatrix(); dirty = true; schedule();
  };
  const ro = new ResizeObserver(resize); ro.observe(el);
  const io = new IntersectionObserver(es => { visible = es[0].isIntersecting; if (visible) { last = performance.now(); schedule(); } }); io.observe(el);
  const onVis = () => { if (!document.hidden) { last = performance.now(); schedule(); } };
  document.addEventListener("visibilitychange", onVis);

  // ---- seleção por clique / hover (partes internas têm prioridade sobre o vidro)
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  const pick = ev => {
    const r = renderer.domElement.getBoundingClientRect();
    ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1); ray.setFromCamera(ndc, camera);
    const hits = ray.intersectObjects(root.children.filter(o => !o.userData.noPick), true).filter(h => h.object.userData.part);
    const parts = new Set(hits.map(h => h.object.userData.part));
    return SELECTABLE_PRIORITY.find(p => parts.has(p)) || null;
  };
  let down = null, hoverRaf = 0;
  renderer.domElement.addEventListener("pointerdown", e => { down = { x: e.clientX, y: e.clientY }; });
  renderer.domElement.addEventListener("pointerup", e => {
    if (!down) return; const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y); down = null;
    if (moved < 5) { const part = pick(e); api.select(part, true); }
  });
  renderer.domElement.addEventListener("pointermove", e => {
    if (hoverRaf || down) return;
    hoverRaf = requestAnimationFrame(() => { hoverRaf = 0; const part = pick(e); if (part !== st.hovered) { st.hovered = part; renderer.domElement.style.cursor = part ? "pointer" : "grab"; applyHighlight(); schedule(); handlers.onHover && handlers.onHover(part); } });
  });
  renderer.domElement.addEventListener("pointerleave", () => { if (st.hovered) { st.hovered = null; applyHighlight(); schedule(); handlers.onHover && handlers.onHover(null); } });

  const api = {
    setState({ p, HL, rpm, vvm, status }) {
      const key = DIM_KEYS.map(k => p[k]).join("|");
      st.p = p; st.rpm = rpm ?? p.RPM; st.vvm = vvm ?? p.vvm; st.status = status || {};
      if (key !== st.dimsKey || !group.vessel) { build(p); frameCamera(); resize(); }
      const lt = (HL ?? p.HL) * 1e3 * MM;                              // HL [m] -> mm -> unidades de cena
      if (!st.level) st.level = lt;
      st.levelTarget = lt;
      // uniformes que dependem de p (posição do aspersor) sem reconstruir a malha
      applyHighlight(); schedule();
    },
    select(part, fromUser = false) { st.selected = part; applyHighlight(); schedule(); if (handlers.onSelect) handlers.onSelect(part, fromUser); },
    setTheme(t) { st.theme = t; applyThemeColors(); applyHighlight(); schedule(); },
    setOptions(o) { Object.assign(st.opts, o); dirty = true; schedule(); },
    resetCamera() { frameCamera(); schedule(); },
    orbit(rad) { const t = controls.target, v = camera.position.clone().sub(t), c = Math.cos(rad), n = Math.sin(rad); camera.position.set(t.x + v.x * c + v.z * n, camera.position.y, t.z - v.x * n + v.z * c); controls.update(); dirty = true; schedule(); },
    snapshot() { renderer.render(scene, camera); return renderer.domElement.toDataURL("image/png"); },
    stats() { return { level: st.levelTarget / MM, rpm: st.rpm, vvm: st.vvm, parts: PARTS.filter(n => group[n]), selected: st.selected, impellers: impellers.length, bubbles: bubbles?.visible ?? false,
      draws: renderer.info.render.calls, reducedMotion: reducedMotion() }; },
    destroy() { disposed = true; cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); document.removeEventListener("visibilitychange", onVis); controls.dispose(); clearParts(); pmrem.dispose(); renderer.dispose(); renderer.domElement.remove(); },
  };
  resize();
  return api;
};
