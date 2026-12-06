"""Modulo 0 - biblioteca de equipamentos/configuracoes (JSON em equipment/). Geometria + operacao + meio salvos por nome."""
import json
import os
import re

import config as cfg
from config import ROOT

DIR = os.environ.get("BIOSTAT_EQUIP", os.path.join(ROOT, "equipment"))
KEEP = tuple(cfg.GEOM_KEYS[:-1]) + ("H_vessel_mm", "geom_status", "RPM", "vvm", "thermo_model", "T_C", "glycerol_wt", "methanol_wt",
                                   "salts_gL", "biomass_gL", "sigma_mNm", "rho_manual", "mu_cP_manual", "operation_mode", "V0_L", "Vf_L",
                                   "feed_point", "F_feed_mLh", "methanol_wt_f", "biomass_gL_f", "rheology", "K_Pa_sn", "n_flow", "tau0_Pa")
KEEP = tuple(k for k in dict.fromkeys(KEEP) if k not in ("cells_Dt", "sparger_on"))

SEED = {
    "Biostat B 2 L — 2× Rushton (padrão)": dict(description="Configuração de referência: vaso Dt 130 mm, 2 Rushton de 6 pás, 4 chicanas.", params={}),
    "Biostat B 2 L — 1× pás inclinadas 45°": dict(description="Um impelidor de pás inclinadas (4 pás), nível 1,2 L.",
                                                    params=dict(n_impellers=1, impeller_type="pitched_blade", n_blades=4, HL=0.0905, C1=0.045)),
    "Biostat B 2 L — carga 1,2 L (2× Rushton)": dict(description="Volume de trabalho 1,2 L (HL ≈ 90 mm).", params=dict(HL=0.0905, C1=0.030, C2=0.073)),
}


def _slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()


def _path(name):
    return os.path.join(DIR, _slug(name) + ".json")


def _seed():
    os.makedirs(DIR, exist_ok=True)
    if not os.listdir(DIR):
        base = {k: cfg.DEFAULTS[k] for k in KEEP if k in cfg.DEFAULTS}
        for n, e in SEED.items():
            json.dump(dict(name=n, description=e["description"], params={**base, **e["params"]}), open(_path(n), "w"), indent=2)


def list_all():
    _seed()
    out = [json.load(open(os.path.join(DIR, f))) for f in sorted(os.listdir(DIR)) if f.endswith(".json")]
    return sorted(out, key=lambda e: e["name"])


def save(name, params, description=""):
    os.makedirs(DIR, exist_ok=True)
    json.dump(dict(name=name, description=description, params={k: params[k] for k in KEEP if k in params}), open(_path(name), "w"), indent=2)


def delete(name):
    if os.path.exists(_path(name)):
        os.remove(_path(name))
