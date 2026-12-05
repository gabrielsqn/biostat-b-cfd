"""Interface Streamlit: parametros -> malha -> solver MPI -> reconstrucao -> KPIs -> video.

    streamlit run app.py
"""
import json
import os
import re
import subprocess
import sys
import time

import streamlit as st

import build_mesh
import config as cfg
import thermo
from config import ROOT

RESULTS, VIDEO = os.path.join(ROOT, "results.json"), os.path.join(ROOT, "biostat_flow.mp4")
PY = sys.executable
NP_RANGE = (8.5, 10.0)                          # literatura: 2 x Rushton, Re turbulento

st.set_page_config(page_title="Biostat B 2 L - CFD", layout="wide")
st.title("Biostat B 2 L - CFD hidrodinamico (OpenFOAM v1912, 360°)")

# ---- entrada ---------------------------------------------------------------------------
P0 = cfg.load()
with st.sidebar:
    st.header("Geometria [mm]")
    g = {k: round(st.number_input(k, value=float(P0[k] * 1e3), step=1.0) / 1e3, 6)
         for k in ("Dt", "HL", "Di", "C1", "C2")}
    cells = st.number_input("Resolução: células ao longo de Dt", value=int(P0["cells_Dt"]), min_value=24, max_value=48,
                            help="32 ≈ 450k células (Np ≈ 8,5); 28 ≈ 300k (mais rápido, Np subestimado)")
    st.header("Operação")
    rpm = st.number_input("RPM", value=float(P0["RPM"]), step=50.0)
    iters = st.number_input("Iterações (simpleFoam)", value=int(P0["endTime"]), step=100)
    nproc = st.number_input("Processos MPI", value=int(P0["nproc"]), min_value=1, max_value=64)
    vvm = st.number_input("Aeração [vvm] (só kLa)", value=float(P0["vvm"]), min_value=0.0, step=0.1)
    st.header("Fluido")
    model = st.selectbox("Modelo Termodinâmico", list(thermo.MODELS), index=list(thermo.MODELS).index(P0["thermo_model"]))
    tp = {}
    for k in thermo.FIELDS[model]:                           # so as entradas relevantes para o modelo escolhido
        label, lo, hi, step = thermo.UI[k]
        tp[k] = st.number_input(label, value=float(min(max(P0[k], lo), hi)), min_value=lo, max_value=hi, step=step, key=f"{model}_{k}")
    reuse = st.checkbox("Reutilizar malha se a geometria não mudou", value=True)
    go = st.button("Executar Simulação", type="primary", use_container_width=True)

params = {**P0, **g, **tp, "thermo_model": model, "cells_Dt": int(cells), "RPM": rpm, "endTime": int(iters),
          "nproc": int(nproc), "vvm": vvm}
try:
    d = cfg.derived(params)
except (ValueError, KeyError) as e:
    st.error(f"Termodinâmica: {e}")
    st.stop()
c = st.columns(6)
c[0].metric("ρ", f"{d['rho']:.1f} kg/m³")
c[1].metric("μ", f"{d['mu_cP']:.3f} cP")
c[2].metric("ν", f"{d['nu']:.3e} m²/s")
c[3].metric("σ", f"{d['sigma'] * 1e3:.1f} mN/m")
c[4].metric("v_tip", f"{d['v_tip']:.2f} m/s")
c[5].metric("Re", f"{d['Re']:,.0f}")
st.caption(d["summary"])
if d["Re"] < 1e4:
    st.warning(f"Re = {d['Re']:,.0f} < 10⁴: fora do regime turbulento em que k-ε com função de parede e o Np de Rushton são válidos.")


# ---- execucao --------------------------------------------------------------------------
def run_solver(bar, label):
    """simpleFoam em MPI; barra de progresso lendo 'Time = N' do log."""
    proc = cfg.popen_of(cfg.solver_cmd(params), "log.simpleFoam")
    while proc.poll() is None:
        try:
            it = re.findall(r"^Time = (\d+)", open(os.path.join(ROOT, "log.simpleFoam")).read(), re.M)
            if it:
                bar.progress(min(int(it[-1]) / params["endTime"], 1.0), text=f"{label}: iteração {it[-1]}/{params['endTime']}")
        except OSError:
            pass
        time.sleep(1.0)
    if proc.returncode:
        raise RuntimeError("simpleFoam falhou (ver log.simpleFoam)")


