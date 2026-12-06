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
FIG_MULTI, FIG_SWEEP, CSV_SWEEP = (os.path.join(ROOT, f) for f in ("biostat_multiphase.png", "biostat_rpm_sweep.png", "biostat_rpm_sweep.csv"))


def blocks(mb):
    """Percorre MultiBlock aninhado -> (nome, bloco)."""
    for k in mb.keys():
        b = mb[k]
        if isinstance(b, pv.MultiBlock):
            yield from blocks(b)
        elif b is not None:
            yield k, b


def load_case(time=None, case=ROOT):
    """(malha interna, {'wall','baffles','impellers'}) no tempo pedido (default: ultimo) do caso 'case'."""
    foam = os.path.join(case, "biostat.foam")
    open(foam, "a").close()
    r = pv.OpenFOAMReader(foam)
    r.enable_all_patch_arrays()
    t = time if time is not None else r.time_values[-1]
    r.set_active_time_value(t)
    found = dict(blocks(r.read()))
    internal = next(v for k, v in found.items() if k.endswith("internalMesh"))
    internal.field_data["t"] = [t]
    patches = {}
    for n in ("wall", "baffles", "impellers"):                           # baffles pode nao existir (n_baffles = 0)
        b = next((v for k, v in found.items() if k.split("/")[-1].startswith(n)), pv.PolyData())
        patches[n] = b if isinstance(b, pv.PolyData) else b.extract_surface()
    return internal, patches


def liquid_view(internal, patches, rho):
    """Caso two_phase: renomeia os campos do liquido para os nomes do monofasico (U, epsilon, nut; p = p_rgh/rho)."""
    for m, names in ((internal, (("U", "U.water"), ("epsilon", "epsilon.water"))), (patches["impellers"], ())):
        for new, old in names:
            for data in (m.cell_data, m.point_data):
                if old in data:
                    data[new] = data[old]
    imp = patches["impellers"]
    imp.cell_data["p"] = imp.cell_data["p_rgh"] / rho                      # pressao dinamica (hidrostatica nao gera torque em z)
    imp.cell_data["nut"] = imp.cell_data["nut.water"]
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
    mzf = lambda F: f[:, 0] * F[:, 1] - f[:, 1] * F[:, 0]                 # torque por face
    mp, mv = mzf(Fp), mzf(Fv)
    C = np.array(cfg.impeller_heights(p))
    own = np.abs(f[:, 2:3] - C[None, :]).argmin(axis=1)                   # face -> impelidor mais proximo em z (eixo incluso)
    split = [(float(mp[own == k].sum()), float(mv[own == k].sum())) for k in range(len(C))]
    return float(mp.sum()), float(mv.sum()), split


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


def flow_stats(internal, p, d, vol, eps):
    """Distribuicao de velocidade (modulo e componentes cilindricas), zonas de baixa circulacao e percentis de gamma = sqrt(eps/nu)."""
    U = internal.cell_data["U"]
    c = internal.cell_centers().points
    r = np.maximum(np.hypot(c[:, 0], c[:, 1]), 1e-9)
    er = np.c_[c[:, 0] / r, c[:, 1] / r]
    Ur, Ut = U[:, 0] * er[:, 0] + U[:, 1] * er[:, 1], -U[:, 0] * er[:, 1] + U[:, 1] * er[:, 0]
    mag, V, vt = np.linalg.norm(U, axis=1), vol.sum(), d["v_tip"]
    avg = lambda x: float((x * vol).sum() / V)
    im = int(mag.argmax())
    g = np.sqrt(np.maximum(eps, 0) / d["nu"])
    return dict(U_mean=avg(mag), Ur_abs_mean=avg(np.abs(Ur)), Ut_abs_mean=avg(np.abs(Ut)), Uz_abs_mean=avg(np.abs(U[:, 2])),
                frac_U_lt_5pct_vtip=float(vol[mag < 0.05 * vt].sum() / V), frac_U_lt_10pct_vtip=float(vol[mag < 0.10 * vt].sum() / V),
                U_max_loc_r_mm=float(r[im] * 1e3), U_max_loc_z_mm=float(c[im, 2] * 1e3),
                gamma_p50=wpercentile(g, vol, 50), gamma_p90=wpercentile(g, vol, 90), gamma_p99=wpercentile(g, vol, 99),
                eta_K_p99_um=float((d["nu"] ** 3 / max(wpercentile(eps, vol, 99), 1e-9)) ** 0.25 * 1e6),
                frac_vol_eps_gt_10x_mean=float(vol[eps > 10 * avg(eps)].sum() / V))


