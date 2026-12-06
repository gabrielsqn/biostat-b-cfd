"""Interface Streamlit: geometria modular -> fluido/regime -> fisica -> solver MPI -> KPIs, figuras e varreduras.

    streamlit run app.py
"""
import json
import math
import os
import subprocess

import streamlit as st

import config as cfg
import runner
import thermo
import ui
from config import ROOT

st.set_page_config(page_title="Biostat B 2 L - CFD", layout="wide")
st.title("Biostat B 2 L - CFD hidrodinâmico e gás-líquido (OpenFOAM v1912, 360°)")
P0 = cfg.load()
S = st.session_state


def field(label, key, default, **kw):
    """number_input ligado ao session_state (permite que os presets alterem o valor)."""
    S.setdefault(key, default)
    return st.number_input(label, key=key, **kw)


def apply_preset(name):
    """Callback dos botoes de preset: grava as chaves de widget (antes da renderizacao)."""
    pr = thermo.PRESETS[name]
    for k, v in pr.items():
        S[k] = v
    if pr["operation_mode"] == "batch":                                   # batch: volume -> altura de liquido
        S["HL_mm"] = round(cfg.HL_from_V(S.get("Dt_mm", P0["Dt"] * 1e3) / 1e3, pr["V0_L"]) * 1e3, 1)


tab_geo, tab_fluid, tab_op = st.tabs(["1 · Vaso & Internos", "2 · Fluido & Regime", "3 · Física & Operação"])

# ---------------------------------------------------------------- Tab 1: geometria
with tab_geo:
    cin, csk = st.columns(2)
    with cin:
        st.caption("Dimensões [mm]")
        c1, c2 = st.columns(2)
        fed = S.get("operation_mode", P0["operation_mode"]) == "fed_batch"
        mm = {}
        for i, k in enumerate(("Dt", "HL", "Di", "C1", "C2")):
            with (c1, c2)[i % 2]:
                S.setdefault(f"{k}_mm", float(P0[k] * 1e3))
                mm[k] = st.number_input(f"{k}{' (do volume)' if k == 'HL' and fed else ''}", key=f"{k}_mm", step=1.0,
                                        disabled=(k == "HL" and fed))
        g = {k: v / 1e3 for k, v in mm.items()}
        c1, c2, c3, c4 = st.columns(4)
        g["n_impellers"] = c1.selectbox("Impelidores", [1, 2], index=[1, 2].index(P0["n_impellers"]))
        g["impeller_type"] = c2.selectbox("Tipo", ["rushton", "pitched_blade"], index=["rushton", "pitched_blade"].index(P0["impeller_type"]),
                                          format_func=lambda s: "Rushton" if s == "rushton" else "Pás inclinadas 45°")
        g["n_blades"] = c3.selectbox("Pás/impelidor", [3, 4, 6, 8], index=[3, 4, 6, 8].index(P0["n_blades"]))
        g["n_baffles"] = c4.selectbox("Chicanas", [0, 3, 4], index=[0, 3, 4].index(P0["n_baffles"]))
        c1, c2 = st.columns(2)
        g["sparger_diameter_mm"] = c1.number_input("Aspersor: diâmetro do anel [mm]", value=float(P0["sparger_diameter_mm"]), step=1.0)
        g["sparger_height_mm"] = c2.number_input("Aspersor: cota do topo [mm]", value=float(P0["sparger_height_mm"]), step=1.0)
    with csk:
        st.pyplot(ui.sketch({**P0, **g, "operation_mode": S.get("operation_mode", P0["operation_mode"]),
                                "V0_L": S.get("V0_L", P0["V0_L"]), "Vf_L": S.get("Vf_L", P0["Vf_L"]),
                                "physics_mode": S.get("physics_mode", P0["physics_mode"])}))

