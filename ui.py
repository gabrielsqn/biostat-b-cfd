"""Pecas de UI do app: croqui 2D vivo e painel de resultados."""
import json
import math
import os

import streamlit as st

import config as cfg
import post_process as pp
from config import ROOT

NP_1 = dict(rushton=(4.25, 5.0), pitched_blade=(1.2, 1.8))          # Np por impelidor, Re turbulento (literatura)


def sketch(p):
    """Corte meridional: nivel (HL0 -> HLf no fed-batch), chicanas, impelidores e anel aspersor."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon, Rectangle
    Dt, HL, Di = (p[k] * 1e3 for k in ("Dt", "HL", "Di"))
    fed = p["operation_mode"] == "fed_batch"
    HL0, HLf = (cfg.HL_from_V(p["Dt"], p[k]) * 1e3 for k in ("V0_L", "Vf_L"))
    top = max(HL, HLf) if fed else HL
    zs = [c * 1e3 for c in cfg.impeller_heights(p)]
    rs, wb, bh, R = 0.11 * Di, Dt / 10, Di / 5, Dt / 2
    fig, ax = plt.subplots(figsize=(4.8, 5.4), dpi=110)
    ax.add_patch(Rectangle((-R, 0), Dt, top * 1.08, fc="none", ec="k", lw=2))
    ax.add_patch(Rectangle((-R, 0), Dt, HL0 if fed else HL, fc="#cfe5f7", ec="none"))
    ax.axhline(HL0 if fed else HL, color="#2c7fb8", lw=1)
    if fed:
        ax.add_patch(Rectangle((-R, HL0), Dt, HLf - HL0, fc="#e6f1fa", ec="none", hatch="///", alpha=0.6))
        ax.axhline(HLf, color="#2c7fb8", lw=1, ls="--")
        ax.text(R - 3, HL0 - 6, f"HL0 = {HL0:.0f}", ha="right", fontsize=7, color="#2c7fb8")
        ax.text(R - 3, HLf + 2, f"HLf = {HLf:.0f}", ha="right", fontsize=7, color="#2c7fb8")
    n = int(p["n_baffles"])
    for k in range(n):                                       # chicanas projetadas em y = 0 (4: 45°; 3: 30°)
        th = math.radians((45 if n == 4 else 30) + 360 / n * k)
        x0, x1 = sorted((math.cos(th) * (R - wb), math.cos(th) * R))
        ax.add_patch(Rectangle((x0, 0), x1 - x0, top * 1.08, fc="#9aa5b1", ec="k", lw=0.5, alpha=0.5))
    ax.add_patch(Rectangle((-rs, zs[0] - bh / 2), 2 * rs, top * 1.1 - zs[0], fc="#6b7683", ec="k", lw=0.6))
    for zc in zs:
        if p["impeller_type"] == "rushton":
            ax.add_patch(Rectangle((-Di / 2, zc - bh / 2), Di, bh, fc="#444", ec="k", lw=0.5))
            ax.add_patch(Rectangle((-0.375 * Di, zc - 0.02 * Di), 0.75 * Di, 0.04 * Di, fc="#222", ec="k"))
        else:
            for s in (-1, 1):                                # pas a 45° (corte: paralelogramo)
                x0, x1, h = s * rs, s * Di / 2, 0.6 * bh
                ax.add_patch(Polygon([(x0, zc - h), (x1, zc), (x1, zc + 2 * h), (x0, zc + h)], fc="#444", ec="k", lw=0.5))
    on = p["physics_mode"] == "two_phase"                    # aspersor: ring de secao quadrada
    r0, sw, zt = p["sparger_diameter_mm"] / 2, 0.05 * Dt, p["sparger_height_mm"]
    for s in (-1, 1):
        ax.add_patch(Rectangle((s * r0 - sw / 2, zt - sw), sw, sw, fc="#d98c1f" if on else "none", ec="#d98c1f", lw=1.2, ls="-" if on else ":"))
        if on:
            ax.annotate("", (s * r0, zt + 14), (s * r0, zt), arrowprops=dict(arrowstyle="->", color="#d98c1f", lw=1))
    ax.text(0, zt - sw - 7, "aspersor" + ("" if on else " (inativo)"), ha="center", fontsize=7, color="#a86a10")
    dim = dict(arrowstyle="<->", lw=0.8, color="#b03a2e")
    ax.annotate("", (-R, -9), (R, -9), arrowprops=dim)
    ax.text(0, -17, f"Dt = {Dt:.0f} mm", ha="center", fontsize=8)
    ax.annotate("", (R + 6, 0), (R + 6, HL), arrowprops=dim)
    ax.text(R + 8, HL / 2, f"HL = {HL:.0f}", rotation=90, va="center", fontsize=8)
    for i, z in enumerate(zs):
        ax.annotate("", (-R - 6 - 10 * i, 0), (-R - 6 - 10 * i, z), arrowprops=dim)
        ax.text(-R - 8 - 10 * i, z / 2, f"C{i + 1} = {z:.0f}", rotation=90, va="center", ha="right", fontsize=8)
    ax.set_xlim(-R - 30, R + 18)
    ax.set_ylim(-26, top * 1.1)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(f"{int(p['n_impellers'])}× {'Rushton' if p['impeller_type'] == 'rushton' else 'pás 45°'} ({int(p['n_blades'])} pás) · "
                 f"{n} chicanas", fontsize=8)
    fig.tight_layout()
    plt.close(fig)
    return fig


def dl(label, path, mime):
    st.download_button(label, open(path, "rb").read(), os.path.basename(path), mime)


def show_results(p):
    rf = os.path.join(ROOT, "results.json")
    if os.path.exists(rf):
        r = json.load(open(rf))
        st.subheader("Resultados")
        st.caption(f"Fluido: {r.get('fluid', '')} · {r.get('physics_mode', 'single_phase')} · {r.get('RPM', p['RPM']):g} rpm")
        n1 = r.get("n_impellers", p["n_impellers"])
        lo, hi = (x * n1 for x in NP_1[r.get("impeller_type", p["impeller_type"])])
        k = st.columns(5)
        ok = lo <= r["Np"] <= hi
        k[0].metric("Np", f"{r['Np']:.2f}", f"na faixa {lo:.1f}–{hi:.1f}" if ok else f"fora de {lo:.1f}–{hi:.1f}",
                    delta_color="normal" if ok else "inverse")
        k[1].metric("Potência P", f"{r['P']:.2f} W")
        k[2].metric("P/V", f"{r['P_V']:.0f} W/m³", f"{r['P_m']:.2f} W/kg", delta_color="off")
        k[3].metric("max |U|", f"{r['U_max']:.2f} m/s", f"{r['U_max'] / r['v_tip']:.2f} × v_tip", delta_color="off")
        k[4].metric("⟨ε⟩", f"{r['eps_avg']:.2f} m²/s³")
        b = st.columns(6)
        b[0].metric("θ95", f"{r['theta95']:.2f} s")
        b[1].metric("γ̇ = √(ε/ν)", f"{r['gamma_dot']:.0f} s⁻¹")
        b[2].metric("η Kolmogorov", f"{r['eta_K_um']:.1f} µm")
        b[3].metric("d32 descarga", f"{r['d32_discharge_mm']:.2f} mm")
        b[4].metric("kLa", f"{r['kLa_h']:.0f} h⁻¹", r["kLa_regime"], delta_color="off")
        if "alpha_g_pct" in r:
            b[5].metric("Holdup ᾱg", f"{r['alpha_g_pct']:.2f} %", f"d32 {r['d32_bubble_mm']:.2f} mm", delta_color="off")
            st.caption(f"t simulado = {r['t_sim_s']:.3g} s (não converge a regime em tempos curtos) · kLa Van't Riet (referência) = {r['kLa_vantriet_h']:.0f} h⁻¹")
        if "t_micromix_ms" in r:
            f = st.columns(3)
            f[0].metric("Micromistura no ponto de alimentação", f"{r['t_micromix_ms']:.0f} ms")
            f[1].metric("ε no ponto", f"{r['eps_feed']:.3g} m²/s³")
            f[2].metric("Duração da alimentação", f"{r['feed_duration_h']:.1f} h")
        tabs = st.tabs(["Artigo (300 DPI)", "Perfis radiais", "Gás-líquido", "Vídeo 3D", "JSON"])
        for t, f, mime in ((tabs[0], pp.FIG_PUB, "image/png"), (tabs[1], pp.FIG_PROF, "image/png"), (tabs[2], pp.FIG_MULTI, "image/png")):
            with t:
                if os.path.exists(f):
                    st.image(f, width="stretch")
                    dl(f"Baixar {os.path.basename(f)}", f, mime)
        with tabs[3]:
            if os.path.exists(pp.VIDEO):
                st.video(pp.VIDEO)
        with tabs[4]:
            st.json(r, expanded=False)
    if os.path.exists(pp.CSV_SWEEP):
        st.subheader("Varredura de RPM")
        import csv
        st.dataframe(list(csv.DictReader(open(pp.CSV_SWEEP))), width="stretch")
        if os.path.exists(pp.FIG_SWEEP):
            st.image(pp.FIG_SWEEP, width=800)
            dl("Baixar biostat_rpm_sweep.png", pp.FIG_SWEEP, "image/png")
        dl("Baixar CSV", pp.CSV_SWEEP, "text/csv")
    t0, tf = (os.path.join(ROOT, f"results_{w}.json") for w in ("t0", "tf"))
    if os.path.exists(t0) and os.path.exists(tf):
        st.subheader("Fed-Batch: início vs. fim")
        a, b = json.load(open(t0)), json.load(open(tf))
        keys = ["HL", "mu_cP", "Re", "Np", "P_V", "kLa_h", "theta95", "gamma_dot", "eta_K_um", "t_micromix_ms", "feed_duration_h"]
        st.dataframe({"Grandeza": keys, "t0": [f"{a.get(k, float('nan')):.4g}" for k in keys],
                      "tf": [f"{b.get(k, float('nan')):.4g}" for k in keys]}, width="stretch", hide_index=True)
