#!/usr/bin/env python3
"""Pos-processamento do ultimo tempo reconstruido (pyvista): KPIs e video 360 graus.

  python3 post_process.py --kpis                      -> results.json
  xvfb-run -a python3 post_process.py --video         -> biostat_flow.mp4
KPIs: torque (pressao + cisalhamento no patch 'impellers', tanque inteiro), P = |Mz|*omega,
Np = P/(rho N^3 Di^5), P/V, Re, v_tip, max|U|, epsilon (media e integral) + bioprocesso():
tempo de mistura, cisalhamento, Kolmogorov, quebra de bolhas (Hinze), kLa (Van't Riet).
"""
import argparse
import json
import math
import os

import numpy as np
import pyvista as pv

import config as cfg
from config import ROOT

pv.OFF_SCREEN = True
RESULTS, VIDEO = os.path.join(ROOT, "results.json"), os.path.join(ROOT, "biostat_flow.mp4")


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


# ---- video ------------------------------------------------------------------------------
def keep_inside(lines, valid):
    """Corta as polilinhas nos pontos fora do fluido, preservando os trechos validos."""
    runs = []
    for i in range(lines.n_cells):
        run = []
        for pid in list(lines.get_cell(i).point_ids) + [-1]:        # -1: fecha o ultimo trecho
            if pid >= 0 and valid[pid]:
                run.append(pid)
                continue
            if len(run) > 1:
                runs.append(run)
            run = []
    conn = np.hstack([[len(r)] + r for r in runs]) if runs else np.array([], int)
    return pv.PolyData(lines.points, lines=conn)


def render_video(internal, patches, p, out=VIDEO, frames=120, fps=20, size=(960, 960)):
    d, R, Di = cfg.derived(p), p["Dt"] / 2, p["Di"]
    vt = d["v_tip"]
    m = internal.copy()
    U = m.point_data["U"]
    m.point_data["Uc"] = U * np.minimum(1.0, 1.2 * vt / np.maximum(np.linalg.norm(U, axis=1), 1e-12))[:, None]
    m.point_data["|U|"] = np.linalg.norm(m.point_data["Uc"], axis=1)
    ctr = m.cell_centers().points
    m = m.extract_cells(np.where(np.hypot(ctr[:, 0], ctr[:, 1]) <= 0.99 * R)[0])      # nada fora da parede

    # campo meridional (u_r, u_z): sem o giro, as linhas fecham aneis de recirculacao radial/axial
    x, y = m.points[:, 0], m.points[:, 1]
    ur = (m.point_data["Uc"][:, 0] * x + m.point_data["Uc"][:, 1] * y) / np.maximum(np.hypot(x, y), 1e-9)
    m.point_data["Um"] = np.c_[ur * x / np.maximum(np.hypot(x, y), 1e-9), ur * y / np.maximum(np.hypot(x, y), 1e-9),
                               m.point_data["Uc"][:, 2]]
    # sementes: 4 quadrantes x 2 turbinas x (2 raios x 3 alturas) no jato e nos aneis de recirculacao
    seeds = np.array([[r * np.cos(a), r * np.sin(a), zc + dz * Di]
                      for zc in (p["C1"], p["C2"]) for a in np.radians(15 + 90 * np.arange(4))
                      for r in (0.75 * Di, 1.0 * Di) for dz in (-0.22, 0.0, 0.22)])
    lines = m.streamlines_from_source(pv.PolyData(seeds), vectors="Um", integrator_type=4,
                                      integration_direction="both", step_unit="l", initial_step_length=5e-4,
                                      min_step_length=1e-4, max_step_length=2e-3, max_steps=20000,
                                      max_length=0.45, terminal_speed=1e-3 * vt)
    # o integrador extrapola alem da malha: descarta pontos fora do fluido (parede, eixo, turbinas)
    lines = keep_inside(lines, m.find_containing_cell(lines.points) >= 0).tube(radius=0.00035)

    pl = pv.Plotter(off_screen=True, window_size=list(size))
    pl.set_background("white", top="#dfe7ee")
    pl.add_mesh(patches["wall"], color="#9ec5e8", opacity=0.07, smooth_shading=True)
    pl.add_mesh(patches["baffles"], color="#7d8b99", opacity=0.55)
    pl.add_mesh(patches["impellers"], color="#c9ced4", smooth_shading=True, specular=1.0, specular_power=60)
    pl.add_mesh(m.slice(normal=(0, 1, 0), origin=(0, 0, 0)), scalars="|U|", cmap="viridis", clim=(0, vt),
                scalar_bar_args=dict(title="|U| [m/s]", n_labels=5, fmt="%.2f", vertical=True, color="black"))
    pl.add_mesh(lines, color="#1b1b1b", smooth_shading=True)
    zc = p["HL"] / 2
    dist = 3.2 * p["Dt"]
    pl.camera_position = [(dist * 0.94, 0, zc + dist * 0.34), (0, 0, zc), (0, 0, 1)]
    pl.open_movie(out, framerate=fps, quality=8)
    for _ in range(frames):
        pl.camera.Azimuth(360.0 / frames)
        pl.write_frame()
    pl.close()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kpis", action="store_true")
    ap.add_argument("--video", action="store_true")
    ap.add_argument("--frames", type=int, default=120)
    ap.add_argument("--time", type=float, default=None, help="iteracao a processar (default: ultima)")
    a = ap.parse_args()
    params = cfg.load()
    if a.kpis or not a.video:
        print(json.dumps(kpis(params, a.time), indent=2))
    if a.video or not a.kpis:
        render_video(*load_case(a.time), params, frames=a.frames)
        print("video:", VIDEO)
