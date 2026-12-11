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
CASE2P = os.path.join(ROOT, "twophase")          # caso Euler-Euler (malha copiada de ROOT)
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
    # --- internos --------------------------------------------------------------------------
    n_impellers=2,             # 1 (ex.: 1 L, HL ~ 75 mm) ou 2 (2 L, HL ~ 150 mm)
    impeller_type="rushton",   # "rushton" | "pitched_blade" (45 graus)
    n_blades=6,                # 3, 4, 6 ou 8 pas por impelidor
    n_baffles=4,               # 0, 3 ou 4 chicanas
    sparger_diameter_mm=32.0,  # anel aspersor (diametro medio) -- so existe no modo two_phase
    sparger_height_mm=20.0,    # cota do topo do anel (patch sparger_inlet) acima do fundo
    H_vessel_mm=220.0,         # altura geometrica interna do vaso (informativa: limita HL; nao entra na malha)
    blade_length_mm=13.25,     # comprimento radial da pa (Di/4)
    blade_height_mm=10.6,      # altura/corda da pa (Di/5)
    blade_thickness_mm=2.12,   # espessura da pa (0.04 Di)
    shaft_diameter_mm=11.66,   # diametro do eixo (0.22 Di)
    disc_diameter_mm=39.75,    # disco do Rushton (0.75 Di)
    disc_thickness_mm=2.12,
    baffle_width_mm=13.0,      # largura radial da chicana (Dt/10)
    baffle_thickness_mm=2.0,   # espessura da chicana
    prop_source="modelo",      # procedencia das propriedades: "modelo" | "medida" | "assumida"
    rheology="newtonian",      # "newtonian" | "power_law" | "herschel_bulkley" (viscosidade aparente por Metzner-Otto)
    K_Pa_sn=0.05, n_flow=0.8, tau0_Pa=0.0,
    coalescence="auto",        # "auto" (por sais) | "coalescente" | "parcial" | "nao_coalescente" (regime informado/observado)
    geom_status={},            # {chave: "informada"|"estimada"|"assumida"}: sobrescreve GEOM_STATUS
    # --- fisica -----------------------------------------------------------------------------
    physics_mode="single_phase",   # "single_phase" (simpleFoam) | "two_phase" (twoPhaseEulerFoam, ar-liquido)
    drag_model="SchillerNaumann",  # "SchillerNaumann" | "Tomiyama"  (so two_phase)
    bubble_d_mm=0.0,               # d32 das bolhas [mm]; 0 = estimar por Hinze (dissipacao do monofasico/estimativa)
    endTime_2p=1.0,                # tempo fisico simulado no two_phase [s]
    # --- regime -----------------------------------------------------------------------------
    operation_mode="batch",    # "batch" (usa HL) | "fed_batch" (V0 -> Vf)
    V0_L=1.2, Vf_L=1.9,        # volumes inicial/final do fed-batch [L]  (-> HL0, HLf)
    feed_point="top_surface",  # "top_surface" | "impeller_discharge"
    F_feed_mLh=10.0,           # vazao de alimentacao [mL/h]
    fedbatch_state="t0",       # estado simulado: "t0" (inicio) | "tf" (fim)
    methanol_wt_f=1.0, biomass_gL_f=100.0,   # composicao no fim do fed-batch (inicio usa methanol_wt / biomass_gL)
)
DEFAULT_PARAMS = DEFAULTS
GEOM_KEYS = ("Dt", "HL", "Di", "C1", "C2", "cells_Dt", "n_impellers", "impeller_type", "n_blades", "n_baffles",
             "sparger_diameter_mm", "sparger_height_mm", "sparger_on", "blade_length_mm", "blade_height_mm",
             "blade_thickness_mm", "shaft_diameter_mm", "disc_diameter_mm", "disc_thickness_mm", "baffle_width_mm",
             "baffle_thickness_mm")   # mudar estes => remalhar


# Procedencia de cada dimensao: informada (dado do equipamento/usuario), estimada (derivada/medida de forma indireta),
# assumida (proporcao tipica da literatura, sem medicao no equipamento). A UI permite reclassificar.
GEOM_STATUS = dict(Dt="informada", HL="informada", Di="informada", C1="informada", C2="informada", n_impellers="informada",
                   impeller_type="informada", n_blades="assumida", n_baffles="informada", H_vessel_mm="assumida",
                   sparger_diameter_mm="estimada", sparger_height_mm="estimada", blade_length_mm="assumida",
                   blade_height_mm="assumida", blade_thickness_mm="assumida", shaft_diameter_mm="assumida",
                   disc_diameter_mm="assumida", disc_thickness_mm="assumida", baffle_width_mm="assumida",
                   baffle_thickness_mm="assumida")


