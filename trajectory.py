"""Perfil hidrodinamico dinamico do cultivo (fed-batch): propriedades -> hidrodinamica analitica -> OTR x OUR.

Estados intermediarios sao interpolados (linear) entre pontos-chave (t, V, X, MeOH, glicerol, T, RPM, vvm) e cada instante
alimenta thermo -> analytic. O CFD pode ancorar pontos selecionados (fed_batch_compare / varredura)."""
import math

import analytic
import config as cfg

KEYS = ("V_L", "biomass_gL", "methanol_wt", "glycerol_wt", "T_C", "RPM", "vvm")


def default_keyframes(p):
    """t0 -> tf do fed-batch configurado (V0->Vf, composicao inicial->final); duracao = (Vf-V0)/F."""
    dur = max((p["Vf_L"] - p["V0_L"]) * 1e3 / max(p["F_feed_mLh"], 1e-9), 1.0)
    a = dict(t_h=0.0, V_L=p["V0_L"], biomass_gL=p["biomass_gL"], methanol_wt=p["methanol_wt"], glycerol_wt=p["glycerol_wt"],
             T_C=p["T_C"], RPM=p["RPM"], vvm=p["vvm"])
    return [a, dict(a, t_h=dur, V_L=p["Vf_L"], biomass_gL=p["biomass_gL_f"], methanol_wt=p["methanol_wt_f"])]


def interpolate(frames, n=25):
    fr = sorted(frames, key=lambda f: f["t_h"])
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
    """Saturacao de O2 do ar em agua a 1 atm [mg/L] (ajuste polinomial; sem correcao de sais/metanol)."""
    return 14.652 - 0.41022 * T_C + 0.007991 * T_C ** 2 - 0.000077774 * T_C ** 3


def evaluate(p, frames=None, n=25, qO2=3.0, DO_pct=30.0, calib=None):
    """qO2 [mmol O2/g/h] (assumido; calibrar), DO_pct [% sat. ar] -> series de P/V, kLa, theta95, gamma, OTR, OUR."""
    rows, flags = [], set()
    for f in interpolate(frames or default_keyframes(p), n):
        model = "high_cell_broth" if f["biomass_gL"] > 0 else "bmgy_bmmy_medium"
        q = {**p, **{k: f[k] for k in ("biomass_gL", "methanol_wt", "glycerol_wt", "T_C", "RPM", "vvm")}, "thermo_model": model,
             "HL": cfg.HL_from_V(p["Dt"], f["V_L"])}
        try:
            r = analytic.evaluate(q, 2, calib)
        except ValueError as e:                                           # ex.: phi >= phi_max
            rows.append(dict(f, error=str(e)))
            flags.add(str(e))
            continue
        v = analytic.values(r)
        d = cfg.derived(q)
        cstar = o2_sat_mgL(f["T_C"]) / 32.0                                # mmol/L
        our = qO2 * f["biomass_gL"]
        otr = v.get("kLa", 0.0) * cstar * (1 - DO_pct / 100)
        rows.append(dict(f, mu_cP=d["mu_cP"], rho=d["rho"], HL_mm=q["HL"] * 1e3, Re=v["Re"], P_V=v["P_V"], kLa=v.get("kLa", 0.0),
                         theta95=v["theta95"], gamma_dot=v["gamma_dot"], eta_K_um=v["eta_K_um"], OTR=otr, OUR=our,
                         ratio=(otr / our) if our > 0 else None, in_domain=all(i["in_domain"] for i in r["items"] if i["key"] in ("kLa", "theta95", "Np1"))))
    return dict(rows=rows, notes=[
        "OTR = kLa (C* − C_L), C* de saturação em água/ar a 1 atm (sem correção de sais/metanol); OUR = qO₂·X com qO₂ assumido.",
        "Balanço GLOBAL: OTR ≥ OUR não exclui limitação local de O₂ (gradientes, zonas mortas).",
        "kLa por correlação de Van't Riet é extrapolada em caldo de alta densidade celular (ver faixa de validade)."] + sorted(flags))
