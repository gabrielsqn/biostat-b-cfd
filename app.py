"""Interface Streamlit: parametros -> malha -> solver MPI -> reconstrucao -> KPIs -> video.

    streamlit run app.py
"""
import json
import math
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
FIG_PUB, FIG_PROF = (os.path.join(ROOT, f) for f in ("biostat_publication.png", "biostat_radial_profiles.png"))

st.set_page_config(page_title="Biostat B 2 L - CFD", layout="wide")
st.title("Biostat B 2 L - CFD hidrodinamico (OpenFOAM v1912, 360°)")

# ---- entrada (abas tematicas) -----------------------------------------------------------
# faixas usuais de biorreatores agitados (Rushton duplo): (lo, hi)
RATIOS = {"Di/Dt": (0.30, 0.50), "HL/Dt": (1.0, 2.0), "C1/Dt": (0.20, 0.50), "ΔC/Di": (1.0, 3.0)}


def sketch(g):
    """Croqui 2D do vaso (corte meridional) com cotas, nivel, eixo, 4 chicanas e 2 Rushton."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    Dt, HL, Di, C1, C2 = (g[k] * 1e3 for k in ("Dt", "HL", "Di", "C1", "C2"))
    rs, wb, tb, bh = 0.11 * Di, Dt / 10, Dt * 2 / 130, Di / 5
    fig, ax = plt.subplots(figsize=(4.6, 5.2), dpi=110)
    ax.add_patch(Rectangle((-Dt / 2, 0), Dt, HL * 1.08, fc="none", ec="k", lw=2))
    ax.add_patch(Rectangle((-Dt / 2, 0), Dt, HL, fc="#cfe5f7", ec="none"))                 # liquido
    ax.axhline(HL, color="#2c7fb8", lw=1)
    cs = math.cos(math.radians(45))
    for sgn in (-1, 1):                                                                      # 4 chicanas a 45° projetadas no plano (2 por lado, sobrepostas)
        x0, x1 = sorted((sgn * (Dt / 2 - wb) * cs, sgn * Dt / 2 * cs))
        ax.add_patch(Rectangle((x0, 0), x1 - x0, HL * 1.08, fc="#9aa5b1", ec="k", lw=0.6, alpha=0.55))
    ax.add_patch(Rectangle((-rs, C1 - bh / 2), 2 * rs, HL * 1.1 - C1, fc="#6b7683", ec="k", lw=0.6))   # eixo
    for zc in (C1, C2):
        ax.add_patch(Rectangle((-Di / 2, zc - bh / 2), Di, bh, fc="#444", ec="k", lw=0.5))   # pas Rushton
        ax.add_patch(Rectangle((-0.375 * Di, zc - 0.02 * Di), 0.75 * Di, 0.04 * Di, fc="#222", ec="k"))   # disco
    dim = dict(arrowstyle="<->", lw=0.8, color="#b03a2e")
    ax.annotate("", (-Dt / 2, -9), (Dt / 2, -9), arrowprops=dim); ax.text(0, -16, f"Dt = {Dt:.0f} mm", ha="center", fontsize=8)
    ax.annotate("", (Dt / 2 + 6, 0), (Dt / 2 + 6, HL), arrowprops=dim); ax.text(Dt / 2 + 8, HL / 2, f"HL = {HL:.0f}", rotation=90, va="center", fontsize=8)
    ax.annotate("", (-Dt / 2 - 6, 0), (-Dt / 2 - 6, C1), arrowprops=dim); ax.text(-Dt / 2 - 8, C1 / 2, f"C1 = {C1:.0f}", rotation=90, va="center", ha="right", fontsize=8)
    ax.annotate("", (-Dt / 2 - 16, 0), (-Dt / 2 - 16, C2), arrowprops=dim); ax.text(-Dt / 2 - 18, C2 / 2, f"C2 = {C2:.0f}", rotation=90, va="center", ha="right", fontsize=8)
    ax.annotate("", (-Di / 2, C2 + 9), (Di / 2, C2 + 9), arrowprops=dim); ax.text(0, C2 + 13, f"Di = {Di:.0f}", ha="center", fontsize=8)
    ax.text(Dt / 2 - 3, HL + 2, "nível", ha="right", fontsize=7, color="#2c7fb8")
    ax.set_xlim(-Dt / 2 - 28, Dt / 2 + 18); ax.set_ylim(-24, HL * 1.1); ax.set_aspect("equal"); ax.axis("off")
    fig.tight_layout()
    return fig


P0 = cfg.load()
t_geo, t_fluid, t_op = st.tabs(["1 · Vaso & Impelidores", "2 · Pacote Termodinâmico & Fluido", "3 · Operação & Solver"])

with t_geo:
    col_in, col_sk = st.columns([1, 1])
    with col_in:
        st.caption("Dimensões [mm]")
        c1, c2 = st.columns(2)
        g = {}
        for i, k in enumerate(("Dt", "HL", "Di", "C1", "C2")):
            g[k] = round((c1, c2)[i % 2].number_input(k, value=float(P0[k] * 1e3), step=1.0) / 1e3, 6)
        vals = {"Di/Dt": g["Di"] / g["Dt"], "HL/Dt": g["HL"] / g["Dt"], "C1/Dt": g["C1"] / g["Dt"], "ΔC/Di": (g["C2"] - g["C1"]) / g["Di"]}
        st.caption("Razões adimensionais (faixa usual de biorreatores agitados)")
        cols = st.columns(4)
        for col, (k, v) in zip(cols, vals.items()):
            lo, hi = RATIOS[k]
            col.metric(k, f"{v:.2f}", f"{'🟢 ok' if lo <= v <= hi else '🟠 fora'} [{lo:g}–{hi:g}]", delta_color="off")
        for e in cfg.validate({**P0, **g}):
            if "termodin" not in e:
                st.warning(e)
    with col_sk:
        fig = sketch(g)
        st.pyplot(fig)
        import matplotlib.pyplot as plt
        plt.close(fig)

with t_fluid:
    col_sel, col_tab = st.columns([1, 1])
    with col_sel:
        model = st.selectbox("Modelo termodinâmico", list(thermo.MODELS), index=list(thermo.MODELS).index(P0["thermo_model"]))
        tp = {}
        for k in thermo.FIELDS[model]:                           # so as entradas relevantes para o modelo escolhido
            label, lo, hi, step = thermo.UI[k]
            tp[k] = st.number_input(label, value=float(min(max(P0[k], lo), hi)), min_value=lo, max_value=hi, step=step, key=f"{model}_{k}")
    with col_tab:
        st.caption("Propriedades calculadas")
        try:
            th = thermo.compute(model, {**P0, **tp})
        except (ValueError, KeyError) as e:
            st.error(f"Termodinâmica: {e}")
            st.stop()
        st.table({"Propriedade": ["ρ [kg/m³]", "μ [cP]", "ν [m²/s]", "σ [mN/m]"],
                  "Valor": [f"{th['rho']:.1f}", f"{th['mu_cP']:.3f}", f"{th['nu']:.3e}", f"{th['sigma'] * 1e3:.1f}"]})
        st.caption(th["summary"])
        re_slot = st.empty()                                  # alerta de Re (preenchido depois de conhecer RPM)

with t_op:
    c1, c2 = st.columns(2)
    rpm = c1.number_input("RPM", value=float(P0["RPM"]), step=50.0)
    vvm = c2.number_input("Aeração [vvm] (só kLa)", value=float(P0["vvm"]), min_value=0.0, step=0.1)
    with st.expander("Malha & Paralelismo MPI"):
        e1, e2, e3 = st.columns(3)
        cells = e1.number_input("Células ao longo de Dt", value=int(P0["cells_Dt"]), min_value=24, max_value=48,
                                help="32 ≈ 450k células (Np ≈ 8,5); 28 ≈ 300k (mais rápido, Np subestimado)")
        iters = e2.number_input("Iterações (simpleFoam)", value=int(P0["endTime"]), step=100)
        nproc = e3.number_input("Processos MPI", value=int(P0["nproc"]), min_value=1, max_value=64)
        reuse = st.checkbox("Reutilizar malha se a geometria não mudou", value=True)
    go = st.button("Executar Simulação CFD", type="primary", width="stretch")

params = {**P0, **g, **tp, "thermo_model": model, "cells_Dt": int(cells), "RPM": rpm, "endTime": int(iters),
          "nproc": int(nproc), "vvm": vvm}
d = cfg.derived(params)
st.caption(f"v_tip = {d['v_tip']:.2f} m/s  ·  Re = {d['Re']:,.0f}  ·  ν = {d['nu']:.3e} m²/s")
if d["Re"] < 1e4:
    re_slot.warning(f"Re = {d['Re']:,.0f} < 10⁴: regime de transição/laminar — fora do regime turbulento em que k-ε com função de parede e o Np de Rushton são válidos.")
else:
    re_slot.success(f"Re = {d['Re']:,.0f}: regime turbulento")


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
    steps = ["Malha", "Decomposição", "Solver MPI", "Reconstrução", "KPIs", "Figuras e vídeo"]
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
    subprocess.run(["python3", "post_process.py", "--figures"], cwd=ROOT, check=True, capture_output=True)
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
def dl(label, path, mime):
    st.download_button(label, open(path, "rb").read(), os.path.basename(path), mime)


if os.path.exists(RESULTS):
    r = json.load(open(RESULTS))
    st.subheader("Resultados")
    st.caption(f"Fluido da simulação: {r.get('fluid', '')}")
    st.markdown("**Hidrodinâmica**")
    k = st.columns(5)
    ok = NP_RANGE[0] <= r["Np"] <= NP_RANGE[1]
    k[0].metric("Np", f"{r['Np']:.2f}", "na faixa 8,5–10" if ok else "fora de 8,5–10", delta_color="normal" if ok else "inverse")
    k[1].metric("Potência P", f"{r['P']:.2f} W")
    k[2].metric("P/V", f"{r['P_V']:.0f} W/m³", f"{r['P_m']:.2f} W/kg", delta_color="off")
    k[3].metric("max |U|", f"{r['U_max']:.2f} m/s", f"{r['U_max'] / r['v_tip']:.2f} × v_tip", delta_color="off")
    k[4].metric("⟨ε⟩ volumétrico", f"{r['eps_avg']:.2f} m²/s³")
    st.markdown("**Engenharia de bioprocesso** (P/V sem aeração; ε do RANS)")
    b = st.columns(6)
    b[0].metric("θ95 (Nienow)", f"{r['theta95']:.2f} s")
    b[1].metric("γ̇ = √(ε/ν)", f"{r['gamma_dot']:.0f} s⁻¹")
    b[2].metric("η Kolmogorov", f"{r['eta_K_um']:.1f} µm")
    b[3].metric("d32 descarga", f"{r['d32_discharge_mm']:.2f} mm", f"d_max {r['dmax_discharge_mm']:.2f} mm", delta_color="off")
    b[4].metric("d32 médio", f"{r['d32_mean_mm']:.2f} mm")
    b[5].metric("kLa (Van't Riet)", f"{r['kLa_h']:.0f} h⁻¹", r["kLa_regime"], delta_color="off")
    st.caption(f"Torque: pressão {r['Mz_pressure']:.4f} + viscoso {r['Mz_viscous']:.4f} N·m")
    v1, v2, v3, v4 = st.tabs(["Figura Estilo Artigo (300 DPI)", "Perfis Radiais", "Animação 3D (.mp4)", "Tabela & JSON"])
    with v1:
        if os.path.exists(FIG_PUB):
            st.image(FIG_PUB, width="stretch")
            dl("Baixar biostat_publication.png", FIG_PUB, "image/png")
    with v2:
        if os.path.exists(FIG_PROF):
            st.image(FIG_PROF, width=800)
            dl("Baixar biostat_radial_profiles.png", FIG_PROF, "image/png")
    with v3:
        if os.path.exists(VIDEO):
            st.video(VIDEO)
            dl("Baixar biostat_flow.mp4", VIDEO, "video/mp4")
    with v4:
        st.dataframe({"Grandeza": list(r), "Valor": [str(x) for x in r.values()]}, width="stretch", hide_index=True)
        st.json(r, expanded=False)
        dl("Baixar results.json", RESULTS, "application/json")
