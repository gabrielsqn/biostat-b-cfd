"""Modulo 1 - calculadora hidrodinamica analitica/empirica (instantanea, sem OpenFOAM).

    evaluate(p, level=2, calib=None) -> dict(items=[...], warnings=[...], state=dict)

Cada item: key, label, value, unit, origin (analitico|correlacao), method, ref, confidence, in_domain, domain, note.
Niveis: 1 = equacoes fundamentais; 2 = + correlacoes empiricas; 3 = nivel 2 com fatores de calibracao `calib`
(ajustados a dados experimentais/CFD do equipamento, ver experimental.py).
Reologia nao newtoniana: viscosidade aparente na taxa de Metzner-Otto, gamma = ks*N.
"""
import math

import config as cfg

G = 9.81
# Np por impelidor em regime turbulento (literatura): Rushton 6 pas ~5.0; PBT 45 graus 4 pas ~1.27
NP_INF = dict(rushton=(5.0, 6), pitched_blade=(1.27, 4))
NQ = dict(rushton=0.72, pitched_blade=0.79)             # numero de bombeamento (fluxo primario/radial total)
KS = dict(rushton=11.5, pitched_blade=13.0)              # constante de Metzner-Otto (Rushton ~ 10-13; PBT ~ 13)


def apparent_viscosity(p, gamma):
    """Viscosidade aparente [Pa.s] na taxa gamma [1/s]. Modelos: newtonian | power_law | herschel_bulkley."""
    m = p.get("rheology", "newtonian")
    if m == "newtonian":
        return cfg.derived(p)["mu"]
    K, n, t0 = p["K_Pa_sn"], p["n_flow"], p.get("tau0_Pa", 0.0)
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (K, n, t0, gamma)):
        raise ValueError("reologia: K, n, τ0 e γ̇ devem ser finitos")
    if not (K > 0 and 0 < n <= 2 and t0 >= 0):
        raise ValueError("reologia: exige K > 0, 0 < n ≤ 2 e τ0 ≥ 0")
    g = max(gamma, 1e-6)
    mu = (t0 if m == "herschel_bulkley" else 0.0) / g + K * g ** (n - 1)
    if not (math.isfinite(mu) and mu > 0):
        raise ValueError("viscosidade aparente não finita/positiva para estes parâmetros reológicos")
    return mu


def _it(key, label, value, unit, origin, method, ref, conf, domain="", ok=True, note=""):
    """validity: in_domain | out_of_domain; usable_for_optimization = so dentro da faixa de validade (extrapolacao nunca otimiza)."""
    return dict(key=key, label=label, value=value, unit=unit, origin=origin, method=method, ref=ref,
                confidence=conf, domain=domain, in_domain=ok, note=note,
                validity="in_domain" if ok else "out_of_domain", usable_for_optimization=bool(ok))


def regime(p):
    """Regime de coalescencia: informado (coalescence != auto) ou estimado so por sais (proxy grosseiro, ver nota)."""
    c = p.get("coalescence", "auto")
    if c != "auto":
        return c, "informado pelo usuário"
    return ("coalescente" if p["salts_gL"] < 5 else "nao_coalescente"), "estimado só por sais (< 5 g/L): proxy — informe o regime observado"


def np_single(Re, typ, nb, nbaf):
    """Np de UM impelidor: Np_inf(tipo, pas, chicanas) com ramo laminar-transicional (Kp/Re)."""
    base, nb0 = NP_INF[typ]
    inf = base * (nb / nb0) ** (0.8 if typ == "rushton" else 0.9)
    inf *= {4: 1.0, 3: 0.93, 0: 0.45}[nbaf]                          # sem chicanas: vortice, Np cai (incerto)
    Kp = 70.0 if typ == "rushton" else 40.0
    return math.sqrt(inf ** 2 + (Kp / max(Re, 1e-9)) ** 2)


def d32_hinze(sigma, rho, eps):
    """Hinze (1955): d32 = 0,6 d_max, d_max = 0,725 (sigma/rho)^0.6 eps^-0.4 [m]."""
    return 0.6 * 0.725 * (sigma / rho) ** 0.6 * max(eps, 1e-6) ** -0.4


