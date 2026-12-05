#!/usr/bin/env python3
"""Pos-processamento do ultimo tempo reconstruido (pyvista): KPIs e video 360 graus.

  python3 post_process.py --kpis                      -> results.json
  xvfb-run -a python3 post_process.py --video         -> biostat_flow.mp4
  python3 post_process.py --figures                   -> biostat_publication.png, biostat_radial_profiles.png
KPIs: torque (pressao + cisalhamento no patch 'impellers', tanque inteiro), P = |Mz|*omega,
Np = P/(rho N^3 Di^5), P/V, Re, v_tip, max|U|, epsilon (media e integral) + bioprocesso():
tempo de mistura, cisalhamento, Kolmogorov, quebra de bolhas (Hinze), kLa (Van't Riet).
"""
import argparse
import json
import math
import os

import warnings

import numpy as np
import pyvista as pv

import config as cfg
from config import ROOT

pv.OFF_SCREEN = True
warnings.filterwarnings("ignore", message="Mean of empty slice")
RESULTS, VIDEO = os.path.join(ROOT, "results.json"), os.path.join(ROOT, "biostat_flow.mp4")
FIG_PUB, FIG_PROF = os.path.join(ROOT, "biostat_publication.png"), os.path.join(ROOT, "biostat_radial_profiles.png")


def blocks(mb):
    """Percorre MultiBlock aninhado -> (nome, bloco)."""
    for k in mb.keys():
        b = mb[k]
        if isinstance(b, pv.MultiBlock):
            yield from blocks(b)
        elif b is not None:
            yield k, b


def load_case(time=None):
    """(malha interna, {'wall','baffles','impellers'}) no tempo pedido (default: ultimo)."""
    foam = os.path.join(ROOT, "biostat.foam")
    open(foam, "a").close()
    r = pv.OpenFOAMReader(foam)
    r.enable_all_patch_arrays()
    r.set_active_time_value(time if time is not None else r.time_values[-1])
    found = dict(blocks(r.read()))
    internal = next(v for k, v in found.items() if k.endswith("internalMesh"))
    patches = {n: next(v for k, v in found.items() if k.split("/")[-1].startswith(n)) for n in ("wall", "baffles", "impellers")}
    patches = {n: (b if isinstance(b, pv.PolyData) else b.extract_surface()) for n, b in patches.items()}
    return internal, patches


def torque(internal, patch, p):
    """Mz [N.m] nos 'impellers': pressao (-p rho n A, n p/ dentro do solido) + cisalhamento de parede."""
    d = cfg.derived(p)
    patch = patch.compute_normals(cell_normals=True, point_normals=False, split_vertices=False,
                                  consistent_normals=False, auto_orient_normals=False)
    n = patch.cell_data["Normals"].copy()
    A = patch.compute_cell_sizes(length=False, area=True, volume=False).cell_data["Area"]
    f = patch.cell_centers().points
    ids = internal.find_closest_cell(f)                                   # celula adjacente a cada face
    c = internal.cell_centers().points[ids]
    flip = np.einsum("ij,ij->i", c - f, n) > 0                            # n deve apontar para fora do fluido
    n[flip] *= -1
    dist = np.maximum(np.abs(np.einsum("ij,ij->i", c - f, n)), 1e-7)
    # pressao cinematica -> Pa; a forca do fluido no corpo tem o sentido de n (fora do fluido)
    Fp = d["rho"] * patch.cell_data["p"][:, None] * n * A[:, None]
    # cisalhamento: rho (nu + nut_parede) (U_c - U_parede)_t / y   (funcao de parede)
    Uw = d["omega"] * np.c_[-f[:, 1], f[:, 0], np.zeros(len(f))]
    dU = internal.cell_data["U"][ids] - Uw
    dUt = dU - np.einsum("ij,ij->i", dU, n)[:, None] * n
    Fv = d["rho"] * (d["nu"] + patch.cell_data["nut"])[:, None] * dUt / dist[:, None] * A[:, None]
    mz = lambda F: float(np.sum(f[:, 0] * F[:, 1] - f[:, 1] * F[:, 0]))
    return mz(Fp), mz(Fv)


def wpercentile(x, w, q):
    """Percentil q (0-100) de x ponderado por w (aqui: volume das celulas)."""
    i = np.argsort(x)
    return float(x[i][np.searchsorted(np.cumsum(w[i]) / w.sum(), q / 100.0)])


