#!/usr/bin/env python3
"""
Gera as superficies STL binarias (numpy + struct apenas) do Biostat B 2 L
em constant/triSurface/ :

    wall.stl      parede lateral (R = 65 mm) + fundo plano (z = 0)      [aberta]
    baffles.stl   4 chicanas (13 x 2 mm, coladas na parede)             [corpos fechados]
    impellers.stl 2 Rushton 6 pas (disco + pas)                         [corpos fechados]
    mrfZone.stl   2 cilindros (r = 32 mm) ao redor dos impelidores      [corpos fechados]

Convencoes
  * SI (metros). Eixo do tanque = z, origem no centro do fundo.
  * A geometria e gerada COMPLETA (360 graus); o setor de 180 graus (y >= 0)
    e recortado pelo background do blockMesh.
  * Normais dos corpos fechados apontam para FORA (necessario p/ cellZone).
  * Pas em 30+60k graus, chicanas em 45+90k graus  ->  nenhuma delas cai sobre
    o plano de corte y = 0 (faces cyclicAMI) e ambos os padroes sao invariantes
    a rotacao de 180 graus.

Dimensoes das pas: a especificacao rotula "largura = 10.6" e "altura = 13.25".
Adotou-se a Rushton padrao: comprimento RADIAL = Di/4 = 13.25 mm e altura
VERTICAL = Di/5 = 10.6 mm. Para inverter, troque BLADE_LEN_RAD / BLADE_HEIGHT.
"""
import math
import os
import struct
import sys

import numpy as np

# ----------------------------------------------------------------------------
# Parametros geometricos [m]
# ----------------------------------------------------------------------------
DT = 0.130                    # diametro do vaso
R_T = DT / 2.0
HL = 0.150                    # altura util (superficie livre = topo do blockMesh)
Z_OVER = HL + 0.010           # STL de parede/chicanas ultrapassa o topo (evita faces coincidentes)

DI = 0.053                    # diametro do impelidor
R_DISC = 0.040 / 2.0          # raio do disco
T_DISC = 0.002                # espessura do disco
BLADE_LEN_RAD = 0.01325       # comprimento radial da pa  (Di/4)
BLADE_HEIGHT = 0.0106         # altura vertical da pa     (Di/5)
BLADE_T = 0.002               # espessura da pa
N_BLADES = 6
BLADE_PHASE_DEG = 30.0
Z_IMP = (0.045, 0.105)        # posicao axial dos impelidores

BAFFLE_W = 0.013              # largura radial
BAFFLE_T = 0.002              # espessura
BAFFLE_ANGLES_DEG = (45.0, 135.0, 225.0, 315.0)
BAFFLE_Z0 = -0.002            # embute 2 mm abaixo do fundo (sem faces coincidentes)
BAFFLE_R_OUT = R_T + 0.001    # penetra 1 mm na parede

R_MRF = 0.032                 # raio da zona MRF
H_MRF = 0.030                 # altura de cada cilindro MRF (centrado no impelidor)

# Resolucao das malhas de superficie (so afeta qualidade do STL, nao o CFD)
N_WALL, H_WALL = 288, 0.0025
N_DISC, H_DISC = 96, 0.0013
N_MRF, H_MRF_EDGE = 128, 0.0016
H_BOX = 0.0015
H_BAFFLE = 0.003

OUT_DIR = os.path.join("constant", "triSurface")


# ----------------------------------------------------------------------------
# Primitivas
# ----------------------------------------------------------------------------
def _P(x, y, z):
    return np.array([x, y, z], dtype=float)


def _nonzero(a, b, c):
    return np.linalg.norm(np.cross(b - a, c - a)) > 1e-18


def quad_grid(p, u, v, h, outward):
    """Retangulo p + s*u + t*v subdividido (aresta ~h), normal orientada p/ 'outward'."""
    nu = max(1, int(math.ceil(np.linalg.norm(u) / h)))
    nv = max(1, int(math.ceil(np.linalg.norm(v) / h)))
    flip = np.dot(np.cross(u, v), outward) < 0.0
    tris = []
    for i in range(nu):
        for j in range(nv):
            a = p + u * (i / nu) + v * (j / nv)
            b = p + u * ((i + 1) / nu) + v * (j / nv)
            c = p + u * ((i + 1) / nu) + v * ((j + 1) / nv)
            d = p + u * (i / nu) + v * ((j + 1) / nv)
            if flip:
                tris += [(a, c, b), (a, d, c)]
            else:
                tris += [(a, b, c), (a, c, d)]
    return tris


