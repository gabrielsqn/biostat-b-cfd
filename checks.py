"""Qualidade dos resultados em quatro dimensoes independentes (sem nota unica):
consistencia fisica, convergencia numerica, verificacao (malha) e validacao (experimento).
Cada item: dict(id, label, status in {ok, warn, fail, na}, detail)."""
import math
import os
import re

import config as cfg
import store
from config import ROOT

RES = ("Ux", "Uy", "Uz", "p", "k", "epsilon")


def _c(id_, label, status, detail):
    return dict(id=id_, label=label, status=status, detail=detail)


def _worst(items):
    st = [i["status"] for i in items if i["status"] != "na"]
    return "na" if not st else "fail" if "fail" in st else "warn" if "warn" in st else "ok"


def solver_history(log):
    """Residuos iniciais por iteracao (simpleFoam) -> dict campo -> lista; 'it' = iteracoes."""
    if not os.path.exists(log):
        return {}
    txt = open(log, errors="ignore").read()
    h, it = {k: [] for k in RES}, []
    for blk in re.split(r"\nTime = ", txt)[1:]:
        it.append(float(blk.split()[0]))
        for k in RES:
            m = re.search(rf"Solving for {k}, Initial residual = ([\d.e+-]+)", blk)
            h[k].append(float(m.group(1)) if m else None)
    h["it"] = it
    return h


def consistency(res, p):
    out = []
    Vm, Vw, Vg = res.get("V_mesh_L"), res.get("V_working_L"), res.get("V_liquid_geom_L")
    if Vm and Vw:
        e = (Vm - Vw) / Vw * 100
        out.append(_c("volume", "Volume da malha × volume de trabalho geométrico", "ok" if abs(e) <= 3 else "warn" if abs(e) <= 6 else "fail",
                      f"V_malha = {Vm:.3f} L; V_trabalho = {Vw:.3f} L (geométrico {Vg:.3f} L − internos); diferença {e:+.1f} % (discretização da parede/internos)"))
    if "P" in res and "V" in res:
        e = abs(res["P_V"] * res["V"] / res["P"] - 1)
        out.append(_c("pv", "Identidade P/V × V = P", "ok" if e < 1e-6 else "fail", f"P/V usa V_malha = {res['V'] * 1e3:.3f} L; erro relativo {e:.1e}"))
    if "eps_over_PVrho" in res:
        r = res["eps_over_PVrho"]
        out.append(_c("energia", "Balanço de potência: ε̄ × (P/ρV)", "ok" if 0.7 <= r <= 1.15 else "warn" if 0.4 <= r <= 1.5 else "fail",
                      f"ε̄(k-ε) = {res['eps_avg']:.3g} m²/s³; P/(ρV) = {res['P_m']:.3g} W/kg; razão {r:.2f}. "
                      "Diferença esperada: k-ε modela só a turbulência (não inclui dissipação viscosa média, parede com função de parede, "
                      "potência de superfície do eixo). Razão fora de 0,7–1,15 indica malha/funções de parede inadequadas ou campo não convergido."))
    if "U_max" in res and "v_tip" in res:
        r = res["U_max"] / res["v_tip"]
        out.append(_c("umax", "Plausibilidade de |U|máx × v_tip", "ok" if r <= 1.8 else "warn",
                      f"|U|máx = {res['U_max']:.2f} m/s = {r:.2f}·v_tip em r = {res.get('U_max_loc_r_mm', float('nan')):.0f} mm, z = {res.get('U_max_loc_z_mm', float('nan')):.0f} mm "
                      "(valor absoluto, célula, campo estacionário MRF; não é percentil nem transiente)"))
    if "Re" in res and "rho" in res:
        out.append(_c("re", "Re e v_tip reconstituídos", "ok", f"Re = {res['Re']:,.0f}; v_tip = {res['v_tip']:.3f} m/s"))
    if res.get("theta95_tracer") and res.get("theta95"):
        r = res["theta95_tracer"] / res["theta95"]
        out.append(_c("mistura", "θ95 traçador × correlação", "ok" if 0.5 <= r <= 2 else "warn",
                      f"traçador {res['theta95_tracer']:.2f} s (critério global; 95 % do volume: {res.get('theta95_vol') or float('nan'):.2f} s) × correlação {res['theta95']:.2f} s (razão {r:.1f}). "
                      "Diferenças > 2× são esperadas se o critério for o pior ponto, o campo congelado não estiver convergido ou a difusividade uniforme for inadequada; nenhum dos dois é validação."))
    if res.get("physics_mode") == "two_phase" and "t_sim_s" in res:
        tau = p["HL"] / 0.25
        out.append(_c("gas_transiente", "Campo de gás em regime?", "ok" if res["t_sim_s"] >= 5 * tau else "warn",
                      f"t simulado = {res['t_sim_s']:.3g} s; tempo de residência da bolha ≈ {tau:.2f} s (HL/0,25 m/s); regime exige ≳ 5 τ = {5 * tau:.1f} s"))
    return out


