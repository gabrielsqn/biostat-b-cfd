"""Rastreabilidade: banco SQLite (runs.db) com parametros, resultados e metadados de cada execucao."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from functools import lru_cache

import config as cfg
from config import ROOT

DB = os.environ.get("BIOSTAT_DB", os.path.join(ROOT, "runs.db"))
# chaves que definem fisicamente o caso (o hash ignora nproc, iteracoes etc.)
INPUT_KEYS = ("Dt", "HL", "Di", "C1", "C2", "n_impellers", "impeller_type", "n_blades", "n_baffles", "sparger_diameter_mm",
              "sparger_height_mm", "blade_length_mm", "blade_height_mm", "blade_thickness_mm", "shaft_diameter_mm",
              "disc_diameter_mm", "disc_thickness_mm", "baffle_width_mm", "baffle_thickness_mm", "RPM", "vvm", "physics_mode",
              "drag_model", "bubble_d_mm", "thermo_model", "T_C", "glycerol_wt", "methanol_wt", "salts_gL", "biomass_gL",
              "sigma_mNm", "rho_manual", "mu_cP_manual", "rheology", "K_Pa_sn", "n_flow", "tau0_Pa")


def inputs_hash(p, keys=INPUT_KEYS):
    return hashlib.sha1(json.dumps({k: p.get(k) for k in keys}, sort_keys=True, default=str).encode()).hexdigest()[:12]


@lru_cache(maxsize=1)
def environment():
    def sh(c):
        try:
            return subprocess.run(["bash", "-c", c], capture_output=True, text=True, timeout=20, cwd=ROOT).stdout.strip()
        except Exception:
            return ""
    import numpy
    return dict(openfoam=sh(f"source {cfg.OF_BASHRC} >/dev/null 2>&1; echo $WM_PROJECT_VERSION") or "n/d",
                git=sh("git rev-parse --short HEAD") or "n/d", python=sys.version.split()[0], numpy=numpy.__version__)


def _db():
    c = sqlite3.connect(DB)
    c.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, ts REAL, kind TEXT, label TEXT, inputs_hash TEXT,
                                        params TEXT, results TEXT, meta TEXT);
        CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, ts REAL, name TEXT, equipment TEXT, rows TEXT);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, ts REAL, state TEXT, body TEXT);""")
    return c


def record(kind, p, res, meta=None, label=""):
    """kind: cfd | cfd_2p | sweep_point | tracer | ..."""
    rid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    meta = {**(meta or {}), "environment": environment(), "version_platform": "2.0"}
    with _db() as c:
        c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?)", (rid, time.time(), kind, label, inputs_hash(p),
                  json.dumps(p, default=str), json.dumps(res, default=str), json.dumps(meta, default=str)))
    return rid


def runs(limit=200, kind=None):
    with _db() as c:
        q = "SELECT id, ts, kind, label, inputs_hash, params, results, meta FROM runs " + ("WHERE kind=? " if kind else "") + "ORDER BY ts DESC LIMIT ?"
        rows = c.execute(q, ((kind, limit) if kind else (limit,))).fetchall()
    return [dict(id=r[0], ts=r[1], kind=r[2], label=r[3], inputs_hash=r[4], params=json.loads(r[5]), results=json.loads(r[6]),
                 meta=json.loads(r[7])) for r in rows]


def get(run_id):
    return next((r for r in runs(10000) if r["id"] == run_id), None)


def add_experiment(name, equipment, rows):
    eid = "exp-" + uuid.uuid4().hex[:6]
    with _db() as c:
        c.execute("INSERT INTO experiments VALUES (?,?,?,?,?)", (eid, time.time(), name, equipment, json.dumps(rows)))
    return eid


def experiments():
    with _db() as c:
        return [dict(id=r[0], ts=r[1], name=r[2], equipment=r[3], rows=json.loads(r[4]))
                for r in c.execute("SELECT * FROM experiments ORDER BY ts DESC")]


def delete_experiment(eid):
    with _db() as c:
        c.execute("DELETE FROM experiments WHERE id=?", (eid,))


# ---- jobs persistentes: o historico sobrevive a reinicios; 'running' orfao vira 'interrupted' ------------
def job_save(job):
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?,?)", (job["id"], job["t0"], job["state"], json.dumps(job, default=str)))


def jobs_load(limit=20):
    with _db() as c:
        return [json.loads(r[0]) for r in c.execute("SELECT body FROM jobs ORDER BY ts DESC LIMIT ?", (limit,))]


def jobs_recover():
    """Chamado na partida do servidor: jobs 'running' de um processo anterior nao existem mais."""
    with _db() as c:
        for (b,) in c.execute("SELECT body FROM jobs WHERE state='running'").fetchall():
            j = json.loads(b)
            j.update(state="interrupted", error="servidor reiniciado durante a execução", text="Interrompido")
            c.execute("UPDATE jobs SET state=?, body=? WHERE id=?", ("interrupted", json.dumps(j), j["id"]))
