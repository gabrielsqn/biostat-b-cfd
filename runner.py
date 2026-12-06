"""Orquestracao dos casos: malha -> decomposicao -> solver MPI -> reconstrucao -> KPIs (-> figuras/video).

    run_case(p)            um caso (single_phase: simpleFoam; two_phase: twoPhaseEulerFoam)
    rpm_sweep(p, rpms)     varre RPM reutilizando a malha; CSV + biostat_rpm_sweep.png
    fed_batch_compare(p)   simula o inicio (V0) e o fim (Vf) do fed-batch; results_t0.json / results_tf.json
'progress(frac, texto)' e opcional (a UI passa a barra de progresso).
"""
import json
import os
import re
import subprocess
import sys
import time

import build_mesh
import config as cfg
import post_process as pp
import twophase
from config import ROOT

SWEEP_RPM = (400, 600, 800, 1000)
_noop = lambda frac, text: None


def _case(p):
    return cfg.CASE2P if p["physics_mode"] == "two_phase" else ROOT


def _solve(p, progress=_noop, reuse=True, lo=0.0, hi=1.0):
    """malha (reutilizada se possivel) + solver + reconstrucao no estado 'p'. Progresso mapeado em [lo, hi]."""
    two = p["physics_mode"] == "two_phase"
    case, solver = _case(p), "twoPhaseEulerFoam" if two else "simpleFoam"
    at = lambda f, txt: progress(lo + (hi - lo) * f, txt)
    at(0.0, "Malha")
    if reuse and build_mesh.mesh_ready(p):
        build_mesh.build(p, run=False)
        build_mesh.clean_run()
    else:
        build_mesh.build(p)
    if two:
        twophase.write_case(p)
        end, env = float(p["endTime_2p"]), "export FOAM_SIGFPE=false; "
    else:
        end, env = float(p["endTime"]), ""
    at(0.1, "Decomposição")
    cfg.run_of("decomposePar -force", "log.decomposePar", case=case)
    proc = cfg.popen_of(env + cfg.solver_cmd(p, solver), "log.solver", case)
    while proc.poll() is None:
        try:
            t = re.findall(r"^Time = ([\d.e+-]+)", open(os.path.join(case, "log.solver")).read(), re.M)
            if t:
                at(0.1 + 0.8 * min(float(t[-1]) / end, 1.0), f"{solver}: t = {float(t[-1]):.4g}/{end:g}")
        except OSError:
            pass
        time.sleep(1.0)
    if proc.returncode:
        raise RuntimeError(f"{solver} falhou (ver {os.path.basename(case)}/log.solver)")
    at(0.9, "Reconstrução")
    cfg.run_of("reconstructPar -latestTime", "log.reconstructPar", case=case)


def run_case(p, progress=_noop, reuse=True, out=pp.RESULTS, figures=True):
    _solve(p, progress, reuse, 0.0, 0.85)
    progress(0.85, "KPIs")
    res = pp.kpis(p, out=out)
    if figures:
        progress(0.92, "Figuras e vídeo")
        subprocess.run([sys.executable, "post_process.py", "--figures"], cwd=ROOT, check=True, capture_output=True)
        subprocess.run(["xvfb-run", "-a", sys.executable, "post_process.py", "--video"], cwd=ROOT,
                       check=True, capture_output=True)
    progress(1.0, "Concluído")
    return res


def rpm_sweep(p, rpms=SWEEP_RPM, progress=_noop):
    """Uma malha, varios RPM. Retorna as linhas (dicts de KPIs) e grava CSV + figura 300 DPI."""
    rows, n = [], len(rpms)
    for i, rpm in enumerate(rpms):
        q = dict(p, RPM=float(rpm))
        _solve(q, lambda f, t, i=i: progress(f, f"{rpm:g} rpm · {t}"), reuse=True, lo=i / n, hi=(i + 0.9) / n)
        rows.append(pp.kpis(q, out=os.path.join(ROOT, f"results_rpm{int(rpm)}.json")))
    pp.figure_rpm_sweep(rows)
    progress(1.0, "Varredura concluída")
    return rows


def fed_batch_compare(p, progress=_noop):
    """Inicio (t0, V0, composicao inicial) vs fim (tf, Vf, composicao final). Malhas distintas (HL muda)."""
    if p["operation_mode"] != "fed_batch":
        raise ValueError("operation_mode deve ser 'fed_batch'")
    out = {}
    for i, which in enumerate(("t0", "tf")):
        q = cfg.state(p, which)
        _solve(q, lambda f, t, w=which: progress(f, f"{w} · {t}"), reuse=True, lo=i / 2, hi=(i + 0.9) / 2)
        out[which] = pp.kpis(q, out=os.path.join(ROOT, f"results_{which}.json"))
    progress(1.0, "Comparação concluída")
    return out
