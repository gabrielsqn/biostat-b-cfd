#!/usr/bin/env python3
"""Tanque completo (360 graus): STLs + dicionarios parametricos + blockMesh/snappyHexMesh.

Uso:  python3 build_mesh.py [--set Di=0.05 RPM=600 ...] [--no-run]
Le params.json (config.py); gera constant/triSurface/*.stl, system/geometryParams
(macros usadas por blockMeshDict/snappyHexMeshDict) e ajusta omega, nu, k0, eps0, endTime.
"""
import argparse
import glob
import json
import math
import os
import re
import shutil
import struct

import numpy as np

import config as cfg
from config import ROOT

Z = np.array([0.0, 0.0, 1.0])


def vec(*a):
    return np.array(a, float)


# ---- primitivas STL: triangulos (a, b, c) com normal = (b-a) x (c-a) -------------------
def segs(r, h):
    """Numero de segmentos (multiplo de 4) para aresta ~h numa circunferencia de raio r."""
    return 4 * max(3, math.ceil(2 * math.pi * r / h / 4))


def quad(p, u, v, h, out):
    """Retangulo p + s*u + t*v, aresta ~h, normal voltada para 'out'."""
    nu, nv = (max(1, math.ceil(np.linalg.norm(w) / h)) for w in (u, v))
    up = np.dot(np.cross(u, v), out) > 0
    T = []
    for i in range(nu):
        for j in range(nv):
            a, b, c, d = (p + u * (i + s) / nu + v * (j + t) / nv for s, t in ((0, 0), (1, 0), (1, 1), (0, 1)))
            T += [(a, b, c), (a, c, d)] if up else [(a, c, b), (a, d, c)]
    return T


def box(c, axes, half, h):
    """Caixa fechada centrada em c, eixos ortonormais 'axes', semi-lados 'half'."""
    T = []
    for k in range(3):
        a, b = [m for m in range(3) if m != k]
        for s in (1, -1):
            p = c + s * axes[k] * half[k] - axes[a] * half[a] - axes[b] * half[b]
            T += quad(p, axes[a] * 2 * half[a], axes[b] * 2 * half[b], h, s * axes[k])
    return T


def ring(r, z, n):
    return [vec(r * math.cos(2 * math.pi * m / n), r * math.sin(2 * math.pi * m / n), z) for m in range(n)]


def strip(A, B):
    """Costura aneis A (interno) -> B (externo) com normal +z; aceita n diferentes."""
    na, nb, i, j, T = len(A), len(B), 0, 0, []
    while i < na or j < nb:
        if j >= nb or (i < na and (i + 1) * nb <= (j + 1) * na):
            t = (A[i % na], B[j % nb], A[(i + 1) % na]); i += 1
        else:
            t = (A[i % na], B[j % nb], B[(j + 1) % nb]); j += 1
        if np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])) > 1e-18:
            T.append(t)
    return T


def disk(r, z, h, up=True):
    nr = max(1, math.ceil(r / h))
    rings = [[vec(0, 0, z)]] + [ring(r * k / nr, z, segs(r, h) if k == nr else segs(r * k / nr, h)) for k in range(1, nr + 1)]
    T = [t for k in range(nr) for t in strip(rings[k], rings[k + 1])]
    return T if up else [(a, c, b) for a, b, c in T]


def cyl(r, z0, z1, h, inward=False, top=True, bottom=True):
    """Cilindro (eixo z); normais para fora (ou para dentro se inward)."""
    n, nz = segs(r, h), max(1, math.ceil((z1 - z0) / h))
    T = []
    for j in range(nz):
        za, zb = z0 + (z1 - z0) * j / nz, z0 + (z1 - z0) * (j + 1) / nz
        A, B = ring(r, za, n), ring(r, zb, n)
        for m in range(n):
            a, b, c, d = A[m], A[(m + 1) % n], B[(m + 1) % n], B[m]
            T += [(a, c, b), (a, d, c)] if inward else [(a, b, c), (a, c, d)]
    if top:
        T += disk(r, z1, h, up=True)
    if bottom:
        T += disk(r, z0, h, up=False)
    return T


# ---- geometria do Biostat B (proporcional a Dt / Di) -----------------------------------
def dims(p):
    Dt, HL, Di = p["Dt"], p["HL"], p["Di"]
    h0 = Dt / p["cells_Dt"]
    return dict(R=Dt / 2, h0=h0, zt=HL + 2 * h0,        # zt: topo dos STL (acima da superficie livre)
                rd=p["disc_diameter_mm"] * 5e-4, td=p["disc_thickness_mm"] * 1e-3,     # disco: raio, espessura
                bl=p["blade_length_mm"] * 1e-3, bh=p["blade_height_mm"] * 1e-3, bt=p["blade_thickness_mm"] * 1e-3,
                rs=p["shaft_diameter_mm"] * 5e-4,       # raio do eixo
                wb=p["baffle_width_mm"] * 1e-3, tb=p["baffle_thickness_mm"] * 1e-3,    # chicana: largura, espessura
                sw=0.05 * Dt,                           # secao quadrada do anel aspersor
                rz=0.6 * Di, hz=0.3 * Di)               # zona MRF: raio, folga axial