def box(center, e1, e2, e3, half, h):
    """Paralelepipedo fechado, eixos (e1,e2,e3) ortonormais, semi-lados 'half'."""
    center = np.asarray(center, dtype=float)
    axes = [np.asarray(e, dtype=float) for e in (e1, e2, e3)]
    tris = []
    for k in range(3):
        a, b = [m for m in range(3) if m != k]
        for s in (+1.0, -1.0):
            c = center + s * axes[k] * half[k]
            p = c - axes[a] * half[a] - axes[b] * half[b]
            tris += quad_grid(p, axes[a] * 2 * half[a], axes[b] * 2 * half[b], h, s * axes[k])
    return tris


def _ring(r, z, n):
    return [_P(r * math.cos(2 * math.pi * m / n), r * math.sin(2 * math.pi * m / n), z)
            for m in range(n)]


def _strip(A, B):
    """Costura anel interno A -> externo B (listas de pontos, ambos CCW), normal +z."""
    na, nb = len(A), len(B)
    i = j = 0
    out = []
    while i < na or j < nb:
        adv_a = (j >= nb) or (i < na and (i + 1) * nb <= (j + 1) * na)
        if adv_a:
            t = (A[i % na], B[j % nb], A[(i + 1) % na])
            i += 1
        else:
            t = (A[i % na], B[j % nb], B[(j + 1) % nb])
            j += 1
        if _nonzero(*t):
            out.append(t)
    return out


def disk(r, z, n, h, up=True):
    """Disco plano em z, aneis concentricos (n multiplo de 4 no anel externo)."""
    nr = max(1, int(math.ceil(r / h)))
    rings = [[_P(0.0, 0.0, z)]]
    for k in range(1, nr + 1):
        nk = n if k == nr else max(4, 4 * int(round(n * k / nr / 4.0)))
        rings.append(_ring(r * k / nr, z, nk))
    tris = []
    for k in range(nr):
        tris += _strip(rings[k], rings[k + 1])
    if not up:
        tris = [(a, c, b) for (a, b, c) in tris]
    return tris


def cyl_side(r, z0, z1, n, h, outward=True):
    nz = max(1, int(math.ceil((z1 - z0) / h)))
    tris = []
    for j in range(nz):
        za = z0 + (z1 - z0) * j / nz
        zb = z0 + (z1 - z0) * (j + 1) / nz
        for m in range(n):
            t0 = 2 * math.pi * m / n
            t1 = 2 * math.pi * ((m + 1) % n) / n if m + 1 < n else 2 * math.pi
            a = _P(r * math.cos(t0), r * math.sin(t0), za)
            b = _P(r * math.cos(t1), r * math.sin(t1), za)
            c = _P(r * math.cos(t1), r * math.sin(t1), zb)
            d = _P(r * math.cos(t0), r * math.sin(t0), zb)
            # (a,b,c): tangente CCW x +z = +r (normal para fora)
            tris += [(a, b, c), (a, c, d)] if outward else [(a, c, b), (a, d, c)]
    return tris


def closed_cylinder(r, z0, z1, n, h, cx=0.0, cy=0.0):
    tris = cyl_side(r, z0, z1, n, h, True)
    tris += disk(r, z1, n, h, up=True)
    tris += disk(r, z0, n, h, up=False)
    return tris


# ----------------------------------------------------------------------------
# Superficies
# ----------------------------------------------------------------------------
def build_wall():
    tris = cyl_side(R_T, 0.0, Z_OVER, N_WALL, H_WALL, outward=False)  # normal p/ dentro
    tris += disk(R_T, 0.0, N_WALL, H_WALL, up=True)                    # fundo, normal +z (p/ fluido)
    return tris


def build_baffles():
    tris = []
    zc = 0.5 * (BAFFLE_Z0 + Z_OVER)
    hz = 0.5 * (Z_OVER - BAFFLE_Z0)
    rc = 0.5 * ((R_T - BAFFLE_W) + BAFFLE_R_OUT)
    hr = 0.5 * (BAFFLE_R_OUT - (R_T - BAFFLE_W))
    for ang in BAFFLE_ANGLES_DEG:
        a = math.radians(ang)
        er = _P(math.cos(a), math.sin(a), 0.0)
        et = _P(-math.sin(a), math.cos(a), 0.0)
        ez = _P(0.0, 0.0, 1.0)
        c = er * rc + ez * zc
        tris += box(c, er, et, ez, (hr, BAFFLE_T / 2, hz), H_BAFFLE)
    return tris


