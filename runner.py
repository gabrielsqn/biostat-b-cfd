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
import checks
import config as cfg
import mixing
import post_process as pp
import store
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


def _run(p, progress, reuse, lo, hi, out, tracer=False, label=""):
    """solve + KPIs + convergencia + (tracador) + registro no banco. Retorna results (dict)."""
    t0 = time.time()
    _solve(p, progress, reuse, lo, hi - 0.1 * (hi - lo))
    two = p["physics_mode"] == "two_phase"
    progress(hi - 0.08 * (hi - lo), "KPIs")
    res = pp.kpis(p, out=out)
    case = _case(p)
    res.update(convergence=checks.convergence(res, p, case), residuals=checks.solver_history(os.path.join(ROOT, "log.solver")) if not two else {},
               inputs_hash=store.inputs_hash(p), params=p, wall_s=time.time() - t0, nproc=int(p["nproc"]),
               solver="twoPhaseEulerFoam" if two else "simpleFoam", iterations=int(p["endTime"]) if not two else None)
    try:
        res["mesh"] = json.load(open(os.path.join(ROOT, "mesh_meta.json")))
    except OSError:
        res["mesh"] = {}
    if tracer and not two:
        progress(hi - 0.05 * (hi - lo), "Traçador (θ95)")
        mx = mixing.run_tracer(p)
        res.update(theta95_tracer=mx["theta95_tracer"], theta95_tracer_range=mx["theta95_range"], theta95_vol=mx["theta95_vol"],
                   theta95_vol_range=mx["theta95_vol_range"], mixing=mx)
    res["run_id"] = store.record("cfd_2p" if two else "cfd", p, res, dict(wall_s=res["wall_s"], mesh=res["mesh"]), label)
    json.dump(res, open(out, "w"), indent=2, default=str)
    return res


def run_case(p, progress=_noop, reuse=True, out=pp.RESULTS, figures=True, tracer=False, label=""):
    res = _run(p, progress, reuse, 0.0, 0.9, out, tracer, label)
    if figures:
        progress(0.92, "Figuras e vídeo")
        subprocess.run([sys.executable, "post_process.py", "--figures"], cwd=ROOT, check=True, capture_output=True)
        subprocess.run(["xvfb-run", "-a", sys.executable, "post_process.py", "--video"], cwd=ROOT, check=True, capture_output=True)
    progress(1.0, "Concluído")
    return res


def rpm_sweep(p, rpms=SWEEP_RPM, progress=_noop):
    """Uma malha, varios RPM. Retorna as linhas (dicts de KPIs) e grava CSV + figura 300 DPI."""
    rows, n = [], len(rpms)
    for i, rpm in enumerate(rpms):
        q = dict(p, RPM=float(rpm))
        rows.append(_run(q, lambda f, t, i=i, rpm=rpm: progress(f, f"{rpm:g} rpm · {t}"), True, i / n, (i + 1) / n,
                         os.path.join(ROOT, f"results_rpm{int(rpm)}.json"), label=f"varredura {rpm:g} rpm"))
    pp.figure_rpm_sweep(rows)
    progress(1.0, "Varredura concluída")
    return rows


def fed_batch_compare(p, progress=_noop, tracer=False):
    """Inicio (t0, V0, composicao inicial) vs fim (tf, Vf, composicao final). Malhas distintas (HL muda)."""
    if p["operation_mode"] != "fed_batch":
        raise ValueError("operation_mode deve ser 'fed_batch'")
    out = {}
    for i, which in enumerate(("t0", "tf")):
        out[which] = _run(cfg.state(p, which), lambda f, t, w=which: progress(f, f"{w} · {t}"), True, i / 2, (i + 1) / 2,
                          os.path.join(ROOT, f"results_{which}.json"), tracer, label=f"fed-batch {which}")
    progress(1.0, "Comparação concluída")
    return out
