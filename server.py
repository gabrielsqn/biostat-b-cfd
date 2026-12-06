"""Servidor da plataforma (FastAPI): API de calculo + SPA estatica em web/.   python3 server.py [--port 8000]"""
import argparse
import json
import math
import os
import threading
import time
import traceback
import uuid

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import analytic
import build_mesh
import checks
import config as cfg
import equipment
import experimental
import post_process as pp
import provenance
import runner
import store
import surrogate
import thermo
import trajectory
import twophase
from config import ROOT

app = FastAPI(title="Biostat Hydrodynamic Intelligence Platform")
WEB = os.path.join(ROOT, "web")
INTS = ("n_impellers", "n_blades", "n_baffles", "nproc", "cells_Dt", "endTime")
STR = ("impeller_type", "thermo_model", "physics_mode", "drag_model", "operation_mode", "feed_point", "fedbatch_state", "rheology", "prop_source")


def coerce(body):
    p = {**cfg.DEFAULTS, **{k: v for k, v in (body or {}).items() if k in cfg.DEFAULTS}}
    for k, v in list(p.items()):
        if k in INTS:
            p[k] = int(v)
        elif k in STR or k == "geom_status":
            pass
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            p[k] = float(v)
    return p


def safe(fn):
    try:
        return fn()
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e))


# ----------------------------------------------------------------------------- metadados
@app.get("/api/meta")
def meta():
    return dict(defaults=cfg.DEFAULTS,
                geom_status=cfg.GEOM_STATUS, models=list(thermo.MODELS), fields=thermo.FIELDS,
                ui={k: list(v) for k, v in thermo.UI.items()}, presets=thermo.PRESETS, sweep_rpm=list(runner.SWEEP_RPM),
                origins=provenance.ORIGINS, kpi=provenance.KPI, environment=store.environment())


@app.post("/api/geometry")
def geometry(body: dict = Body(...)):
    p = cfg.state(coerce(body))
    g = build_mesh.dims(p)
    return dict(report=cfg.geom_report(p), errors=[e for e in cfg.validate(p) if "termodin" not in e], status=cfg.geom_status(p),
                derived={k: v * 1e3 for k, v in g.items() if k not in ("h0",)}, ratios=dict(
                    Di_Dt=p["Di"] / p["Dt"], HL_Dt=p["HL"] / p["Dt"], C1_Dt=p["C1"] / p["Dt"], S_Di=(p["C2"] - p["C1"]) / p["Di"]),
                heights=cfg.impeller_heights(p))


@app.post("/api/thermo")
def thermo_(body: dict = Body(...)):
    p = coerce(body)
    d = safe(lambda: cfg.derived(p))
    g = cfg.state(p)
    mu_app = analytic.apparent_viscosity(p, analytic.KS[p["impeller_type"]] * d["N"])
    return dict(rho=d["rho"], mu_cP=d["mu_cP"], nu=d["nu"], sigma=d["sigma"], summary=d["summary"], N=d["N"], v_tip=d["v_tip"], Re=d["Re"],
                mu_app_cP=mu_app * 1e3, model=p["thermo_model"],
                provenance=dict(modelo=p["thermo_model"], origem="modelo termodinâmico/correlação" if p["thermo_model"] != "manual" else "valor informado pelo usuário"))


@app.post("/api/analytic")
def analytic_(body: dict = Body(...)):
    p = coerce(body.get("params"))
    level, calib = int(body.get("level", 2)), body.get("calib")
    return safe(lambda: analytic.evaluate(cfg.state(p), level, calib))


@app.post("/api/trajectory")
def trajectory_(body: dict = Body(...)):
    p = coerce(body.get("params"))
    return safe(lambda: trajectory.evaluate(p, body.get("frames"), int(body.get("n", 25)), float(body.get("qO2", 3.0)),
                                            float(body.get("DO_pct", 30.0)), body.get("calib")))


@app.get("/api/trajectory/defaults")
def traj_defaults(V0: float = 1.2, Vf: float = 1.9):
    return trajectory.default_keyframes(coerce(dict(V0_L=V0, Vf_L=Vf)))


# ----------------------------------------------------------------------------- equipamentos
@app.get("/api/equipment")
def equip_list():
    return equipment.list_all()


@app.post("/api/equipment")
def equip_save(body: dict = Body(...)):
    equipment.save(body["name"], coerce(body["params"]), body.get("description", ""))
    return equipment.list_all()


@app.delete("/api/equipment")
def equip_del(name: str):
    equipment.delete(name)
    return equipment.list_all()


# ----------------------------------------------------------------------------- jobs CFD
JOBS, LOCK = {}, threading.Lock()


