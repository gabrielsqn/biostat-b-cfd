"""Testes rapidos (sem OpenFOAM):  python3 -m pytest tests -q   ou   python3 tests/test_thermo.py"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config as cfg
import post_process as pp
import thermo as th


def near(x, ref, tol):
    assert abs(x - ref) <= tol, f"{x} != {ref} +- {tol}"


def test_contract():
    for name in th.MODELS:
        r = th.compute(name, {})
        assert set(r) == {"rho", "mu_cP", "nu", "sigma", "summary"} and isinstance(r["summary"], str)
        near(r["nu"], r["mu_cP"] * 1e-3 / r["rho"], 1e-15)
    assert set(th.FIELDS) == set(th.MODELS)


def test_water_25_and_30():
    r = th.compute("water_iapws", {"T_C": 25})
    near(r["rho"], 997.05, 0.1); near(r["mu_cP"], 0.890, 0.003); near(r["sigma"] * 1e3, 71.97, 0.1)
    r = th.compute("water_iapws", {"T_C": 30})
    near(r["rho"], 995.65, 0.1); near(r["mu_cP"], 0.797, 0.003); near(r["nu"], 8.0e-7, 0.02e-7); near(r["sigma"] * 1e3, 71.2, 0.2)


def test_methanol_medium_28C():
    w, m = th.compute("water_iapws", {"T_C": 28}), th.compute("bmgy_bmmy_medium", {"T_C": 28, "methanol_wt": 1})
    assert 1.0 < m["mu_cP"] / w["mu_cP"] < 1.06 and m["rho"] < w["rho"]
    assert 1.5e-3 < w["sigma"] - m["sigma"] < 3.5e-3                       # queda de sigma com 1 % de metanol


def test_hydroalcoholic_peak_and_glycerol():
    mu = {x: th.compute("bmgy_bmmy_medium", {"T_C": 20, "methanol_wt": x})["mu_cP"] for x in range(0, 90, 5)}
    top = max(mu, key=mu.get)
    assert 30 <= top <= 50 and 1.7 < mu[top] < 2.0                          # pico de viscosidade
    near(th.compute("bmgy_bmmy_medium", {"T_C": 20, "glycerol_wt": 10})["mu_cP"], 1.31, 0.05)   # Cheng
    assert th.compute("bmgy_bmmy_medium", {"salts_gL": 40})["sigma"] < th.compute("bmgy_bmmy_medium", {})["sigma"]


def test_broth_80gL_and_manual():
    base, b = th.compute("bmgy_bmmy_medium", {}), th.compute("high_cell_broth", {"biomass_gL": 80})
    assert 2.0 < b["mu_cP"] / base["mu_cP"] < 3.5 and 1020 < b["rho"] < 1060
    m = th.compute("manual", {"rho_manual": 1000, "mu_cP_manual": 2.0, "sigma_mNm": 50})
    assert (m["rho"], m["mu_cP"], m["sigma"]) == (1000, 2.0, 0.05)
    for bad in ({"T_C": 120}, {"methanol_wt": 95}):
        try:
            th.compute("bmgy_bmmy_medium", bad); raise AssertionError("deveria falhar")
        except ValueError:
            pass


def test_bioprocess_hinze_and_kla():
    p = cfg.load() | {"vvm": 1.0, "salts_gL": 0.0, "thermo_model": "water_iapws", "T_C": 30}
    d = cfg.derived(p)
    eps, vol = np.full(100, 4.0), np.full(100, 2e-5)                        # campo uniforme: p90 = media = 4
    r = pp.bioprocess(p, d, eps, vol, P_V=4000.0, P_m=4.0)
    near(r["dmax_discharge_mm"], 0.725 * (d["sigma"] / d["rho"]) ** 0.6 * 4.0 ** -0.4 * 1e3, 1e-9)
    near(r["d32_discharge_mm"], 0.6 * r["dmax_discharge_mm"], 1e-9)
    near(r["gamma_dot"], math.sqrt(4.0 / d["nu"]), 1e-6); near(r["eta_K_um"], (d["nu"] ** 3 / 4.0) ** 0.25 * 1e6, 1e-6)
    assert 80 < r["kLa_h"] < 200 and pp.bioprocess(p | {"vvm": 0.0}, d, eps, vol, 4000.0, 4.0)["kLa_h"] == 0.0
    assert r["theta95"] > 0 and pp.bioprocess(p | {"salts_gL": 40.0}, d, eps, vol, 4000.0, 4.0)["kLa_regime"] == "nao-coalescente"


if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
