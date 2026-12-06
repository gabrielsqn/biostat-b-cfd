"""Verificacao numerica automatizada: API + analytic.py + feeding.py + trajectory.py contra 4 benchmarks de referencia.
Saida: tabela Markdown (Esperado x Calculado) em benchmark_report.md e no resumo do job. Codigo de saida != 0 se algum item FALHAR."""
import json
import math
import os
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
os.environ["BIOSTAT_DB"] = os.path.join(tempfile.mkdtemp(), "bench.db")

from fastapi.testclient import TestClient

import analytic
import bioprocess
import config as cfg
import feeding
import server
import trajectory
import validation

c = TestClient(server.app)
ROWS = []


def add(bench, quantity, expected, got, tol_pct, unit="", source="", note=""):
    """tol_pct: tolerancia relativa [%]; expected/got numericos ou booleanos/texto (igualdade)."""
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        err = abs(got - expected) / abs(expected) * 100 if expected else abs(got)
        ok = err <= tol_pct
        e_s, g_s, er_s = f"{expected:.4g}", f"{got:.4g}", f"{err:.2f} %"
    else:
        ok, e_s, g_s, er_s = (expected == got), str(expected), str(got), "—"
    ROWS.append(dict(bench=bench, q=quantity, exp=e_s, got=g_s, unit=unit, err=er_s, tol=f"{tol_pct:g} %" if isinstance(expected, (int, float)) and not isinstance(expected, bool) else "exato",
                     ok=ok, src=source, note=note))


def post(url, **b):
    r = c.post(url, json=b)
    assert r.status_code == 200, (url, r.status_code, r.text[:300])
    return r.json()


def item(res, key):
    return next(i for i in res["items"] if i["key"] == key)


# ============================================================ Benchmark 1: agua, 2x Rushton, 800 rpm, 1 vvm
B1 = dict(cfg.DEFAULTS, thermo_model="water_iapws", T_C=30.0, Dt=0.130, HL=0.150, Di=0.053, C1=0.045, C2=0.105, RPM=800.0, vvm=1.0,
          n_impellers=2, impeller_type="rushton", rheology="newtonian")
th = post("/api/thermo", **B1)
an = post("/api/analytic", params=B1, level=2)
ge = post("/api/geometry", **B1)
N, Di = 800 / 60, 0.053
add("1", "v_tip = π N Di", 2.22, th["v_tip"], 0.5, "m/s", "API /api/thermo")
add("1", "Re = ρ N Di² / μ", 4.68e4, th["Re"], 1.0, "–", "API /api/thermo", f"água 30 °C: ρ={th['rho']:.1f}, μ={th['mu_cP']:.3f} cP")
Np1 = item(an, "Np1")["value"]
add("1", "Np por impelidor", 5.0, Np1, 1.0, "–", "analytic.py")
add("1", "P0 total (2 impelidores)", 9.88, item(an, "P_tot")["value"], 1.0, "W", "API /api/analytic", "P = 2·Np·ρ·N³·Di⁵ (f_int = 1: S/Di = 1,13)")
add("1", "V_geom do líquido", 1.991, ge["report"]["V_liquid_geom_L"], 0.1, "L", "API /api/geometry", f"V de trabalho (– internos) = {ge['report']['V_working_L']:.3f} L")
# kLa: sem valor de referencia externo -> reconstruido de forma independente (Michel-Miller + Van't Riet coalescente) como consistencia
V = ge["report"]["V_working_L"] * 1e-3
rho, P0 = th["rho"], item(an, "P_tot")["value"]
Q = 1.0 * V / 60
Pg = min(0.783 * (P0 ** 2 * N * Di ** 3 / Q ** 0.56) ** 0.459, P0)
vs = Q / (math.pi / 4 * 0.13 ** 2)
kla_ref = 0.026 * (Pg / V) ** 0.4 * vs ** 0.5 * 3600
kla = item(an, "kLa")
add("1", "kLa (Van't Riet, coalescente)", kla_ref, kla["value"], 0.5, "1/h", "analytic.py", f"referência recalculada de forma independente (não é valor externo); validade: {kla['validity']}")
add("1", "kLa dentro da faixa de validade", True, kla["in_domain"], 0, "", "analytic.py", "água, Re turbulento, X = 0")

# ============================================================ Benchmark 2: lei da potencia
B2 = dict(cfg.DEFAULTS, thermo_model="manual", rho_manual=1020.0, mu_cP_manual=1.0, rheology="power_law", K_Pa_sn=0.15, n_flow=0.70, tau0_Pa=0.0,
          Dt=0.130, HL=0.150, Di=0.053, RPM=600.0, vvm=0.0, impeller_type="rushton")