def frame(a):
    return vec(math.cos(a), math.sin(a), 0), vec(-math.sin(a), math.cos(a), 0)    # (radial, tangencial)


def blade(a, zc, p, g):
    """Pa na direcao a, centrada na cota zc: Rushton = placa vertical; pitched_blade = placa inclinada 45 graus."""
    er, et = frame(a)
    if p["impeller_type"] == "rushton":
        return box(er * (p["Di"] / 2 - g["bl"] / 2) + Z * zc, (er, et, Z), (g["bl"] / 2, g["bt"] / 2, g["bh"] / 2), g["h0"] / 2)
    c45 = math.sqrt(0.5)
    rh = g["rs"]                                                    # cubo = eixo
    L = p["Di"] / 2 - rh
    return box(er * (rh + L / 2) + Z * zc, (er, c45 * et + c45 * Z, -c45 * et + c45 * Z),
               (L / 2, g["bt"] / 2, g["bh"] * 0.6), g["h0"] / 2)


def sparger_tris(p, g):
    """Anel aspersor (secao quadrada sw): (topo = sparger_inlet, resto = sparger_wall)."""
    r0, hs, sw, h = p["sparger_diameter_mm"] * 5e-4, p["sparger_height_mm"] * 1e-3, g["sw"], g["h0"] / 2
    ri, ro, z0 = r0 - sw / 2, r0 + sw / 2, hs - sw
    n = segs(ro, h)
    top = strip(ring(ri, hs, n), ring(ro, hs, n))
    wall = cyl(ro, z0, hs, h, top=False, bottom=False) + cyl(ri, z0, hs, h, inward=True, top=False, bottom=False)
    wall += [(a, c, b) for a, b, c in strip(ring(ri, z0, n), ring(ro, z0, n))]
    return top, wall


def surfaces(p, g):
    """STLs dinamicos: wall, baffles (se n_baffles>0), impellers (eixo + n_impellers turbinas), mrfZone, sparger."""
    h, R, Di, C = g["h0"] / 2, g["R"], p["Di"], cfg.impeller_heights(p)
    wall = cyl(R, 0, g["zt"], h, inward=True, top=False) + disk(R, 0, h, up=True)
    out = dict(wall=wall)

    nb = int(p["n_baffles"])
    if nb:
        r_in, r_out, z0, z1 = R - g["wb"], R * 1.015, -g["h0"] / 2, g["zt"]      # penetra 1.5 % na parede
        off = 45 if nb == 4 else 30                                              # fora do plano y = 0 de pos-processamento
        baffles = []
        for a in np.radians(off + 360 / nb * np.arange(nb)):
            er, et = frame(a)
            baffles += box(er * (r_in + r_out) / 2 + Z * (z0 + z1) / 2, (er, et, Z),
                           ((r_out - r_in) / 2, g["tb"] / 2, (z1 - z0) / 2), g["h0"])
        out["baffles"] = baffles

    imp = cyl(g["rs"], C[0] - g["bh"] / 2, g["zt"], h)          # eixo (do cubo inferior ate acima da superficie)
    for zc in C:
        if p["impeller_type"] == "rushton":
            imp += cyl(g["rd"], zc - g["td"] / 2, zc + g["td"] / 2, h)
        for a in np.radians(30 + 360 / int(p["n_blades"]) * np.arange(int(p["n_blades"]))):
            imp += blade(a, zc, p, g)
    out["impellers"] = imp
    out["mrfZone"] = cyl(g["rz"], C[0] - g["hz"], C[-1] + g["hz"], h)   # uma zona unica envolvendo todas as turbinas
    if p["physics_mode"] == "two_phase":
        out["sparger"] = sparger_tris(p, g)
    return out


