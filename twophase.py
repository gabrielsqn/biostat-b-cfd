"""Caso Euler-Euler ar-liquido (twoPhaseEulerFoam, OpenFOAM v1912) em ./twophase.

write_case(p) copia a malha de ROOT (patches wall, baffles, impellers, top, sparger_inlet, sparger_wall) e escreve
constant/ system/ 0/ a partir de p (fluido via thermo, RPM, vvm, arrasto). Fase continua = liquido (rho, mu, sigma do thermo,
kEpsilon); fase dispersa = ar, bolhas de diametro d32 constante (Hinze ou 'bubble_d_mm'). MRF atua nas duas fases (limitacao do solver).
Topo: desgaseificacao = liquido com 'slip' + gas sai por pressureInletOutletVelocity (alpha inletOutlet).
"""
import json
import math
import os
import shutil

import config as cfg
from config import ROOT, CASE2P

HDR = """FoamFile { version 2.0; format ascii; class %s; location "%s"; object %s; }
// gerado por twophase.py - nao editar
"""
WALLS = '"(wall|baffles|sparger_wall)"'


def put(path, cls, body):
    """Escreve CASE2P/path (cabecalho FoamFile + corpo)."""
    full = os.path.join(CASE2P, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(HDR % (cls, os.path.dirname(path) or ".", os.path.basename(path)) + body)


def d32_estimate(p, d):
    """d32 [m] de Hinze (d32 = 0.6 d_max) com eps da zona de descarga ~ 2.4 x <eps>, <eps> = Np_est N^3 Di^5 / V."""
    Np1 = 4.25 if p["impeller_type"] == "rushton" else 1.4                 # Np por turbina (literatura)
    V = math.pi / 4 * p["Dt"] ** 2 * p["HL"]
    eps = 2.4 * Np1 * int(p["n_impellers"]) * d["N"] ** 3 * p["Di"] ** 5 / V
    return 0.6 * 0.725 * (d["sigma"] / d["rho"]) ** 0.6 * eps ** -0.4


def drag(p, pair):
    if p["drag_model"] == "SchillerNaumann":
        return f"""    {pair}
    {{
        type SchillerNaumann; residualRe 1e-3;
        swarmCorrection {{ type none; }}
    }}
"""
    return f"""    {pair}
    {{
        type TomiyamaCorrelated; A 24; residualRe 1e-3;        // A = 24: liquido puro; 72: contaminado
        swarmCorrection {{ type none; }}
    }}
"""


def write_case(p, d32=None):
    d = cfg.derived(p)
    d32 = d32 or (p["bubble_d_mm"] * 1e-3 if p["bubble_d_mm"] > 0 else d32_estimate(p, d))
    T = p["T_C"] + 273.15
    V = math.pi / 4 * p["Dt"] ** 2 * p["HL"]
    Q = p["vvm"] * V / 60.0                                                  # vazao de gas [m3/s]
    k0 = 0.01 * d["v_tip"] ** 2
    eps0 = 0.09 * k0 ** 2 / (280 * d["nu"])
    for sub in ("constant", "system", "0"):
        shutil.rmtree(os.path.join(CASE2P, sub), ignore_errors=True)
    os.makedirs(CASE2P, exist_ok=True)
    shutil.copytree(os.path.join(ROOT, "constant", "polyMesh"), os.path.join(CASE2P, "constant", "polyMesh"))
    open(os.path.join(CASE2P, "biostat.foam"), "a").close()

    # ---- constant -------------------------------------------------------------------------
    put("constant/g", "uniformDimensionedVectorField", "dimensions [0 1 -2 0 0 0 0];\nvalue (0 0 -9.81);\n")
    put("constant/MRFProperties", "dictionary", f"""MRF1 {{ cellZone mrfZone; active yes; nonRotatingPatches (); origin (0 0 0); axis (0 0 1); omega {d['omega']:.6f}; }}
""")
    put("constant/phaseProperties", "dictionary", f"""type basicTwoPhaseSystem;
phases (air water);

air   {{ diameterModel constant; constantCoeffs {{ d {d32:.6g}; }} residualAlpha 1e-6; }}
water {{ diameterModel constant; constantCoeffs {{ d 1e-4; }} residualAlpha 1e-6; }}

blending {{ default {{ type none; continuousPhase water; }} }}

sigma ( (air and water) {d['sigma']:.6g} );
aspectRatio ();

drag
(
{drag(p, '(air in water)')}
{drag(p, '(water in air)')}
    (air and water)
    {{
        type segregated; m 0.5; n 8;
        swarmCorrection {{ type none; }}
    }}
);

virtualMass
(
    (air in water) {{ type constantCoefficient; Cvm 0.5; }}
    (water in air) {{ type constantCoefficient; Cvm 0.5; }}
);

heatTransfer
(
    (air in water) {{ type RanzMarshall; residualAlpha 1e-4; }}
    (water in air) {{ type RanzMarshall; residualAlpha 1e-4; }}
);

lift ();
wallLubrication ();
turbulentDispersion ( (air in water) {{ type LopezDeBertodano; Ctd 1.0; }} );

pMin 10000;
""")
    # Isotermico por construcao: calor especifico muito alto amortece qualquer fonte de energia; gas incompressivel (rho do ar a T, 1 bar)
    thermo = lambda mol, rho, mu, Pr: f"""thermoType {{ type heRhoThermo; mixture pureMixture; transport const; thermo eConst;
    equationOfState rhoConst; specie specie; energy sensibleInternalEnergy; }}
mixture
{{
    specie {{ molWeight {mol}; }}
    equationOfState {{ rho {rho:.6g}; }}
    thermodynamics {{ Cv 4.2e6; Hf 0; }}
    transport {{ mu {mu:.6g}; Pr {Pr:.4g}; }}
}}
"""
    put("constant/thermophysicalProperties.air", "dictionary", thermo(28.9, 1e5 * 28.9e-3 / (8.314 * T), 1.84e-5, 0.7))
    put("constant/thermophysicalProperties.water", "dictionary", thermo(18.0, d["rho"], d["mu"], d["mu"] * 4195 / 0.6))
    put("constant/turbulenceProperties.air", "dictionary", "simulationType laminar;\n")
    put("constant/turbulenceProperties.water", "dictionary",
        "simulationType RAS;\nRAS { RASModel kEpsilon; turbulence on; printCoeffs off; }\n")

    # ---- 0 -------------------------------------------------------------------------------
    rot = f"""impellers {{ type rotatingWallVelocity; origin (0 0 0); axis (0 0 1); omega {d['omega']:.6f}; value uniform (0 0 0); }}"""

    def bc(name, cls, dims, internal, body):
        put(f"0/{name}", cls, f"dimensions {dims};\ninternalField {internal};\nboundaryField\n{{\n{body}}}\n")

    V0 = "uniform (0 0 0)"
    bc("U.air", "volVectorField", "[0 1 -1 0 0 0 0]", V0, f"""    {WALLS} {{ type noSlip; }}
    {rot}
    top {{ type pressureInletOutletVelocity; value uniform (0 0 0); }}
    sparger_inlet {{ type flowRateInletVelocity; volumetricFlowRate {Q:.6g}; value uniform (0 0 0); }}
""")
    bc("U.water", "volVectorField", "[0 1 -1 0 0 0 0]", V0, f"""    {WALLS} {{ type noSlip; }}
    {rot}
    top {{ type slip; }}
    sparger_inlet {{ type noSlip; }}
""")
    bc("alpha.air", "volScalarField", "[0 0 0 0 0 0 0]", "uniform 1e-3", """    ".*" { type zeroGradient; }
    top { type inletOutlet; inletValue uniform 0; value uniform 0; }
    sparger_inlet { type fixedValue; value uniform 1; }
""")
    bc("p", "volScalarField", "[1 -1 -2 0 0 0 0]", "uniform 1e5", '    ".*" { type calculated; value $internalField; }\n')
    prgh = 1e5 + d["rho"] * 9.81 * p["HL"]                   # equilibrio: p = 1e5 no topo => p_rgh uniforme = 1e5 + rho g HL
    bc("p_rgh", "volScalarField", "[1 -1 -2 0 0 0 0]", f"uniform {prgh:.8g}", f"""    ".*" {{ type fixedFluxPressure; value $internalField; }}
    top {{ type prghPressure; p uniform 1e5; value $internalField; }}
""")
    for ph in ("air", "water"):
        bc(f"T.{ph}", "volScalarField", "[0 0 0 1 0 0 0]", f"uniform {T:.2f}", f"""    ".*" {{ type zeroGradient; }}
    top {{ type inletOutlet; inletValue uniform {T:.2f}; value uniform {T:.2f}; }}
    sparger_inlet {{ type fixedValue; value uniform {T:.2f}; }}
""")
        bc(f"alphat.{ph}", "volScalarField", "[1 -1 -1 0 0 0 0]", "uniform 0", """    ".*" { type calculated; value uniform 0; }
    "(wall|baffles|impellers|sparger_wall)" { type compressible::alphatWallFunction; Prt 0.85; value uniform 0; }
""")
    bc("k.water", "volScalarField", "[0 2 -2 0 0 0 0]", f"uniform {k0:.6g}", """    ".*" { type zeroGradient; }
    "(wall|baffles|impellers|sparger_wall)" { type kqRWallFunction; value $internalField; }
""")
    bc("epsilon.water", "volScalarField", "[0 2 -3 0 0 0 0]", f"uniform {eps0:.6g}", """    ".*" { type zeroGradient; }
    "(wall|baffles|impellers|sparger_wall)" { type epsilonWallFunction; value $internalField; }
""")
    bc("nut.water", "volScalarField", "[0 2 -1 0 0 0 0]", "uniform 0", """    ".*" { type calculated; value uniform 0; }
    "(wall|baffles|impellers|sparger_wall)" { type nutkWallFunction; value uniform 0; }
""")

    # ---- system --------------------------------------------------------------------------
    n = int(p["nproc"])
    a = max(i for i in range(1, int(n ** 0.5) + 1) if n % i == 0)
    put("system/decomposeParDict", "dictionary",
        f"numberOfSubdomains {n};\nmethod hierarchical;\nhierarchicalCoeffs {{ n ({n // a} {a} 1); delta 0.001; order xyz; }}\n")
    T_end = float(p["endTime_2p"])
    put("system/controlDict", "dictionary", f"""application twoPhaseEulerFoam;
startFrom startTime; startTime 0; stopAt endTime; endTime {T_end};
deltaT 1e-4; adjustTimeStep yes; maxCo 1.0; maxDeltaT 2e-3;
writeControl adjustableRunTime; writeInterval {T_end / 4:.6g}; purgeWrite 0;
writeFormat binary; writePrecision 8; timeFormat general; timePrecision 6; runTimeModifiable true;
""")
    put("system/fvSchemes", "dictionary", """ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes
{
    default none;
    "div\\(phi,alpha.*\\)"  Gauss vanLeer;
    "div\\(phir,alpha.*\\)" Gauss vanLeer;
    "div\\(alphaRhoPhi.*,U.*\\)" Gauss limitedLinearV 1;
    "div\\(phi.*,U.*\\)"         Gauss limitedLinearV 1;
    "div\\(alphaRhoPhi.*,(h|e).*\\)" Gauss limitedLinear 1;
    "div\\(alphaRhoPhi.*,K.*\\)"     Gauss limitedLinear 1;
    "div\\(alphaPhi.*,p\\)"          Gauss limitedLinear 1;
    "div\\(alphaRhoPhi.*,\\(p\\|rho.*\\)\\)" Gauss limitedLinear 1;
    "div\\(alphaRhoPhi.*,(k|epsilon).*\\)"   Gauss limitedLinear 1;
    "div\\(\\(\\(\\(alpha.*\\*thermo:rho.*\\)\\*nuEff.*\\)\\*dev2\\(T\\(grad\\(U.*\\)\\)\\)\\)\\)" Gauss linear;
}
laplacianSchemes { default Gauss linear uncorrected; }
interpolationSchemes { default linear; }
snGradSchemes { default uncorrected; }
wallDist { method meshWave; }
""")
    put("system/fvSolution", "dictionary", """solvers
{
    "alpha.air.*" { nAlphaCorr 1; nAlphaSubCycles 3; implicitPhasePressure yes;
                    solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0; }
    "p_rgh.*"     { solver GAMG; smoother DIC; tolerance 1e-8; relTol 0.01; }
    "p_rghFinal"  { solver GAMG; smoother DIC; tolerance 1e-8; relTol 0; }
    "(h|e).*"     { solver PBiCGStab; preconditioner DILU; tolerance 1e-8; relTol 0; }
    "(U|k|epsilon).*" { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-6; relTol 0; }
}
PIMPLE { nOuterCorrectors 3; nCorrectors 1; nNonOrthogonalCorrectors 1; faceMomentum no; partialElimination no; }
relaxationFactors { equations { ".*" 1; } }
""")
    meta = dict(d32_mm=d32 * 1e3, Q_m3s=Q, vs=Q / (math.pi / 4 * p["Dt"] ** 2))
    json.dump(meta, open(os.path.join(CASE2P, "meta.json"), "w"))
    return meta