th2 = post("/api/thermo", **B2)
an2 = post("/api/analytic", params=B2, level=2)
gmo = analytic.KS["rushton"] * (600 / 60)
add("2", "γ̇_MO = ks·N (ks = 11,5)", 115.0, gmo, 0.1, "1/s", "analytic.py")
add("2", "μ_ap = K γ̇^(n−1)", 36.1, th2["mu_app_cP"], 0.5, "cP", "API /api/thermo")
Re2 = item(an2, "Re")
add("2", "Re (μ_ap)", 793.0, Re2["value"], 0.5, "–", "API /api/analytic")
add("2", "Regime turbulento (Re ≥ 1e4)?", False, Re2["in_domain"], 0, "", "API /api/analytic", "esperado: NÃO turbulento → correlações turbulentas sinalizadas")
add("2", "Aviso de faixa de validade emitido", True, any("Reynolds" in w or "Re" in w for w in an2["warnings"]), 0, "", "API /api/analytic", "; ".join(an2["warnings"])[:160])

# ============================================================ Benchmark 3: fed-batch com pulso
feeds = [dict(substrate="methanol", strategy="constant", F0=15.0, Sf=500.0, t_start=0.0, t_end=20.0),
         dict(substrate="methanol", strategy="pulses", F0=0.0, Sf=500.0, pulses=[dict(t=10.0, V_mL=50.0)])]
sim = feeding.simulate(feeds, 1.0, S0=None, X_of_t=lambda t: 0.0, qS={"methanol": 0.0}, t_end=20.0, n=41)
add("3", "V(20 h)", 1.350, sim["V_L"][-1], 0.01, "L", "feeding.py", "1,0 + 15 mL/h·20 h + 50 mL")
add("3", "S(20 h), qS = 0", 129.63, sim["S"]["methanol"][-1], 0.05, "g/L", "feeding.py", "(150 g + 25 g) / 1,350 L")
i10 = [k for k, t in enumerate(sim["t"]) if abs(t - 10.0) < 1e-9]
step = sim["V_L"][i10[-1]] - sim["V_L"][i10[0]] if len(i10) >= 2 else float("nan")
add("3", "Degrau de volume em t = 10 h", 0.050, step, 0.1, "L", "feeding.py", f"{len(i10)} registros em t = 10 h (antes/depois do pulso)")
add("3", "Massa alimentada (20 h)", 175.0, sim["fed_g"]["methanol"][-1], 0.05, "g", "feeding.py")
api_f = post("/api/feeding", params=B1, feeds=feeds, V0_L=1.0, t_end=20.0, n=41, qS={"methanol": 0.0})
add("3", "V(20 h) via API /api/feeding", 1.350, api_f["V_L"][-1], 0.01, "L", "API /api/feeding")
add("3", "S(20 h) via API /api/feeding", 129.63, api_f["S"]["methanol"][-1], 0.05, "g/L", "API /api/feeding")
P3 = dict(B1, operation_mode="fed_batch", V0_L=1.0, Vf_L=1.35, C2=0.105, methanol_wt=0.0, biomass_gL=0.0)
fr = [dict(t_h=0.0, V_L=1.0, biomass_gL=0.0, methanol_wt=0.0, glycerol_wt=0.0, T_C=30.0, RPM=800.0, vvm=1.0),
      dict(t_h=20.0, V_L=1.35, biomass_gL=0.0, methanol_wt=0.0, glycerol_wt=0.0, T_C=30.0, RPM=800.0, vvm=1.0)]
tr = post("/api/trajectory", params=P3, frames=fr, n=41, qO2=2.5, DO_pct=30.0, feeds=feeds, qS={"methanol": 0.0})
rows = tr["rows"]
add("3", "V(20 h) via /api/trajectory", 1.350, rows[-1]["V_L"], 0.01, "L", "API /api/trajectory", "volume vem do balanço de massa, não do ponto-chave")
add("3", "Bloqueio geométrico em t = 0 (C2 = 105 mm)", "geom_invalid", rows[0]["status"], 0, "", "API /api/trajectory", rows[0].get("error", ""))
g0 = post("/api/geometry", **P3)
add("3", "Bloqueio em t0 via /api/geometry", True, any(m["state"] == "t0" for m in g0["blocking"]), 0, "", "API /api/geometry")
tf_blocked = any(m["state"] == "tf" for m in g0["blocking"])
add("3", "[achado] estado tf (V = 1,35 L, HL = 101,7 mm) também bloqueado?", "informativo", "sim" if tf_blocked else "não", 0, "", "API /api/geometry",
    "C2 = 105 mm + pá 5,3 mm = 110 mm > HL 101,7 mm: o impelidor superior fica emerso também em tf" if tf_blocked else "")