def convergence(res, p, case=ROOT):
    out = []
    two = p["physics_mode"] == "two_phase"
    log = os.path.join(case, "log.solver")
    if two:
        txt = open(log, errors="ignore").read() if os.path.exists(log) else ""
        co = [float(x) for x in re.findall(r"Courant Number mean: [\d.e+-]+ max: ([\d.e+-]+)", txt)]
        out.append(_c("nan", "Solver concluído sem NaN/divergência", "ok" if txt and "nan" not in txt.lower() and "End" in txt else "fail",
                      "log.solver: término normal" if "End" in txt else "log.solver incompleto"))
        if co:
            out.append(_c("co", "Courant máximo", "ok" if max(co[-50:]) < 2 else "warn", f"último trecho: {max(co[-50:]):.2f}"))
        return out
    h = solver_history(log)
    if not h or not h["it"]:
        return [_c("res", "Resíduos do simpleFoam", "na", "log.simpleFoam indisponível")]
    last = {k: h[k][-1] for k in RES if h[k] and h[k][-1] is not None}
    mx = max(last.values())
    out.append(_c("res", "Resíduos iniciais finais", "ok" if mx < 1e-3 else "warn" if mx < 1e-2 else "fail",
                  "; ".join(f"{k} {v:.1e}" for k, v in last.items()) + f" após {int(h['it'][-1])} iterações (alvo < 1e-3)"))
    out.append(_c("iter", "Iterações suficientes", "ok" if h["it"][-1] >= 500 else "warn",
                  f"{int(h['it'][-1])} iterações; regime estacionário RANS costuma exigir ≥ 500–1000"))
    return out


VERIF_KEYS = (("Np", "Np", 5.0), ("P_V", "P/V", 5.0), ("U_mean", "|U| médio", 5.0), ("eps_avg", "ε médio", 10.0), ("eps_p90", "ε p90", 15.0),
              ("gamma_p90", "γ̇ p90", 15.0), ("theta95_tracer", "θ95 (traçador)", 15.0), ("kLa_h", "kLa", 15.0))


def gci(f_coarse, f_mid, f_fine, r, Fs=1.25):
    """Grid Convergence Index (Roache) com 3 malhas e razao de refino r constante. Devolve dict ou None se nao-monotono/degenerado."""
    e32, e21 = f_mid - f_coarse, f_fine - f_mid
    if e21 == 0 or e32 == 0 or r <= 1:
        return None
    ratio = e32 / e21
    if ratio <= 0:
        return dict(monotone=False, note="convergência oscilatória: GCI não aplicável")
    p_ = math.log(ratio) / math.log(r)
    if not 0.2 <= p_ <= 6:
        return dict(monotone=True, p=p_, note="ordem observada fora de [0,2; 6]: GCI pouco confiável")
    f_ext = (r ** p_ * f_fine - f_mid) / (r ** p_ - 1)
    return dict(monotone=True, p=p_, gci_fine_pct=Fs * abs(e21 / f_fine) / (r ** p_ - 1) * 100, f_extrap=f_ext)


