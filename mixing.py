"""Tempo de mistura por traçador passivo em campo congelado (scalarTransportFoam sobre o U/phi do simpleFoam).

Definicao:  theta95 = ultimo instante em que algum ponto da malha tem |C - C_medio|/C_medio > 5 %  (criterio global, rigoroso).
Esquema upwind implicito (estavel em Co >> 1): sua difusao numerica (~|U| h/2) favorece a mistura => theta95 e uma ESTIMATIVA
INFERIOR; ela nao substitui medicao nem um traçador resolvido em esquema de alta ordem (limitedLinear exige dt ~ 1e-3 e dias de CPU).
Hipoteses (declaradas nos resultados): campo de escoamento estacionario (MRF) congelado; difusividade turbulenta UNIFORME
D = nu/Sc + nu_t/Sc_t (Sc_t = 0,7) -- scalarTransportFoam aceita so DT constante; por isso sao rodadas duas variantes
(nu_t mediano = bulk, nu_t medio = limite superior) e o resultado e um intervalo. Pulso esferico injetado no ponto escolhido.
"""
import glob
import json
import math
import os
import re
import shutil

import numpy as np

import config as cfg
from config import ROOT

SC, SCT = 1.0, 0.7
WRITE_DT = 0.05                                    # intervalo de gravacao de T [s] (resolucao de theta95)
HDR = 'FoamFile { version 2.0; format ascii; class %s; object %s; }\n'