def bioprocess(p, d, eps, vol, P_V, P_m):
    """Metricas de bioprocesso a partir do campo local de epsilon, P/V (sem aeracao) e vvm."""
    V, Dt, Di, rho, nu, sig = vol.sum(), p["Dt"], p["Di"], d["rho"], d["nu"], d["sigma"]
    e_bar = float((eps * vol).sum() / V)
    # Hinze-Kolmogorov: d_max = 0.725 (sigma/rho)^0.6 eps^-0.4; d32 ~ 0.6 d_max.
    # eps >= 1e-3 e d_max <= 4 x comprimento capilar evitam valores irreais em zonas quase paradas.
    dmax = lambda e: np.minimum(0.725 * (sig / rho) ** 0.6 * np.maximum(e, 1e-3) ** -0.4,
                                4 * math.sqrt(sig / (rho * 9.81)))
    e90 = wpercentile(eps, vol, 90)                                       # zona de descarga: 10 % do volume com maior eps
    vs = p["vvm"] * V / 60.0 / (math.pi / 4 * Dt ** 2)                    # velocidade superficial do gas [m/s]
    coal = p["salts_gL"] < 5                                              # nao-coalescente se sais >= 5 g/L
    kla = (0.026 * P_V ** 0.4 * vs ** 0.5 if coal else 0.002 * P_V ** 0.7 * vs ** 0.2) * 3600 if vs > 0 else 0.0
    return dict(theta95=5.9 * Dt ** (2 / 3) * P_m ** (-1 / 3) * (Di / Dt) ** (-1 / 3),   # Nienow: Grenville & Nienow (2004)
                gamma_dot=math.sqrt(e_bar / nu), eta_K_um=(nu ** 3 / e_bar) ** 0.25 * 1e6,
                eps_p90=e90, dmax_discharge_mm=float(dmax(e90)) * 1e3, d32_discharge_mm=0.6 * float(dmax(e90)) * 1e3,
                dmax_mean_mm=float((dmax(eps) * vol).sum() / V) * 1e3, d32_mean_mm=0.6 * float((dmax(eps) * vol).sum() / V) * 1e3,
                vs=vs, kLa_h=float(kla), kLa_regime="coalescente" if coal else "nao-coalescente")


def kpis(p, time=None):
    internal, patches = load_case(time)
    d = cfg.derived(p)
    Mp, Mv = torque(internal, patches["impellers"], p)                    # pressao + cisalhamento viscoso
    Mz = Mp + Mv
    P = abs(Mz) * d["omega"]
    vol = internal.compute_cell_sizes(length=False, area=False, volume=True).cell_data["Volume"]
    V = float(vol.sum())
    umag = np.linalg.norm(internal.cell_data["U"], axis=1)
    eps = internal.cell_data["epsilon"]
    res = dict(Mz=Mz, Mz_pressure=Mp, Mz_viscous=Mv, P=P, Np=P / (d["rho"] * d["N"] ** 3 * p["Di"] ** 5),
               V=V, P_V=P / V, P_m=P / (d["rho"] * V), Re=d["Re"], v_tip=d["v_tip"],
               U_max=float(umag.max()), U_p99=float(np.percentile(umag, 99)),
               frac_U_gt_1p2vtip=float(vol[umag > 1.2 * d["v_tip"]].sum() / V),
               eps_avg=float((eps * vol).sum() / V), eps_int=float((eps * vol).sum()),
               P_eps=float(d["rho"] * (eps * vol).sum()), cells=int(internal.n_cells),
               fluid=d["summary"], rho=d["rho"], mu_cP=d["mu_cP"], nu=d["nu"], sigma=d["sigma"])
    res.update(bioprocess(p, d, eps, vol, P / V, P / (d["rho"] * V)))
    json.dump(res, open(RESULTS, "w"), indent=2)
    return res


# ---- plano meridional y = 0 (entre chicanas a +-45 graus) ---------------------------------
def plane_fields(internal, p, nx=520, nz=600):
    """Amostra o campo numa grade regular XZ em y = 0 -> dict(x, z, ux, uz, eps, mask); mask = fluido."""
    R, HL = p["Dt"] / 2, p["HL"]
    g = pv.ImageData(dimensions=(nx, 1, nz), spacing=(2 * R / (nx - 1), 1.0, HL / (nz - 1)), origin=(-R, 0, 0))
    s = g.sample(internal)
    ok = s["vtkValidPointMask"].reshape(nz, nx).astype(bool)
    U = s["U"].reshape(nz, nx, 3)
    f = lambda a: np.where(ok, a, np.nan)
    return dict(x=np.linspace(-R, R, nx), z=np.linspace(0, HL, nz), ux=f(U[..., 0]), uz=f(U[..., 2]),
                eps=f(s["epsilon"].reshape(nz, nx)), mask=ok)


