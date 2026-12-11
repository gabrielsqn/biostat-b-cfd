/* Biostat Hydrodynamic Intelligence Platform — cliente. Sem framework: estado único S, views como funções. */
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const fmt = Charts.fmt;
const S = { p: null, meta: null, view: "equipment", calib: null, useCalib: false, level: 2, job: null, tab: "kpi", sel: null,
            traj: null, thermo: null, field: "U", lastResults: null, geom: null, v3d: null, lastView: {} };

async function api(url, body, method) {
  const r = await fetch(url, { method: method || (body ? "POST" : "GET"), headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const save = () => localStorage.setItem("bhip.params", JSON.stringify(S.p));
const esc = s => String(s ?? "").replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
const tagHTML = o => `<span class="tag ${o}">${esc(S.meta.origins[o] || o)}</span>`;
const conf = c => c ? `<span class="conf ${c}">confiança <b>${c}</b></span>` : "";
const dot = st => `<span class="dot ${st}"></span>`;

/* ------------------------------------------------------------------ campos de formulário */
function field(key, label, o = {}) {
  const sc = o.scale || 1, v = S.p[key] * sc, dis = o.disabled ? "disabled" : "";
  const st = o.status ? `<select class="status-sel" data-status="${key}" title="procedência da dimensão">${["informada", "estimada", "assumida"].map(x => `<option ${((S.p.geom_status || {})[key] || S.meta.geom_status[key]) === x ? "selected" : ""}>${x}</option>`).join("")}</select>` : "";
  return `<label class="f${o.status ? " has-st" : ""}"><span>${label}<em>${o.unit || ""}</em></span><div class="row" style="flex-wrap:nowrap"><input type="number" data-k="${key}" data-sc="${sc}" value="${+v.toPrecision(7)}" step="${o.step || "any"}" ${o.min !== undefined ? `min="${o.min}"` : ""} ${o.max !== undefined ? `max="${o.max}"` : ""} ${dis}>${st}</div></label>`;
}
function select(key, label, opts, o = {}) {
  return `<label class="f"><span>${label}</span><select data-k="${key}" data-type="${o.type || "str"}">${opts.map(([v, t]) => `<option value="${v}" ${String(S.p[key]) === String(v) ? "selected" : ""}>${t}</option>`).join("")}</select></label>`;
}
const seg = (key, opts) => `<div class="seg" data-seg="${key}">${opts.map(([v, t]) => `<button data-v="${v}" class="${S.p[key] === v ? "on" : ""}">${t}</button>`).join("")}</div>`;
const panel = (title, body, meta = "", id = "") => `<section class="panel" ${id ? `id="${id}"` : ""}><header><h3>${title}</h3><span class="meta">${meta}</span></header><div class="body">${body}</div></section>`;
const panelFlush = (title, body, meta = "", id = "") => `<section class="panel" ${id ? `id="${id}"` : ""}><header><h3>${title}</h3><span class="meta">${meta}</span></header><div class="body flush">${body}</div></section>`;
const kpi = (l, v, u, s = "", tag = "") => `<div class="kpi"><div class="l"><span>${l}</span></div><div class="v">${v}<small>${u}</small></div><div class="s">${s}${tag ? " " + tagHTML(tag) : ""}</div></div>`;

/* delegados de formulário: toda alteração grava em S.p (com escala) e sincroniza campos duplicados */
const syncInputs = (k, v, except) => $$(`[data-k="${k}"]`).forEach(x => { if (x !== except && x.type === "number") x.value = +(v * (+x.dataset.sc || 1)).toPrecision(7); });
document.addEventListener("input", e => {
  const el = e.target;
  if (el.dataset.k !== undefined && el.type === "number") {
    const v = parseFloat(el.value); if (isNaN(v)) return;
    S.p[el.dataset.k] = v / (+el.dataset.sc || 1); syncInputs(el.dataset.k, S.p[el.dataset.k], el); onParams(el.dataset.k);
    if (S.view === "equipment" && (el.dataset.k === "RPM" || el.dataset.k === "vvm")) paintState();          // rotação e aeração: resposta imediata, sem esperar a API
  }
});
document.addEventListener("change", e => {
  const el = e.target;
  if (el.dataset.k !== undefined && el.tagName === "SELECT") { const v = el.dataset.type === "int" ? parseInt(el.value) : el.value; S.p[el.dataset.k] = v; onParams(el.dataset.k, true); }
  if (el.dataset.status) { S.p.geom_status = { ...(S.p.geom_status || {}), [el.dataset.status]: el.value }; save(); }
  if (el.dataset.k !== undefined && el.type === "checkbox") { S.p[el.dataset.k] = el.checked; onParams(el.dataset.k); }
});
document.addEventListener("click", e => {
  const b = e.target.closest(".seg button[data-v]"); if (!b || !b.parentElement.dataset.seg) return;
  S.p[b.parentElement.dataset.seg] = b.dataset.v; onParams(b.parentElement.dataset.seg, true);
});

new MutationObserver(() => $$('input:not([autocomplete])').forEach(i => { i.setAttribute('autocomplete', 'off'); if (i.type === 'text' || i.type === 'number') i.setAttribute('spellcheck', 'false'); if (!i.name && i.dataset.k) i.name = i.dataset.k; })).observe(document.body, { childList: true, subtree: true });

/* ------------------------------------------------------------------ tema */
function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t); try { localStorage.setItem("bhip.theme", t); } catch (e) {}
  if (S.v3d) S.v3d.setTheme(t); $('meta[name="theme-color"]')?.setAttribute("content", t === "dark" ? "#202827" : "#F4F3EF"); const b = $("#themebtn"); if (b) { b.innerHTML = Icons(t === "dark" ? "sun" : "moon", 20); b.setAttribute("aria-label", t === "dark" ? "Usar tema claro" : "Usar tema escuro"); b.title = b.getAttribute("aria-label"); }
}
const theme = () => document.documentElement.getAttribute("data-theme");

/* ------------------------------------------------------------------ navegação: cinco áreas */
const AREAS = [
  { id: "equipment", icon: "container", label: "Equipamento", hint: "vaso, internos e volume", views: [["equipment", "Configurador"]] },
  { id: "process", icon: "flask-conical", label: "Processo", hint: "meio, regime e operação", views: [["medium", "Meio e operação"]] },
  { id: "simulation", icon: "cpu", label: "Simulação", hint: "analítica e CFD", views: [["analytic", "Calculadora analítica"], ["cfd", "Motor CFD"], ["cfdviz", "Visualização CFD"]] },
  { id: "analysis", icon: "chart-line", label: "Análise", hint: "predição, dados e rastreio", views: [["predict", "Predição e otimização"], ["experimental", "Experimental"], ["trace", "Rastreabilidade"]] },
  { id: "twin", icon: "activity", label: "Gêmeo digital", hint: "trajetória do cultivo", views: [["twin", "Processo dinâmico"]] }];
const areaOf = v => AREAS.find(a => a.views.some(x => x[0] === v));
function renderRail() {
  $("#rail").innerHTML = `<div class="brand"><b>Biostat Hydrodynamic<br>Intelligence Platform</b><span>Hidrodinâmica, predição e gêmeo digital</span></div><nav class="nav" aria-label="Áreas">` +
    AREAS.map(a => `<a href="#${a.views[0][0]}" data-area="${a.id}" data-first="${a.views[0][0]}" class="${areaOf(S.view)?.id === a.id ? "on" : ""}" ${areaOf(S.view)?.id === a.id ? 'aria-current="page"' : ""}>${Icons(a.icon, 20)}<b>${a.label}</b><small>${a.hint}</small></a>`).join("") +
    `</nav><div class="railfoot">OpenFOAM ${esc(S.meta.environment.openfoam)}<br>commit ${esc(S.meta.environment.git)}</div>`;
  $$("#rail a").forEach(a => a.onclick = ev => { ev.preventDefault(); const ar = AREAS.find(x => x.id === a.dataset.area); go(areaOf(S.view)?.id === ar.id ? S.view : S.lastView?.[ar.id] || ar.views[0][0]); });
  const a = areaOf(S.view);
  $("#subnav").innerHTML = a.views.length > 1 ? a.views.map(([v, t]) => `<a href="#${v}" data-view="${v}" class="${S.view === v ? "on" : ""}" ${S.view === v ? 'aria-current="page"' : ""}>${t}</a>`).join("") : "";
  $("#subnav").hidden = a.views.length < 2; $$("#subnav a").forEach(x => x.onclick = ev => { ev.preventDefault(); go(x.dataset.view); });
}
function go(v) {
  if (S.v3d && v !== "equipment") { S.v3d.destroy(); S.v3d = null; }
  S.view = v; (S.lastView ||= {})[areaOf(v).id] = v; renderRail(); renderTop(); VIEWS[v](); $("#main").scrollTop = 0; try { history.replaceState(null, "", "#" + v); } catch (e) {}
}

/* ------------------------------------------------------------------ cabeçalho */
async function renderTop() {
  let t = S.thermo;
  try { t = S.thermo = await api("/api/thermo", S.p); } catch (e) { t = null; }
  const g = await api("/api/geometry", S.p).catch(() => null);
  const ar = areaOf(S.view), vt = ar.views.find(x => x[0] === S.view)[1], eq = S.eqName ? `<span class="eq">${esc(S.eqName)}</span>` : "";
  const cs = [`${fmt(S.p.RPM, 4)} rpm`, g ? `V ${fmt(g.report.V_working_L, 3)} L` : "", t ? `${fmt(t.rho, 4)} kg/m³ · ${fmt(t.mu_cP, 3)} cP` : "",
    `${S.p.physics_mode === "two_phase" ? "bifásico" : "monofásico"} · ${S.p.operation_mode === "fed_batch" ? "fed-batch" : "batch"}`].filter(Boolean);
  $("#top").innerHTML = `<h1>${esc(ar.views.length > 1 ? `${ar.label} · ${vt}` : ar.label)}</h1>${eq}<div class="chips">${cs.map(c => `<span class="chip">${c}</span>`).join("")}${S.job && S.job.state === "running" ? `<span class="chip run">CFD ${(S.job.progress * 100).toFixed(0)} %</span>` : ""}</div>` +
    `<button class="iconbtn" id="themebtn" type="button"></button>`;
  $("#themebtn").onclick = () => applyTheme(theme() === "dark" ? "light" : "dark"); applyTheme(theme());
}

/* procedência das figuras: preenchida a partir do estado atual; cada gráfico acrescenta o que é específico (o.prov) */
const hash = s => { let h = 2166136261; for (const c of s) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return (h >>> 0).toString(16).padStart(8, "0"); };
const PROV = {
  predict: ["analytic.py — correlações (nível " + "{L}" + ")", "varredura unidimensional da calculadora analítica", "Np (Rushton), Michel–Miller, Van't Riet, Grenville–Nienow", "correlações fora da faixa são sinalizadas; sem validação experimental da planta", "válido nas faixas de cada correlação; kLa de Van't Riet é extrapolado em caldo celular denso"],
  twin: ["trajectory.py + feeding.py", "estados sucessivos → propriedades → hidrodinâmica analítica; balanço de massa (RK4) quando ativado", "feeding.py, bioprocess.py (Benson–Krause), analytic.py", "balanço de massa verificado por testes; OTR/OUR é indicativo", "biomassa não é prevista; qO₂ é hipótese; balanço de O₂ global, sem gradientes locais"],
  cfd: ["OpenFOAM v1912 — simpleFoam, k-ε realizável, MRF", "pós-processamento por integração nas superfícies dos impelidores", "execução registrada (aba Rastreabilidade)", "ver qualidade em quatro dimensões; sem validação experimental salvo dado cadastrado", "campo estacionário (MRF); P é dissipada no fluido, não a potência do motor"]};
Charts.provenance = o => {
  const k = S.view === "twin" ? "twin" : S.view === "cfd" || S.view === "cfdviz" ? "cfd" : "predict", [m, me, so, va, li] = PROV[k], fixed = (S.p.RPM, ["RPM", "vvm", "T_C", "HL"].map(x => `${x} = ${fmt(S.p[x] * (x === "HL" ? 1e3 : 1), 4)}`).join(" · "));
  return { "Modelo": m.replace("{L}", S.level), "Versão": `plataforma ${S.meta.environment.git}${k === "cfd" ? " · OpenFOAM " + S.meta.environment.openfoam : ""}`, "Execução": k === "cfd" && S.lastResults?.results?.inputs_hash ? `hash ${S.lastResults.results.inputs_hash}` : "cálculo instantâneo (sem execução registrada)",
    "Gerado em": new Date().toISOString().replace("T", " ").slice(0, 19) + " UTC", "Entradas": `${fixed} · hash do cliente ${hash(JSON.stringify(S.p))}`, "Unidades": `${o.xLabel || "x"}; ${o.yLabel || "y"}`, "Método": me, "Fonte": so, "Validação": S.useCalib ? "calibrado com dados experimentais cadastrados (nível 3)" : va, "Limitações": li };
};

const onParams = debounce(async (key, rerender) => {
  save(); renderTop();
  if (S.view === "equipment") await updateEquipment(rerender);
  if (S.view === "medium") updateMedium(rerender);
  if (S.view === "analytic") updateAnalytic();
  if (S.view === "cfd" && rerender) VIEWS.cfd();
}, 220);

/* ------------------------------------------------------------------ Equipamento · configurador 3D */
const DIMS = [
  ["Vaso", [["Dt", "Diâmetro interno Dt", 1e3, "mm"], ["H_vessel_mm", "Altura interna do vaso", 1, "mm"], ["HL", "Altura de líquido HL", 1e3, "mm"]]],
  ["Impelidores", [["Di", "Diâmetro Di", 1e3, "mm"], ["C1", "Cota do impelidor 1 (C1)", 1e3, "mm"], ["C2", "Cota do impelidor 2 (C2)", 1e3, "mm"],
                   ["blade_length_mm", "Comprimento radial da pá", 1, "mm"], ["blade_height_mm", "Altura (corda) da pá", 1, "mm"], ["blade_thickness_mm", "Espessura da pá", 1, "mm"],
                   ["disc_diameter_mm", "Diâmetro do disco (Rushton)", 1, "mm"], ["disc_thickness_mm", "Espessura do disco", 1, "mm"], ["shaft_diameter_mm", "Diâmetro do eixo", 1, "mm"]]],
  ["Chicanas", [["baffle_width_mm", "Largura radial", 1, "mm"], ["baffle_thickness_mm", "Espessura", 1, "mm"]]],
  ["Aspersor (anel)", [["sparger_diameter_mm", "Diâmetro médio do anel", 1, "mm"], ["sparger_height_mm", "Cota do topo (patch de entrada)", 1, "mm"]]]];
const PART_LABEL = { vessel: "Vaso", liquid: "Líquido", impeller: "Impelidor", shaft: "Eixo", baffles: "Chicanas", sparger: "Aspersor", feed: "Entrada de alimentação" };
const PART_ICON = { vessel: "container", liquid: "droplets", impeller: "rotate-ccw", shaft: "sliders-horizontal", baffles: "layers", sparger: "activity", feed: "flask-conical" };
/* código de validação → componente afetado (a interface só repete o que a validação do servidor diz) */
const CODE_PART = { HL_GT_VESSEL: "vessel", FILL_HIGH: "vessel", IMPELLER_EMERGED: "impeller", MRF_OUT_OF_LIQUID: "impeller", MRF_BELOW_BOTTOM: "impeller", IMPELLER_SPACING: "impeller", DISC_GT_DI: "impeller", DI_GE_DT: "impeller", DI_RATIO: "impeller",
  SHAFT_GE_DI: "shaft", SPARGER_OUT_OF_LIQUID: "sparger", BAFFLE_GE_RADIUS: "baffles", BAFFLE_HITS_IMPELLER: "baffles", FED_VOLUMES: "liquid" };
const ctxFields = {
  vessel: () => `${field("Dt", "Diâmetro interno Dt", { unit: "mm", scale: 1e3, step: 1, min: 20, max: 1000, status: true })}${field("H_vessel_mm", "Altura interna", { unit: "mm", step: 1, min: 10, status: true })}`,
  impeller: () => `${select("impeller_type", "Tipo", [["rushton", "Rushton"], ["pitched_blade", "Pás inclinadas 45°"]])}${select("n_impellers", "Impelidores", [[1, "1"], [2, "2"]], { type: "int" })}${select("n_blades", "Pás por impelidor", [3, 4, 6, 8].map(v => [v, v]), { type: "int" })}
    ${field("Di", "Diâmetro Di", { unit: "mm", scale: 1e3, step: 1, status: true })}${field("C1", "Cota do impelidor 1", { unit: "mm", scale: 1e3, step: 1, status: true })}${field("C2", "Cota do impelidor 2", { unit: "mm", scale: 1e3, step: 1, disabled: S.p.n_impellers == 1, status: true })}
    ${field("blade_length_mm", "Comprimento da pá", { unit: "mm", step: .5 })}${field("blade_height_mm", "Altura da pá", { unit: "mm", step: .5 })}${field("blade_thickness_mm", "Espessura da pá", { unit: "mm", step: .1 })}
    ${field("disc_diameter_mm", "Diâmetro do disco", { unit: "mm", step: .5, disabled: S.p.impeller_type !== "rushton" })}${field("disc_thickness_mm", "Espessura do disco", { unit: "mm", step: .1, disabled: S.p.impeller_type !== "rushton" })}`,
  shaft: () => field("shaft_diameter_mm", "Diâmetro do eixo", { unit: "mm", step: .5, status: true }),
  baffles: () => `${select("n_baffles", "Chicanas", [[0, "0 (sem)"], [3, "3"], [4, "4"]], { type: "int" })}${field("baffle_width_mm", "Largura radial", { unit: "mm", step: .5, disabled: S.p.n_baffles == 0 })}${field("baffle_thickness_mm", "Espessura", { unit: "mm", step: .1, disabled: S.p.n_baffles == 0 })}`,
  sparger: () => `${select("physics_mode", "Modo físico", [["single_phase", "Monofásico (aspersor inativo)"], ["two_phase", "Bifásico (aspersor ativo)"]])}${field("sparger_diameter_mm", "Diâmetro médio do anel", { unit: "mm", step: .5, status: true })}${field("sparger_height_mm", "Cota do topo", { unit: "mm", step: .5, status: true })}${field("vvm", "Aeração", { unit: "vvm", step: .05, min: 0 })}`,
  feed: () => `${select("feed_point", "Ponto de alimentação", [["top_surface", "Superfície (topo)"], ["impeller_discharge", "Descarga do impelidor"]])}${field("F_feed_mLh", "Vazão F", { unit: "mL/h", step: 1, min: 0, disabled: S.p.operation_mode !== "fed_batch" })}`,
  liquid: () => "" };
const PART_NOTE = {
  vessel: "As alturas e volumes abaixo são calculados a partir desta geometria.", impeller: "A rotação visual é proporcional à agitação, mas não representa a velocidade angular real.",
  shaft: "O eixo desloca volume de líquido; o volume de trabalho já desconta esse efeito.", baffles: "Chicanas deslocam volume e interferem no impelidor se forem largas demais.",
  sparger: "O aspersor só entra no cálculo no modo bifásico. Bolhas ilustrativas aparecem quando a aeração é maior que zero.", feed: "A posição define onde o CFD injeta a alimentação; o tubo é uma representação esquemática.", liquid: "O nível é a altura de líquido calculada pela API a partir do volume de trabalho." };
const pill = c => `<span class="tag ${c}">${c}</span>`;

VIEWS = {};
VIEWS.equipment = async () => {
  const fed = S.p.operation_mode === "fed_batch", eqs = await api("/api/equipment").catch(() => []);
  const rows = DIMS.map(([g, ks]) => `<tr class="grp"><td colspan="4">${g}</td></tr>` + ks.map(([k, l, sc, u]) => {
    const dis = (k === "HL" && fed) || (k === "C2" && S.p.n_impellers == 1) || ((k === "disc_diameter_mm" || k === "disc_thickness_mm") && S.p.impeller_type !== "rushton");
    const st = (S.p.geom_status || {})[k] || S.meta.geom_status[k];
    return `<tr><td>${l}${k === "HL" && fed ? ' <span class="conf">(derivada de V0/Vf)</span>' : ""}</td><td><input type="number" data-k="${k}" data-sc="${sc}" value="${+(S.p[k] * sc).toPrecision(7)}" step="any" ${dis ? "disabled" : ""} style="width:110px"></td><td class="u">${u}</td>
      <td><select class="status-sel" data-status="${k}" aria-label="procedência de ${l}">${["informada", "estimada", "assumida"].map(x => `<option ${st === x ? "selected" : ""}>${x}</option>`).join("")}</select></td></tr>`;
  }).join("")).join("");
  const partBtn = n => `<button type="button" data-part="${n}" aria-pressed="${S.sel === n}">${Icons(PART_ICON[n], 16)}${PART_LABEL[n]}</button>`;
  $("#main").innerHTML = `<div class="page"><h2>Biorreator de bancada</h2><p class="lede">Selecione um componente no modelo ou na lista para editar seus parâmetros. O nível de líquido segue o volume de trabalho calculado pela geometria; tudo o que aparece vem da mesma configuração usada nos cálculos.</p>
  <div class="eq"><div>
    <div class="viewer" id="viewer">
      <div class="gl" id="gl" tabindex="0" role="application" aria-label="Modelo tridimensional do biorreator. Setas giram a vista; use a lista de componentes para selecionar."></div>
      <div class="ov tl"><span class="badge-sci" id="vizbadge">${Icons("info", 14)}Pré-visualização ilustrativa. O movimento do fluido não é CFD</span></div>
      <div class="ov tr">${fed ? `<div class="seg" data-seg="fedbatch_state" role="group" aria-label="Estado exibido">${[["t0", "Início (V0)"], ["tf", "Fim (Vf)"]].map(([v, t]) => `<button data-v="${v}" class="${S.p.fedbatch_state === v ? "on" : ""}">${t}</button>`).join("")}</div>` : ""}
        <button class="iconbtn hud" id="vz-left" type="button" aria-label="Girar vista para a esquerda" title="Girar para a esquerda"><span style="display:inline-grid;transform:scaleX(-1)">${Icons("chevron-right", 20)}</span></button>
        <button class="iconbtn hud" id="vz-right" type="button" aria-label="Girar vista para a direita" title="Girar para a direita">${Icons("chevron-right", 20)}</button>
        <button class="iconbtn hud" id="vz-reset" type="button" aria-label="Reiniciar câmera" title="Reiniciar câmera">${Icons("rotate-ccw", 20)}</button>
        <button class="iconbtn hud" id="vz-circ" type="button" aria-pressed="true" aria-label="Circulação ilustrativa" title="Circulação ilustrativa (ligar ou desligar)">${Icons("droplets", 20)}</button></div>
      <div class="ov bl"><div class="parts" role="group" aria-label="Componentes">${Object.keys(PART_LABEL).map(partBtn).join("")}</div>
        <div class="hud controls">
          <div class="ctl"><label for="c-vol"><span id="c-vol-l">${fed ? (S.p.fedbatch_state === "tf" ? "Volume final Vf" : "Volume inicial V0") : "Volume de trabalho"}</span><span class="mono">L</span></label>
            <div class="pair"><input type="range" id="c-vol" min="0.1" max="2.4" step="0.01" aria-label="Volume em litros"><input type="number" id="c-voln" step="0.01" min="0.05" aria-label="Volume em litros (valor)"></div>
            <div class="volbar" aria-hidden="true"><i id="vb-work"></i></div><div class="sub" id="c-volsub">–</div></div>
          <div class="ctl"><label for="c-rpm"><span>Agitação</span><span class="mono">rpm</span></label><div class="pair"><input type="range" id="c-rpm" min="0" max="1500" step="10" aria-label="Agitação em rpm"><input type="number" id="c-rpmn" data-k="RPM" step="10" min="1" aria-label="Agitação em rpm (valor)"></div><div class="sub" id="c-rpmsub">–</div></div>
          <div class="ctl"><label for="c-vvm"><span>Aeração</span><span class="mono">vvm</span></label><div class="pair"><input type="range" id="c-vvm" min="0" max="2" step="0.05" aria-label="Aeração em vvm"><input type="number" id="c-vvmn" data-k="vvm" step="0.05" min="0" aria-label="Aeração em vvm (valor)"></div><div class="sub" id="c-vvmsub">–</div></div>
        </div></div>
    </div>
    <p class="note">Arraste para girar a vista, role para aproximar. Sensores não são modelados nesta versão (sem dados de engenharia para representá-los).</p>
  </div>
  <aside class="side">
    <section class="panel ctx" id="ctx" aria-live="polite"></section>
    <section class="panel"><header><h3>Volumes</h3><span class="meta">calculados pela geometria</span></header><div class="body flush" id="vols"></div></section>
    <div id="geomerr"></div>
  </aside></div>
  <details class="adv"><summary>${Icons("chevron-right", 16)}Todas as dimensões, procedência e biblioteca</summary>
    <div class="cols c-side" style="margin-top:12px"><div>
      ${panel("Biblioteca", `<div class="row"><select id="eqsel" style="flex:1" aria-label="Configuração salva">${eqs.map(e => `<option ${e.name === S.eqName ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select><button class="btn" id="eqload" type="button">Carregar</button></div>
        <div class="row" style="margin-top:8px"><input type="text" id="eqname" placeholder="nome da configuração…" style="flex:1;font-family:var(--sans)"><button class="btn" id="eqsave" type="button">Salvar</button><button class="btn" id="eqdel" type="button">Excluir</button></div>`)}
      ${panel("Esquema 2D", `<div class="row" style="align-items:flex-start;flex-wrap:nowrap"><div id="elev" style="flex:1;min-width:0"></div><div id="plan" style="width:150px;flex:none"></div></div><p class="note">Tracejado: nível final do fed-batch. Anel do aspersor sólido apenas no modo bifásico.</p>`)}
    </div><div>${panelFlush("Dimensões e procedência", `<table class="t"><tbody>${rows}</tbody></table>`, "informada · estimada · assumida")}</div></div></details></div>`;
  $("#eqload").onclick = () => { const e = eqs.find(x => x.name === $("#eqsel").value); S.p = { ...S.meta.defaults, ...e.params }; S.eqName = e.name; save(); go("equipment"); };
  $("#eqsave").onclick = async () => { const n = $("#eqname").value.trim(); if (!n) return; await api("/api/equipment", { name: n, params: S.p, description: "" }); S.eqName = n; go("equipment"); };
  $("#eqdel").onclick = async () => { if (!confirm("Excluir a configuração selecionada?")) return; await api("/api/equipment?name=" + encodeURIComponent($("#eqsel").value), null, "DELETE"); go("equipment"); };
  wireViewer(); await mountViewer(); renderCtx(); updateEquipment();
};

/* componentes: lista (teclado), seleção e painel contextual */
function selectPart(p, fromViewer) {
  S.sel = p; $$(".parts button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.part === p)));
  if (S.v3d && !fromViewer) S.v3d.select(p); renderCtx();
}
function renderCtx() {
  const c = $("#ctx"); if (!c) return; const p = S.sel;
  if (!p) { c.innerHTML = `<header><h3>Componente</h3></header><div class="body"><p class="empty-ctx">Selecione um componente no modelo 3D ou na lista para ver e editar seus parâmetros.</p></div>`; return; }
  c.innerHTML = `<header><h3>${Icons(PART_ICON[p], 18)}${PART_LABEL[p]}</h3><button class="iconbtn" id="ctxx" type="button" aria-label="Limpar seleção">${Icons("x", 18)}</button></header>
    <div class="body">${p === "liquid" ? `<div id="liqinfo"></div>` : `<div class="form">${ctxFields[p]()}</div>`}<div id="ctxissues"></div><p class="note">${PART_NOTE[p]}</p></div>`;
  $("#ctxx").onclick = () => selectPart(null); paintIssues(); if (p === "liquid") paintLiquid();
}
function paintLiquid() {
  const t = S.thermo, r = S.geom?.report, el = $("#liqinfo"); if (!el) return;
  el.innerHTML = `<table class="t"><tbody>${r ? `<tr><td>Volume de trabalho</td><td class="n">${fmt(r.V_working_L, 4)}</td><td class="u">L</td></tr><tr><td>Altura de líquido</td><td class="n">${fmt(r.HL_mm, 4)}</td><td class="u">mm</td></tr>` : ""}
    ${t ? `<tr><td>Densidade</td><td class="n">${fmt(t.rho, 4)}</td><td class="u">kg/m³</td></tr><tr><td>Viscosidade</td><td class="n">${fmt(t.mu_cP, 3)}</td><td class="u">cP</td></tr>` : ""}</tbody></table><p class="note"><a href="#medium" data-go="medium">Editar meio e operação</a></p>`;
  $$("[data-go]", el).forEach(a => a.onclick = ev => { ev.preventDefault(); go(a.dataset.go); });
}
function partStatus() {
  const st = {}; (S.geom?.blocking || []).forEach(m => { const p = CODE_PART[m.code]; if (p) st[p] = "invalid"; }); return st;
}
function paintIssues() {
  const g = S.geom, box = $("#ctxissues"); if (!box || !g) return;
  const mine = [...g.blocking, ...g.warnings].filter(m => CODE_PART[m.code] === S.sel);
  box.innerHTML = mine.map(m => `<div class="issue ${m.severity === "BLOCKING" ? "fail" : "warn"}">${Icons("triangle-alert", 16)}<span><b>${m.severity === "BLOCKING" ? "Bloqueante" : "Aviso"}.</b> ${esc(m.message)}</span></div>`).join("");
}
function paintParts() {
  const st = partStatus(); $$(".parts button").forEach(b => { const bad = st[b.dataset.part] === "invalid"; if (bad) b.dataset.state = "invalid"; else delete b.dataset.state;
    b.querySelector(".mark")?.remove(); if (bad) b.insertAdjacentHTML("beforeend", `<span class="mark" aria-label="inválido"> inválido</span>`); });
}

async function mountViewer() {
  const host = $("#gl"); if (!host) return;
  try { const mod = await import("./bioreactor3d.js"); S.v3d = await mod.mount(host, { onSelect: (p, user) => { if (user || p !== S.sel) selectPart(p, true); } }); }
  catch (e) { console.warn("3D indisponível:", e.message); S.v3d = null; }
  if (S.v3d) { S.v3d.setTheme(theme()); S.v3d.select(S.sel); }
  else { const sk = Charts.schematic({ ...S.p }); host.removeAttribute("role"); host.innerHTML = `<div class="fallback2d"><div id="elev2">${sk.elevation}</div><div>${sk.plan}</div></div>`; $("#vizbadge").innerHTML = `${Icons("info", 14)}WebGL indisponível: esquema 2D no lugar do modelo 3D`; }
}
function wireViewer() {
  $$(".parts button").forEach(b => b.onclick = () => selectPart(S.sel === b.dataset.part ? null : b.dataset.part));
  $("#vz-reset").onclick = () => S.v3d?.resetCamera(); $("#vz-left").onclick = () => S.v3d?.orbit(-.35); $("#vz-right").onclick = () => S.v3d?.orbit(.35);
  $("#vz-circ").onclick = e => { const on = e.currentTarget.getAttribute("aria-pressed") !== "true"; e.currentTarget.setAttribute("aria-pressed", String(on)); e.currentTarget.style.color = on ? "" : "var(--fg-2)"; S.v3d?.setOptions({ circulation: on }); };
  $("#gl").addEventListener("keydown", e => { if (e.key === "ArrowLeft") { S.v3d?.orbit(-.2); e.preventDefault(); } else if (e.key === "ArrowRight") { S.v3d?.orbit(.2); e.preventDefault(); } else if (e.key === "Escape") selectPart(null); });
  const fed = S.p.operation_mode === "fed_batch", vk = () => S.p.fedbatch_state === "tf" ? "Vf_L" : "V0_L";
  const setVol = debounce(async v => {
    if (!(v > 0)) return;
    if (fed) { S.p[vk()] = v; save(); updateEquipment(); renderTop(); return; }
    try { const r = await api("/api/volume", { params: S.p, V_working_L: v }); S.p.HL = r.HL; save(); updateEquipment(); renderTop(); }
    catch (e) { $("#geomerr").innerHTML = `<div class="issue fail">${Icons("triangle-alert", 16)}<span><b>Volume rejeitado.</b> ${esc(e.message)}</span></div>`; }
  }, 120);
  const pair = (rng, num, k, sc = 1) => { const apply = v => { if (isNaN(v)) return; S.p[k] = v / sc; syncInputs(k, S.p[k]); if (k === "RPM" || k === "vvm") { onParams(k); paintState(); } };
    $(rng).addEventListener("input", e => { $(num).value = e.target.value; apply(parseFloat(e.target.value)); });
    $(num).addEventListener("input", e => { const v = parseFloat(e.target.value); if (!isNaN(v)) $(rng).value = v; }); };
  pair("#c-rpm", "#c-rpmn", "RPM"); pair("#c-vvm", "#c-vvmn", "vvm");
  $("#c-vol").addEventListener("input", e => { $("#c-voln").value = e.target.value; setVol(parseFloat(e.target.value)); });
  $("#c-voln").addEventListener("input", e => { const v = parseFloat(e.target.value); if (v > 0) { $("#c-vol").value = Math.min(v, +$("#c-vol").max); setVol(v); } });
}
function paintState() {
  if (S.v3d && S.geom) S.v3d.setState({ p: S.p, HL: S.geom.report.HL_mm * 1e-3, rpm: S.p.RPM, vvm: S.p.vvm, status: partStatus() });
  const rs = $("#c-rpmsub"), vs = $("#c-vvmsub"); if (rs && S.thermo) rs.textContent = `Re = ${fmt(S.thermo.Re, 4)} · ponta ${fmt(S.thermo.v_tip, 3)} m/s`;
  if (vs) vs.textContent = S.p.physics_mode === "two_phase" ? "aspersor ativo (bifásico)" : S.p.vvm > 0 ? "bolhas ilustrativas; no CFD o aspersor só atua no modo bifásico" : "sem aeração";
}
/** estado efetivamente simulado (fed-batch: HL do estágio selecionado) para o croqui */
function effective() { return { ...S.p }; }
async function updateEquipment(rerender) {
  let g;
  try { g = S.geom = await api("/api/geometry", S.p); } catch (e) { S.geom = null; if ($("#geomerr")) $("#geomerr").innerHTML = `<div class="issue fail">${Icons("triangle-alert", 16)}<span><b>Entrada inválida (rejeitada pela API).</b> ${esc(e.message)}</span></div>`; if ($("#vols")) $("#vols").innerHTML = ""; return; }
  if (!$("#vols")) return;
  S.thermo = await api("/api/thermo", S.p).catch(() => S.thermo);
  if (!$("#vols")) return;                                   // navegou para outra vista durante a requisição
  const r = g.report, fed = S.p.operation_mode === "fed_batch", cap = r.V_vessel_L, head = r.V_vessel_L - r.V_liquid_geom_L;
  const rng = $("#c-vol"), num = $("#c-voln"); if (rng) { rng.max = (Math.ceil(cap * 20) / 20).toFixed(2); const vv = fed ? (S.p.fedbatch_state === "tf" ? S.p.Vf_L : S.p.V0_L) : r.V_working_L;
    if (document.activeElement !== num) num.value = +(+vv).toPrecision(5); if (document.activeElement !== rng) rng.value = vv; $("#vb-work").style.width = Math.min(100, 100 * r.V_working_L / cap) + "%";
    $("#c-volsub").textContent = `trabalho ${fmt(r.V_working_L, 4)} L · capacidade ${fmt(cap, 4)} L · headspace ${fmt(Math.max(head, 0), 3)} L`; }
  const rp = $("#c-rpm"), vp = $("#c-vvm"); if (rp && document.activeElement !== rp) { rp.value = S.p.RPM; $("#c-rpmn").value = S.p.RPM; } if (vp && document.activeElement !== vp) { vp.value = S.p.vvm; $("#c-vvmn").value = S.p.vvm; }
  const row = (l, v, u, n = "") => `<tr><td>${l}${n ? `<small>${n}</small>` : ""}</td><td class="n">${v}</td><td class="u">${u}</td></tr>`;
  $("#vols").innerHTML = `<table class="t"><tbody>${row("Altura interna do vaso", fmt(r.H_vessel_mm, 4), "mm")}${row("Altura de líquido (HL)", fmt(r.HL_mm, 4), "mm", `${fmt(r.fill_pct, 3)} % do vaso`)}
    ${row("Capacidade do vaso", fmt(cap, 4), "L", "geométrica")}${row("Volume deslocado pelos internos", fmt(r.V_internals_L * 1e3, 3), "mL", "eixo, discos, pás, chicanas")}${row("Headspace", fmt(Math.max(head, 0), 3), "L", "acima do líquido")}
    ${row("<b>Volume de trabalho</b>", "<b>" + fmt(r.V_working_L, 4) + "</b>", "L", "usado em P/V, θ e kLa")}</tbody></table>`;
  const sev = (m, cls, lab, ic) => `<div class="issue ${cls}">${Icons(ic, 16)}<span><b>${lab}${m.state ? ` · ${m.state}` : ""}.</b> ${esc(m.message)}</span></div>`;
  const sts = Object.entries(g.operational_states || {});
  $("#geomerr").innerHTML = `<section class="panel"><header><h3>Validação da geometria</h3><span class="meta">${g.valid ? "sem bloqueios" : g.blocking.length + " bloqueio(s)"}</span></header><div class="body">` +
    (g.valid && !g.warnings.length ? `<div class="issue info">${Icons("circle-check", 16)}<span>Geometria compatível com o modelo em todos os estados.</span></div>` : "") +
    g.blocking.map(m => sev(m, "fail", "Bloqueante", "triangle-alert")).join("") + g.warnings.map(m => sev(m, "warn", "Aviso", "triangle-alert")).join("") + g.info.map(m => sev(m, "info", "Nota", "info")).join("") +
    (sts.length > 1 ? `<table class="t" style="margin-top:8px"><thead><tr><th>Estado</th><th class="n">V [L]</th><th class="n">HL [mm]</th><th class="n">V trabalho [L]</th><th class="n">enchimento [%]</th></tr></thead><tbody>${sts.map(([k, v]) => `<tr><td>${k}</td><td class="n">${fmt(v.V_L, 4)}</td><td class="n">${fmt(v.HL_mm, 4)}</td><td class="n">${fmt(v.report.V_working_L, 4)}</td><td class="n">${fmt(v.report.fill_pct, 3)}</td></tr>`).join("")}</tbody></table>` : "") +
    (g.ratios ? `<p class="note">Razões: Di/Dt = ${fmt(g.ratios.Di_Dt, 3)} · HL/Dt = ${fmt(g.ratios.HL_Dt, 3)} · C1/Dt = ${fmt(g.ratios.C1_Dt, 3)}${S.p.n_impellers == 2 ? ` · S/Di = ${fmt(g.ratios.S_Di, 3)}` : ""}</p>` : "") + `</div></section>`;
  const sk = Charts.schematic(effective()); if ($("#elev")) { $("#elev").innerHTML = sk.elevation; $("#plan").innerHTML = sk.plan; }
  if (!S.v3d && $("#elev2")) { $("#elev2").innerHTML = sk.elevation; }
  paintParts(); paintIssues(); if (S.sel === "liquid") paintLiquid(); paintState();
  if (rerender) renderCtx();
}

/* ------------------------------------------------------------------ M0 · meio & operação */
VIEWS.medium = () => {
  const fed = S.p.operation_mode === "fed_batch", m = S.p.thermo_model, fields = S.meta.fields[m];
  const ui = k => { const [l, lo, hi, st] = S.meta.ui[k]; return field(k, l.replace(/\s*\[.*\]/, ""), { unit: (l.match(/\[(.*)\]/) || [])[1] || "", step: st, min: lo, max: hi }); };
  $("#main").innerHTML = `<div class="page"><h2>Meio e operação</h2><p class="lede">Propriedades dependentes do estado do cultivo. O modelo usado, sua origem e a viscosidade aparente aplicada ao escoamento ficam registrados nos resultados.</p>
  <div class="cols c2"><div>
    ${panel("Presets de cultivo · Komagataella phaffii", `<div class="row">${Object.keys(S.meta.presets).map((n, i) => `<button class="btn" data-preset="${esc(n)}">${esc(n.split(" (")[0])}</button>`).join("")}</div><p class="note">Cada preset ajusta regime, meio, composição e volumes. As propriedades físicas resultantes vêm do modelo termodinâmico — não de valores medidos.</p>`)}
    ${panel("Regime", `<div class="row sp">${seg("operation_mode", [["batch", "Batch"], ["fed_batch", "Fed-batch"]])}</div>
      ${fed ? `<hr class="rule"><div class="form">${field("V0_L", "Volume inicial V0", { unit: "L", step: .05, min: .3, max: 2.2 })}${field("Vf_L", "Volume final Vf", { unit: "L", step: .05, min: .3, max: 2.2 })}${field("F_feed_mLh", "Vazão de alimentação F", { unit: "mL/h", step: 1, min: .1 })}
      ${select("feed_point", "Ponto de alimentação", [["top_surface", "Superfície (topo)"], ["impeller_discharge", "Descarga do impelidor"]])}${field("methanol_wt_f", "Metanol no fim", { unit: "% m/m", step: .1 })}${field("biomass_gL_f", "Biomassa no fim", { unit: "g/L", step: 5 })}</div><div id="fbinfo" class="note"></div>` :
      `<p class="note">Batch: o volume segue a altura de líquido definida no equipamento.</p>`}`)}
    ${panel("Meio", `<div class="form one">${select("thermo_model", "Modelo termodinâmico", S.meta.models.map(x => [x, x.replace(/_/g, " ")]))}</div><div class="form" style="margin-top:12px">${fields.map(ui).join("")}</div>
      ${m === "manual" ? `<div class="form one" style="margin-top:12px">${select("prop_source", "Procedência dos valores informados", [["medida", "Medidos experimentalmente"], ["assumida", "Assumidos / literatura"]])}</div>` : ""}`)}
    ${panel("Reologia", `<div class="form one">${select("coalescence", "Regime de coalescência (kLa)", [["auto", "automático (proxy por sais)"], ["coalescente", "coalescente"], ["parcial", "parcialmente inibido (hipótese)"], ["nao_coalescente", "não coalescente"]])}${select("rheology", "Modelo", [["newtonian", "Newtoniano (μ do meio)"], ["power_law", "Lei da potência  μ = K γ̇ⁿ⁻¹"], ["herschel_bulkley", "Herschel–Bulkley  τ = τ₀ + K γ̇ⁿ"]])}</div>
      ${S.p.rheology !== "newtonian" ? `<div class="form" style="margin-top:12px">${field("K_Pa_sn", "K", { unit: "Pa·sⁿ", step: .005 })}${field("n_flow", "n", { unit: "–", step: .05, min: .05, max: 2 })}${S.p.rheology === "herschel_bulkley" ? field("tau0_Pa", "τ₀", { unit: "Pa", step: .1 }) : ""}</div>
      <p class="note">A viscosidade aparente é avaliada na taxa de Metzner–Otto γ̇ = k<sub>s</sub>·N e alimenta a calculadora analítica. O CFD usa o meio newtoniano equivalente.</p>` : ""}`)}
  </div><div>
    ${panel("Operação", `<div class="form">${field("RPM", "Agitação", { unit: "rpm", step: 50, min: 50 })}${field("vvm", "Aeração", { unit: "vvm", step: .1, min: 0 })}</div>`)}
    ${panelFlush("Propriedades usadas", `<div id="props"></div>`, "")}
  </div></div></div>`;
  $$("[data-preset]").forEach(b => b.onclick = () => { if (!confirm(`O preset "${b.dataset.preset.split(" (")[0]}" substitui regime, meio, composição e volumes atuais. Continuar?`)) return; Object.assign(S.p, S.meta.presets[b.dataset.preset]); if (S.p.operation_mode === "batch") S.p.HL = S.p.V0_L * 1e-3 / (Math.PI / 4 * S.p.Dt ** 2); save(); VIEWS.medium(); renderTop(); });
  updateMedium();
};
async function updateMedium(rerender) {
  if (rerender) { const y = $("#main").scrollTop; VIEWS.medium(); $("#main").scrollTop = y; return; }
  const t = await api("/api/thermo", S.p).catch(e => ({ error: e.message })); if (!$("#props")) return;
  if (t.error) { $("#props").innerHTML = `<div class="body"><div class="alert fail">${esc(t.error)}</div></div>`; return; }
  const r = (l, v, u, tg = "") => `<tr><td>${l}</td><td class="n">${v}</td><td class="u">${u}</td><td>${tg}</td></tr>`;
  const src = S.p.thermo_model === "manual" ? (S.p.prop_source === "medida" ? "medida" : "assumida") : "modelo", tg = { modelo: tagHTML("modelo"), medida: '<span class="tag analitico">medida</span>', assumida: '<span class="tag correlacao">assumida</span>' }[src];
  $("#props").innerHTML = `<table class="t"><tbody>${r("Densidade ρ", fmt(t.rho, 5), "kg/m³", tg)}${r("Viscosidade μ", fmt(t.mu_cP, 4), "cP", tg)}${r("Viscosidade cinemática ν", t.nu.toExponential(3), "m²/s", tg)}${r("Tensão superficial σ", fmt(t.sigma * 1e3, 4), "mN/m", tg)}
    ${S.p.rheology !== "newtonian" ? r("μ aparente (Metzner–Otto)", fmt(t.mu_app_cP, 4), "cP", tagHTML("correlacao")) : ""}${r("Re do impelidor", fmt(t.Re, 5), "–", tagHTML("analitico"))}${r("Velocidade de ponta", fmt(t.v_tip, 4), "m/s", tagHTML("analitico"))}</tbody></table>
    <div class="body"><p class="note" style="margin-top:0">${esc(t.summary)}</p></div>`;
  if ($("#fbinfo")) { const A = Math.PI / 4 * S.p.Dt ** 2; $("#fbinfo").innerHTML = `HL0 = ${fmt(S.p.V0_L / A, 4)} mm → HLf = ${fmt(S.p.Vf_L / A, 4)} mm · duração da alimentação ≈ ${fmt((S.p.Vf_L - S.p.V0_L) * 1e3 / S.p.F_feed_mLh, 3)} h`; }
}

/* ------------------------------------------------------------------ M1 · analítico */
const GROUPS = [["Regime", ["Re", "v_tip", "V_work", "mu_app"]], ["Potência e torque", ["Np1", "P1", "P_tot", "torque_1", "P_V", "eps_mean"]], ["Mistura e circulação", ["theta95", "Nq", "t_circ"]],
                ["Turbulência", ["gamma_dot", "eta_K_um"]], ["Gás-líquido", ["vs", "Pg_P0", "kLa", "holdup", "d32"]]];
VIEWS.analytic = () => {
  $("#main").innerHTML = `<div class="page"><h2>Calculadora analítica</h2><p class="lede">Resposta instantânea, sem CFD. Cada valor informa o método, a referência e a faixa de validade; fora dela o resultado é sinalizado, não escondido.</p>
  <div class="row sp" style="margin-bottom:16px"><div class="seg" id="lvl">${[[1, "1 · Equações fundamentais"], [2, "2 · + Correlações empíricas"], [3, "3 · Calibrado"]].map(([v, t]) => `<button data-l="${v}" class="${S.level === v ? "on" : ""}">${t}</button>`).join("")}</div>
  <span class="note" id="calnote" style="margin:0"></span></div><div id="awarn"></div><div id="atab"></div></div>`;
  $$("#lvl button").forEach(b => b.onclick = () => { S.level = +b.dataset.l; VIEWS.analytic(); });
  updateAnalytic();
};
async function updateAnalytic() {
  if (!$("#atab")) return;
  if (S.level === 3 && !S.calib) { $("#calnote").textContent = "Nível 3 requer calibração: cadastre dados no módulo M4 e aplique."; }
  else $("#calnote").textContent = S.level === 3 ? "Fatores: " + Object.entries(S.calib).map(([k, v]) => `${k} ×${fmt(v, 3)}`).join(" · ") : "";
  let r; try { r = await api("/api/analytic", { params: S.p, level: S.level, calib: S.level === 3 ? S.calib : null }); } catch (e) { $("#atab").innerHTML = `<div class="alert fail">${esc(e.message)}</div>`; return; }
  const by = Object.fromEntries(r.items.map(i => [i.key, i]));
  $("#awarn").innerHTML = r.warnings.length ? `<div class="alert"><b>Fora da faixa de validade ou de baixa confiança:</b><ul class="plain" style="margin-top:4px">${r.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div>` : "";
  const rows = GROUPS.map(([g, ks]) => { const its = ks.map(k => by[k]).filter(Boolean); return its.length ? `<tr class="grp"><td colspan="6">${g}</td></tr>` + its.map(i =>
    `<tr class="click" data-key="${i.key}"><td>${dot(i.in_domain ? "ok" : "warn")}${esc(i.label)}</td><td class="n">${fmt(i.value, 4)}</td><td class="u">${esc(i.unit)}</td><td>${tagHTML(i.origin)}</td><td>${conf(i.confidence)}</td><td class="conf">${esc(i.ref)}</td></tr>`).join("") : ""; }).join("");
  $("#atab").innerHTML = panelFlush("Resultados", `<table class="t"><thead><tr><th>Grandeza</th><th class="n">Valor</th><th></th><th>Origem</th><th>Confiança</th><th>Fundamento</th></tr></thead><tbody>${rows}</tbody></table><div id="adr"></div>`, `nível ${S.level}`);
  $$("#atab tr.click").forEach(tr => tr.onclick = () => { const i = by[tr.dataset.key]; $$("#atab tr").forEach(x => x.classList.remove("sel")); tr.classList.add("sel");
    $("#adr").innerHTML = `<div class="drawer"><dl><dt>Método</dt><dd>${esc(i.method)}</dd><dt>Referência</dt><dd>${esc(i.ref)}</dd><dt>Faixa de validade</dt><dd>${esc(i.domain || "—")} ${i.in_domain ? "" : "<b style='color:var(--warn)'>(fora)</b>"}</dd>${i.note ? `<dt>Observação</dt><dd>${esc(i.note)}</dd>` : ""}</dl></div>`; });
}

/* ------------------------------------------------------------------ M2 · CFD */
VIEWS.cfd = async () => {
  const two = S.p.physics_mode === "two_phase", fed = S.p.operation_mode === "fed_batch";
  const rpms = S.sweepRpm ||= [...S.meta.sweep_rpm];
  $("#main").innerHTML = `<div class="page"><h2>Motor CFD</h2><p class="lede">OpenFOAM v1912 como motor independente da interface: a plataforma monta a geometria, a malha e os dicionários. Os resultados são classificados em <b>CFD direto</b>, <b>derivado do CFD</b> e <b>correlação</b>.</p>
  <div class="cols c-side"><div>
    ${panel("Modelo físico", `${seg("physics_mode", [["single_phase", "Monofásico · simpleFoam"], ["two_phase", "Euler-Euler · twoPhaseEulerFoam"]])}
      ${two ? `<div class="form" style="margin-top:12px">${select("drag_model", "Arrasto", [["SchillerNaumann", "Schiller–Naumann"], ["Tomiyama", "Tomiyama (corr., A = 24)"]])}${field("bubble_d_mm", "d32 das bolhas (0 = Hinze)", { unit: "mm", step: .1, min: 0 })}${field("endTime_2p", "Tempo físico simulado", { unit: "s", step: .1, min: .01 })}</div>
      <div class="alert" style="margin-top:12px"><b>Malha castellated.</b> O solver bifásico diverge em malhas ajustadas à superfície; d32 constante (sem balanço populacional); isotérmico; MRF nas duas fases. Tempos curtos não atingem regime.</div>` :
      `<p class="note">RANS k-ε realizável, MRF, SIMPLEC. Potência e torque por integração nas superfícies dos impelidores.</p>`}`)}
    ${panel("Malha e paralelismo", `<div class="form">${field("cells_Dt", "Células ao longo de Dt", { step: 2, min: 16, max: 48 })}${field("nproc", "Processos MPI", { step: 1, min: 1, max: 64 })}${field("endTime", "Iterações (simpleFoam)", { step: 100, min: 10 })}</div>
      <div class="check" style="margin-top:10px"><input type="checkbox" id="reuse" checked><label for="reuse">Reutilizar malha se a geometria não mudou</label></div>
      ${two ? "" : `<div class="check" style="margin-top:6px"><input type="checkbox" id="tracer"><label for="tracer">Calcular θ95 por traçador (CFD, minutos)</label></div>`}`)}
    ${panel("Execução", `<div class="row"><button class="btn primary" id="run">Executar simulação</button>${fed ? '<button class="btn" id="cmp">Comparar início × fim</button>' : ""}</div>
      <hr class="rule"><div class="note" style="margin:0 0 6px">Varredura de RPM (malha reutilizada)</div><div class="row">${[200, 400, 600, 800, 1000, 1200].map(v => `<label class="check"><input type="checkbox" class="rpmck" value="${v}" ${rpms.includes(v) ? "checked" : ""}>${v}</label>`).join("")}</div>
      <div class="row" style="margin-top:8px"><button class="btn" id="sweep">Executar varredura</button></div><div id="jobbox"></div>`)}
  </div><div id="cres"></div></div></div>`;
  $("#run").onclick = () => startJob("run"); $("#sweep").onclick = () => { S.sweepRpm = $$(".rpmck").filter(c => c.checked).map(c => +c.value); startJob("sweep"); }; if ($("#cmp")) $("#cmp").onclick = () => startJob("compare");
  if (S.job && S.job.state === "running") pollJob(); else showJob();
  loadResults();
};
async function startJob(kind) {
  try {
    const opts = { reuse: $("#reuse")?.checked ?? true, tracer: $("#tracer")?.checked ?? false, rpms: S.sweepRpm };
    S.job = await api("/api/jobs", { kind, params: S.p, options: opts }); pollJob();
  } catch (e) { $("#jobbox").innerHTML = `<div class="alert fail" style="margin-top:10px">${esc(e.message)}</div>`; }
}
function showJob() {
  const j = S.job, b = $("#jobbox"); if (!b || !j) return;
  b.innerHTML = j.state === "error" ? `<div class="alert fail" style="margin-top:10px"><b>Falha.</b> ${esc(j.error)}</div>` : `<div class="prog"><i style="width:${(j.progress * 100).toFixed(1)}%"></i></div><div class="row sp"><span class="num" style="font-size:12px">${esc(j.text)}</span><span class="conf">${fmt(j.elapsed || 0, 3)} s</span></div>${j.log && j.state === "running" ? `<pre class="log">${esc(j.log)}</pre>` : ""}`;
}
async function pollJob() {
  const j = S.job; if (!j) return;
  S.job = await api("/api/jobs/" + j.id); showJob(); renderTop();
  if (S.job.state === "running") setTimeout(pollJob, 1500); else if (S.view === "cfd") { S.tab = "kpi"; loadResults(); }
}
async function loadResults() {
  const r = await api("/api/results/latest", { params: S.p });
  S.lastResults = r; const box = $("#cres"); if (!box) return;
  if (!r.results) { box.innerHTML = panel("Resultados", `<div class="empty">Nenhuma simulação executada ainda. Configure e execute o caso à esquerda.</div>`); return; }
  const R = r.results, tabs = [["kpi", "Indicadores"], ["fields", "Campos"], ["fig", "Figuras"], ["conv", "Convergência"], ["mix", "Mistura"], ["qual", "Qualidade"]];
  box.innerHTML = (r.stale ? `<div class="alert"><b>Resultados de outra configuração.</b> Os parâmetros atuais diferem dos desta execução (hash ${esc(R.inputs_hash)} × ${esc(r.current_hash)}); os valores abaixo correspondem a: ${esc(R.fluid)} · ${fmt(R.RPM, 4)} rpm · V = ${fmt(R.V_mesh_L, 4)} L.</div>` : "") +
    `<div class="kpis">${kpi("Np", fmt(R.Np, 3), "", "", "derivado")}${kpi("P", fmt(R.P, 3), "W", "", "derivado")}${kpi("P/V", fmt(R.P_V, 4), "W/m³", `V = ${fmt(R.V_mesh_L, 4)} L`, "derivado")}${kpi("kLa", fmt(R.kLa_h, 3), "h⁻¹", R.kLa_regime, S.meta.kpi.kLa_h ? (R.physics_mode === "two_phase" ? "derivado" : "correlacao") : "")}${kpi("θ95", fmt(R.theta95_tracer ?? R.theta95, 3), "s", R.theta95_tracer ? "traçador CFD" : "correlação", R.theta95_tracer ? "derivado" : "correlacao")}</div>
    <div class="tabs" id="rtabs">${tabs.map(([k, t]) => `<button data-t="${k}" class="${S.tab === k ? "on" : ""}">${t}</button>`).join("")}</div><div id="rbody"></div>`;
  $$("#rtabs button").forEach(b => b.onclick = () => { S.tab = b.dataset.t; $$("#rtabs button").forEach(x => x.classList.toggle("on", x === b)); resTab(R, r); }); resTab(R, r);
}
const PCT = new Set(["frac_U_lt_5pct_vtip", "frac_U_lt_10pct_vtip", "frac_vol_eps_gt_10x_mean"]);
const KGROUPS = [["Potência e torque", ["Np", "P", "P_V", "P_m", "Mz"]], ["Velocidade e circulação", ["U_mean", "Ur_abs_mean", "Ut_abs_mean", "Uz_abs_mean", "U_p99", "U_max", "Nq", "frac_U_lt_5pct_vtip", "frac_U_lt_10pct_vtip"]],
  ["Turbulência e deformação", ["eps_avg", "eps_p90", "frac_vol_eps_gt_10x_mean", "gamma_dot", "gamma_p50", "gamma_p90", "gamma_p99", "eta_K_um", "eta_K_p99_um"]], ["Mistura", ["theta95", "theta95_tracer", "theta95_vol"]],
  ["Gás-líquido", ["alpha_g_pct", "alpha_g_max_pct", "kLa_higbie_h", "kLa_vantriet_h", "d32_discharge_mm", "kLa_h"]], ["Alimentação (fed-batch)", ["t_micromix_ms", "eps_feed", "feed_duration_h"]]];
function resTab(R, r) {
  const b = $("#rbody"); if (!b) return;
  if (S.tab === "kpi") {
    const rows = KGROUPS.map(([g, ks]) => { const it = ks.filter(k => R[k] !== undefined && R[k] !== null && S.meta.kpi[k]); if (!it.length) return "";
      return `<tr class="grp"><td colspan="5">${g}</td></tr>` + it.map(k => { const [l, u, o] = S.meta.kpi[k]; let v = R[k]; if (PCT.has(k)) v *= 100; const extra = k === "theta95_tracer" && R.theta95_tracer_range ? ` <span class="conf">[${fmt(R.theta95_tracer_range[0], 3)}–${fmt(R.theta95_tracer_range[1], 3)}]</span>` : k === "U_max" && R.U_max_loc_r_mm !== undefined ? ` <span class="conf">r=${fmt(R.U_max_loc_r_mm, 3)}, z=${fmt(R.U_max_loc_z_mm, 3)} mm</span>` : "";
        return `<tr class="click" data-k="${k}"><td>${esc(l)}</td><td class="n">${fmt(v, 4)}${extra}</td><td class="u">${esc(PCT.has(k) ? "%" : u)}</td><td>${tagHTML(o)}</td></tr>`; }).join(""); }).join("");
    const imp = (R.per_impeller || []).length ? panelFlush("Por impelidor", `<table class="t"><thead><tr><th>Impelidor</th><th class="n">z [mm]</th><th class="n">Torque [N·m]</th><th class="n">P [W]</th><th class="n">Np</th><th class="n">Nq</th></tr></thead><tbody>${R.per_impeller.map((x, i) => `<tr><td>${i + 1}</td><td class="n">${fmt(x.z_mm, 3)}</td><td class="n">${fmt(x.Mz, 3)}</td><td class="n">${fmt(x.P, 3)}</td><td class="n">${fmt(x.Np, 3)}</td><td class="n">${fmt(R.circ?.Nq_per_impeller?.[i], 3)}</td></tr>`).join("")}</tbody></table>`, "eixo incluído no impelidor mais próximo") : "";
    b.innerHTML = panelFlush("Indicadores", `<table class="t"><thead><tr><th>Grandeza</th><th class="n">Valor</th><th></th><th>Origem</th></tr></thead><tbody>${rows}</tbody></table><div id="kdr"></div>`, "clique para ver a definição") + imp +
      `<p class="note">P é a potência dissipada no fluido (torque × ω nas superfícies dos impelidores), não a potência mecânica do motor. Campo estacionário (MRF): |U| é absoluto, não transiente.</p>`;
    $$("#rbody tr.click").forEach(tr => tr.onclick = () => { $$("#rbody tr").forEach(x => x.classList.remove("sel")); tr.classList.add("sel"); const m = S.meta.kpi[tr.dataset.k]; $("#kdr").innerHTML = `<div class="drawer"><dl><dt>Definição</dt><dd>${esc(m[3])}</dd><dt>Origem</dt><dd>${tagHTML(m[2])}</dd></dl></div>`; });
  } else if (S.tab === "fields") {
    b.innerHTML = panel("Campos no plano meridional", `<div class="row" id="fsel"></div><div id="fmap" style="margin-top:12px;max-width:520px"></div><p class="note" id="fnote"></p>`);
    api("/api/fields", { params: S.p }).then(pl => { S.fields = pl; const keys = Object.keys(pl.fields); if (!pl.fields[S.field]) S.field = keys[0];
      const draw = () => { $("#fsel").innerHTML = `<div class="seg">${keys.map(k => `<button data-f="${k}" class="${S.field === k ? "on" : ""}">${pl.fields[k].label}</button>`).join("")}</div>`;
        $$("#fsel button").forEach(x => x.onclick = () => { S.field = x.dataset.f; draw(); }); Charts.heat($("#fmap"), pl, S.field, { log: ["eps", "gamma", "kLa", "nut"].includes(S.field) });
        const f = pl.fields[S.field]; $("#fnote").innerHTML = `Plano ${esc(pl.plane)} · unidade ${esc(f.unit)} · origem ${tagHTML(f.origin)}. Escala entre os percentis 0,2–99,8 %; cinza = sólido/fora do domínio.`; }; draw(); })
      .catch(e => $("#fmap").innerHTML = `<div class="alert fail">${esc(e.message)}</div>`);
  } else if (S.tab === "fig") {
    const a = r.artifacts, im = (k, t) => a[k] ? panel(t, `<img class="fig" src="/api/artifact/${k}?t=${Date.now()}"><div class="row" style="margin-top:8px"><a class="btn sm" href="/api/artifact/${k}" download>Baixar PNG 300 DPI</a></div>`) : "";
    b.innerHTML = im("pub", "Figura de publicação") + im("prof", "Perfis radiais") + (R.physics_mode === "two_phase" ? im("multi", "Gás-líquido: α_g e kLa") : "") + im("sweep", "Varredura de RPM") + (a.video ? panel("Animação 3D", `<video controls style="width:100%" src="/api/artifact/video"></video>`) : "");
  } else if (S.tab === "conv") {
    const h = R.residuals || {}; b.innerHTML = panel("Resíduos iniciais por iteração", h.it && h.it.length ? `<div id="cch"></div><p class="note">Alvo usual: queda de 3 ordens ou resíduo final < 10⁻³. Os resíduos sozinhos não validam a solução.</p>` : `<div class="empty">Sem histórico de resíduos (modo bifásico registra apenas Courant/estabilidade).</div>`);
    if (h.it && h.it.length) Charts.line($("#cch"), { series: ["Ux", "Uy", "Uz", "p", "k", "epsilon"].map(k => ({ name: k, x: h.it, y: h[k], marker: false })), xLabel: "iteração", yLabel: "resíduo inicial", logY: true, height: 300 });
  } else if (S.tab === "mix") {
    const m = R.mixing; b.innerHTML = m ? panel("Homogeneização por traçador", `<div id="mch"></div><dl class="drawer" style="margin-top:12px;display:grid;grid-template-columns:150px 1fr;gap:4px 12px"><dt>Critério</dt><dd>${esc(m.definition)}</dd><dt>Injeção</dt><dd>${esc(m.where)} em (${m.injection.map(v => (v * 1e3).toFixed(1)).join(", ")}) mm</dd><dt>Esquema</dt><dd>${esc(m.scheme)}</dd><dt>Difusividade</dt><dd>D = ν/Sc + ν_t/Sc_t, ν_t uniforme (mediana: ${m.variants.mediana.D_eff.toExponential(2)}; média: ${m.variants.media.D_eff.toExponential(2)} m²/s)</dd><dt>θ95 (global)</dt><dd>${m.theta95_range ? fmt(m.theta95_range[0], 3) + " – " + fmt(m.theta95_range[1], 3) + " s" : "não atingido em " + m.t_end + " s"}</dd><dt>θ95 (95 % do volume)</dt><dd>${m.theta95_vol_range ? fmt(m.theta95_vol_range[0], 3) + " – " + fmt(m.theta95_vol_range[1], 3) + " s" : "não atingido"}</dd><dt>Conservação</dt><dd>deriva da média: ${fmt(m.variants.mediana.mass_drift_pct, 2)} %</dd><dt>Sensibilidade à malha</dt><dd>${esc(m.mesh_sensitivity)}</dd></dl>`) :
      panel("Homogeneização por traçador", `<div class="empty">θ95 mostrado é a correlação de Grenville–Nienow. Marque “Calcular θ95 por traçador” antes de executar para obter o valor por CFD.</div>`);
    if (m) Charts.line($("#mch"), { series: [{ name: "ν_t mediano", x: m.variants.mediana.t, y: m.variants.mediana.dev, marker: false }, { name: "ν_t médio", x: m.variants.media.t, y: m.variants.media.dev, marker: false }, { name: "limite 5 %", x: [m.variants.mediana.t[0], m.t_end], y: [.05, .05], dash: true, marker: false, color: "#9b2c2c" }], xLabel: "tempo [s]", yLabel: "máx |C−C̄|/C̄", logY: true, height: 280 });
  } else if (S.tab === "qual") {
    const q = R.quality, names = { consistencia: "Consistência física", convergencia: "Convergência numérica", verificacao: "Verificação (malha)", validacao: "Validação experimental" };
    b.innerHTML = panel("Qualidade em quatro dimensões", `<div class="qgrid">${Object.entries(q).map(([k, v]) => `<div class="qcol"><h4>${dot(v.status)}${names[k]}</h4><ul class="plain">${v.items.map(i => `<li><b>${dot(i.status)}${esc(i.label)}</b>${esc(i.detail)}</li>`).join("")}</ul></div>`).join("")}</div>
      <p class="note">Sem nota única: resíduos convergidos não implicam validação. “Não avaliado” indica que falta o ensaio correspondente (malhas adicionais ou dados experimentais).</p>`);
  }
}

/* Visualização CFD: modo dedicado aos campos simulados (nunca à animação ilustrativa do configurador) */
VIEWS.cfdviz = async () => {
  $("#main").innerHTML = `<div class="page"><h2>Visualização CFD</h2><p class="lede">Campos do último resultado do OpenFOAM no plano meridional, com escala e unidade. Esta vista mostra somente dados simulados; a animação do configurador 3D é ilustrativa e não vem destes campos.</p><div id="cres"></div></div>`;
  const r = await api("/api/results/latest", { params: S.p }).catch(() => ({})); S.lastResults = r;
  if (!r.results) { $("#cres").innerHTML = panel("Campos simulados", `<div class="empty">Nenhuma simulação executada ainda.<br><a href="#cfd" id="togo">Configurar e executar no Motor CFD</a></div>`); $("#togo").onclick = e => { e.preventDefault(); go("cfd"); }; return; }
  $("#cres").innerHTML = (r.stale ? `<div class="alert"><b>Resultados de outra configuração.</b> Os campos correspondem a ${esc(r.results.fluid)} · ${fmt(r.results.RPM, 4)} rpm.</div>` : "") + `<div id="rbody"></div>`;
  S.tab = "fields"; resTab(r.results, r);
};

/* ------------------------------------------------------------------ M3 · predição */
VIEWS.predict = () => {
  const V = S.pv ||= { variable: "RPM", lo: 300, hi: 1100 };
  const defs = { RPM: [300, 1100, "rpm"], vvm: [.2, 1.5, "vvm"], V_L: [1.0, 2.0, "L"], mu_cP: [.8, 5, "cP"], T_C: [25, 35, "°C"] };
  $("#main").innerHTML = `<div class="page"><h2>Predição</h2><p class="lede">Análise de sensibilidade instantânea (calculadora analítica) e modelo substituto treinado nas simulações CFD. O substituto recusa extrapolar: fora do domínio simulado ele pede nova CFD.</p>
  ${panel("Análise de sensibilidade", `<div class="row"><label class="f"><span>Variável</span><select id="pv">${Object.entries(defs).map(([k, d]) => `<option value="${k}" ${V.variable === k ? "selected" : ""}>${k} [${d[2]}]</option>`).join("")}</select></label>
      <label class="f"><span>De</span><input type="number" id="plo" value="${V.lo}" style="width:90px"></label><label class="f"><span>Até</span><input type="number" id="phi" value="${V.hi}" style="width:90px"></label><button class="btn primary" id="prun" style="align-self:flex-end">Calcular</button></div>
      <div id="sens" style="margin-top:16px"></div>`)}
  ${panel("Otimização operacional", `<div class="row"><label class="f"><span>γ̇ máx [s⁻¹]</span><input type="number" id="ogm" value="3000" style="width:100px"></label><label class="f"><span>P/V máx [W/m³]</span><input type="number" id="opv" value="8000" style="width:110px"></label><button class="btn primary" id="orun" style="align-self:flex-end">Otimizar</button></div><p class="note">Maximiza kLa (correlação) variando rpm × vvm sujeito aos limites. Resultado vale dentro da faixa de validade da correlação; confirmar com CFD/experimento.</p><div id="opt" style="margin-top:12px"></div>`)}
  ${panel("Modelo substituto (Gaussian Process)", `<div id="sur"></div>`, "treinado no banco de execuções CFD")}
  <div id="swp"></div></div>`;
  $("#pv").onchange = () => { const d = defs[$("#pv").value]; $("#plo").value = d[0]; $("#phi").value = d[1]; };
  $("#prun").onclick = async () => { V.variable = $("#pv").value; V.lo = +$("#plo").value; V.hi = +$("#phi").value;
    const r = await api("/api/sensitivity", { params: S.p, variable: V.variable, lo: V.lo, hi: V.hi, n: 17, calib: S.useCalib ? S.calib : null }).catch(e => ({ rows: [], error: e.message })); const x = r.rows.map(a => a.x);
    $("#sens").innerHTML = `<div class="cols c2"><div id="s1"></div><div id="s2"></div><div id="s3"></div><div id="s4"></div></div><div id="s5" style="max-width:640px;margin-top:16px"></div>`;
    const L = (id, k, yl, o = {}) => Charts.line($(id), { series: [{ name: yl, x, y: r.rows.map(a => a[k]) }], xLabel: `${V.variable} [${defs[V.variable][2]}]`, yLabel: yl, height: 230, ...o });
    L("#s1", "P_V", "P/V [W/m³]", { logY: true }); L("#s2", "kLa", "kLa [h⁻¹]"); L("#s3", "theta95", "θ95 [s]"); L("#s4", "gamma_dot", "γ̇ [s⁻¹]");
    Charts.line($("#s5"), { series: [{ name: "kLa × P/V", x: r.rows.map(a => a.P_V), y: r.rows.map(a => a.kLa) }], xLabel: "P/V [W/m³]", yLabel: "kLa [h⁻¹]", height: 240, logX: true }); };
  $("#orun").onclick = async () => { let o; try { o = await api("/api/optimize", { params: S.p, gamma_max: +$("#ogm").value, pv_max: +$("#opv").value, calib: S.useCalib ? S.calib : null }); } catch (e) { $("#opt").innerHTML = `<div class="alert fail">${esc(e.message)}</div>`; return; }
    $("#opt").innerHTML = (o.message ? `<div class="alert ${o.best ? "info" : "fail"}"><b>Domínio de validade.</b> ${esc(o.message)}</div>` : "") + (o.best ? `<div class="alert ok"><b>Melhor ponto viável:</b> ${fmt(o.best.RPM, 4)} rpm · ${fmt(o.best.vvm, 3)} vvm → kLa ${fmt(o.best.kLa, 3)} h⁻¹, P/V ${fmt(o.best.P_V, 4)} W/m³, γ̇ ${fmt(o.best.gamma, 4)} s⁻¹</div>` : `<div class="alert fail">Nenhum ponto atende aos limites.</div>`) + `<div id="och" style="max-width:700px"></div>`;
    Charts.line($("#och"), { series: [{ name: "fora da faixa de validade", x: o.points.filter(p => !p.in_domain).map(p => p.P_V), y: o.points.filter(p => !p.in_domain).map(p => p.kLa), scatter: true, color: "#d9b8a0", r: 1.6, opacity: .5 }, { name: "inviável", x: o.points.filter(p => p.in_domain && !p.feasible).map(p => p.P_V), y: o.points.filter(p => p.in_domain && !p.feasible).map(p => p.kLa), scatter: true, color: "#b9c0c6" }, { name: "viável", x: o.points.filter(p => p.feasible).map(p => p.P_V), y: o.points.filter(p => p.feasible).map(p => p.kLa), scatter: true, color: "#0b5d73" }, { name: "fronteira de Pareto", x: o.pareto.map(p => p.P_V), y: o.pareto.map(p => p.kLa), color: "#b4531b", marker: false }], xLabel: "P/V [W/m³]", yLabel: "kLa [h⁻¹]", logX: true, height: 280 }); };
  api("/api/surrogate", { params: S.p }).then(s => { const m = s.models || {};
    $("#sur").innerHTML = `<div class="alert ${s.status === "ok" ? "ok" : "info"}"><b>${s.n} execuções CFD (monofásico) no banco; mínimo ${s.min_points}.</b> ${esc(s.message || "Condição dentro do domínio simulado.")}</div>` +
      (s.status === "ok" ? `<table class="t"><thead><tr><th>Grandeza</th><th class="n">Predição</th><th class="n">IC 95 %</th><th class="n">Erro LOO</th></tr></thead><tbody>${Object.entries(s.predictions).map(([k, v]) => `<tr><td>${k}</td><td class="n">${fmt(v.value, 4)}</td><td class="n">${fmt(v.low, 3)} – ${fmt(v.high, 3)}</td><td class="n">${fmt(m[k].loo_mape_pct, 3)} %</td></tr>`).join("")}</tbody></table><p class="note">LOO: validação cruzada leave-one-out. Um R² alto no treino não basta; avalie os resíduos LOO e a distância ao domínio.</p>` : "");
  });
  api("/api/sweep").then(rows => { if (!rows.length) return; $("#swp").innerHTML = panelFlush("Última varredura CFD de RPM", `<table class="t"><thead><tr>${Object.keys(rows[0]).map(k => `<th class="n">${k}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${Object.values(r).map(v => `<td class="n">${fmt(+v, 4)}</td>`).join("")}</tr>`).join("")}</tbody></table>`); });
};

/* ------------------------------------------------------------------ M4 · experimental */
VIEWS.experimental = async () => {
  const sets = await api("/api/experimental");
  $("#main").innerHTML = `<div class="page"><h2>Experimental</h2><p class="lede">Cadastro de ensaios (torque/potência, kLa, tempo de mistura, retenção gasosa), comparação com o modelo, métricas de erro e calibração do nível 3 da calculadora.</p>
  <div class="cols c2"><div>${panel("Importar campanha", `<div class="form one"><label class="f"><span>Nome</span><input type="text" id="xname" value="campanha 1" style="font-family:var(--sans)"></label>
    <label class="f"><span>CSV <em>colunas: RPM, vvm, V_L, T_C, P_W, Np, torque_Nm, kLa_h, theta_mix_s, holdup_pct</em></span><textarea id="xcsv" rows="7" placeholder="RPM,vvm,V_L,P_W,kLa_h&#10;600,1.0,1.95,3.9,72&#10;800,1.0,1.95,9.2,98"></textarea></label>
    <div class="row"><input type="file" id="xfile" accept=".csv,.txt"><button class="btn primary" id="xsave">Cadastrar</button></div></div><div id="xerr"></div>`)}
    ${panelFlush("Campanhas", sets.length ? `<table class="t"><tbody>${sets.map(s => `<tr><td>${esc(s.name)}</td><td class="n">${s.rows.length} pontos</td><td><button class="btn sm" data-del="${s.id}">remover</button></td></tr>`).join("")}</tbody></table>` : `<div class="empty">Nenhuma campanha cadastrada.</div>`)}</div>
  <div id="xcmp"></div></div></div>`;
  $("#xfile").onchange = e => { const f = e.target.files[0]; if (f) f.text().then(t => $("#xcsv").value = t); };
  $("#xsave").onclick = async () => { try { await api("/api/experimental/upload", { name: $("#xname").value, csv: $("#xcsv").value }); VIEWS.experimental(); } catch (e) { $("#xerr").innerHTML = `<div class="alert fail" style="margin-top:10px">${esc(e.message)}</div>`; } };
  $$("[data-del]").forEach(b => b.onclick = async () => { if (!confirm("Remover esta campanha?")) return; await api("/api/experimental?id=" + b.dataset.del, null, "DELETE"); VIEWS.experimental(); });
  if (!sets.length) return;
  const c = await api("/api/experimental/compare", { params: S.p, calib: S.useCalib ? S.calib : null }).catch(e => null); if (!c) return;
  $("#xcmp").innerHTML = panelFlush("Modelo × experimento", `<table class="t"><thead><tr><th>Grandeza</th><th class="n">n</th><th class="n">Viés [%]</th><th class="n">MAPE [%]</th><th class="n">IC95 viés</th></tr></thead><tbody>${Object.entries(c.metrics).map(([k, m]) => `<tr><td>${k}</td><td class="n">${m.n}</td><td class="n">${fmt(m.bias_pct, 3)}</td><td class="n">${fmt(m.mape_pct, 3)}</td><td class="n">${m.ci95_pct == null ? "–" : "± " + fmt(m.ci95_pct, 2)}</td></tr>`).join("")}</tbody></table>`, S.useCalib ? "com calibração" : "nível 2") +
    panel("Calibração (nível 3)", `<table class="t"><thead><tr><th>Fator</th><th class="n">Valor</th></tr></thead><tbody>${Object.entries(c.calibration.calib).map(([k, v]) => `<tr><td>${k}</td><td class="n">× ${fmt(v, 4)}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="xapply">${S.useCalib ? "Remover calibração" : "Aplicar calibração"}</button></div><p class="note">Fatores multiplicativos (média geométrica experimento/modelo). Validar com pontos independentes; não use o mesmo conjunto para calibrar e validar.</p>`) +
    panelFlush("Pares", `<table class="t"><thead><tr><th>Campanha</th><th>Grandeza</th><th class="n">RPM</th><th class="n">Modelo</th><th class="n">Experimento</th><th class="n">Erro [%]</th></tr></thead><tbody>${c.pairs.map(p => `<tr><td>${esc(p.set)}</td><td>${esc(p.quantity)}</td><td class="n">${p.RPM}</td><td class="n">${fmt(p.sim, 4)}</td><td class="n">${fmt(p.exp, 4)}</td><td class="n">${fmt(p.err_pct, 3)}</td></tr>`).join("")}</tbody></table>`);
  $("#xapply").onclick = () => { S.useCalib = !S.useCalib; S.calib = S.useCalib ? c.calibration.calib : null; VIEWS.experimental(); };
};

/* ------------------------------------------------------------------ M5 · processo dinâmico */
const STAT = { ok: ["ok", "calculado"], out_of_domain: ["warn", "fora do domínio"], geom_invalid: ["fail", "geometria inválida"], numeric_error: ["fail", "falha numérica"] };
VIEWS.twin = async () => {
  if (!S.traj) { const dur = Math.max((S.p.Vf_L - S.p.V0_L) * 1e3 / S.p.F_feed_mLh, 1); const a = { t_h: 0, V_L: S.p.V0_L, biomass_gL: S.p.biomass_gL, methanol_wt: S.p.methanol_wt, glycerol_wt: S.p.glycerol_wt, T_C: S.p.T_C, RPM: S.p.RPM, vvm: S.p.vvm };
    S.traj = { frames: [a, { ...a, t_h: dur, V_L: S.p.Vf_L, biomass_gL: S.p.biomass_gL_f, methanol_wt: S.p.methanol_wt_f }], qO2: 3, DO: 30, pos: 0,
               useFeed: S.p.operation_mode === "fed_batch", lastMode: S.p.operation_mode, feed: { substrate: "methanol", strategy: "constant", F0: S.p.F_feed_mLh, a: 0, k: 0.05, Sf: 790, pulses: "10:50, 20:50" }, qmode: "constant", organism: "k_phaffii", qS: 0 }; }
  if (S.traj.lastMode !== S.p.operation_mode) { S.traj.lastMode = S.p.operation_mode; S.traj.useFeed = S.p.operation_mode === "fed_batch"; }   // fed_batch => balanço de massa ligado por padrão
  S.bio ||= await api("/api/bioprocess").catch(() => ({ organisms: {}, substrates: [] }));
  const T = S.traj, cols = [["t_h", "t [h]"], ["V_L", "V [L]"], ["biomass_gL", "X [g/L]"], ["methanol_wt", "MeOH [%]"], ["glycerol_wt", "Glic. [%]"], ["T_C", "T [°C]"], ["RPM", "rpm"], ["vvm", "vvm"]];
  const F = T.feed, opt = (v, t, cur) => `<option value="${v}" ${cur === v ? "selected" : ""}>${t}</option>`;
  $("#main").innerHTML = `<div class="page"><h2>Processo dinâmico</h2><p class="lede">Trajetória do cultivo. Os pontos-chave descrevem o estado (biomassa, T, rotação, aeração); o <b>volume e os substratos</b> podem vir de um perfil de alimentação com balanço de massa. Cada instante recalcula propriedades e hidrodinâmica e é validado (geometria e faixa das correlações); nenhum ponto é descartado.</p>
  ${panel("Pontos-chave", `<table class="t"><thead><tr>${cols.map(c => `<th class="n">${c[1]}</th>`).join("")}<th></th></tr></thead><tbody>${T.frames.map((f, i) => `<tr>${cols.map(([k]) => `<td class="n"><input type="number" data-fi="${i}" data-fk="${k}" value="${f[k]}" step="any" style="width:78px"></td>`).join("")}<td>${T.frames.length > 2 ? `<button class="btn sm" data-rm="${i}">×</button>` : ""}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:12px"><button class="btn sm" id="addf">Adicionar ponto</button></div>`)}
  ${panel("Alimentação (balanço de massa)", `<label class="check"><input type="checkbox" id="usef" ${T.useFeed ? "checked" : ""}><span>Calcular V(t) e substratos pelo balanço dV/dt = ΣF, d(SV)/dt = ΣF·Sf − qS·X·V (senão: V interpolado dos pontos-chave)</span></label>
    <div class="form" style="margin-top:12px"><label class="f"><span>Substrato</span><select id="fsub">${(S.bio.substrates || []).map(x => opt(x, x, F.substrate)).join("")}</select></label>
    <label class="f"><span>Estratégia</span><select id="fstr">${opt("constant", "constante", F.strategy)}${opt("ramp", "rampa (F0 + a·t)", F.strategy)}${opt("exp", "exponencial (F0·e^{k t})", F.strategy)}${opt("pulses", "pulsos (eventos)", F.strategy)}</select></label>
    <label class="f"><span>F0<em>mL/h</em></span><input type="number" id="ff0" value="${F.F0}" step="any"></label>
    ${F.strategy === "ramp" ? `<label class="f"><span>a<em>mL/h² (negativo = decrescente)</em></span><input type="number" id="fa" value="${F.a}" step="any"></label>` : ""}
    ${F.strategy === "exp" ? `<label class="f"><span>k<em>1/h (negativo = decrescente)</em></span><input type="number" id="fk" value="${F.k}" step="any"></label>` : ""}
    ${F.strategy === "pulses" ? `<label class="f"><span>Pulsos<em>t[h]:V[mL], …</em></span><input type="text" id="fpl" value="${esc(F.pulses)}" style="font-family:var(--mono)"></label>` : ""}
    <label class="f"><span>Sf (alimentação)<em>g/L</em></span><input type="number" id="fsf" value="${F.Sf}" step="any"></label>
    <label class="f"><span>qS consumo<em>g/(g·h)</em></span><input type="number" id="fqs" value="${T.qS}" step="any"></label></div>
    <p class="note">Sf = 790 g/L corresponde a metanol puro (assumido). Biomassa não é prevista (sem cinética de crescimento): segue os pontos-chave.</p>`)}
  ${panel("Oxigênio", `<div class="form"><label class="f"><span>qO₂</span><select id="qmode">${opt("constant", "constante (informado)", T.qmode)}${opt("experimental", "estimado de dados (informar valor)", T.qmode)}${opt("organism", "registro do organismo (assumido)", T.qmode)}</select></label>
    ${T.qmode === "organism" ? `<label class="f"><span>Organismo</span><select id="qorg">${Object.entries(S.bio.organisms || {}).map(([k, v]) => opt(k, v.name, T.organism)).join("")}</select></label>` : `<label class="f"><span>qO₂<em>mmol/(g·h)</em></span><input type="number" id="qo2" value="${T.qO2}" step=".25"></label>`}
    <label class="f"><span>OD<em>% sat.</em></span><input type="number" id="dopct" value="${T.DO}" min="0" max="100"></label></div>
    <div class="row" style="margin-top:12px"><button class="btn primary" id="trun">Calcular trajetória</button></div><div id="terr"></div>`, "qO₂ é hipótese; calibrar")}
  <div id="tres"></div></div>`;
  $$("[data-fi]").forEach(i => i.oninput = () => T.frames[+i.dataset.fi][i.dataset.fk] = parseFloat(i.value));
  $$("[data-rm]").forEach(b => b.onclick = () => { T.frames.splice(+b.dataset.rm, 1); VIEWS.twin(); });
  $("#addf").onclick = () => { const l = T.frames[T.frames.length - 1]; T.frames.push({ ...l, t_h: l.t_h + 10 }); VIEWS.twin(); };
  $("#fstr").onchange = e => { F.strategy = e.target.value; keep(); T.useFeed = true; VIEWS.twin(); }; $("#qmode").onchange = e => { T.qmode = e.target.value; keep(); VIEWS.twin(); };
  const keep = () => { T.useFeed = $("#usef").checked; F.substrate = $("#fsub").value; F.F0 = +$("#ff0").value; F.Sf = +$("#fsf").value; T.qS = +$("#fqs").value; T.DO = +$("#dopct").value;
    if ($("#fa")) F.a = +$("#fa").value; if ($("#fk")) F.k = +$("#fk").value; if ($("#fpl")) F.pulses = $("#fpl").value; if ($("#qo2")) T.qO2 = +$("#qo2").value; if ($("#qorg")) T.organism = $("#qorg").value; };
  $("#trun").onclick = async () => { keep(); $("#terr").innerHTML = "";
    const feed = { substrate: F.substrate, strategy: F.strategy, F0: F.F0, Sf: F.Sf, a: F.a, k: F.k, pulses: F.strategy === "pulses" ? F.pulses.split(",").map(x => x.trim()).filter(Boolean).map(x => { const [t, v] = x.split(":").map(Number); return { t, V_mL: v }; }) : undefined };
    const body = { params: S.p, frames: T.frames, n: 30, qO2: T.qO2 > 0 ? T.qO2 : 3, DO_pct: T.DO, calib: S.useCalib ? S.calib : null, qo2: { mode: T.qmode, organism: T.organism, value: T.qO2 },
                   feeds: T.useFeed ? [feed] : undefined, qS: T.useFeed ? { [F.substrate]: T.qS } : undefined };
    try { T.res = await api("/api/trajectory", body); } catch (e) { T.res = null; $("#tres").innerHTML = ""; $("#terr").innerHTML = `<div class="alert fail" style="margin-top:10px"><b>Entrada rejeitada.</b> ${esc(e.message)}</div>`; return; }
    drawTraj(); };
  if (T.res) drawTraj();
};
function drawTraj() {
  const r = S.traj.res; if (!r) return;
  const rows = r.rows, t = rows.map(x => x.t_h), pos = Math.min(S.traj.pos ?? 0, rows.length - 1), cur = rows[pos], sm = r.summary, bad = cur.status === "geom_invalid" || cur.status === "numeric_error";
  const col = k => rows.map(x => (x.status === "geom_invalid" || x.status === "numeric_error") && !["t_h", "V_L", "biomass_gL"].includes(k) ? null : x[k]);
  const st = STAT[cur.status] || ["", cur.status];
  const strip = rows.map((x, i) => `<i title="t = ${fmt(x.t_h, 3)} h · ${STAT[x.status][1]}" class="${i === pos ? "cur " : ""}${STAT[x.status][0]}" style="flex:1;height:10px;background:var(--${STAT[x.status][0] === "ok" ? "ok" : STAT[x.status][0] === "warn" ? "warn" : "fail"});opacity:${i === pos ? 1 : .55};margin-right:1px"></i>`).join("");
  $("#tres").innerHTML = `${panel("Estado do processo", `<input type="range" class="range" id="tpos" min="0" max="${rows.length - 1}" value="${pos}"><div style="display:flex;margin:8px 0 2px" aria-label="validade por instante">${strip}</div><div class="note">${sm.ok} calculados · ${sm.out_of_domain} fora do domínio das correlações · ${sm.geom_invalid} geometricamente inválidos · ${sm.numeric_error} com falha numérica</div>
    <div class="alert ${st[0] === "ok" ? "ok" : st[0] === "warn" ? "" : "fail"}" style="margin:10px 0"><b>t = ${fmt(cur.t_h, 3)} h — ${st[1]}.</b> ${esc(cur.error || (cur.status === "out_of_domain" ? "kLa/θ95/Np fora da faixa de validade: valor indicativo, não use para decisão." : ""))}</div>
    <div class="kpis" style="margin:12px 0 0">${kpi("volume", fmt(cur.V_L, 3), "L", `HL ${fmt(cur.HL_mm, 3)} mm`)}${kpi("biomassa", fmt(cur.biomass_gL, 3), "g/L")}${bad ? "" : kpi("viscosidade", fmt(cur.mu_cP, 3), "cP", `ρ ${fmt(cur.rho, 4)}`) + kpi("P/V", fmt(cur.P_V, 4), "W/m³", "", "correlacao") + kpi("kLa", fmt(cur.kLa, 3), "h⁻¹", cur.kLa_in_domain ? "" : "fora da faixa", "correlacao") + kpi("OTR/OUR", cur.ratio == null ? "–" : fmt(cur.ratio, 3), "", cur.ratio != null && cur.ratio < 1 ? "limitação global de O₂" : "global", "correlacao")}</div>`)}
  <div class="cols c3">${panel("Volume (pontos)", `<div id="t1"></div>`)}${panel("Biomassa", `<div id="t1b"></div>`)}${panel("Viscosidade", `<div id="t2"></div>`)}${panel("P/V e kLa", `<div id="t3"></div>`)}${panel("Tempo de mistura θ95", `<div id="t3b"></div>`, "correlação")}${panel("Oxigênio: OTR × OUR", `<div id="t4"></div>`, "balanço global")}</div>
  ${r.feeding ? panel("Perfil de alimentação (balanço de massa)", `<div class="cols c2"><div id="f1"></div><div id="f2"></div></div>`, `${r.feeding.events.length} evento(s) de pulso`) : ""}
  ${(() => { const lim = rows.find(x => x.ratio != null && x.ratio < 1 && x.status !== "geom_invalid"); return lim ? `<div class="alert"><b>Recomendação.</b> A capacidade global de transferência de O₂ (correlação) fica abaixo da demanda já em t = ${fmt(lim.t_h, 3)} h (OTR/OUR = ${fmt(lim.ratio, 2)}${lim.status === "out_of_domain" ? ", kLa fora da faixa de validade: confirmar com medição" : ""}). Avalie aumentar rpm/vvm (aba Predição → Otimização), enriquecer o ar com O₂ ou limitar a taxa de alimentação; confirme com kLa experimental (M4).</div>` : `<div class="alert ok">OTR ≥ OUR nos pontos calculados (balanço global; não exclui limitação local).</div>`; })()}
  <div class="alert info">${r.notes.map(esc).join("<br>")}</div>`;
  const L = (id, ser, yl, o = {}) => Charts.line($(id), { series: ser.map(([n, k, c]) => ({ name: n, x: t, y: col(k), color: c })), xLabel: "tempo [h]", yLabel: yl, height: 200, ...o });
  L("#t1", [["V [L]", "V_L"]], "V [L]"); L("#t1b", [["X [g/L]", "biomass_gL"]], "X [g/L]"); L("#t2", [["μ [cP]", "mu_cP"]], "μ [cP]"); L("#t3b", [["θ95 [s]", "theta95"]], "θ95 [s]");
  L("#t3", [["P/V [W/m³]", "P_V"], ["kLa [h⁻¹]", "kLa"]], "P/V · kLa", { logY: true }); L("#t4", [["OTR [mmol/L/h]", "OTR"], ["OUR [mmol/L/h]", "OUR", "#b4531b"]], "mmol/L/h");
  if (r.feeding) { const f = r.feeding; Charts.line($("#f1"), { series: [{ name: "V [L]", x: f.t, y: f.V_L, marker: false }], xLabel: "tempo [h]", yLabel: "V [L]", height: 200 });
    Charts.line($("#f2"), { series: Object.entries(f.fed_g).map(([k, v]) => ({ name: `${k} alimentado [g]`, x: f.t, y: v, marker: false })).concat(Object.entries(f.S).map(([k, v]) => ({ name: `${k} no reator [g/L]`, x: f.t, y: v, marker: false, dash: true }))), xLabel: "tempo [h]", yLabel: "g · g/L", height: 200 }); }
  $("#tpos").oninput = e => { S.traj.pos = +e.target.value; drawTraj(); };
}

/* ------------------------------------------------------------------ rastreabilidade */
VIEWS.trace = async () => {
  const rs = await api("/api/runs?limit=100");
  $("#main").innerHTML = `<div class="page"><h2>Rastreabilidade</h2><p class="lede">Cada execução grava parâmetros, versão do OpenFOAM, commit, malha, tempo computacional e resultados. Nada é sobrescrito: dá para auditar a origem de qualquer número.</p>
  ${panelFlush("Execuções", rs.length ? `<table class="t"><thead><tr><th>ID</th><th>Tipo</th><th>Rótulo</th><th class="n">rpm</th><th class="n">cells/Dt</th><th class="n">Np</th><th class="n">P/V</th><th class="n">kLa</th><th class="n">tempo [s]</th><th>OpenFOAM</th></tr></thead><tbody>${rs.map(r => `<tr class="click" data-id="${r.id}"><td class="num">${r.id}</td><td>${r.kind}</td><td>${esc(r.label)}</td><td class="n">${r.RPM}</td><td class="n">${r.cells_Dt}</td><td class="n">${fmt(r.Np, 3)}</td><td class="n">${fmt(r.P_V, 4)}</td><td class="n">${fmt(r.kLa_h, 3)}</td><td class="n">${fmt(r.wall_s, 3)}</td><td class="num">${esc(r.openfoam)}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">Nenhuma execução registrada.</div>`)}<div id="rdet"></div></div>`;
  $$("tr.click").forEach(tr => tr.onclick = async () => { $$("tr.click").forEach(x => x.classList.remove("sel")); tr.classList.add("sel"); const r = await api("/api/runs/" + tr.dataset.id), m = r.meta, p = r.params;
    $("#rdet").innerHTML = panel("Execução " + r.id, `<dl class="drawer" style="display:grid;grid-template-columns:170px 1fr;gap:4px 12px;border:0;padding:0"><dt>Hash das entradas</dt><dd class="num">${r.inputs_hash}</dd><dt>Ambiente</dt><dd class="num">OpenFOAM ${esc(m.environment.openfoam)} · commit ${esc(m.environment.git)} · Python ${esc(m.environment.python)}</dd><dt>Malha</dt><dd class="num">${m.mesh?.cells?.toLocaleString("pt-BR")} células · não-ortog. máx ${fmt(m.mesh?.maxNonOrtho, 3)}° · tetraedros ruins ${m.mesh?.badTetFaces}</dd>
      <dt>Modelo</dt><dd>${esc(r.results.solver)} · ${p.physics_mode === "two_phase" ? "Euler-Euler, " + p.drag_model : "RANS k-ε realizável, MRF"}</dd><dt>Fluido</dt><dd>${esc(r.results.fluid)}</dd><dt>Tempo computacional</dt><dd class="num">${fmt(m.wall_s, 4)} s com ${r.results.nproc} processos</dd></dl>
      <hr class="rule"><div class="qgrid">${Object.entries(r.results.quality).map(([k, v]) => `<div class="qcol"><h4>${dot(v.status)}${k}</h4><ul class="plain">${v.items.map(i => `<li>${dot(i.status)}${esc(i.label)}</li>`).join("")}</ul></div>`).join("")}</div>`); $("#rdet").scrollIntoView({ behavior: "smooth" }); });
};

/* ------------------------------------------------------------------ init */
(async () => {
  S.meta = await api("/api/meta");
  S.p = { ...S.meta.defaults, ...JSON.parse(localStorage.getItem("bhip.params") || "{}") };
  S.eqName = "Biostat B 2 L — 2× Rushton (padrão)";
  const h = location.hash.slice(1); if (h && VIEWS[h]) S.view = h;
  renderRail(); renderTop(); VIEWS[S.view]();
  setInterval(() => { if (S.job && S.job.state === "running" && S.view !== "cfd") api("/api/jobs/" + S.job.id).then(j => { S.job = j; renderTop(); }); }, 3000);
})();