def _job(kind, p, opts):
    jid = uuid.uuid4().hex[:8]
    job = dict(id=jid, kind=kind, state="running", progress=0.0, text="Iniciando", t0=time.time(), result=None, error=None)
    JOBS[jid] = job

    def prog(f, t):
        job.update(progress=float(f), text=t)

    def work():
        try:
            if kind == "run":
                r = runner.run_case(cfg.state(p), prog, opts.get("reuse", True), tracer=opts.get("tracer", False), label=opts.get("label", ""))
                job["result"] = dict(run_id=r["run_id"])
            elif kind == "sweep":
                rows = runner.rpm_sweep(cfg.state(p), sorted(float(x) for x in opts.get("rpms", runner.SWEEP_RPM)), prog)
                job["result"] = dict(run_ids=[r["run_id"] for r in rows])
            elif kind == "compare":
                r = runner.fed_batch_compare(p, prog, opts.get("tracer", False))
                job["result"] = dict(run_ids=[r["t0"]["run_id"], r["tf"]["run_id"]])
            job.update(state="done", progress=1.0, text="Concluído")
        except Exception as e:
            job.update(state="error", error=str(e), trace=traceback.format_exc()[-1500:])
        finally:
            job["t1"] = time.time()
            LOCK.release()

    threading.Thread(target=work, daemon=True).start()
    return job


@app.post("/api/jobs")
def jobs_start(body: dict = Body(...)):
    p, kind = coerce(body.get("params")), body["kind"]
    states = [cfg.state(p, w) for w in ("t0", "tf")] if kind == "compare" else [cfg.state(p)]
    errs = sorted({e for q in states for e in cfg.validate(q)})
    if errs:
        raise HTTPException(422, "; ".join(errs))
    if kind == "compare" and p["operation_mode"] != "fed_batch":
        raise HTTPException(422, "comparação exige operation_mode = fed_batch")
    if not LOCK.acquire(blocking=False):
        raise HTTPException(409, "há uma simulação em andamento (o OpenFOAM usa um único diretório de caso)")
    return _job(kind, p, body.get("options", {}))


@app.get("/api/jobs/{jid}")
def jobs_get(jid: str):
    j = JOBS.get(jid)
    if not j:
        raise HTTPException(404)
    log = ""
    for f in ("twophase/log.solver", "log.solver", "log.blockMesh"):
        fp = os.path.join(ROOT, f)
        if os.path.exists(fp) and j["state"] == "running":
            log = open(fp, errors="ignore").read()[-1800:]
            break
    return {**j, "elapsed": (j.get("t1") or time.time()) - j["t0"], "log": log}


@app.get("/api/jobs")
def jobs_list():
    return sorted(JOBS.values(), key=lambda j: -j["t0"])[:20]


# ----------------------------------------------------------------------------- resultados e rastreabilidade
def _payload(r):
    p = r["params"] if "params" in r else cfg.load()
    out = dict(r)
    out["quality"] = checks.quality(r, {**cfg.DEFAULTS, **p})
    return out


@app.post("/api/results/latest")
def results_latest(body: dict = Body(default={})):
    f = pp.RESULTS
    if not os.path.exists(f):
        return dict(results=None)
    r = json.load(open(f))
    cur = store.inputs_hash(cfg.state(coerce(body.get("params")))) if body.get("params") else None
    arts = {k: os.path.exists(v) and time.time() for k, v in dict(pub=pp.FIG_PUB, prof=pp.FIG_PROF, multi=pp.FIG_MULTI, sweep=pp.FIG_SWEEP,
                                                                   video=pp.VIDEO, csv=pp.CSV_SWEEP).items()}
    return dict(results=_payload(r), stale=(cur is not None and cur != r.get("inputs_hash")), current_hash=cur,
                artifacts={k: bool(v) for k, v in arts.items()})


@app.get("/api/runs")
def runs_list(limit: int = 100):
    return [dict(id=r["id"], ts=r["ts"], kind=r["kind"], label=r["label"], inputs_hash=r["inputs_hash"],
                 RPM=r["params"].get("RPM"), physics=r["params"].get("physics_mode"), cells_Dt=r["params"].get("cells_Dt"),
                 Np=r["results"].get("Np"), P_V=r["results"].get("P_V"), kLa_h=r["results"].get("kLa_h"),
                 wall_s=r["meta"].get("wall_s"), openfoam=r["meta"]["environment"]["openfoam"]) for r in store.runs(limit)]


@app.get("/api/runs/{rid}")
def run_get(rid: str):
    r = store.get(rid)
    if not r:
        raise HTTPException(404)
    r["results"]["quality"] = checks.quality(r["results"], {**cfg.DEFAULTS, **r["params"]})
    return r


_FC = {}


@app.post("/api/fields")
def fields(body: dict = Body(default={})):
    p = coerce(body.get("params"))
    two = p["physics_mode"] == "two_phase"
    case = cfg.CASE2P if two else ROOT
    try:
        key = (case, os.path.getmtime(os.path.join(case, "constant", "polyMesh", "boundary")), tuple(sorted(os.listdir(case))), p["HL"], p["RPM"])
    except OSError:
        raise HTTPException(404, "sem caso CFD")
    if key not in _FC:
        _FC.clear()
        internal, patches = pp.load_case(case=case)
        if two:
            pp.liquid_view(internal, patches, cfg.derived(p)["rho"])
        _FC[key] = pp.fields_payload(internal, p)
    return _FC[key]


