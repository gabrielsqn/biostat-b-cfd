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


def verification(p, res):
    """Independencia de malha: compara Np entre malhas (cells_Dt diferentes) do mesmo caso fisico, no banco de execucoes."""
    key = store.inputs_hash(p)
    rs = [r for r in store.runs(2000, "cfd") if r["inputs_hash"] == key and r["params"]["physics_mode"] == p["physics_mode"]]
    by = {}
    for r in rs:
        by.setdefault(r["params"]["cells_Dt"], r)          # a mais recente de cada malha
    if len(by) < 2:
        return [_c("malha", "Independência de malha", "na", "não verificada: execute o mesmo caso com ao menos 2 valores de 'células ao longo de Dt'")]
    ks = sorted(by)
    a, b = by[ks[-2]]["results"]["Np"], by[ks[-1]]["results"]["Np"]
    e = abs(b - a) / b * 100
    return [_c("malha", "Independência de malha (Np)", "ok" if e < 5 else "warn" if e < 10 else "fail",
               f"cells_Dt {ks[-2]} → {ks[-1]}: Np {a:.2f} → {b:.2f} (Δ {e:.1f} %); critério < 5 %")]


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
