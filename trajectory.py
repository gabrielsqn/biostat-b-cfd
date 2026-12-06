"""Perfil hidrodinamico dinamico do cultivo (fed-batch): estado -> propriedades -> hidrodinamica analitica -> OTR x OUR.

Duas fontes de estado:
  1. pontos-chave interpolados linearmente (t, V, X, MeOH, glicerol, T, RPM, vvm) -- o volume e uma ENTRADA;
  2. perfil de alimentacao (feeding.py): V(t) e a concentracao dos substratos saem do BALANCO DE MASSA; X, T, RPM, vvm seguem
     os pontos-chave (a biomassa nao e prevista: sem cinetica de crescimento no modelo, e entrada do usuario).
Cada instante recebe um status (ok | out_of_domain | geom_invalid | numeric_error); nenhum ponto e descartado.
"""
import math

import analytic
import bioprocess
import config as cfg
import feeding
import validation

KEYS = ("V_L", "biomass_gL", "methanol_wt", "glycerol_wt", "T_C", "RPM", "vvm")
LIMITS = dict(V_L=(0, 100, True), biomass_gL=(0, 400, False), methanol_wt=(0, 100, False), glycerol_wt=(0, 100, False),
              T_C=(0, 100, False), RPM=(0, 5000, True), vvm=(0, 5, False))
WT_PER_GL = 0.1             # % m/m por g/L, supondo rho ~ 1000 g/L (aproximacao; a densidade real vem de thermo)
S_FEED_METHANOL = 790.0     # g/L de metanol puro (assumido)


def default_keyframes(p):
    """t0 -> tf do fed-batch configurado (V0->Vf, composicao inicial->final); duracao = (Vf-V0)/F (vazao constante)."""
    dur = max((p["Vf_L"] - p["V0_L"]) * 1e3 / max(p["F_feed_mLh"], 1e-9), 1.0)
    a = dict(t_h=0.0, V_L=p["V0_L"], biomass_gL=p["biomass_gL"], methanol_wt=p["methanol_wt"], glycerol_wt=p["glycerol_wt"],
             T_C=p["T_C"], RPM=p["RPM"], vvm=p["vvm"])
    return [a, dict(a, t_h=dur, V_L=p["Vf_L"], biomass_gL=p["biomass_gL_f"], methanol_wt=p["methanol_wt_f"])]


def default_feeds(p):
    return [dict(substrate="methanol", strategy="constant", F0=p["F_feed_mLh"], Sf=S_FEED_METHANOL, t_start=0.0)]