def circulation(internal, p, d, nphi=72, nz=15):
    """Numero de bombeamento (fluxo radial) por impelidor: Q = integral de U_r em r = 1.05 Di/2, |z - zc| <= 0.5 Di/2... (cilindro de amostragem)."""
    out = []
    r0, h = 1.05 * p["Di"] / 2, 0.5 * p["Di"] / 2 * 1.0
    for zc in cfg.impeller_heights(p):
        phi = np.linspace(0, 2 * math.pi, nphi, endpoint=False) + math.pi / nphi
        zz = np.linspace(zc - h, zc + h, nz)
        P_, Z_ = np.meshgrid(phi, zz)
        pts = np.c_[r0 * np.cos(P_).ravel(), r0 * np.sin(P_).ravel(), Z_.ravel()]
        U = internal.cell_data["U"][internal.find_closest_cell(pts)]
        ur = U[:, 0] * np.cos(P_).ravel() + U[:, 1] * np.sin(P_).ravel()
        Q = float(ur.mean() * 2 * math.pi * r0 * 2 * h)
        out.append(Q / (d["N"] * p["Di"] ** 3))
    return dict(Nq_per_impeller=out, Nq_mean=float(np.mean(out)))


def D_O2(T_C, mu_cP):
    """Difusividade do O2 no liquido [m2/s]: 2.1e-9 a 30 C em agua, escalada por Stokes-Einstein (T/mu)."""
    return 2.1e-9 * (T_C + 273.15) / 303.15 * 0.797 / mu_cP


def gas_metrics(internal, p, d, eps, vol, d32):
    """Retencao gasosa global e kLa local (Higbie): kL = 2 sqrt(D/pi) (eps/nu)^(1/4), a = 6 alpha_g / d32."""
    ag = np.clip(internal.cell_data["alpha.air"], 0, 1)
    kL = 2 * np.sqrt(D_O2(p["T_C"], d["mu_cP"]) / math.pi) * (np.maximum(eps, 1e-6) / d["nu"]) ** 0.25
    kla = kL * 6 * ag / d32 * 3600                                        # [1/h] por celula
    V = vol.sum()
    return dict(alpha_g_pct=float((ag * vol).sum() / V * 100), alpha_g_max_pct=float(ag.max() * 100), d32_bubble_mm=d32 * 1e3,
                kLa_higbie_h=float((kla * vol).sum() / V), kL_mean_m_s=float((kL * vol).sum() / V)), kla


def feed_zone(internal, p, d, eps_cell):
    """Alimentacao do fed-batch: eps medio no ponto de dosagem e tempo de micromistura (engulfment) t = 17.3 sqrt(nu/eps)."""
    R, Di = p["Dt"] / 2, p["Di"]
    zc = max(cfg.impeller_heights(p))
    r, z = (0.5 * R, p["HL"] - 3e-3) if p["feed_point"] == "top_surface" else (0.6 * Di, zc)   # superficie a r = R/2 | descarga da turbina superior
    ang = np.radians(22.5 + 45 * np.arange(8))
    pts = np.c_[r * np.cos(ang), r * np.sin(ang), np.full(8, z)]
    e = float(np.mean(eps_cell[internal.find_closest_cell(pts)]))
    dur = (p["Vf_L"] - p["V0_L"]) * 1e3 / p["F_feed_mLh"]                 # h para ir de V0 a Vf
    return dict(feed_point=p["feed_point"], eps_feed=e, t_micromix_ms=17.3 * math.sqrt(d["nu"] / e) * 1e3, feed_duration_h=dur)


def kpis(p, time=None, out=RESULTS):
    two = p["physics_mode"] == "two_phase"
    d = cfg.derived(p)
    internal, patches = load_case(time, cfg.CASE2P if two else ROOT)
    if two:
        liquid_view(internal, patches, d["rho"])
    Mp, Mv, split = torque(internal, patches["impellers"], p)             # pressao + cisalhamento viscoso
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
               fluid=d["summary"], rho=d["rho"], mu_cP=d["mu_cP"], nu=d["nu"], sigma=d["sigma"],
               physics_mode=p["physics_mode"], operation_mode=p["operation_mode"], n_impellers=int(p["n_impellers"]),
               impeller_type=p["impeller_type"], HL=p["HL"], T_C=p["T_C"], RPM=p["RPM"], vvm=p["vvm"])
    res.update(bioprocess(p, d, eps, vol, P / V, P / (d["rho"] * V)))
    res.update(flow_stats(internal, p, d, vol, eps), per_impeller=[
        dict(z_mm=c * 1e3, Mz=a + b, P=abs(a + b) * d["omega"], Np=abs(a + b) * d["omega"] / (d["rho"] * d["N"] ** 3 * p["Di"] ** 5))
        for c, (a, b) in zip(cfg.impeller_heights(p), split)])
    gr = cfg.geom_report(p)
    res.update(V_mesh_L=V * 1e3, V_working_L=gr["V_working_L"], V_liquid_geom_L=gr["V_liquid_geom_L"], HL_mm=p["HL"] * 1e3,
               geom_status=cfg.geom_status(p), eps_over_PVrho=res["eps_avg"] / res["P_m"],
               circ=circulation(internal, p, d))
    res["Nq"] = res["circ"]["Nq_mean"]
    if two:                                                               # Higbie local substitui Van't Riet como kLa principal
        gm, _ = gas_metrics(internal, p, d, eps, vol, json.load(open(os.path.join(cfg.CASE2P, "meta.json")))["d32_mm"] * 1e-3)
        res.update(gm, kLa_vantriet_h=res["kLa_h"], kLa_h=gm["kLa_higbie_h"], kLa_regime="Higbie (Euler-Euler)",
                   t_sim_s=float(internal.field_data["t"][0]))
    if p["operation_mode"] == "fed_batch":
        res.update(feed_zone(internal, p, d, eps), fedbatch_state=p["fedbatch_state"])
    json.dump(res, open(out, "w"), indent=2)
    return res