def write_stl(name, tris):
    """Binario; 'tris' pode ser (topo, resto) -> ASCII multi-solid com regioes sparger_inlet / sparger_wall (= nomes dos patches)."""
    path = os.path.join(ROOT, "constant", "triSurface", name + ".stl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(tris, tuple):
        with open(path, "w") as f:
            for reg, tr in zip(("sparger_inlet", "sparger_wall"), tris):
                f.write(f"solid {reg}\n")
                for a, b, c in tr:
                    n = np.cross(b - a, c - a)
                    n = n / max(np.linalg.norm(n), 1e-30)
                    f.write(f"facet normal {n[0]:.6g} {n[1]:.6g} {n[2]:.6g}\n outer loop\n" + "".join(
                        f"  vertex {v[0]:.8g} {v[1]:.8g} {v[2]:.8g}\n" for v in (a, b, c)) + " endloop\nendfacet\n")
                f.write(f"endsolid {reg}\n")
        tris = tris[0] + tris[1]
        T = np.array(tris)
        assert np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() > 0, f"{name}: normais invertidas"
        return
    T = np.array(tris)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    with open(path, "wb") as f:
        f.write(f"biostat {name}".encode().ljust(80))
        f.write(struct.pack("<I", len(T)))
        for k in range(len(T)):
            f.write(struct.pack("<12fH", *n[k], *T[k].ravel(), 0))
    if name != "wall":                                           # corpos fechados: volume > 0 => normais p/ fora
        assert np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() > 0, f"{name}: normais invertidas"


def write_macros(p, g):
    """system/geometryParams (macros $nome de blockMeshDict) + includes do snappyHexMeshDict que dependem da geometria."""
    h0, R, Di, HL = g["h0"], g["R"], p["Di"], p["HL"]
    C = cfg.impeller_heights(p)
    nxy = 2 * math.ceil((R + 2 * h0) / h0)                       # caixa de fundo com 2 celulas de folga
    nz = math.ceil((HL + 2 * h0) / h0)
    ang = math.radians(17.3)                                     # locationInMesh: entre chicanas, fora do raio da MRF
    locZ = (C[0] + C[1]) / 2 + 4e-4 if len(C) == 2 else C[0] + 0.45 * Di
    m = dict(half=nxy * h0 / 2, mhalf=-nxy * h0 / 2, zb=HL - nz * h0, zt=HL, nxy=nxy, nz=nz,
             coreR=0.58 * Di, jetR=min(1.06 * Di, 0.92 * R), locX=0.77 * R * math.cos(ang), locY=0.77 * R * math.sin(ang), locZ=locZ)
    sysdir = os.path.join(ROOT, "system")
    geom, surf, regs = ["wall.stl { type triSurfaceMesh; name wall; }", "impellers.stl { type triSurfaceMesh; name impellers; }",
                        "mrfZone.stl { type triSurfaceMesh; name mrfZone; }"], [], []
    surf += ["wall { level (1 1); patchInfo { type wall; } }", "impellers { level (3 3); patchInfo { type wall; } }",
             "mrfZone { level (1 1); cellZone mrfZone; faceZone mrfZone; cellZoneInside inside; faceType internal; }"]
    if p["n_baffles"]:
        geom += ["baffles.stl { type triSurfaceMesh; name baffles; }"]
        surf += ["baffles { level (2 2); patchInfo { type wall; } }"]
    if p["physics_mode"] == "two_phase":                          # patches sparger_inlet (topo do anel) e sparger_wall
        geom += ["sparger.stl { type triSurfaceMesh; name sparger; regions { sparger_inlet { name sparger_inlet; } sparger_wall { name sparger_wall; } } }"]
        surf += ["sparger { level (2 2); regions { sparger_inlet { level (2 2); patchInfo { type patch; } } "
                 "sparger_wall { level (2 2); patchInfo { type wall; } } } }"]
    for i, c in enumerate(C, 1):
        m.update({f"core{i}lo": c - 0.15 * Di, f"core{i}hi": c + 0.15 * Di, f"jet{i}lo": c - 0.265 * Di, f"jet{i}hi": c + 0.265 * Di})
        geom += [f"core{i} {{ type searchableCylinder; point1 (0 0 ${f'core{i}lo'}); point2 (0 0 ${f'core{i}hi'}); radius $coreR; }}",
                 f"jet{i} {{ type searchableCylinder; point1 (0 0 ${f'jet{i}lo'}); point2 (0 0 ${f'jet{i}hi'}); radius $jetR; }}"]
        regs += [f"core{i} {{ mode inside; levels ((1E15 2)); }}", f"jet{i} {{ mode inside; levels ((1E15 1)); }}"]
    hdr = "// gerado por build_mesh.py - nao editar\n"
    with open(os.path.join(sysdir, "geometryParams"), "w") as f:
        f.write(hdr + "".join(f"{k} {v:.8g};\n" for k, v in m.items()))
    # Euler-Euler (twoPhaseEulerFoam) diverge em malhas com snap/camadas (celulas de parede inclinadas); castellated puro e estavel
    tp = p["physics_mode"] == "two_phase"
    steps = [f"castellatedMesh true;", f"snap {'false' if tp else 'true'};", f"addLayers {'false' if tp else 'true'};"]
    for name, lines in (("snappySteps", steps), ("snappyGeometry", geom), ("snappyRefSurfaces", surf), ("snappyRefRegions", regs)):
        with open(os.path.join(sysdir, name), "w") as f:
            f.write(hdr + "\n".join(lines) + "\n")


def apply_operating(p):
    """Propaga RPM / fluido / iteracoes para os dicionarios (nao exige remalhar)."""
    d = cfg.derived(p)
    k0 = 0.01 * d["v_tip"] ** 2                                  # nut0 ~ 280 nu: partida amortecida
    eps0 = 0.09 * k0 ** 2 / (280 * d["nu"])
    cfg.set_line("constant/MRFProperties", "omega", f"{d['omega']:.6f}")
    cfg.set_line("0/U", "omega", f"{d['omega']:.6f}")
    cfg.set_line("constant/transportProperties", "nu", f"{d['nu']:.6e}")
    cfg.set_line("0/k", "k0", f"{k0:.6g}")
    cfg.set_line("0/epsilon", "eps0", f"{eps0:.6g}")
    cfg.set_line("system/controlDict", "endTime", int(p["endTime"]))
    cfg.set_line("system/controlDict", "writeInterval", int(p["endTime"]))
    n = int(p["nproc"])
    a = max(i for i in range(1, int(n ** 0.5) + 1) if n % i == 0)          # n = (n/a, a, 1)
    cfg.set_line("system/decomposeParDict", "numberOfSubdomains", n)
    cfg.set_line("system/decomposeParDict", "n", f"({n // a} {a} 1)")


def clean_run():
    """Apaga resultados antigos (processor*, tempos, post-processamento, KPIs, video)."""
    for pat in ("processor*", "postProcessing", "results.json", "biostat_flow.mp4"):
        for f in glob.glob(os.path.join(ROOT, pat)):
            shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)
    for d in glob.glob(os.path.join(ROOT, "*")):
        if os.path.isdir(d) and re.fullmatch(r"[0-9.e+-]+", os.path.basename(d)) and os.path.basename(d) != "0":
            shutil.rmtree(d)