def render_video(internal, patches, p, out=VIDEO, frames=120, fps=20, size=(960, 960)):
    """Linhas de corrente 2D (RK4, passo fino) no plano y = 0 projetado em XZ; geometria 3D nitida."""
    d, R, Di, vt = cfg.derived(p), p["Dt"] / 2, p["Di"], cfg.derived(p)["v_tip"]
    sl = internal.slice(normal=(0, 1, 0), origin=(0, 0, 0))
    U = sl.point_data["U"]
    sl.point_data["V2"] = np.c_[U[:, 0], np.zeros(len(U)), U[:, 2]]                  # [u_x, 0, u_z]
    sl.point_data["|U|"] = np.linalg.norm(U, axis=1)
    rs = 0.11 * Di                                                                   # raio do eixo (build_mesh.dims)
    xs, zs = np.linspace(-0.94 * R, 0.94 * R, 19), np.linspace(0.03, 0.97, 11) * p["HL"]
    seeds = np.array([[x, 0, z] for x in xs if abs(x) > rs for z in zs])             # grade simetrica fora do eixo
    lines = sl.streamlines_from_source(pv.PolyData(seeds), vectors="V2", integrator_type=4,
                                       integration_direction="both", initial_step_length=0.0008,
                                       max_step_length=0.0015, min_step_length=1e-4, max_length=0.22,
                                       max_steps=20000, terminal_speed=1e-3 * vt)

    pl = pv.Plotter(off_screen=True, window_size=list(size))
    pl.set_background("white", top="#dfe7ee")
    pl.add_mesh(patches["wall"], color="#9ec5e8", opacity=0.08, smooth_shading=True)
    pl.add_mesh(patches["baffles"], color="#7d8b99", opacity=0.6)
    pl.add_mesh(patches["impellers"], color="#c9ced4", smooth_shading=True, specular=1.0, specular_power=60)
    pl.add_mesh(sl, scalars="|U|", cmap="viridis", clim=(0, vt), show_edges=False,
                scalar_bar_args=dict(title="|U| [m/s]", n_labels=5, fmt="%.2f", vertical=True, color="black"))
    for dy in (-4e-4, 4e-4):                                                         # copias levemente afastadas: sem z-fighting nos dois lados
        pl.add_mesh(lines.translate((0, dy, 0), inplace=False), color="white", line_width=1.4, opacity=0.75)
    zc, dist = p["HL"] / 2, 3.2 * p["Dt"]
    pl.camera_position = [(0, -dist * 0.94, zc + dist * 0.30), (0, 0, zc), (0, 0, 1)]   # olha de frente para o plano XZ
    pl.open_movie(out, framerate=fps, quality=8)
    for k in range(frames):                                                          # vai-e-volta de +-65 graus: o plano nunca fica de perfil
        a = 65 * math.sin(2 * math.pi * (k + 1) / frames) - 65 * math.sin(2 * math.pi * k / frames)
        pl.camera.Azimuth(a)
        pl.write_frame()
    pl.close()
    return out