# ---- plano meridional y = 0 (entre chicanas a +-45 graus) ---------------------------------
def plane_fields(internal, p, nx=520, nz=600, extra=()):
    """Amostra o campo numa grade regular XZ em y = 0 -> dict(x, z, ux, uz, eps, mask, + 'extra'); mask = fluido."""
    R, HL = p["Dt"] / 2, p["HL"]
    g = pv.ImageData(dimensions=(nx, 1, nz), spacing=(2 * R / (nx - 1), 1.0, HL / (nz - 1)), origin=(-R, 0, 0))
    s = g.sample(internal)
    ok = s["vtkValidPointMask"].reshape(nz, nx).astype(bool)
    U = s["U"].reshape(nz, nx, 3)
    f = lambda a: np.where(ok, a, np.nan)
    return dict(x=np.linspace(-R, R, nx), z=np.linspace(0, HL, nz), ux=f(U[..., 0]), uy=f(U[..., 1]), uz=f(U[..., 2]),
                eps=f(s["epsilon"].reshape(nz, nx)), mask=ok, **{k: f(s[k].reshape(nz, nx)) for k in extra})


def fields_payload(internal, p, nx=140):
    """Campos no plano meridional y = 0 para a UI: nome -> (rotulo, unidade, origem, matriz [z][x], NaN = solido)."""
    d = cfg.derived(p)
    extra = [k for k in ("k", "nut", "alpha.air") if k in internal.cell_data or k in internal.point_data]
    if "alpha.air" in extra:
        vol = internal.compute_cell_sizes(length=False, area=False, volume=True).cell_data["Volume"]
        d32 = json.load(open(os.path.join(cfg.CASE2P, "meta.json")))["d32_mm"] * 1e-3
        internal.cell_data["kLa"] = gas_metrics(internal, p, d, internal.cell_data["epsilon"], vol, d32)[1]
        extra.append("kLa")
    nz = max(int(nx * p["HL"] / p["Dt"]), 24)
    f = plane_fields(internal, p, nx, nz, tuple(extra))
    mag = np.sqrt(f["ux"] ** 2 + f["uy"] ** 2 + f["uz"] ** 2)
    out = {"U": ("|U|", "m/s", "cfd", mag), "Ur": ("U radial", "m/s", "cfd", f["ux"]), "Ut": ("U tangencial", "m/s", "cfd", f["uy"]),
           "Uz": ("U axial", "m/s", "cfd", f["uz"]), "eps": ("ε (k-ε)", "m²/s³", "cfd", f["eps"]),
           "gamma": ("√(ε/ν)", "1/s", "derivado", np.sqrt(np.maximum(f["eps"], 0) / d["nu"]))}
    for k, lab, u, o in (("k", "k turbulenta", "m²/s²", "cfd"), ("nut", "ν_t", "m²/s", "cfd"), ("alpha.air", "α_g", "–", "cfd"),
                         ("kLa", "kLa local (Higbie)", "1/h", "derivado")):
        if k in f:
            out[k] = (lab, u, o, f[k])
    num = lambda a: [[None if not np.isfinite(v) else float(f"{v:.4g}") for v in row] for row in a]
    return dict(x_mm=(f["x"] * 1e3).round(2).tolist(), z_mm=(f["z"] * 1e3).round(2).tolist(), plane="y = 0 (meridional, entre chicanas)",
                fields={k: dict(label=l, unit=u, origin=o, data=num(a)) for k, (l, u, o, a) in out.items()})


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
    if patches["baffles"].n_points:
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