def mesh_ready(p):
    """True se ja existe malha gerada com a mesma geometria."""
    try:
        meta = json.load(open(os.path.join(ROOT, "mesh_meta.json")))
    except OSError:
        return False
    return meta["geom"] == cfg.geom_of(p) and os.path.exists(
        os.path.join(ROOT, "constant", "polyMesh", "boundary"))


def build(p, run=True):
    """Gera STL + dicionarios e (run=True) malha. Retorna dict com celulas e status do checkMesh."""
    erros = cfg.validate(p)
    if erros:
        raise ValueError("; ".join(erros))
    cfg.save(p)
    g = dims(p)
    stl = os.path.join(ROOT, "constant", "triSurface")
    for f in glob.glob(os.path.join(stl, "*.stl")):               # sem STL velho de configuracoes anteriores
        os.remove(f)
    for name, tris in surfaces(p, g).items():
        write_stl(name, tris)
    write_macros(p, g)
    apply_operating(p)
    if not run:
        return {}
    shutil.rmtree(os.path.join(ROOT, "constant", "polyMesh"), ignore_errors=True)
    clean_run()
    cfg.run_of("blockMesh", "log.blockMesh")
    cfg.run_of("snappyHexMesh -overwrite", "log.snappyHexMesh")
    cfg.run_of("checkMesh -allGeometry -allTopology", "log.checkMesh", check=False)
    txt = open(os.path.join(ROOT, "log.checkMesh")).read()
    bnd = open(os.path.join(ROOT, "constant", "polyMesh", "boundary")).read()
    if "impellers" not in bnd:
        raise RuntimeError("snappyHexMesh nao gerou o patch 'impellers' (ver log.snappyHexMesh)")
    nonOrtho = float(re.search(r"non-orthogonality Max:\s+([\d.]+)", txt).group(1))
    m = re.search(r"Error in face tets:\s+(\d+) faces", txt)
    nbad = int(m.group(1)) if m else 0       # tetraedros ruins: 10 -> roda bem; ~100 -> solver diverge (observado)
    meta = dict(geom=cfg.geom_of(p), cells=int(re.search(r"cells:\s+(\d+)", txt).group(1)),
                maxNonOrtho=nonOrtho, badTetFaces=nbad, meshOK=nonOrtho < 70 and nbad <= 25)
    if nbad > 50:
        raise RuntimeError(f"checkMesh: {nbad} faces com tetraedros ruins/negativos (ver log.checkMesh); "
                           "mude levemente cells_Dt e remalhe")
    json.dump(meta, open(os.path.join(ROOT, "mesh_meta.json"), "w"), indent=2)
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", nargs="*", default=[], metavar="CHAVE=VALOR", help="sobrescreve params.json")
    ap.add_argument("--no-run", action="store_true", help="so gera STL/dicionarios (sem blockMesh/snappy)")
    a = ap.parse_args()
    params = cfg.load()
    params.update({k: float(v) for k, v in (s.split("=") for s in a.set)})
    print(build(params, run=not a.no_run))