def evaluate(p, level=2, calib=None):
    calib = {"Np": 1.0, "kLa": 1.0, "theta95": 1.0, "holdup": 1.0, **(calib or {})}
    d = cfg.derived(p)
    rho, sig, typ = d["rho"], d["sigma"], p["impeller_type"]
    N, Di, Dt, HL, n = d["N"], p["Di"], p["Dt"], p["HL"], int(p["n_impellers"])
    gr = cfg.geom_report(p)
    V = gr["V_working_L"] * 1e-3
    gamma_mo = KS[typ] * N
    mu = apparent_viscosity(p, gamma_mo)
    nu = mu / rho
    warn, out = [], []
    turb = rho * N * Di ** 2 / mu >= 1e4
    Re = rho * N * Di ** 2 / mu
    vtip = math.pi * N * Di
    out += [_it("Re", "Reynolds do impelidor", Re, "–", "analitico", "Re = ρ N Di² / μ_ap", "definição", "alta",
                "turbulento Re ≥ 1·10⁴", turb, "μ_ap em γ̇ = ks·N (Metzner-Otto)" if p.get("rheology", "newtonian") != "newtonian" else ""),
            _it("v_tip", "Velocidade de ponta", vtip, "m/s", "analitico", "v_tip = π N Di", "definição", "alta"),
            _it("V_work", "Volume de líquido (trabalho)", gr["V_working_L"], "L", "analitico",
                "π/4·Dt²·HL − volume de internos", "geometria", "alta", note=f"geométrico {gr['V_liquid_geom_L']:.3f} L; internos {gr['V_internals_L']*1e3:.0f} mL")]
    if p.get("rheology", "newtonian") != "newtonian":
        out.append(_it("mu_app", "Viscosidade aparente", mu * 1e3, "cP", "correlacao", "Metzner-Otto γ̇ = ks N, ks = %.1f" % KS[typ],
                       "Metzner & Otto (1957): ks = %.1f (tabela por tipo de impelidor; não calibrada para o Biostat B 2 L)" % KS[typ], "baixa",
                       "estimativa CARACTERÍSTICA em γ̇ = ks·N; o campo real tem distribuição espacial de γ̇ (ver percentis do CFD)", True))
    if level == 1:
        return dict(items=out, warnings=warn, state=dict(Re=Re, mu=mu, N=N, vtip=vtip, V=V))
    # ---- nivel 2: correlacoes ------------------------------------------------------------------
    Np1 = np_single(Re, typ, int(p["n_blades"]), int(p["n_baffles"])) * calib["Np"]
    S = (p["C2"] - p["C1"]) / Di
    f_int = 1.0 if (n == 1 or S >= 1.0) else 0.85
    P1 = Np1 * rho * N ** 3 * Di ** 5
    Ptot = n * P1 * f_int
    PV, Pm = Ptot / V, Ptot / (rho * V)
    dom_np = "Re ≥ 1·10³, geometria padrão (S/Di ≥ 1 entre impelidores)"
    out += [_it("Np1", "Np por impelidor", Np1, "–", "correlacao", "Np∞(tipo, pás, chicanas) com ramo Kp/Re", "Rushton ≈ 5,0; PBT45 ≈ 1,27 (literatura)",
                "media", dom_np, Re >= 1e3, f"fator de calibração {calib['Np']:.3f}" if level == 3 else ""),
            _it("P1", "Potência por impelidor", P1, "W", "correlacao", "P = Np ρ N³ Di⁵", "definição de Np", "media"),
            _it("P_tot", "Potência total (impelidores)", Ptot, "W", "correlacao", f"n·P1·f_int, f_int = {f_int:.2f}",
                "interação entre impelidores: f_int=1 se S/Di ≥ 1; 0,85 abaixo disso é HIPÓTESE DE ENGENHARIA (sem base experimental neste equipamento)", "baixa" if f_int < 1 else "media", dom_np, S >= 1.0 or n == 1,
                f"S/Di = {S:.2f}" if n == 2 else ""),
            _it("torque_1", "Torque por impelidor", P1 / (2 * math.pi * N), "N·m", "correlacao", "M = P1/(2π N)", "definição", "media"),
            _it("P_V", "P/V", PV, "W/m³", "correlacao", "P_tot / V_trabalho", "definição", "media"),
            _it("eps_mean", "ε médio (balanço de potência)", Pm, "m²/s³", "analitico", "ε̄ = P/(ρ V) (toda a potência dissipada no volume)", "balanço energético", "alta")]
    th = calib["theta95"] * 5.9 * Dt ** (2 / 3) * Pm ** (-1 / 3) * (Di / Dt) ** (-1 / 3)
    th2 = calib["theta95"] * 5.3 * Np1 ** (-1 / 3) * (Dt / Di) ** 2 / N
    hd = HL / Dt
    out.append(_it("theta95", "Tempo de mistura θ95", th, "s", "correlacao", "Grenville & Nienow (2004): θ95 = 5,9 Dt^⅔ (P/ρV)^-⅓ (Di/Dt)^-⅓",
                   "Grenville & Nienow (2004); alternativa Nθ95 = 5,3 Np^-⅓ (Dt/Di)² → %.2f s" % th2, "media", "turbulento, chicanado, H ≈ Dt; 2 impelidores podem reduzir θ95",
                   turb and 0.8 <= hd <= 1.3 and p["n_baffles"] > 0, f"HL/Dt = {hd:.2f}; faixa entre as duas formas: {min(th, th2):.2f}–{max(th, th2):.2f} s"))
    Nq = NQ[typ]
    Qc = n * Nq * N * Di ** 3
    out += [_it("Nq", "Número de bombeamento", Nq, "–", "correlacao", "valor de literatura (fluxo primário)", "Rushton ≈ 0,72; PBT45 ≈ 0,79", "media", "turbulento", turb),
            _it("t_circ", "Tempo de circulação", V / Qc, "s", "correlacao", "t_c = V/(n Nq N Di³)", "definição com Nq", "baixa", "ignora fluxo secundário/entranhamento", turb)]
    gdot = math.sqrt(Pm / nu)
    out += [_it("gamma_dot", "γ̇ = √(ε̄/ν)", gdot, "1/s", "analitico", "escala de deformação turbulenta", "definição", "media",
                note="não é o cisalhamento local; use as distribuições do CFD"),
            _it("eta_K_um", "Escala de Kolmogorov", (nu ** 3 / Pm) ** 0.25 * 1e6, "µm", "analitico", "η = (ν³/ε̄)^¼", "Kolmogorov (1941)", "media")]
    # ---- gas ----------------------------------------------------------------------------------------
    if p["vvm"] > 0:
        Q = p["vvm"] * V / 60
        vs = Q / (math.pi / 4 * Dt ** 2)
        reg, reg_src = regime(p)
        Pg_ratio, ok_pg = 1.0, True
        # Michel & Miller (1962): Pg = 0.783 (P0^2 N Di^3 / Q^0.56)^0.459  (P em W, N em rps)
        Pg = 0.783 * (Ptot ** 2 * N * Di ** 3 / Q ** 0.56) ** 0.459
        Pg_ratio = min(Pg / Ptot, 1.0)
        out.append(_it("Pg_P0", "Pg/P0 (potência aerada)", Pg_ratio, "–", "correlacao", "Michel & Miller (1962)", "Michel & Miller (1962); desenvolvida p/ Rushton",
                       "baixa" if typ != "rushton" else "media", "Rushton, turbulento, líquidos de baixa viscosidade", typ == "rushton" and turb))
        PVg = Pg_ratio * PV
        k_co, k_nc = 0.026 * PVg ** 0.4 * vs ** 0.5, 0.002 * PVg ** 0.7 * vs ** 0.2
        kla_c = {"coalescente": k_co, "nao_coalescente": k_nc, "parcial": math.sqrt(k_co * k_nc)}[reg] * 3600 * calib["kLa"]
        biom = p.get("biomass_gL", 0.0)
        ok_k = turb and biom <= 20 and mu * 1e3 < 2.0
        out.append(_it("vs", "Velocidade superficial do gás", vs, "m/s", "analitico", "v_s = Q/(π/4 Dt²)", "definição", "alta"))
        out.append(_it("kLa", "kLa", kla_c, "1/h", "correlacao",
                       "Van't Riet (1979): %s" % {"coalescente": "kLa = 0,026 (Pg/V)^0,4 v_s^0,5", "nao_coalescente": "kLa = 0,002 (Pg/V)^0,7 v_s^0,2",
                                                  "parcial": "média geométrica das duas formas (hipótese para regime parcialmente inibido)"}[reg],
                       f"Van't Riet (1979); regime {reg} ({reg_src})", "baixa" if not ok_k else "media",
                       "água/eletrólitos diluídos, μ < 2 cP, biomassa ≲ 20 g/L, Re ≥ 1·10⁴ (critérios adotados, a justificar por calibração com o Biostat B 2 L)", ok_k,
                       "FORA DO DOMÍNIO: não usar em otimização/decisão (extrapolação em caldo denso)" if not ok_k else ""))
        U_RISE = 0.25                                  # velocidade de subida de enxame em agua [m/s] (assumida)
        eg = min(vs / U_RISE * calib["holdup"], 0.4)
        out.append(_it("holdup", "Retenção gasosa (piso por deriva)", eg * 100, "%", "correlacao",
                       "fluxo de deriva: ε_g = v_s/u_rise, u_rise = 0,25 m/s (assumida)", "Wallis (1969), forma de deriva", "baixa",
                       "subestima a retenção sob agitação forte (recirculação de gás); use CFD bifásico ou calibre (nível 3)", True,
                       "limite inferior: não inclui gás recirculado pelos impelidores"))
        eps_d = 2.4 * Pm
        out.append(_it("d32", "d32 de bolhas (descarga)", d32_hinze(sig, rho, eps_d) * 1e3, "mm", "correlacao", "Hinze (1955) com ε_descarga ≈ 2,4 ε̄",
                       "Hinze (1955)", "baixa", "sem coalescência/quebra resolvidas", True, "fator 2,4 empírico (zona de descarga)"))
    for it in out:
        if not it["in_domain"]:
            warn.append(f"{it['label']}: fora da faixa de validade ({it['domain']})")
    return dict(items=out, warnings=warn, state=dict(Re=Re, mu=mu, N=N, vtip=vtip, V=V, Np_total=Ptot / (rho * N ** 3 * Di ** 5)))


def values(res):
    return {i["key"]: i["value"] for i in res["items"]}


def usable(res):
    """key -> pode entrar em otimizacao/decisao (dentro da faixa de validade)."""
    return {i["key"]: i["usable_for_optimization"] for i in res["items"]}