def figure_multiphase(internal, p, out=FIG_MULTI):
    """Mapa meridional (y = 0) de alpha_g [%] e kLa local de Higbie [1/h] (two_phase)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm
    d, R = cfg.derived(p), p["Dt"] / 2
    vol = internal.compute_cell_sizes(length=False, area=False, volume=True).cell_data["Volume"]
    d32 = json.load(open(os.path.join(cfg.CASE2P, "meta.json")))["d32_mm"] * 1e-3
    gm, kla = gas_metrics(internal, p, d, internal.cell_data["epsilon"], vol, d32)
    internal.cell_data["kLa"] = kla
    f = plane_fields(internal, p, extra=("alpha.air", "kLa"))
    ext = [-R * 1e3, R * 1e3, 0, p["HL"] * 1e3]
    fig, ax = plt.subplots(1, 2, figsize=(11, 5.5), dpi=300)
    for a in ax:
        a.set_facecolor("#c8ccd1")
        a.set_xlabel("x [mm]"); a.set_ylabel("z [mm]")
    im = ax[0].imshow(100 * f["alpha.air"], origin="lower", extent=ext, cmap="magma", vmin=0, vmax=max(np.nanpercentile(100 * f["alpha.air"], 99.5), 1e-3))
    fig.colorbar(im, ax=ax[0], fraction=0.046, pad=0.03, label=r"$\alpha_g$ [%]")
    ax[0].set_title(rf"(a) Retenção gasosa  ($\bar\alpha_g$ = {gm['alpha_g_pct']:.2f} %)")
    k = np.where(f["kLa"] > 0, f["kLa"], np.nan)
    im = ax[1].imshow(k, origin="lower", extent=ext, cmap="viridis", norm=LogNorm(*np.nanpercentile(k, [1, 99.5])))
    fig.colorbar(im, ax=ax[1], fraction=0.046, pad=0.03, label=r"$k_La$ local [h$^{-1}$]")
    ax[1].set_title(rf"(b) $k_La$ de Higbie  (média = {gm['kLa_higbie_h']:.0f} h$^{{-1}}$)")
    fig.suptitle(f"Euler-Euler ar-líquido  |  {p['RPM']:.0f} rpm, {p['vvm']:g} vvm, d32 = {d32 * 1e3:.2f} mm  |  {d['summary']}", fontsize=9)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    return out


def figure_rpm_sweep(rows, out=FIG_SWEEP, csv=CSV_SWEEP):
    """rows: lista de dicts (RPM + KPIs). Salva CSV e figura 2x2 (P/V, kLa, theta95, gamma) vs RPM."""
    import csv as _csv
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = sorted(rows, key=lambda r: r["RPM"])
    cols = ["RPM", "Np", "P", "P_V", "kLa_h", "theta95", "gamma_dot", "eta_K_um", "d32_discharge_mm", "U_max"]
    with open(csv, "w", newline="") as fh:
        w = _csv.writer(fh)
        w.writerow(cols)
        w.writerows([[f"{r[c]:.6g}" for c in cols] for r in rows])
    x = [r["RPM"] for r in rows]
    fig, ax = plt.subplots(2, 2, figsize=(10, 7), dpi=300, sharex=True)
    for a, (k, lab) in zip(ax.ravel(), (("P_V", r"$P/V$ [W/m$^3$]"), ("kLa_h", r"$k_La$ [h$^{-1}$]"),
                                        ("theta95", r"$\theta_{95}$ [s]"), ("gamma_dot", r"$\dot\gamma=\sqrt{\bar\varepsilon/\nu}$ [s$^{-1}$]"))):
        a.plot(x, [r[k] for r in rows], "o-", color="#3b6ea5")
        a.set_ylabel(lab); a.grid(alpha=0.3)
        if k in ("P_V", "kLa_h"):
            a.set_yscale("log")
    for a in ax[1]:
        a.set_xlabel("RPM")
    fig.suptitle(f"Varredura de RPM  |  {rows[0]['fluid']}", fontsize=9)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kpis", action="store_true")
    ap.add_argument("--video", action="store_true")
    ap.add_argument("--out", default=RESULTS, help="arquivo de KPIs (default results.json)")
    ap.add_argument("--figures", action="store_true", help="biostat_publication.png + biostat_radial_profiles.png (300 DPI)")
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--time", type=float, default=None, help="iteracao a processar (default: ultima)")
    a = ap.parse_args()
    params = cfg.load()
    todo = a.kpis or a.video or a.figures
    if a.kpis or not todo:
        print(json.dumps(kpis(params, a.time, a.out), indent=2))
    if a.video or a.figures or not todo:
        two = params["physics_mode"] == "two_phase"
        case = load_case(a.time, cfg.CASE2P if two else ROOT)
        if two:
            liquid_view(*case, cfg.derived(params)["rho"])
            if a.figures or not todo:
                print(figure_multiphase(case[0], params))
        if a.figures or not todo:
            print(figure_publication(case[0], params), figure_profiles(case[0], params))
        if a.video or not todo:
            print("video:", render_video(*case, params, frames=a.frames))