ART = dict(pub=pp.FIG_PUB, prof=pp.FIG_PROF, multi=pp.FIG_MULTI, sweep=pp.FIG_SWEEP, video=pp.VIDEO, csv=pp.CSV_SWEEP)


@app.get("/api/artifact/{name}")
def artifact(name: str):
    f = ART.get(name)
    if not f or not os.path.exists(f):
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


@app.get("/api/sweep")
def sweep_rows():
    import csv
    return list(csv.DictReader(open(pp.CSV_SWEEP))) if os.path.exists(pp.CSV_SWEEP) else []


# ----------------------------------------------------------------------------- experimental e predicao
@app.post("/api/experimental/upload")
def exp_upload(body: dict = Body(...)):
    rows = safe(lambda: experimental.parse_csv(body["csv"]))
    store.add_experiment(body.get("name") or "campanha", body.get("equipment", ""), rows)
    return store.experiments()


@app.get("/api/experimental")
def exp_list():
    return store.experiments()


@app.delete("/api/experimental")
def exp_del(id: str):
    store.delete_experiment(id)
    return store.experiments()


@app.post("/api/experimental/compare")
def exp_compare(body: dict = Body(...)):
    p, sets = cfg.state(coerce(body.get("params"))), store.experiments()
    if not sets:
        raise HTTPException(404, "sem dados experimentais")
    pairs, m = experimental.analytic_vs_experiment(sets, p, body.get("calib"))
    fit = experimental.fit_calibration(sets, p)
    return dict(pairs=pairs, metrics=m, calibration=fit)


@app.post("/api/surrogate")
def surrogate_(body: dict = Body(...)):
    return surrogate.predict(cfg.state(coerce(body.get("params"))))


@app.post("/api/sensitivity")
def sensitivity(body: dict = Body(...)):
    """Varredura analitica instantanea de uma variavel (RPM, vvm, volume, viscosidade, temperatura)."""
    p = cfg.state(coerce(body.get("params")))
    var, lo, hi, n = body["variable"], float(body["lo"]), float(body["hi"]), int(body.get("n", 15))
    rows = []
    for i in range(n):
        v = lo + (hi - lo) * i / max(n - 1, 1)
        q = dict(p)
        if var == "V_L":
            q["HL"] = cfg.HL_from_V(p["Dt"], v)
        elif var == "mu_cP":
            q.update(thermo_model="manual", mu_cP_manual=v, rho_manual=cfg.derived(p)["rho"])
        else:
            q[var] = v
        try:
            vals = analytic.values(analytic.evaluate(q, 2, body.get("calib")))
        except ValueError:
            continue
        rows.append(dict(x=v, **{k: vals.get(k) for k in ("Re", "P_tot", "P_V", "kLa", "theta95", "gamma_dot", "eta_K_um", "holdup", "t_circ")}))
    return dict(variable=var, rows=rows)


@app.post("/api/optimize")
def optimize(body: dict = Body(...)):
    """Maximiza kLa sujeito a gamma_dot <= limite e P/V <= limite (grade RPM x vvm na calculadora analitica); devolve fronteira de Pareto kLa x P/V."""
    p = cfg.state(coerce(body.get("params")))
    g_lim, pv_lim = float(body.get("gamma_max", 3000)), float(body.get("pv_max", 8000))
    rpm0, rpm1, v0, v1 = (float(body.get(k, d)) for k, d in (("rpm_lo", 300), ("rpm_hi", 1200), ("vvm_lo", .2), ("vvm_hi", 1.5)))
    pts = []
    for i in range(25):
        for j in range(14):
            q = dict(p, RPM=rpm0 + (rpm1 - rpm0) * i / 24, vvm=v0 + (v1 - v0) * j / 13)
            try:
                v_ = analytic.values(analytic.evaluate(q, 2, body.get("calib")))
            except ValueError:
                continue
            pts.append(dict(RPM=q["RPM"], vvm=q["vvm"], kLa=v_["kLa"], P_V=v_["P_V"], gamma=v_["gamma_dot"], feasible=v_["gamma_dot"] <= g_lim and v_["P_V"] <= pv_lim))
    feas = [x for x in pts if x["feasible"]]
    pareto, best_pv = [], 1e99
    for x in sorted(pts, key=lambda x: (-x["kLa"], x["P_V"])):                  # nao dominados: mais kLa com menos P/V
        if x["P_V"] < best_pv:
            pareto.append(x)
            best_pv = x["P_V"]
    return dict(points=pts, pareto=sorted(pareto, key=lambda x: x["P_V"]), best=max(feas, key=lambda x: x["kLa"]) if feas else None,
                limits=dict(gamma_max=g_lim, pv_max=pv_lim))


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")
