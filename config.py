"""Parametros centrais do caso + utilitarios para executar o OpenFOAM v1912.

Tudo que o usuario pode mudar mora em DEFAULTS (SI, exceto mu em cP).
params.json guarda os valores vigentes; build_mesh / post_process / app leem daqui.
"""
import json
import math
import os
import re
import subprocess

import thermo

ROOT = os.path.dirname(os.path.abspath(__file__))
PARAMS_FILE = os.path.join(ROOT, "params.json")
OF_BASHRC = os.environ.get("OF_BASHRC", "/usr/share/openfoam/etc/bashrc")

DEFAULTS = dict(
    Dt=0.130, HL=0.150,        # diametro do vaso e altura util [m]
    Di=0.053,                  # diametro dos impelidores Rushton [m]
    C1=0.045, C2=0.105,        # altura (a partir do fundo) das turbinas 1 e 2 [m]
    RPM=800.0,                 # rotacao [rpm]
    thermo_model="water_iapws",  # modelo de fluido: ver thermo.MODELS (entradas em thermo.INPUTS abaixo)
    **thermo.INPUTS,           # T_C, P_bar, glycerol_wt, methanol_wt, salts_gL, biomass_gL, sigma_mNm, rho_manual, mu_cP_manual
    vvm=1.0,                   # aeracao [volume de gas / volume de liquido / min] (so para kLa)
    endTime=1000,              # iteracoes do simpleFoam
    nproc=4,                   # processos MPI
    cells_Dt=32,               # celulas base ao longo de Dt  (32 -> ~450k celulas com pas em nivel 3)
)
DEFAULT_PARAMS = DEFAULTS
GEOM_KEYS = ("Dt", "HL", "Di", "C1", "C2", "cells_Dt")   # mudar estes => remalhar


def load(path=PARAMS_FILE):
    p = dict(DEFAULTS)
    if os.path.exists(path):
        p.update(json.load(open(path)))
    return p


def save(p, path=PARAMS_FILE):
    json.dump(p, open(path, "w"), indent=2)


def derived(p):
    """Fluido (via thermo.MODELS) + N [rps], omega, v_tip, Re, vs [m/s]."""
    th = thermo.compute(p["thermo_model"], p)
    N, mu = p["RPM"] / 60.0, th["mu_cP"] * 1e-3
    return dict(th, mu=mu, N=N, omega=2 * math.pi * N, v_tip=math.pi * N * p["Di"],
                Re=th["rho"] * N * p["Di"] ** 2 / mu)


def validate(p):
    """Lista de problemas geometricos/operacionais (vazia = ok)."""
    Dt, HL, Di, C1, C2 = (p[k] for k in ("Dt", "HL", "Di", "C1", "C2"))
    erros = []
    if not 0.25 * Dt <= Di <= 0.5 * Dt:
        erros.append("Di deve estar entre 0.25*Dt e 0.5*Dt")
    if C1 - 0.3 * Di <= 0 or C2 + 0.3 * Di >= HL:
        erros.append("zona MRF (+-0.3*Di em torno das turbinas) sai do volume: ajuste C1/C2/HL")
    if C2 - C1 < 0.8 * Di:
        erros.append("C2 - C1 < 0.8*Di: turbinas muito proximas")
    if min(p["RPM"], p["endTime"], p["nproc"]) <= 0 or p["vvm"] < 0:
        erros.append("RPM, endTime e nproc devem ser positivos e vvm >= 0")
    try:
        d = derived(p)
        if min(d["rho"], d["mu_cP"]) <= 0:
            erros.append("rho e mu do modelo termodinamico devem ser positivos")
    except (ValueError, KeyError) as e:
        erros.append(f"termodinamica: {e}")
    return erros


def set_line(relpath, key, value):
    """Troca o valor de 'key <valor>;' num dicionario OpenFOAM, mantendo o resto da linha de fora."""
    path = os.path.join(ROOT, relpath)
    txt = open(path).read()
    new, n = re.subn(rf"(?m)^(\s*{key}\s+)(\[[^\]]*\]\s*)?[^;\n]*;",
                     lambda m: f"{m.group(1)}{m.group(2) or ''}{value};", txt)
    if n == 0:
        raise KeyError(f"'{key}' nao encontrado em {relpath}")
    open(path, "w").write(new)


def popen_of(cmd, logname):
    """Executa 'cmd' com o ambiente OpenFOAM carregado; stdout/stderr -> ROOT/logname."""
    log = open(os.path.join(ROOT, logname), "w")
    return subprocess.Popen(["bash", "-c", f"source {OF_BASHRC} >/dev/null 2>&1; {cmd}"],
                            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)


def run_of(cmd, logname, check=True):
    rc = popen_of(cmd, logname).wait()
    if check and rc != 0:
        txt = open(os.path.join(ROOT, logname)).read()
        i = txt.find("FOAM FATAL")
        raise RuntimeError(f"'{cmd}' falhou (ver {logname})\n{txt[i:i + 1200] if i >= 0 else txt[-800:]}")
    return rc


def solver_cmd(p):
    """simpleFoam em paralelo (flags exigidas pelo OpenMPI do Ubuntu 24.04)."""
    root = "--allow-run-as-root " if os.geteuid() == 0 else ""
    return (f"mpirun {root}--use-hwthread-cpus -x WM_PROJECT_DIR "
            f"-np {int(p['nproc'])} simpleFoam -parallel")