# ---------------------------------------------------------------- Tab 2: fluido e regime
with tab_fluid:
    S.setdefault("operation_mode", P0["operation_mode"])
    st.radio("Regime de operação", ["batch", "fed_batch"], key="operation_mode", horizontal=True,
             format_func=lambda s: "Batch" if s == "batch" else "Fed-Batch")
    st.caption("Presets de cultivo — *Komagataella phaffii* (1 clique)")
    for col, name in zip(st.columns(3), thermo.PRESETS):
        col.button(name, on_click=apply_preset, args=(name,), width="stretch")
    mode = S["operation_mode"]
    cl, cr = st.columns(2)
    with cl:
        S.setdefault("thermo_model", P0["thermo_model"])
        model = st.selectbox("Modelo termodinâmico", list(thermo.MODELS), key="thermo_model")
        tp = {}
        for k in thermo.FIELDS[model]:
            label, lo, hi, step = thermo.UI[k]
            tp[k] = field(label, k, float(min(max(P0[k], lo), hi)), min_value=lo, max_value=hi, step=step)
        fb = {}
        if mode == "fed_batch":
            st.markdown("**Fed-Batch**")
            a, b = st.columns(2)
            with a:
                fb["V0_L"] = field("V0 [L]", "V0_L", float(P0["V0_L"]), min_value=0.3, max_value=2.0, step=0.1)
                fb["methanol_wt_f"] = field("MeOH final [% m/m]", "methanol_wt_f", float(P0["methanol_wt_f"]), min_value=0.0, max_value=60.0, step=0.1)
                fb["F_feed_mLh"] = field("Alimentação F [mL/h]", "F_feed_mLh", float(P0["F_feed_mLh"]), min_value=0.1, step=1.0)
            with b:
                fb["Vf_L"] = field("Vf [L]", "Vf_L", float(P0["Vf_L"]), min_value=0.3, max_value=2.0, step=0.1)
                fb["biomass_gL_f"] = field("Biomassa final [g/L]", "biomass_gL_f", float(P0["biomass_gL_f"]), min_value=0.0, max_value=120.0, step=5.0)
                fb["feed_point"] = st.selectbox("Ponto de alimentação", ["top_surface", "impeller_discharge"], key="feed_point",
                                                format_func=lambda s: "Superfície (topo)" if s == "top_surface" else "Descarga do impelidor")
            S.setdefault("feed_point", P0["feed_point"])
            S.setdefault("fedbatch_state", P0["fedbatch_state"])
            fb["fedbatch_state"] = st.radio("Estado simulado", ["t0", "tf"], horizontal=True, key="fedbatch_state",
                                            format_func=lambda s: "Início (t0, V0)" if s == "t0" else "Fim (tf, Vf)")
    with cr:
        try:
            th = thermo.compute(model, {**P0, **tp})
        except (ValueError, KeyError) as e:
            st.error(f"Termodinâmica: {e}")
            st.stop()
        st.caption("Propriedades calculadas (estado inicial)")
        st.table({"Propriedade": ["ρ [kg/m³]", "μ [cP]", "ν [m²/s]", "σ [mN/m]"],
                  "Valor": [f"{th['rho']:.1f}", f"{th['mu_cP']:.3f}", f"{th['nu']:.3e}", f"{th['sigma'] * 1e3:.1f}"]})
        st.caption(th["summary"])
        if mode == "fed_batch":
            Dt = g["Dt"]
            st.info(f"HL0 = {cfg.HL_from_V(Dt, fb['V0_L']) * 1e3:.1f} mm → HLf = {cfg.HL_from_V(Dt, fb['Vf_L']) * 1e3:.1f} mm · "
                    f"duração da alimentação ≈ {(fb['Vf_L'] - fb['V0_L']) * 1e3 / fb['F_feed_mLh']:.1f} h")

