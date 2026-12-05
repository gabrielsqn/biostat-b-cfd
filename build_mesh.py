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
                rd=0.375 * Di, td=0.04 * Di,            # disco 0.75*Di, espessura
                bl=Di / 4, bh=Di / 5, bt=0.04 * Di,     # pa Rushton: comprimento radial, altura, espessura
                rs=0.11 * Di,                           # eixo
                wb=Dt / 10, tb=Dt * 2 / 130,            # chicana: largura, espessura
                rz=0.6 * Di, hz=0.3 * Di)               # zona MRF: raio, folga axial


def surfaces(p, g):
    h, R, Di, C = g["h0"] / 2, g["R"], p["Di"], (p["C1"], p["C2"])
    wall = cyl(R, 0, g["zt"], h, inward=True, top=False) + disk(R, 0, h, up=True)

    baffles, r_in, r_out = [], R - g["wb"], R * 1.015           # penetra 1.5 % na parede
    for a in np.radians(45 + 90 * np.arange(4)):
        er, et = vec(math.cos(a), math.sin(a), 0), vec(-math.sin(a), math.cos(a), 0)
        z0, z1 = -g["h0"] / 2, g["zt"]
        baffles += box(er * (r_in + r_out) / 2 + Z * (z0 + z1) / 2, (er, et, Z),
                       ((r_out - r_in) / 2, g["tb"] / 2, (z1 - z0) / 2), g["h0"])

    imp = cyl(g["rs"], C[0] - g["bh"] / 2, g["zt"], h)          # eixo (do cubo inferior ate acima da superficie)
    for zc in C:
        imp += cyl(g["rd"], zc - g["td"] / 2, zc + g["td"] / 2, h)
        for a in np.radians(30 + 60 * np.arange(6)):
            er, et = vec(math.cos(a), math.sin(a), 0), vec(-math.sin(a), math.cos(a), 0)
            imp += box(er * (Di / 2 - g["bl"] / 2) + Z * zc, (er, et, Z), (g["bl"] / 2, g["bt"] / 2, g["bh"] / 2), h)

    mrf = cyl(g["rz"], C[0] - g["hz"], C[1] + g["hz"], h)       # uma zona unica envolvendo as duas turbinas
    return dict(wall=wall, baffles=baffles, impellers=imp, mrfZone=mrf)


def write_stl(name, tris):
    T = np.array(tris)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    os.makedirs(os.path.join(ROOT, "constant", "triSurface"), exist_ok=True)
    with open(os.path.join(ROOT, "constant", "triSurface", name + ".stl"), "wb") as f:
        f.write(f"biostat {name}".encode().ljust(80))
        f.write(struct.pack("<I", len(T)))
        for k in range(len(T)):
            f.write(struct.pack("<12fH", *n[k], *T[k].ravel(), 0))
    if name != "wall":                                           # corpos fechados: volume > 0 => normais p/ fora
        assert np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() > 0, f"{name}: normais invertidas"


def write_macros(p, g):
    """system/geometryParams: valores que blockMeshDict e snappyHexMeshDict referenciam como $nome."""
    h0, R, Di, HL, C1, C2 = g["h0"], g["R"], p["Di"], p["HL"], p["C1"], p["C2"]
    nxy = 2 * math.ceil((R + 2 * h0) / h0)                       # caixa de fundo com 2 celulas de folga
    nz = math.ceil((HL + 2 * h0) / h0)
    ang = math.radians(17.3)                                     # locationInMesh: entre chicanas, entre turbinas
    m = dict(half=nxy * h0 / 2, mhalf=-nxy * h0 / 2, zb=HL - nz * h0, zt=HL, nxy=nxy, nz=nz,
             coreR=0.58 * Di, jetR=min(1.06 * Di, 0.92 * R),
             locX=0.77 * R * math.cos(ang), locY=0.77 * R * math.sin(ang), locZ=(C1 + C2) / 2 + 4e-4)
    for i, c in ((1, C1), (2, C2)):
        m.update({f"core{i}lo": c - 0.15 * Di, f"core{i}hi": c + 0.15 * Di,
                  f"jet{i}lo": c - 0.265 * Di, f"jet{i}hi": c + 0.265 * Di})
    with open(os.path.join(ROOT, "system", "geometryParams"), "w") as f:
        f.write("// gerado por build_mesh.py - nao editar\n" + "".join(f"{k} {v:.8g};\n" for k, v in m.items()))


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
    return meta["geom"] == {k: p[k] for k in cfg.GEOM_KEYS} and os.path.exists(
        os.path.join(ROOT, "constant", "polyMesh", "boundary"))


def build(p, run=True):
    """Gera STL + dicionarios e (run=True) malha. Retorna dict com celulas e status do checkMesh."""
    erros = cfg.validate(p)
    if erros:
        raise ValueError("; ".join(erros))
    cfg.save(p)
    g = dims(p)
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
    meta = dict(geom={k: p[k] for k in cfg.GEOM_KEYS}, cells=int(re.search(r"cells:\s+(\d+)", txt).group(1)),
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