def pipeline():
    steps = ["Malha", "Decomposição", "Solver MPI", "Reconstrução", "KPIs", "Vídeo"]
    status = st.status("Executando...", expanded=True)
    bar = st.progress(0.0)

    def step(i):
        status.update(label=f"Etapa {i + 1}/{len(steps)}: {steps[i]}")
        bar.progress(i / len(steps), text=steps[i])

    step(0)
    if reuse and build_mesh.mesh_ready(params):
        build_mesh.build(params, run=False)
        build_mesh.clean_run()
        status.write("Malha reutilizada (geometria inalterada).")
    else:
        meta = build_mesh.build(params)
        status.write(f"Malha: {meta['cells']:,} células, não-ortogonalidade máx. {meta['maxNonOrtho']:.1f}°")
    step(1)
    cfg.run_of("decomposePar -force", "log.decomposePar")
    step(2)
    run_solver(bar, steps[2])
    step(3)
    cfg.run_of("reconstructPar -latestTime", "log.reconstructPar")
    step(4)
    subprocess.run([PY, "post_process.py", "--kpis"], cwd=ROOT, check=True, capture_output=True)
    step(5)
    subprocess.run(["xvfb-run", "-a", PY, "post_process.py", "--video"], cwd=ROOT, check=True, capture_output=True)
    bar.progress(1.0, text="Concluído")
    status.update(label="Concluído", state="complete", expanded=False)


if go:
    try:
        errs = cfg.validate(params)
        if errs:
            st.error("Parâmetros inválidos: " + "; ".join(errs))
        else:
            pipeline()
    except Exception as e:                                           # mostra o FOAM FATAL na tela
        st.error(f"Falha: {e}")
        if isinstance(e, subprocess.CalledProcessError):
            st.code((e.stderr or b"").decode()[-1500:])

# ---- resultados ------------------------------------------------------------------------
if os.path.exists(RESULTS):
    r = json.load(open(RESULTS))
    st.subheader("Resultados")
    k = st.columns(5)
    ok = NP_RANGE[0] <= r["Np"] <= NP_RANGE[1]
    k[0].metric("Np", f"{r['Np']:.2f}", "na faixa 8,5–10" if ok else "fora de 8,5–10", delta_color="normal" if ok else "inverse")
    k[1].metric("Potência P", f"{r['P']:.2f} W")
    k[2].metric("P/V", f"{r['P_V']:.0f} W/m³", f"{r['P_m']:.2f} W/kg", delta_color="off")
    k[3].metric("max |U|", f"{r['U_max']:.2f} m/s", f"{r['U_max'] / r['v_tip']:.2f} × v_tip", delta_color="off")
    k[4].metric("⟨ε⟩ volumétrico", f"{r['eps_avg']:.2f} m²/s³")
    st.caption("Bioprocesso (P/V sem aeração; ε do RANS)")
    b = st.columns(6)
    b[0].metric("θ95 (Nienow)", f"{r['theta95']:.2f} s")
    b[1].metric("γ̇ = √(ε/ν)", f"{r['gamma_dot']:.0f} s⁻¹")
    b[2].metric("η Kolmogorov", f"{r['eta_K_um']:.1f} µm")
    b[3].metric("d_max / d32 (descarga)", f"{r['dmax_discharge_mm']:.2f} / {r['d32_discharge_mm']:.2f} mm",
                f"ε p90 = {r['eps_p90']:.1f} m²/s³", delta_color="off")
    b[4].metric("d32 médio no tanque", f"{r['d32_mean_mm']:.2f} mm")
    b[5].metric("kLa (Van't Riet)", f"{r['kLa_h']:.0f} h⁻¹", r["kLa_regime"], delta_color="off")
    st.caption(f"Torque: pressão {r['Mz_pressure']:.4f} + viscoso {r['Mz_viscous']:.4f} N·m  |  fluido: {r.get('fluid', '')}")
    with st.expander("Detalhes"):
        st.json(r)
if os.path.exists(VIDEO):
    st.video(VIDEO)
    st.download_button("Baixar biostat_flow.mp4", open(VIDEO, "rb").read(), "biostat_flow.mp4", "video/mp4")