def verification(p, res):
    """Independencia de malha por VARIAS grandezas (Np, P/V, |U|, epsilon, gamma, theta95, kLa) entre execucoes do mesmo caso fisico
    com cells_Dt diferentes; com >= 3 malhas calcula o GCI (Roache, Fs = 1,25)."""
    key = store.inputs_hash(p)
    rs = [r for r in store.runs(2000, "cfd") if r["inputs_hash"] == key and r["params"]["physics_mode"] == p["physics_mode"]]
    by = {}
    for r in rs:
        by.setdefault(r["params"]["cells_Dt"], r)          # a mais recente de cada malha
    if len(by) < 2:
        return [_c("malha", "Independência de malha", "na", "não verificada: execute o mesmo caso com ao menos 2 valores de 'células ao longo de Dt' (3 para GCI)")]
    ks = sorted(by)
    out = []
    for k, label, tol in VERIF_KEYS:
        v = [by[c]["results"].get(k) for c in ks]
        if v[-1] in (None, 0) or v[-2] is None or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (v[-1], v[-2])):
            continue
        e = abs(v[-1] - v[-2]) / abs(v[-1]) * 100
        det = f"cells_Dt {ks[-2]} → {ks[-1]}: {v[-2]:.4g} → {v[-1]:.4g} (Δ {e:.1f} %; critério < {tol:g} %)"
        st = "ok" if e < tol else "warn" if e < 2 * tol else "fail"
        if len(ks) >= 3 and all(isinstance(x, (int, float)) for x in v[-3:]):
            r_ = ((ks[-1] / ks[-2]) * (ks[-2] / ks[-3])) ** 0.5
            g = gci(v[-3], v[-2], v[-1], r_)
            if g and "gci_fine_pct" in g:
                det += f"; ordem observada p = {g['p']:.2f}, GCI(fina) = {g['gci_fine_pct']:.1f} %"
                if g["gci_fine_pct"] > tol and st == "ok":
                    st = "warn"
            elif g:
                det += "; " + g["note"]
        out.append(_c("malha_" + k, f"Independência de malha: {label}", st, det))
    if not out:
        return [_c("malha", "Independência de malha", "na", "as execuções comparadas não têm as grandezas em comum")]
    if len(ks) < 3:
        out.append(_c("malha_gci", "GCI", "na", "requer ≥ 3 malhas sistematicamente refinadas (razão ~ constante)"))
    return out


def validation(p, res):
    import experimental
    sets = store.experiments()
    if not sets:
        return [_c("exp", "Validação experimental", "na", "sem dados experimentais cadastrados (módulo 4)")]
    cmp = experimental.compare_all(sets, res, p)
    if not cmp["pairs"]:
        return [_c("exp", "Validação experimental", "na", "nenhum ponto experimental na condição simulada (RPM/vvm/volume)")]
    worst = max(abs(x["err_pct"]) for x in cmp["pairs"])
    return [_c("exp", "Concordância com experimento", "ok" if worst < 15 else "warn" if worst < 30 else "fail",
               "; ".join(f"{x['quantity']}: sim {x['sim']:.3g} × exp {x['exp']:.3g} ({x['err_pct']:+.0f} %)" for x in cmp["pairs"]))]


def quality(res, p):
    """Convergencia vem gravada no results (o log pertence a execucao); verificacao/validacao consultam o banco ao vivo."""
    dims = dict(consistencia=consistency(res, p), convergencia=res.get("convergence") or [_c("res", "Convergência", "na", "sem registro")],
                verificacao=verification(p, res), validacao=validation(p, res))
    return {k: dict(status=_worst(v), items=v) for k, v in dims.items()}