def _put(path, cls, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(HDR % (cls, os.path.basename(path)) + body)


def injection_point(p, where):
    R, Di = p["Dt"] / 2, p["Di"]
    zt = max(cfg.impeller_heights(p))
    return dict(top_surface=(0.5 * R, 0.0, p["HL"] - 8e-3), impeller_discharge=(0.6 * Di, 0.0, zt),
                bottom=(0.5 * R, 0.0, 12e-3))[where]


def _latest(root):
    ts = [(float(os.path.basename(d)), d) for d in glob.glob(os.path.join(root, "*"))
          if os.path.isdir(d) and re.fullmatch(r"[0-9.e+-]+", os.path.basename(d)) and float(os.path.basename(d)) > 0]
    return max(ts)[1]


def write_case(p, where, tag, DT, t_end, dt, case):
    src = _latest(ROOT)
    shutil.rmtree(case, ignore_errors=True)
    os.makedirs(os.path.join(case, "constant"))
    shutil.copytree(os.path.join(ROOT, "constant", "polyMesh"), os.path.join(case, "constant", "polyMesh"))
    for f in ("U", "phi"):
        shutil.copy(os.path.join(src, f), os.path.join(case, "0", f) if os.path.isdir(os.path.join(case, "0")) else _mk0(case, src, f))
    x, y, z = injection_point(p, where)
    h = p["Dt"] / p["cells_Dt"]
    rad = 1.3 * h                                                         # pulso ~ 2-3 celulas de raio
    _put(os.path.join(case, "0", "T"), "volScalarField",
         'dimensions [0 0 0 0 0 0 0];\ninternalField uniform 0;\nboundaryField { ".*" { type zeroGradient; } }\n')
    _put(os.path.join(case, "constant", "transportProperties"), "dictionary", f"DT DT [0 2 -1 0 0 0 0] {DT:.6e};\n")
    _put(os.path.join(case, "system", "setFieldsDict"), "dictionary",
         f"defaultFieldValues (volScalarFieldValue T 0);\nregions ( sphereToCell {{ origin ({x} {y} {z}); radius {rad}; "
         f"fieldValues (volScalarFieldValue T 1); }} );\n")
    _put(os.path.join(case, "system", "controlDict"), "dictionary", f"""application scalarTransportFoam;
startFrom startTime; startTime 0; stopAt endTime; endTime {t_end}; deltaT {dt};
writeControl runTime; writeInterval {WRITE_DT}; writeFormat binary; writePrecision 8; runTimeModifiable no;
""")
    _put(os.path.join(case, "system", "fvSchemes"), "dictionary", """ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,T) bounded Gauss upwind; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
""")
    _put(os.path.join(case, "system", "fvSolution"), "dictionary", """solvers { T { solver PBiCGStab; preconditioner DILU; tolerance 1e-7; relTol 0; } }
SIMPLE { nNonOrthogonalCorrectors 0; }
""")
    open(os.path.join(case, "t.foam"), "w").close()


def _mk0(case, src, f):
    os.makedirs(os.path.join(case, "0"), exist_ok=True)
    return os.path.join(case, "0", f)


def read_scalar(path):
    """Campo escalar binario (double) de uma pasta de tempo."""
    raw = open(path, "rb").read()
    i = raw.index(b"List<scalar>")
    m = re.match(rb"\s*(\d+)\s*\(", raw[i + 12:i + 80])
    n, k = int(m.group(1)), i + 12 + m.end()
    return np.frombuffer(raw[k:k + 8 * n], dtype="<f8")


def _parse(case, vol):
    """Min, max e media volumetrica de T em cada tempo gravado -> theta95 (criterio global de 5 %)."""
    dirs = sorted((float(os.path.basename(d)), d) for d in glob.glob(os.path.join(case, "*"))
                  if os.path.isdir(d) and re.fullmatch(r"[0-9.e+-]+", os.path.basename(d)) and float(os.path.basename(d)) > 0)
    t, mn, mx, cm, fw = [], [], [], [], []
    for ti, d in dirs:
        T = read_scalar(os.path.join(d, "T"))
        c = float((T * vol).sum() / vol.sum())
        t.append(ti); mn.append(T.min()); mx.append(T.max()); cm.append(c)
        fw.append(float(vol[np.abs(T - c) <= 0.05 * c].sum() / vol.sum()))      # fracao do volume dentro de +-5 %
        shutil.rmtree(d)                                            # so a serie interessa; evita gigabytes em disco
    t, mn, mx, cm = map(np.array, (t, mn, mx, cm))
    dev = np.maximum(np.abs(mx - cm), np.abs(mn - cm)) / np.maximum(cm, 1e-30)
    bad = np.where(dev > 0.05)[0]
    theta = None if (len(bad) and bad[-1] + 1 >= len(t)) else float(t[bad[-1] + 1] if len(bad) else t[0])
    fw = np.array(fw)
    bad2 = np.where(fw < 0.95)[0]
    theta_v = None if (len(bad2) and bad2[-1] + 1 >= len(t)) else float(t[bad2[-1] + 1] if len(bad2) else t[0])
    return dict(theta95=theta, theta95_vol=theta_v, frac_within=fw.tolist(), converged=theta is not None, t=t.tolist(), dev=dev.tolist(), C_mean=float(cm[-1]),
                mass_drift_pct=float(abs(cm[-1] - cm[0]) / cm[0] * 100))


def run_tracer(p, where=None, t_end=None, dt=0.02, progress=lambda f, t: None):
    """Duas variantes de difusividade em paralelo; devolve intervalo de theta95 e a curva de homogeneizacao."""
    where = where or ("top_surface" if p["feed_point"] == "top_surface" else "impeller_discharge")
    d = cfg.derived(p)
    import post_process as pp
    internal = pp.load_case()[0]
    nut = np.asarray(internal.cell_data["nut"], float)
    vol = internal.compute_cell_sizes(length=False, area=False, volume=True).cell_data["Volume"]
    variants = {"mediana": float(np.median(nut)), "media": float(nut.mean())}
    t_end = t_end or 8.0
    procs, cases = {}, {}
    for tag, nt in variants.items():
        case = os.path.join(ROOT, f"tracer_{tag}")
        DT = d["nu"] / SC + nt / SCT
        write_case(p, where, tag, DT, t_end, dt, case)
        cfg.run_of("setFields", "log.setFields", case=case)
        procs[tag] = cfg.popen_of("export FOAM_SIGFPE=false; scalarTransportFoam", "log.tracer", case)
        cases[tag] = (case, DT)
    res = {}
    for tag, pr in procs.items():
        pr.wait()
        case, DT = cases[tag]
        if pr.returncode:
            raise RuntimeError(f"scalarTransportFoam falhou (ver tracer_{tag}/log.tracer)")
        for junk in ("constant", "0"):                                   # malha e campos copiados nao sao mais necessarios (so os logs)
            shutil.rmtree(os.path.join(case, junk), ignore_errors=True)
        res[tag] = dict(_parse(case, vol), D_eff=DT, nut_used=variants[tag])
    th = [r["theta95"] for r in res.values() if r["theta95"] is not None]
    tv = [r["theta95_vol"] for r in res.values() if r["theta95_vol"] is not None]
    out = dict(where=where, definition="último instante com |C−C̄|/C̄ > 5 % em qualquer célula (critério global); alternativo: 95 % do volume dentro de ±5 %",
               frozen_field=True, theta95_tracer=res["mediana"]["theta95"], theta95_range=[min(th), max(th)] if th else None,
               theta95_vol=res["mediana"]["theta95_vol"], theta95_vol_range=[min(tv), max(tv)] if tv else None,
               scheme="upwind implícito (difusão numérica favorece a mistura: estimativa inferior)", Sc_t=SCT,
               mesh_sensitivity="não avaliada", variants=res, t_end=t_end, dt=dt, injection=injection_point(p, where))
    json.dump(out, open(os.path.join(ROOT, "mixing.json"), "w"))
    return out