def geom_status(p):
    return {**GEOM_STATUS, **p.get("geom_status", {})}


def geom_report(p):
    """Alturas e volumes SEPARADOS: vaso (geometrico), liquido (geometrico), internos deslocados e volume de trabalho."""
    Dt, HL, Di = p["Dt"], p["HL"], p["Di"]
    A = math.pi / 4 * Dt ** 2
    rs, n = p["shaft_diameter_mm"] * 5e-4, int(p["n_impellers"])
    zs = impeller_heights(p)
    shaft = math.pi * rs ** 2 * max(HL - (zs[0] - p["blade_height_mm"] * 5e-4), 0)
    discs = n * math.pi * (p["disc_diameter_mm"] * 5e-4) ** 2 * p["disc_thickness_mm"] * 1e-3 if p["impeller_type"] == "rushton" else 0.0
    blades = n * int(p["n_blades"]) * p["blade_length_mm"] * p["blade_height_mm"] * p["blade_thickness_mm"] * 1e-9
    baffles = int(p["n_baffles"]) * p["baffle_width_mm"] * 1e-3 * p["baffle_thickness_mm"] * 1e-3 * HL
    internals = shaft + discs + blades + baffles
    to_L = 1e3
    return dict(H_vessel_mm=p["H_vessel_mm"], HL_mm=HL * 1e3, V_vessel_L=A * p["H_vessel_mm"] * 1e-3 * to_L,
                V_liquid_geom_L=A * HL * to_L, V_internals_L=internals * to_L, V_working_L=(A * HL - internals) * to_L,
                fill_pct=100 * HL / (p["H_vessel_mm"] * 1e-3))


def HL_from_Vworking(p, V_L, tol=1e-9):
    """Altura de liquido [m] que produz o volume de TRABALHO V_L (geometrico menos internos deslocados), por bissecao em geom_report.
    Fonte unica para o controle de volume da interface: a visualizacao nunca converte volume em altura por conta propria."""
    Hv = p["H_vessel_mm"] * 1e-3
    f = lambda h: geom_report(dict(p, HL=h))["V_working_L"] - V_L
    if V_L <= 0 or f(Hv) < 0:
        raise ValueError(f"volume de trabalho {V_L:g} L fora de (0; {geom_report(dict(p, HL=Hv))['V_working_L']:.4g}] L (capacidade do vaso)")
    lo, hi = 0.0, Hv
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
        if hi - lo < tol:
            break
    return 0.5 * (lo + hi)


def geom_of(p):
    """Subconjunto de p que define a malha (o aspersor so existe no modo two_phase)."""
    return {k: (p["physics_mode"] == "two_phase" if k == "sparger_on" else p[k]) for k in GEOM_KEYS}


def impeller_heights(p):
    """Cotas das turbinas ativas [m]."""
    return [p["C1"], p["C2"]][:int(p["n_impellers"])]


def HL_from_V(Dt, V_L):
    """Altura de liquido [m] de V [L] num cilindro de diametro Dt (2 L em Dt = 130 mm -> 150.7 mm)."""
    return V_L * 1e-3 / (math.pi / 4 * Dt ** 2)


def V_from_HL(Dt, HL):
    return math.pi / 4 * Dt ** 2 * HL * 1e3