def validate_frames(frames, p=None):
    """Pontos-chave: >= 2, tempos estritamente crescentes (sem duplicatas), grandezas finitas e em faixa. Levanta ValueError."""
    if not isinstance(frames, list) or len(frames) < 2:
        raise ValueError("trajetória exige ao menos 2 pontos-chave")
    errs = []
    for i, f in enumerate(frames):
        if not isinstance(f, dict):
            errs.append(f"ponto {i + 1}: objeto esperado")
            continue
        for k in ("t_h",) + KEYS:
            v = f.get(k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                errs.append(f"ponto {i + 1}: '{k}' ausente ou não finito")
                continue
            if k == "t_h" and v < 0:
                errs.append(f"ponto {i + 1}: t_h negativo")
            if k in LIMITS:
                lo, hi, excl = LIMITS[k]
                if v < lo or (excl and v == lo) or v > hi:
                    errs.append(f"ponto {i + 1}: {k} = {v:g} fora de {'(' if excl else '['}{lo};{hi}]")
    if errs:
        raise ValueError("; ".join(errs))
    ts = [f["t_h"] for f in frames]
    if any(b <= a for a, b in zip(ts, ts[1:])):
        raise ValueError("tempos dos pontos-chave devem ser estritamente crescentes (sem duplicatas nem ordem invertida)")
    return frames


def interpolate(frames, n=25):
    fr = sorted(frames, key=lambda f: f["t_h"])
    if len(fr) < 2:
        raise ValueError("trajetória exige ao menos 2 pontos-chave")
    t0, t1 = fr[0]["t_h"], fr[-1]["t_h"]
    out = []
    for i in range(n):
        t = t0 + (t1 - t0) * i / max(n - 1, 1)
        j = max(k for k in range(len(fr)) if fr[k]["t_h"] <= t) if t < t1 else len(fr) - 2
        a, b = fr[j], fr[min(j + 1, len(fr) - 1)]
        w = 0.0 if b["t_h"] == a["t_h"] else (t - a["t_h"]) / (b["t_h"] - a["t_h"])
        out.append(dict(t_h=t, **{k: a[k] + w * (b[k] - a[k]) for k in KEYS}))
    return out


def o2_sat_mgL(T_C):
    """Saturacao de O2 do ar em agua a 1 atm [mg/L] (ajuste polinomial; sem correcao de sais/metanol). Mantida por compatibilidade."""
    return 14.652 - 0.41022 * T_C + 0.007991 * T_C ** 2 - 0.000077774 * T_C ** 3


def _interp1(ts, ys, t):
    if t <= ts[0]:
        return ys[0]
    for i in range(1, len(ts)):
        if t <= ts[i]:
            if ts[i] == ts[i - 1]:
                return ys[i]
            w = (t - ts[i - 1]) / (ts[i] - ts[i - 1])
            return ys[i - 1] + w * (ys[i] - ys[i - 1])
    return ys[-1]


def _states(p, frames, n, feeds, qS):
    """Lista de estados (t, V, X, wt, T, RPM, vvm) e a serie de alimentacao (ou None)."""
    base = interpolate(frames, n)
    if not feeds:
        return base, None
    fr = sorted(frames, key=lambda f: f["t_h"])
    ts, X = [f["t_h"] for f in fr], [f["biomass_gL"] for f in fr]
    sim = feeding.simulate(feeds, fr[0]["V_L"], S0=dict(methanol=fr[0]["methanol_wt"] / WT_PER_GL, glycerol=fr[0]["glycerol_wt"] / WT_PER_GL),
                           X_of_t=lambda t: _interp1(ts, X, t), qS=qS, t_end=fr[-1]["t_h"] - fr[0]["t_h"], n=max(4 * n, 80),
                           Vmax_L=cfg.V_from_HL(p["Dt"], p["H_vessel_mm"] * 1e-3))
    st = []
    for f in base:
        tt = f["t_h"] - fr[0]["t_h"]
        # avanca ate o ultimo ponto da simulacao com t <= tt (degraus de pulso preservados: pega o valor pos-salto)
        idx = max(i for i, t in enumerate(sim["t"]) if t <= tt + 1e-12)
        g = dict(f, V_L=sim["V_L"][idx])
        for s, key in (("methanol", "methanol_wt"), ("glycerol", "glycerol_wt")):
            if s in sim["S"]:
                g[key] = min(sim["S"][s][idx] * WT_PER_GL, 100.0)
        st.append(g)
    return st, sim


def evaluate(p, frames=None, n=25, qO2=3.0, DO_pct=30.0, calib=None, feeds=None, qo2_cfg=None, medium=None, qS=None, y_O2=0.2095):
    """qo2_cfg = dict(mode=constant|organism|experimental, organism, substrate, value, limit_DO=bool). `qO2` (float) = modo constante.
    feeds != None => V(t) e substratos por balanco de massa. medium: modelo de propriedades (padrao p['thermo_model'])."""
    if not (isinstance(DO_pct, (int, float)) and math.isfinite(DO_pct) and 0 <= DO_pct <= 100):
        raise ValueError("DO deve estar entre 0 e 100 %")
    qo2_cfg = dict(qo2_cfg or dict(mode="constant", value=qO2))
    if qo2_cfg.get("mode", "constant") == "constant":
        qo2_cfg["value"] = qo2_cfg.get("value", qO2)
    if not isinstance(n, int) or not 2 <= n <= 400:
        raise ValueError("n de pontos deve estar entre 2 e 400")
    frames = validate_frames(frames or default_keyframes(p))
    states, sim = _states(p, frames, n, feeds, qS)
    rows, flags = [], set()
    model0 = medium or p["thermo_model"]
    for f in states:
        model = "high_cell_broth" if (model0 == "bmgy_bmmy_medium" and f["biomass_gL"] > 0) else model0      # o modelo celular embrulha o meio
        q = {**p, **{k: f[k] for k in ("biomass_gL", "methanol_wt", "glycerol_wt", "T_C", "RPM", "vvm")}, "thermo_model": model,
             "HL": cfg.HL_from_V(p["Dt"], f["V_L"])}
        issues = [m for m in validation._state_issues(q, "t=%.2f h" % f["t_h"]) if m["severity"] == "BLOCKING"]
        if issues:
            rows.append(dict(f, status="geom_invalid", error="; ".join(m["message"] for m in issues), HL_mm=q["HL"] * 1e3))
            flags.add("estados geometricamente inválidos presentes")
            continue
        try:
            r = analytic.evaluate(q, 2, calib)
            d = cfg.derived(q)
        except (ValueError, ZeroDivisionError, OverflowError) as e:                      # ex.: phi >= phi_max
            rows.append(dict(f, status="numeric_error", error=str(e), HL_mm=q["HL"] * 1e3))
            flags.add(str(e))
            continue
        v = analytic.values(r)
        dom = {i["key"]: i["in_domain"] for i in r["items"]}
        cstar = bioprocess.o2_saturation_mmolL(f["T_C"], p.get("P_bar", 1.013), y_O2)                  # mmol/L
        q_o2 = bioprocess.qO2(qo2_cfg.get("organism", "k_phaffii"), qo2_cfg.get("substrate", "default"), qo2_cfg.get("mode", "constant"),
                              qo2_cfg.get("value", 3.0), DO_pct=DO_pct if qo2_cfg.get("limit_DO") else None)
        our = q_o2 * f["biomass_gL"]
        kla = v.get("kLa", 0.0)
        otr = kla * cstar * (1 - DO_pct / 100)
        ok = all(i["in_domain"] for i in r["items"] if i["key"] in ("kLa", "theta95", "Np1"))
        rows.append(dict(f, status="ok" if ok else "out_of_domain", mu_cP=d["mu_cP"], rho=d["rho"], HL_mm=q["HL"] * 1e3, Re=v["Re"], P_V=v["P_V"],
                         kLa=kla, kLa_in_domain=dom.get("kLa", True), theta95=v["theta95"], gamma_dot=v["gamma_dot"], eta_K_um=v["eta_K_um"],
                         OTR=otr, OUR=our, qO2=q_o2, Cstar_mmolL=cstar, ratio=(otr / our) if our > 0 else None, in_domain=ok))
    n_ok = sum(1 for r in rows if r["status"] == "ok")
    notes = [
        "OTR = kLa (C* − C_L); C* = saturação em água/ar corrigida por T, pressão total e fração de O₂ do gás; SEM correção de sais, metanol ou outros orgânicos. OUR = qO₂·X.",
        f"qO₂ ({qo2_cfg.get('mode', 'constant')}): {'valor informado' if qo2_cfg.get('mode', 'constant') != 'organism' else 'tabela do registro (assumida, calibrar)'}; "
        "varia com substrato, µ e estado fisiológico — OTR/OUR é indicativo, não preciso.",
        "Balanço GLOBAL: OTR ≥ OUR não exclui limitação local de O₂ (gradientes, zonas mortas).",
        "kLa por correlação de Van't Riet é extrapolada em caldo de alta densidade celular: pontos marcados 'out_of_domain' não devem ser usados para decisão."]
    if sim is not None:
        notes.append("V(t) e substratos por balanço de massa (feeding.py); biomassa e T/RPM/vvm seguem os pontos-chave (sem cinética de crescimento).")
        notes += sim.get("warnings", [])
    return dict(rows=rows, summary=dict(n=len(rows), ok=n_ok, out_of_domain=sum(r["status"] == "out_of_domain" for r in rows),
                                        geom_invalid=sum(r["status"] == "geom_invalid" for r in rows), numeric_error=sum(r["status"] == "numeric_error" for r in rows)),
                feeding=sim, notes=notes + sorted(flags))