def build_impellers():
    tris = []
    for zc in Z_IMP:
        # disco (cilindro fechado)
        tris += closed_cylinder(R_DISC, zc - T_DISC / 2, zc + T_DISC / 2, N_DISC, H_DISC)
        # pas: caixas fechadas; r in [RI - L, RI]
        r_tip = DI / 2
        r_in = r_tip - BLADE_LEN_RAD
        rc = 0.5 * (r_in + r_tip)
        for k in range(N_BLADES):
            a = math.radians(BLADE_PHASE_DEG + 360.0 / N_BLADES * k)
            er = _P(math.cos(a), math.sin(a), 0.0)
            et = _P(-math.sin(a), math.cos(a), 0.0)
            ez = _P(0.0, 0.0, 1.0)
            c = er * rc + ez * zc
            tris += box(c, er, et, ez, (BLADE_LEN_RAD / 2, BLADE_T / 2, BLADE_HEIGHT / 2), H_BOX)
    return tris


def build_mrf():
    tris = []
    for zc in Z_IMP:
        tris += closed_cylinder(R_MRF, zc - H_MRF / 2, zc + H_MRF / 2, N_MRF, H_MRF_EDGE)
    return tris


# ----------------------------------------------------------------------------
# I/O e verificacao
# ----------------------------------------------------------------------------
def to_array(tris):
    return np.array([[a, b, c] for (a, b, c) in tris], dtype=float)


def signed_volume(T):
    return float(np.sum(np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2]))) / 6.0)


def write_stl(path, T, tag):
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1)
    n = n / np.where(ln > 0, ln, 1.0)[:, None]
    hdr = ("biostatB-2L " + tag)[:80].encode("ascii").ljust(80, b" ")
    with open(path, "wb") as f:
        f.write(hdr)
        f.write(struct.pack("<I", len(T)))
        for k in range(len(T)):
            f.write(struct.pack("<12fH", *n[k], *T[k].ravel(), 0))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    pi = math.pi
    vol_disc = pi * R_DISC ** 2 * T_DISC
    vol_blade = BLADE_LEN_RAD * BLADE_T * BLADE_HEIGHT
    expected = {
        "wall": None,  # aberta
        "baffles": len(BAFFLE_ANGLES_DEG) * (BAFFLE_R_OUT - (R_T - BAFFLE_W)) * BAFFLE_T * (Z_OVER - BAFFLE_Z0),
        "impellers": len(Z_IMP) * (vol_disc + N_BLADES * vol_blade),
        "mrfZone": len(Z_IMP) * pi * R_MRF ** 2 * H_MRF,
    }
    builders = {"wall": build_wall, "baffles": build_baffles,
                "impellers": build_impellers, "mrfZone": build_mrf}
    ok = True
    print(f"{'surface':10s} {'triangles':>9s} {'signed vol [m3]':>16s} {'expected [m3]':>14s}  bbox [mm]")
    for name, fn in builders.items():
        T = to_array(fn())
        write_stl(os.path.join(OUT_DIR, name + ".stl"), T, name)
        v = signed_volume(T)
        e = expected[name]
        lo, hi = T.reshape(-1, 3).min(0) * 1e3, T.reshape(-1, 3).max(0) * 1e3
        es = "open" if e is None else f"{e:.4e}"
        vs = "-" if e is None else f"{v:.4e}"
        print(f"{name:10s} {len(T):9d} {vs:>16s} {es:>14s}  "
              f"x[{lo[0]:.1f},{hi[0]:.1f}] y[{lo[1]:.1f},{hi[1]:.1f}] z[{lo[2]:.1f},{hi[2]:.1f}]")
        if e is not None:
            # impellers: pas sobrepostas ao disco -> volume assinado = soma dos volumes (tol. pequena)
            if not (v > 0 and abs(v - e) / e < 1e-3):
                print(f"  !! {name}: volume/orientacao inconsistente (normais devem apontar p/ fora)")
                ok = False
    if not ok:
        sys.exit(1)
    print(f"STL escritos em {OUT_DIR}/")


if __name__ == "__main__":
    main()