ROWS[-1]["ok"] = True
add("3", "HTTP 422 ao iniciar CFD com t0 bloqueado", 422, c.post("/api/jobs", json=dict(params=P3, kind="run")).status_code, 0, "", "API /api/jobs")

# ============================================================ Benchmark 4: OTR / OUR
T, DO, KLA, X, QO2 = 30.0, 30.0, 120.0, 40.0, 2.5
cstar = bioprocess.o2_saturation_mmolL(T)
otr = KLA * cstar * (1 - DO / 100)
our = bioprocess.qO2("k_phaffii", "default", "constant", QO2) * X
add("4", "C* (O₂ no ar, 30 °C)", 0.2357, cstar, 2.0, "mmol/L", "bioprocess.py", "referência: 7,56 mg/L (Benson & Krause) ÷ 32; o ajuste polinomial do código dá 7,44 mg/L")
add("4", "OTR = kLa (C* − C_L)", 19.8, otr, 2.0, "mmol/(L·h)", "bioprocess.py", f"kLa = {KLA:g} 1/h, DO = {DO:g} %")
add("4", "OUR = qO₂·X", 100.0, our, 0.01, "mmol/(L·h)", "bioprocess.py")
add("4", "OTR/OUR", 0.20, otr / our, 3.0, "–", "bioprocess.py", "< 1 → limitação global de O₂")
P4 = dict(B1, thermo_model="manual", operation_mode="fed_batch", n_impellers=1, V0_L=1.2, Vf_L=1.9, T_C=30.0, biomass_gL=40.0, biomass_gL_f=40.0)
fr4 = [dict(t_h=0.0, V_L=1.2, biomass_gL=40.0, methanol_wt=0.0, glycerol_wt=0.0, T_C=30.0, RPM=800.0, vvm=1.0),
       dict(t_h=10.0, V_L=1.9, biomass_gL=40.0, methanol_wt=0.0, glycerol_wt=0.0, T_C=30.0, RPM=800.0, vvm=1.0)]
t4 = post("/api/trajectory", params=P4, frames=fr4, n=3, qO2=QO2, DO_pct=DO)
r4 = next(r for r in t4["rows"] if "OTR" in r)
add("4", "trajectory.py: OUR (X = 40, qO₂ = 2,5)", 100.0, r4["OUR"], 0.01, "mmol/(L·h)", "API /api/trajectory")
add("4", "trajectory.py: OTR = kLa_calc·C*·(1−DO)", r4["kLa"] * cstar * 0.7, r4["OTR"], 0.01, "mmol/(L·h)", "API /api/trajectory", f"kLa calculado pelo módulo = {r4['kLa']:.1f} 1/h (≠ 120 do benchmark)")
add("4", "trajectory.py: status do ponto (X = 40 g/L)", "out_of_domain", r4["status"], 0, "", "API /api/trajectory", "kLa por Van't Riet fora da faixa (X > 20 g/L): OTR indicativo")

# ============================================================ saida
nfail = sum(not r["ok"] for r in ROWS)
md = ["# Verificação numérica — Esperado × Calculado", "",
      f"**{len(ROWS) - nfail}/{len(ROWS)} aprovados**" + ("" if not nfail else f" · **{nfail} FALHA(S)**"), "",
      "| Bench | Grandeza | Esperado | Calculado | Δ rel. | Tol. | Unid. | Resultado | Fonte | Nota |", "|---|---|---|---|---|---|---|---|---|---|"]
for r in ROWS:
    md.append(f"| {r['bench']} | {r['q']} | {r['exp']} | {r['got']} | {r['err']} | {r['tol']} | {r['unit']} | {'✅' if r['ok'] else '❌'} | {r['src']} | {r['note']} |".replace("\n", " "))
out = "\n".join(md)
open(os.path.join(ROOT, "benchmark_report.md"), "w").write(out + "\n")
json.dump(ROWS, open(os.path.join(ROOT, "benchmark_report.json"), "w"), indent=1, ensure_ascii=False)
print(out)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    open(os.environ["GITHUB_STEP_SUMMARY"], "a").write(out + "\n")
sys.exit(1 if nfail else 0)