# ---------------------------------------------------------------- Tab 3: fisica e operacao
with tab_op:
    S.setdefault("physics_mode", P0["physics_mode"])
    phys = st.radio("Modelo físico", ["single_phase", "two_phase"], key="physics_mode", horizontal=True,
                    format_func=lambda s: "Monofásico (simpleFoam, RANS k-ε)" if s == "single_phase"
                    else "Bifásico Euler-Euler ar-líquido (twoPhaseEulerFoam)")
    c1, c2, c3 = st.columns(3)
    rpm = c1.number_input("RPM", value=float(P0["RPM"]), step=50.0)
    vvm = c2.number_input("Aeração [vvm]", value=float(P0["vvm"]), min_value=0.0, step=0.1)
    op = {}
    if phys == "two_phase":
        S.setdefault("drag_model", P0["drag_model"])
        op["drag_model"] = c3.selectbox("Arrasto", ["SchillerNaumann", "Tomiyama"], key="drag_model")
        a, b = st.columns(2)
        op["bubble_d_mm"] = a.number_input("d32 das bolhas [mm] (0 = Hinze)", value=float(P0["bubble_d_mm"]), min_value=0.0, step=0.1)
        op["endTime_2p"] = b.number_input("Tempo físico simulado [s]", value=float(P0["endTime_2p"]), min_value=0.01, step=0.1,
                                         help="Caro: ~2 s de CPU por passo de 1e-4…2e-3 s em 140k células/4 núcleos")
        st.warning("Euler-Euler roda em malha *castellated* (sem snap/camadas) — o solver diverge em malhas ajustadas à superfície. "
                   "Tempos curtos não atingem o estado estacionário do campo de gás.")
    with st.expander("Malha & Paralelismo MPI"):
        e1, e2, e3 = st.columns(3)
        cells = e1.number_input("Células ao longo de Dt", value=int(P0["cells_Dt"]), min_value=16, max_value=48,
                                help="32 ≈ 450k células; 20 ≈ 140k (rápido)")
        iters = e2.number_input("Iterações (simpleFoam)", value=int(P0["endTime"]), step=100)
        nproc = e3.number_input("Processos MPI", value=int(P0["nproc"]), min_value=1, max_value=64)
        reuse = st.checkbox("Reutilizar malha se a geometria não mudou", value=True)
    sw_rpm = st.multiselect("RPM da varredura", [200, 400, 600, 800, 1000, 1200], default=list(runner.SWEEP_RPM))
    b1, b2, b3 = st.columns(3)
    go = b1.button("Executar Simulação CFD", type="primary", width="stretch")
    go_sweep = b2.button("Varredura de RPM", width="stretch")
    go_cmp = b3.button("Comparar Início vs. Fim do Fed-Batch", width="stretch", disabled=S["operation_mode"] != "fed_batch")

params = {**P0, **g, **tp, **fb, **op, "thermo_model": model, "operation_mode": mode, "physics_mode": phys,
          "RPM": rpm, "vvm": vvm, "cells_Dt": int(cells), "endTime": int(iters), "nproc": int(nproc)}
if mode == "batch":
    params["V0_L"] = cfg.V_from_HL(params["Dt"], params["HL"])
sim = cfg.state(params)                                   # estado efetivamente simulado (HL/composicao de t0 ou tf)
d = cfg.derived(sim)
st.caption(f"v_tip = {d['v_tip']:.2f} m/s · Re = {d['Re']:,.0f} · ν = {d['nu']:.3e} m²/s · HL = {sim['HL'] * 1e3:.1f} mm "
           f"({cfg.V_from_HL(sim['Dt'], sim['HL']):.2f} L)")
(st.warning if d["Re"] < 1e4 else st.success)(
    f"Re = {d['Re']:,.0f}: " + ("transição/laminar — fora do regime turbulento do k-ε e dos Np de literatura." if d["Re"] < 1e4 else "regime turbulento"))


# ---------------------------------------------------------------- execucao
def execute(fn, *args):
    errs = cfg.validate(sim)
    if errs:
        st.error("Parâmetros inválidos: " + "; ".join(errs))
        return None
    bar = st.progress(0.0)
    try:
        out = fn(*args, progress=lambda f, t: bar.progress(min(max(f, 0.0), 1.0), text=t))
        bar.progress(1.0, text="Concluído")
        return out
    except Exception as e:
        st.error(f"Falha: {e}")
        if isinstance(e, subprocess.CalledProcessError):
            st.code((e.stderr or b"").decode()[-1500:])


if go:
    execute(lambda progress: runner.run_case(sim, progress, reuse))
if go_sweep:
    execute(lambda progress: runner.rpm_sweep(sim, sorted(sw_rpm), progress))
if go_cmp:
    execute(lambda progress: runner.fed_batch_compare(params, progress))

ui.show_results(params)