# ---- figuras de publicacao (300 DPI) ----------------------------------------------------------
def figure_publication(internal, p, out=FIG_PUB):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm
    d, R, vt = cfg.derived(p), p["Dt"] / 2, cfg.derived(p)["v_tip"]
    f = plane_fields(internal, p)
    X, Z = np.meshgrid(f["x"] * 1e3, f["z"] * 1e3)
    ext = [-R * 1e3, R * 1e3, 0, p["HL"] * 1e3]
    fig, ax = plt.subplots(1, 3, figsize=(18, 5.5), dpi=300, gridspec_kw=dict(width_ratios=[1, 1, 1.25]))
    for a in ax[:2]:
        a.set_facecolor("#c8ccd1")                                                   # solido (eixo/impelidores) em cinza
        a.set_xlabel("x [mm]"); a.set_ylabel("z [mm]")
    mag = np.hypot(f["ux"], f["uz"]) / vt
    im = ax[0].imshow(mag, origin="lower", extent=ext, cmap="viridis", vmin=0, vmax=1.2, aspect="equal")
    ax[0].streamplot(X, Z, np.ma.masked_invalid(f["ux"]), np.ma.masked_invalid(f["uz"]), color="white",
                     linewidth=0.7, density=2.2, arrowsize=0.8)
    fig.colorbar(im, ax=ax[0], fraction=0.046, pad=0.03, label=r"$|\mathbf{U}|/v_{tip}$")
    ax[0].set_title(r"(a) Velocidade e recirculação ($y=0$)")
    eps = f["eps"]
    im = ax[1].imshow(eps, origin="lower", extent=ext, cmap="inferno", aspect="equal",
                      norm=LogNorm(*np.nanpercentile(eps, [1, 99.9])))
    fig.colorbar(im, ax=ax[1], fraction=0.046, pad=0.03, label=r"$\varepsilon$ [m$^2$/s$^3$]")
    ax[1].set_title(r"(b) Dissipação turbulenta $\varepsilon$")
    for a in ax[:2]:                                                                 # croqui dos impelidores: posicao dos discos
        for zc in (p["C1"], p["C2"]):
            a.axhline(zc * 1e3, color="k", lw=0.4, ls=":")

    vol = internal.compute_cell_sizes(length=False, area=False, volume=True).cell_data["Volume"]
    gd = np.sqrt(np.maximum(internal.cell_data["epsilon"], 1e-12) / d["nu"])        # taxa de cisalhamento [1/s]
    tau = d["mu"] * gd
    bins = np.logspace(np.log10(gd.min()), np.log10(gd.max()), 60)
    ax[2].hist(gd, bins=bins, weights=vol / vol.sum() * 100, color="#3b6ea5", edgecolor="white", linewidth=0.3)
    ax[2].set_xscale("log")
    mean = float((gd * vol).sum() / vol.sum())
    below = float(vol[tau < 0.5].sum() / vol.sum() * 100)
    ax[2].axvline(mean, color="k", ls="--", lw=1.2, label=rf"média volumétrica: {mean:.0f} s$^{{-1}}$ ({d['mu'] * mean:.2f} Pa)")
    ax[2].axvline(0.5 / d["mu"], color="#b03a2e", ls=":", lw=1.2, label=r"$\tau = 0{,}5$ Pa")
    ax[2].text(0.03, 0.97, rf"{below:.1f} % do volume com $\tau<0{{,}}5$ Pa", transform=ax[2].transAxes, va="top",
               bbox=dict(fc="white", ec="0.6"))
    ax[2].set_xlabel(r"$\dot\gamma=\sqrt{\varepsilon/\nu}$ [s$^{-1}$]"); ax[2].set_ylabel("fração do volume [% por classe]")
    top = ax[2].secondary_xaxis("top", functions=(lambda g: g * d["mu"], lambda t: t / d["mu"]))
    top.set_xlabel(r"$\tau=\mu\dot\gamma$ [Pa]")
    ax[2].legend(loc="upper right", fontsize=8)
    ax[2].set_title(r"(c) Distribuição volumétrica de cisalhamento")
    fig.suptitle(f"Biostat B 2 L  |  {p['RPM']:.0f} rpm  |  {d['summary']}", fontsize=10)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    return out


def figure_profiles(internal, p, out=FIG_PROF):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    R, vt = p["Dt"] / 2, cfg.derived(p)["v_tip"]
    f = plane_fields(internal, p)
    r = f["x"][f["x"] >= 0]
    fig, ax = plt.subplots(1, 2, figsize=(10, 4), dpi=300, sharex=True)
    for zc, col, lab in ((p["C1"], "#1f77b4", "$z=C_1$"), (p["C2"], "#d95f02", "$z=C_2$")):
        k = int(np.argmin(abs(f["z"] - zc)))
        # media das duas metades do plano (x>0 e x<0 sao equivalentes por simetria de 180 graus)
        ur = np.nanmean([f["ux"][k, f["x"] >= 0], -f["ux"][k, f["x"] <= 0][::-1]], axis=0) / vt
        uz = np.nanmean([f["uz"][k, f["x"] >= 0], f["uz"][k, f["x"] <= 0][::-1]], axis=0) / vt
        ax[0].plot(r / R, ur, color=col, label=lab)
        ax[1].plot(r / R, uz, color=col, label=lab)
    for a, t in zip(ax, (r"$u_r/v_{tip}$", r"$u_z/v_{tip}$")):
        a.set_xlabel(r"$r/R_t$"); a.set_ylabel(t); a.set_xlim(0, 1); a.axhline(0, color="0.6", lw=0.6)
        a.axvline(p["Di"] / p["Dt"], color="0.5", ls="--", lw=0.8); a.grid(alpha=0.3); a.legend()
    ax[0].set_title("Velocidade radial (jato do Rushton)"); ax[1].set_title("Velocidade axial")
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kpis", action="store_true")
    ap.add_argument("--video", action="store_true")
    ap.add_argument("--figures", action="store_true", help="biostat_publication.png + biostat_radial_profiles.png (300 DPI)")
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--time", type=float, default=None, help="iteracao a processar (default: ultima)")
    a = ap.parse_args()
    params = cfg.load()
    todo = a.kpis or a.video or a.figures
    if a.kpis or not todo:
        print(json.dumps(kpis(params, a.time), indent=2))
    if a.video or a.figures or not todo:
        case = load_case(a.time)
        if a.figures or not todo:
            print(figure_publication(case[0], params), figure_profiles(case[0], params))
        if a.video or not todo:
            print("video:", render_video(*case, params, frames=a.frames))