def state(p, which=None):
    """Parametros do estado simulado. batch -> p; fed_batch -> HL/composicao de t0 ou tf."""
    if p["operation_mode"] != "fed_batch":
        return dict(p)
    which = which or p["fedbatch_state"]
    q = dict(p, HL=HL_from_V(p["Dt"], p["V0_L"] if which == "t0" else p["Vf_L"]), fedbatch_state=which)
    if which == "tf":
        q.update(methanol_wt=p["methanol_wt_f"], biomass_gL=p["biomass_gL_f"])
    return q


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
    n, erros = int(p["n_impellers"]), []
    if not 0.25 * Dt <= Di <= 0.5 * Dt:
        erros.append("Di deve estar entre 0.25*Dt e 0.5*Dt")
    if C1 - 0.3 * Di <= 0 or max(impeller_heights(p)) + 0.3 * Di >= HL:
        erros.append("zona MRF (+-0.3*Di em torno das turbinas) sai do volume: ajuste C1/C2/HL ou use 1 impelidor")
    if n == 2 and C2 - C1 < 0.8 * Di:
        erros.append("C2 - C1 < 0.8*Di: turbinas muito proximas")
    if n not in (1, 2) or p["impeller_type"] not in ("rushton", "pitched_blade") or int(p["n_blades"]) not in (3, 4, 6, 8) \
            or int(p["n_baffles"]) not in (0, 3, 4):
        erros.append("n_impellers em {1,2}; impeller_type em {rushton, pitched_blade}; n_blades em {3,4,6,8}; n_baffles em {0,3,4}")
    if p["physics_mode"] not in ("single_phase", "two_phase") or p["drag_model"] not in ("SchillerNaumann", "Tomiyama") \
            or p["operation_mode"] not in ("batch", "fed_batch") or p["feed_point"] not in ("top_surface", "impeller_discharge"):
        erros.append("physics_mode/drag_model/operation_mode/feed_point invalidos")
    if p["physics_mode"] == "two_phase":
        r0, sw, hs = p["sparger_diameter_mm"] * 5e-4, 0.05 * Dt, p["sparger_height_mm"] * 1e-3     # raio medio, secao do anel, cota do topo
        if not (p["shaft_diameter_mm"] * 5e-4 + 2e-3 < r0 - sw / 2 and r0 + sw / 2 < 0.6 * Di and sw < hs < C1 - 0.3 * Di):
            erros.append("aspersor: anel deve ficar fora do eixo, dentro de 0.6*Di e abaixo da zona MRF da turbina inferior")
    if p["operation_mode"] == "fed_batch" and not 0 < p["V0_L"] <= p["Vf_L"]:
        erros.append("fed-batch: 0 < V0 <= Vf")
    if HL > p["H_vessel_mm"] * 1e-3:
        erros.append("HL excede a altura interna do vaso (H_vessel)")      # 85 % e so recomendacao: validation.geometry_report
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


def of_preflight():
    """None se o OpenFOAM pode rodar aqui; senao, mensagem que NOMEIA o que falta (em vez de um 'WinError 2' opaco)."""
    import shutil
    if os.name == "nt" or shutil.which("bash") is None:
        return ("O motor CFD precisa de Linux: o OpenFOAM v1912 e o interpretador 'bash' não existem no Windows. "
                "Rode o servidor no WSL2 ou em um Codespace (Linux) com o OpenFOAM instalado; as demais seções funcionam sem ele.")
    miss = [x for x in ("blockMesh", "snappyHexMesh", "simpleFoam") if shutil.which(x) is None] if not os.path.exists(OF_BASHRC) else []
    if miss:
        return (f"OpenFOAM não encontrado: executável(is) {', '.join(miss)} fora do PATH e {OF_BASHRC} inexistente. "
                "Instale o OpenFOAM v1912 (ex.: sudo apt-get install openfoam) ou defina OF_BASHRC.")
    return None


def popen_of(cmd, logname, case=ROOT):
    """Executa 'cmd' com o ambiente OpenFOAM carregado em 'case'; stdout/stderr -> case/logname."""
    msg = of_preflight()
    if msg:
        raise RuntimeError(msg)
    log = open(os.path.join(case, logname), "w")
    return subprocess.Popen(["bash", "-c", f"source {OF_BASHRC} >/dev/null 2>&1; {cmd}"],
                            cwd=case, stdout=log, stderr=subprocess.STDOUT)


def run_of(cmd, logname, check=True, case=ROOT):
    rc = popen_of(cmd, logname, case).wait()
    if check and rc != 0:
        txt = open(os.path.join(case, logname)).read()
        i = txt.find("FOAM FATAL")
        raise RuntimeError(f"'{cmd}' falhou (ver {logname})\n{txt[i:i + 1200] if i >= 0 else txt[-800:]}")
    return rc


def solver_cmd(p, solver="simpleFoam"):
    """Solver em paralelo (flags exigidas pelo OpenMPI do Ubuntu 24.04)."""
    root = "--allow-run-as-root " if os.geteuid() == 0 else ""
    return (f"mpirun {root}--use-hwthread-cpus -x WM_PROJECT_DIR "
            f"-np {int(p['nproc'])} {solver} -parallel")
