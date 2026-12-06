/* Gráficos SVG/canvas sem dependências: linhas (eixos linear/log), mapa de campo, croqui do vaso. */
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const PAL = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"];
  let UID = 0;
  const tip = () => document.getElementById("tip");
  const fmt = (v, d = 3) => (v === null || v === undefined || !isFinite(v)) ? "–" : (Math.abs(v) >= 1e5 || (Math.abs(v) < 1e-2 && v !== 0)) ? v.toExponential(d - 1).replace(/\.?0+e/, "e").replace("e+", "e") : (+v.toPrecision(d)).toString();

  function niceTicks(lo, hi, n = 6) {
    const span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) || mag * 10;
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }
  function logTicks(lo, hi) {
    const a = Math.floor(Math.log10(lo)), b = Math.ceil(Math.log10(hi)), out = [];
    for (let e = a; e <= b; e++) out.push(Math.pow(10, e));
    return out;
  }

  /** opts: series[{name,x,y,color?,dash?,marker?}], xLabel, yLabel, logY, logX, height, yMin, yMax */
  function line(el, o) {
    const W = 640, H = o.height || 260, m = { l: 62, r: 16, t: 12, b: 42 }, uid = ++UID;
    const ok = (v, lg) => v !== null && v !== undefined && Number.isFinite(v) && (!lg || v > 0);
    const bad = o.series.find(s => s.x.length !== s.y.length);
    if (bad) { el.innerHTML = `<div class="empty">série "${bad.name || ""}" inválida: x e y com comprimentos diferentes (${bad.x.length} × ${bad.y.length})</div>`; return; }
    // pares (x,y) filtrados em conjunto; pontos invalidos viram LACUNA (null) para nao ligar artificialmente vizinhos validos
    const S = o.series.map(s => ({ ...s, pairs: s.x.map((x, i) => [x, s.y[i]]) })).filter(s => s.pairs.length);
    const valid = s => s.pairs.filter(([x, y]) => ok(x, o.logX) && ok(y, o.logY));
    if (!S.some(s => valid(s).length)) { el.innerHTML = '<div class="empty">Sem dados válidos</div>'; return; }
    const xs = S.flatMap(s => valid(s).map(p => p[0])), ys = S.flatMap(s => valid(s).map(p => p[1]));
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = o.yMin ?? Math.min(...ys), y1 = o.yMax ?? Math.max(...ys);
    if (x0 === x1) { x0 -= 1; x1 += 1; }
    if (y0 === y1) { y0 *= 0.9; y1 = y1 * 1.1 + 1e-9; }
    const tx = o.logX ? logTicks(x0, x1) : niceTicks(x0, x1), ty = o.logY ? logTicks(y0, y1) : niceTicks(y0, y1);
    if (o.logX) { x0 = tx[0]; x1 = tx[tx.length - 1]; } else { x0 = Math.min(x0, tx[0]); x1 = Math.max(x1, tx[tx.length - 1]); }
    if (o.logY) { y0 = ty[0]; y1 = ty[ty.length - 1]; } else if (o.yMin === undefined) { y0 = Math.min(y0, ty[0]); y1 = Math.max(y1, ty[ty.length - 1]); }
    const sx = v => m.l + ((o.logX ? Math.log10(v) - Math.log10(x0) : v - x0) / (o.logX ? Math.log10(x1) - Math.log10(x0) : x1 - x0)) * (W - m.l - m.r);
    const sy = v => H - m.b - ((o.logY ? Math.log10(v) - Math.log10(y0) : v - y0) / (o.logY ? Math.log10(y1) - Math.log10(y0) : y1 - y0)) * (H - m.t - m.b);
    let g = `<g class="grid">${ty.map(v => `<line x1="${m.l}" x2="${W - m.r}" y1="${sy(v)}" y2="${sy(v)}"/>`).join("")}</g><g class="ax">`;
    g += ty.map(v => `<text x="${m.l - 7}" y="${sy(v) + 3.5}" text-anchor="end">${fmt(v, 3)}</text>`).join("");
    g += tx.map(v => `<line x1="${sx(v)}" x2="${sx(v)}" y1="${H - m.b}" y2="${H - m.b + 4}"/><text x="${sx(v)}" y="${H - m.b + 16}" text-anchor="middle">${fmt(v, 3)}</text>`).join("");
    g += `<path d="M${m.l} ${m.t}V${H - m.b}H${W - m.r}"/></g>`;
    g = `<defs><clipPath id="cp${uid}"><rect x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}"/></clipPath></defs>` + g + `<g clip-path="url(#cp${uid})">`;
    S.forEach((s, i) => {
      const c = s.color || PAL[i % PAL.length], pts = valid(s);
      if (s.scatter) { g += pts.map(([x, y]) => `<circle cx="${sx(x).toFixed(1)}" cy="${sy(y).toFixed(1)}" r="${s.r || 2.4}" fill="${c}" opacity="${s.opacity || .8}"/>`).join(""); return; }
      const segs = []; let cur = [];                                               // segmentos contiguos: lacunas quebram a linha
      s.pairs.forEach(([x, y]) => { if (ok(x, o.logX) && ok(y, o.logY)) cur.push([x, y]); else if (cur.length) { segs.push(cur); cur = []; } });
      if (cur.length) segs.push(cur);
      segs.forEach(sg => { g += `<polyline fill="none" stroke="${c}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" ${s.dash ? 'stroke-dasharray="5 3"' : ""} points="${sg.map(([x, y]) => sx(x).toFixed(1) + "," + sy(y).toFixed(1)).join(" ")}"/>`; });
      if (s.marker !== false && pts.length <= 40) g += pts.map(([x, y]) => `<circle cx="${sx(x).toFixed(1)}" cy="${sy(y).toFixed(1)}" r="2.6" class="pt" stroke="${c}" stroke-width="1.5"/>`).join("");
    });
    (o.marks || []).forEach(mk => { if (ok(mk.x, o.logX) && ok(mk.y, o.logY)) g += `<path d="M${sx(mk.x) - 4} ${sy(mk.y) - 4}l8 8m0 -8l-8 8" stroke="${mk.color || "var(--danger)"}" stroke-width="1.6"><title>${mk.title || ""}</title></path>`; });
    g += "</g>";
    if (o.xLabel) g += `<text class="lab" x="${(m.l + W - m.r) / 2}" y="${H - 5}" text-anchor="middle">${o.xLabel}</text>`;
    if (o.yLabel) g += `<text class="lab" transform="translate(13 ${(m.t + H - m.b) / 2}) rotate(-90)" text-anchor="middle">${o.yLabel}</text>`;
    g += `<line id="gd" y1="${m.t}" y2="${H - m.b}" stroke="var(--fg)" stroke-width="0.8" opacity="0"/><rect class="hit" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
    el.className = "chart";
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${o.yLabel || "gráfico"}">${g}</svg>` +
      (S.length > 1 || o.legend ? `<div class="legend">${S.map((s, i) => `<span><i style="background:${s.color || PAL[i % PAL.length]}"></i>${s.name}</span>`).join("")}</div>` : "");
    const svg = el.querySelector("svg"), hit = svg.querySelector(".hit"), gd = svg.querySelector("#gd");
    if (o.tools !== false) tools(el, svg, o, S);
    hit.addEventListener("mousemove", e => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
      const near = ss => { let best = -1, bd = 1e99; ss.pairs.forEach(([x, y], k) => { if (ok(x, o.logX) && ok(y, o.logY)) { const d = Math.abs(sx(x) - px); if (d < bd) { bd = d; best = k; } } }); return best; };
      const ref = S.find(ss => near(ss) >= 0); if (!ref) return;
      const rx = ref.pairs[near(ref)][0];
      gd.setAttribute("x1", sx(rx)); gd.setAttribute("x2", sx(rx)); gd.setAttribute("opacity", .5);
      const t = tip(); t.hidden = false; t.style.left = e.clientX + 14 + "px"; t.style.top = e.clientY + 12 + "px";
      // cada serie usa o SEU ponto mais proximo (nunca o indice da primeira serie); mostra o x proprio quando difere
      t.innerHTML = `${o.xLabel ? o.xLabel.split(" [")[0] : "x"} ≈ ${fmt(rx, 4)}<br>` + S.map((ss, i) => { const k = near(ss); if (k < 0) return `<span style="opacity:.7">${ss.name}: –</span>`;
        const [x, y] = ss.pairs[k]; return `<span style="opacity:${i ? .85 : 1}">${ss.name}: ${fmt(y, 4)}${ss.unit ? " " + ss.unit : ""}${Math.abs(x - rx) > 1e-9 ? ` (em ${fmt(x, 4)})` : ""}</span>`; }).join("<br>");
    });
    hit.addEventListener("mouseleave", () => { tip().hidden = true; gd.setAttribute("opacity", 0); });
  }

  /* ---- exportação (SVG/PNG/CSV) e procedência da figura ---- */
  const resolveVars = str => { const cs = getComputedStyle(document.documentElement); return str.replace(/var\((--[\w-]+)\)/g, (_, n) => cs.getPropertyValue(n).trim() || "#000"); };
  const download = (name, blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); };
  const svgText = svg => {
    const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
    const css = `.ax text{font:11px "IBM Plex Mono",monospace;fill:${v("--fg-2")}}.grid line{stroke:${v("--border")}}.ax line,.ax path{stroke:${v("--fg-2")};fill:none}.lab{font:500 12px Manrope,sans-serif;fill:${v("--fg-2")}}.pt{fill:${v("--surface")}}`;
    const clone = svg.cloneNode(true); clone.querySelectorAll(".hit,#gd").forEach(n => n.remove());
    clone.setAttribute("xmlns", NS); clone.insertAdjacentHTML("afterbegin", `<style>${css}</style><rect width="100%" height="100%" fill="${v("--surface")}"/>`);
    return resolveVars(new XMLSerializer().serializeToString(clone));
  };
  const slug = o => (o.yLabel || "figura").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "figura";
  const csvOf = (S, o) => {
    const q = s => `"${String(s).replace(/"/g, '""')}"`, head = [], cols = [];
    S.forEach(s => { head.push(q((s.name || "série") + " — " + (o.xLabel || "x")), q((s.name || "série") + " — " + (o.yLabel || "y"))); cols.push(s.pairs); });
    const n = Math.max(...cols.map(c => c.length)), lines = [head.join(",")];
    for (let i = 0; i < n; i++) lines.push(cols.map(c => c[i] ? `${c[i][0] ?? ""},${c[i][1] ?? ""}` : ",").join(","));
    return lines.join("\n") + "\n";
  };
  /** Procedência mínima da figura: preenchida por Charts.provenance (definido pela aplicação) e por o.prov (específico do gráfico). */
  function provRows(o) { const base = Charts.provenance ? Charts.provenance(o) : {}; return Object.entries({ ...base, ...(o.prov || {}) }).filter(([, v]) => v !== undefined && v !== null && v !== ""); }
  function tools(el, svg, o, S) {
    const bar = document.createElement("div"); bar.className = "figtools"; const nm = slug(o);
    const btn = (t, fn, label) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = t; b.setAttribute("aria-label", label); b.onclick = fn; bar.appendChild(b); };
    btn("SVG", () => download(nm + ".svg", new Blob([svgText(svg)], { type: "image/svg+xml" })), "Exportar figura como SVG");
    btn("PNG", () => { const txt = svgText(svg), vb = svg.viewBox.baseVal, sc = 3, img = new Image();
      img.onload = () => { const c = document.createElement("canvas"); c.width = vb.width * sc; c.height = vb.height * sc; const x = c.getContext("2d"); x.drawImage(img, 0, 0, c.width, c.height); c.toBlob(b => download(nm + ".png", b), "image/png"); };
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(txt); }, "Exportar figura como PNG");
    btn("CSV", () => download(nm + ".csv", new Blob(["\ufeff" + csvOf(S, o)], { type: "text/csv;charset=utf-8" })), "Exportar dados como CSV");
    const rows = provRows(o);
    if (rows.length) { const d = document.createElement("details"); d.innerHTML = `<summary>${typeof Icons !== "undefined" ? Icons("info", 14) : ""}Procedência</summary><dl class="prov">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`; bar.appendChild(d); }
    el.appendChild(bar);
  }

  const VIRIDIS = ["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58", "#b5de2b", "#fde725"];
  const MAGMA = ["#000004", "#140e36", "#3b0f70", "#641a80", "#8c2981", "#b5367a", "#de4968", "#f66e5b", "#fe9f6d", "#fecf92", "#fcfdbf"];
  const lut = stops => { const c = document.createElement("canvas"); c.width = 256; c.height = 1; const x = c.getContext("2d"), g = x.createLinearGradient(0, 0, 256, 0); stops.forEach((s, i) => g.addColorStop(i / (stops.length - 1), s)); x.fillStyle = g; x.fillRect(0, 0, 256, 1); return x.getImageData(0, 0, 256, 1).data; };
  const LUTS = {};

  /** Mapa de campo 2D (corte meridional): payload.fields[key].data[z][x]; z crescente para cima. */
  function heat(el, pl, key, o = {}) {
    const f = pl.fields[key], nz = f.data.length, nx = f.data[0].length;
    const vals = f.data.flat().filter(v => v !== null).sort((a, b) => a - b);
    if (!vals.length) { el.innerHTML = '<div class="empty">campo vazio</div>'; return; }
    const log = o.log && vals[0] > 0, q = p => vals[Math.min(vals.length - 1, Math.floor(p * vals.length))];
    const lo = o.min ?? (key.startsWith("U") && key !== "U" || key === "Ur" ? q(0.005) : q(0.002)), hi = o.max ?? q(0.998);
    const stops = (key === "alpha.air" ? MAGMA : VIRIDIS); const L = LUTS[key === "alpha.air"] ||= lut(stops);
    const t = v => log ? (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(hi) - Math.log10(lo)) : (v - lo) / (hi - lo);
    const cv = document.createElement("canvas"); cv.width = nx; cv.height = nz; cv.className = "field";
    const ctx = cv.getContext("2d"), img = ctx.createImageData(nx, nz);
    for (let j = 0; j < nz; j++) for (let i = 0; i < nx; i++) {
      const v = f.data[nz - 1 - j][i], k = (j * nx + i) * 4;
      if (v === null) { img.data.set([221, 225, 228, 255], k); continue; }
      const c = Math.round(Math.min(1, Math.max(0, t(v))) * 255) * 4; img.data.set([L[c], L[c + 1], L[c + 2], 255], k);
    }
    ctx.putImageData(img, 0, 0);
    const bar = document.createElement("canvas"); bar.width = 256; bar.height = 1; bar.getContext("2d").putImageData(new ImageData(L, 256, 1), 0, 0);
    el.innerHTML = `<div class="row sp" style="margin-bottom:6px"><span class="num" style="font-size:12px"><b>${f.label}</b> [${f.unit}]</span><span id="hv" class="num" style="font-size:12px;color:var(--ink-3)">&nbsp;</span></div>`;
    el.appendChild(cv); cv.style.aspectRatio = nx / nz;
    const lg = document.createElement("div"); lg.style.cssText = "display:grid;grid-template-columns:auto 1fr auto;gap:8px;align-items:center;margin-top:8px;font:11px var(--mono);color:var(--ink-3)";
    bar.style.cssText = "width:100%;height:10px;border:1px solid var(--line);image-rendering:auto"; lg.innerHTML = `<span>${fmt(lo, 3)}</span>`; lg.appendChild(bar); lg.insertAdjacentHTML("beforeend", `<span>${fmt(hi, 3)}${log ? " (log)" : ""}</span>`);
    el.appendChild(lg);
    const hv = el.querySelector("#hv");
    cv.addEventListener("mousemove", e => { const r = cv.getBoundingClientRect(), i = Math.floor((e.clientX - r.left) / r.width * nx), j = Math.floor((e.clientY - r.top) / r.height * nz);
      const v = f.data[nz - 1 - j]?.[i]; hv.textContent = `x = ${pl.x_mm[i]?.toFixed(1)} mm · z = ${pl.z_mm[nz - 1 - j]?.toFixed(1)} mm · ${v === null || v === undefined ? "sólido" : fmt(v, 4) + " " + f.unit}`; });
    cv.addEventListener("mouseleave", () => hv.innerHTML = "&nbsp;");
  }

  /** Croqui em elevação (corte meridional) + vista em planta. p = parâmetros; devolve HTML de dois SVGs. */
  function schematic(p) {
    const pos = ["Dt", "HL", "Di", "C1", "C2"].every(k => Number.isFinite(p[k]) && p[k] > 0) && ["H_vessel_mm", "blade_height_mm", "shaft_diameter_mm", "baffle_width_mm"].every(k => Number.isFinite(p[k]) && p[k] > 0);
    if (!pos) return { elevation: '<div class="empty">Dimensões inválidas (≤ 0 ou não finitas): croqui não desenhado.</div>', plan: "" };
    const mm = k => p[k] * 1e3, Dt = mm("Dt"), HL = mm("HL"), Di = mm("Di"), R = Dt / 2, Hv = p.H_vessel_mm;
    const fed = p.operation_mode === "fed_batch", A = Math.PI / 4 * Dt * Dt;
    const hl = V => V * 1e6 / A, HL0 = fed ? hl(p.V0_L) : HL, HLf = fed ? hl(p.Vf_L) : HL, top = Math.max(Hv, HLf, HL);
    const zs = (p.n_impellers == 2 ? [mm("C1"), mm("C2")] : [mm("C1")]);
    const bh = p.blade_height_mm, rs = p.shaft_diameter_mm / 2, bw = p.baffle_width_mm, nb = +p.n_baffles;
    const W = Dt + 120, X = x => x + R + 60, Y = z => top + 36 - z;                     // z -> y (SVG)
    let s = `<svg viewBox="0 0 ${W} ${top + 74}" role="img" aria-label="Corte do vaso"><defs><pattern id="hat" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="5" stroke="var(--accent)" stroke-width="1"/></pattern></defs>`;
    s += `<rect x="${X(-R)}" y="${Y(HL0)}" width="${Dt}" height="${HL0}" fill="var(--accent-soft)"/>`;
    if (fed && HLf > HL0) s += `<rect x="${X(-R)}" y="${Y(HLf)}" width="${Dt}" height="${HLf - HL0}" fill="url(#hat)" opacity=".8"/>`;
    s += `<line x1="${X(-R)}" x2="${X(R)}" y1="${Y(HL0)}" y2="${Y(HL0)}" stroke="var(--accent)" stroke-width="1"/>`;
    if (fed) s += `<line x1="${X(-R)}" x2="${X(R)}" y1="${Y(HLf)}" y2="${Y(HLf)}" stroke="var(--accent)" stroke-width="1" stroke-dasharray="4 3"/><text x="${X(R) - 4}" y="${Y(HLf) - 3}" text-anchor="end" font-size="8" fill="var(--accent)">HLf ${HLf.toFixed(0)}</text><text x="${X(R) - 4}" y="${Y(HL0) + 10}" text-anchor="end" font-size="8" fill="var(--accent)">HL0 ${HL0.toFixed(0)}</text>`;
    for (let k = 0; k < nb; k++) { const th = ((nb === 4 ? 45 : 30) + 360 / nb * k) * Math.PI / 180, a = Math.cos(th) * (R - bw), b = Math.cos(th) * R, x0 = Math.min(a, b), x1 = Math.max(a, b);
      s += `<rect x="${X(x0)}" y="${Y(Hv)}" width="${x1 - x0}" height="${Hv}" fill="var(--fg-2)" opacity=".5" stroke="var(--fg-2)" stroke-width=".4"/>`; }
    s += `<rect x="${X(-rs)}" y="${Y(Hv + 14)}" width="${2 * rs}" height="${Hv + 14 - (zs[0] - bh / 2)}" fill="var(--fg-2)"/>`;
    zs.forEach(z => {
      if (p.impeller_type === "rushton") s += `<rect x="${X(-Di / 2)}" y="${Y(z + bh / 2)}" width="${Di}" height="${bh}" fill="var(--fg)"/><rect x="${X(-p.disc_diameter_mm / 2)}" y="${Y(z + p.disc_thickness_mm / 2)}" width="${p.disc_diameter_mm}" height="${p.disc_thickness_mm}" fill="var(--fg)"/>`;
      else [-1, 1].forEach(sg => { const h = 0.6 * bh; s += `<polygon fill="var(--fg)" points="${X(sg * rs)},${Y(z - h)} ${X(sg * Di / 2)},${Y(z)} ${X(sg * Di / 2)},${Y(z + 2 * h)} ${X(sg * rs)},${Y(z + h)}"/>`; });
    });
    const two = p.physics_mode === "two_phase", r0 = p.sparger_diameter_mm / 2, sw = 0.05 * Dt, zt = p.sparger_height_mm;
    [-1, 1].forEach(sg => { s += `<rect x="${X(sg * r0 - sw / 2)}" y="${Y(zt)}" width="${sw}" height="${sw}" fill="${two ? "var(--copper)" : "none"}" stroke="var(--copper)" stroke-width="1" ${two ? "" : 'stroke-dasharray="2 2"'}/>`;
      if (two) s += `<path d="M${X(sg * r0)} ${Y(zt) - 2} v-12 m-3 4 l3 -4 l3 4" stroke="var(--copper)" fill="none" stroke-width="1"/>`; });
    s += `<path d="M${X(-R)} ${Y(Hv)} V${Y(0)} H${X(R)} V${Y(Hv)}" fill="none" stroke="var(--fg)" stroke-width="2"/>`;
    const dim = (x1, y1, x2, y2, t, rot) => `<g stroke="var(--danger)" stroke-width=".8" fill="var(--danger)"><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/><line x1="${x1}" y1="${y1}" x2="${x1 + (x1 === x2 ? -3 : 0)}" y2="${y1 + (y1 === y2 ? -3 : 0)}"/><line x1="${x2}" y1="${y2}" x2="${x2 + (x1 === x2 ? 3 : 0)}" y2="${y2 + (y1 === y2 ? 3 : 0)}"/></g><text ${rot ? `transform="translate(${x1 + (rot < 0 ? -4 : 9)} ${(y1 + y2) / 2}) rotate(-90)" text-anchor="middle"` : `x="${(x1 + x2) / 2}" y="${y1 + 11}" text-anchor="middle"`} font-size="8.5" fill="var(--danger)">${t}</text>`;
    s += dim(X(-R), Y(0) + 12, X(R), Y(0) + 12, `Dt = ${Dt.toFixed(0)} mm`);
    s += dim(X(R) + 8, Y(0), X(R) + 8, Y(HL), `HL = ${HL.toFixed(0)}`, 1);
    s += dim(X(-R) - 6, Y(0), X(-R) - 6, Y(Hv), `H vaso = ${Hv.toFixed(0)}`, -1);
    zs.forEach((z, i) => { s += dim(X(-R) - 18 - 12 * i, Y(0), X(-R) - 18 - 12 * i, Y(z), `C${i + 1} = ${z.toFixed(0)}`, -1); });
    s += dim(X(-Di / 2), Y(zs[zs.length - 1] + bh) - 6, X(Di / 2), Y(zs[zs.length - 1] + bh) - 6, `Di = ${Di.toFixed(0)}`);
    s += `<text x="${X(0)}" y="${Y(zt) + sw + 11}" text-anchor="middle" font-size="8" fill="var(--copper)">aspersor${two ? "" : " (inativo)"}</text></svg>`;
    // planta
    const S2 = 150, c = S2 / 2, k = (S2 - 16) / Dt; let pl = `<svg viewBox="0 0 ${S2} ${S2}" role="img" aria-label="Vista em planta"><circle cx="${c}" cy="${c}" r="${R * k}" fill="var(--surface)" stroke="var(--fg)" stroke-width="1.6"/>`;
    for (let q = 0; q < nb; q++) { const th = ((nb === 4 ? 45 : 30) + 360 / nb * q) * Math.PI / 180; pl += `<line x1="${c + Math.cos(th) * R * k}" y1="${c - Math.sin(th) * R * k}" x2="${c + Math.cos(th) * (R - bw) * k}" y2="${c - Math.sin(th) * (R - bw) * k}" stroke="var(--fg-2)" stroke-width="2.4"/>`; }
    const nbl = +p.n_blades; for (let q = 0; q < nbl; q++) { const th = (30 + 360 / nbl * q) * Math.PI / 180; pl += `<line x1="${c + Math.cos(th) * rs * k}" y1="${c - Math.sin(th) * rs * k}" x2="${c + Math.cos(th) * Di / 2 * k}" y2="${c - Math.sin(th) * Di / 2 * k}" stroke="var(--fg)" stroke-width="${Math.max(1.4, p.blade_length_mm * k * .5)}"/>`; }
    pl += `<circle cx="${c}" cy="${c}" r="${Di / 2 * k}" fill="none" stroke="var(--fg)" stroke-width=".5" stroke-dasharray="2 2"/><circle cx="${c}" cy="${c}" r="${rs * k}" fill="var(--fg-2)"/><circle cx="${c}" cy="${c}" r="${r0 * k}" fill="none" stroke="var(--copper)" stroke-width="${two ? 1.6 : .8}" ${two ? "" : 'stroke-dasharray="2 2"'}/></svg>`;
    return { elevation: s, plan: pl };
  }
  return { line, heat, schematic, fmt, PAL, provenance: null };
})();
