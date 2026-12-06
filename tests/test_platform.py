"""Modulos cientificos da plataforma (sem OpenFOAM): analitico, checks, store, experimental, trajetoria, substituto, API."""
import math
import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import analytic
import checks
import config as cfg
import equipment
import experimental
import mixing
import store
import surrogate
import thermo
import trajectory


def P(**kw):
    return {**cfg.DEFAULTS, "thermo_model": "manual", **kw}


def V(p, level=2, **kw):
    return analytic.values(analytic.evaluate(p, level, **kw))


def test_reynolds_and_tip_speed_match_hand_calculation():
    v = V(P(RPM=800.0), 1)
    N, Di, nu = 800 / 60, 0.053, 0.89e-3 / 995.6
    assert v["v_tip"] == pytest.approx(math.pi * N * Di, rel=1e-9)
    assert v["Re"] == pytest.approx(N * Di ** 2 / nu, rel=1e-9)            # ~ 4.19e4 (valor auditado)


def test_power_chain_is_self_consistent():
    p = P(RPM=800.0)
    v, d = V(p), cfg.derived(p)
    assert v["P1"] == pytest.approx(v["Np1"] * d["rho"] * d["N"] ** 3 * p["Di"] ** 5, rel=1e-9)
    assert v["P_V"] * v["V_work"] * 1e-3 == pytest.approx(v["P_tot"], rel=1e-9)
    assert v["eps_mean"] == pytest.approx(v["P_tot"] / (d["rho"] * v["V_work"] * 1e-3), rel=1e-9)


def test_volume_uses_working_volume_not_geometric():
    gr = cfg.geom_report(P())
    assert gr["V_working_L"] < gr["V_liquid_geom_L"]                         # internos deslocam volume
    assert gr["V_liquid_geom_L"] == pytest.approx(math.pi / 4 * 0.13 ** 2 * 0.15 * 1e3, rel=1e-9)
    assert cfg.geom_report(P(HL=cfg.HL_from_V(0.13, 1.2)))["V_working_L"] == pytest.approx(1.2, abs=0.06)
    assert gr["fill_pct"] == pytest.approx(100 * 150 / 220)


def test_np_depends_on_impeller_type_baffles_and_laminar_branch():
    base = analytic.np_single(5e4, "rushton", 6, 4)
    assert base == pytest.approx(5.0, rel=1e-3)
    assert analytic.np_single(5e4, "pitched_blade", 4, 4) < 1.5
    assert analytic.np_single(5e4, "rushton", 6, 0) < base
    assert analytic.np_single(5.0, "rushton", 6, 4) > base                    # Re baixo -> Np sobe (Kp/Re)


def test_aeration_reduces_power_and_flags_domain():
    r = analytic.evaluate(P(vvm=1.0, biomass_gL=60.0, thermo_model="high_cell_broth"), 2)
    v = analytic.values(r)
    assert 0 < v["Pg_P0"] < 1
    kla = next(i for i in r["items"] if i["key"] == "kLa")
    assert not kla["in_domain"] and kla["confidence"] == "baixa"              # extrapolada p/ caldo denso


def test_every_item_has_provenance_fields():
    for i in analytic.evaluate(P(vvm=1.0), 2)["items"]:
        assert i["origin"] in ("analitico", "correlacao") and i["method"] and i["ref"] and i["confidence"] in ("alta", "media", "baixa")


def test_non_newtonian_apparent_viscosity():
    pl = P(rheology="power_law", K_Pa_sn=0.1, n_flow=0.6, RPM=600.0)
    g = analytic.KS["rushton"] * 10.0
    assert analytic.apparent_viscosity(pl, g) == pytest.approx(0.1 * g ** -0.4)
    hb = dict(pl, rheology="herschel_bulkley", tau0_Pa=2.0)
    assert analytic.apparent_viscosity(hb, g) == pytest.approx(2.0 / g + 0.1 * g ** -0.4)
    assert V(pl)["Re"] < V(P(RPM=600.0))["Re"]


def test_calibration_scales_outputs():
    p = P(vvm=1.0)
    assert V(p, 3, calib={"Np": 0.8})["P_tot"] == pytest.approx(0.8 * V(p)["P_tot"], rel=1e-9)
    assert V(p, 3, calib={"kLa": 1.5})["kLa"] > V(p)["kLa"]


# ---------------------------------------------------------------- checks / qualidade
def res(**kw):
    r = dict(V_mesh_L=1.91, V_working_L=1.955, V_liquid_geom_L=1.99, P=8.4, P_V=4401.0, V=1.91e-3, P_m=4.42, eps_avg=2.96,
             eps_over_PVrho=2.96 / 4.42, U_max=3.74, v_tip=2.22, Re=4e4, rho=995.6)
    r["P_V"] = r["P"] / r["V"]
    r.update(kw)
    return r


def test_consistency_detects_volume_mismatch_and_energy_gap():
    items = {i["id"]: i for i in checks.consistency(res(V_mesh_L=1.2), P())}
    assert items["volume"]["status"] == "fail"                                # V_malha 1,2 L x trabalho 1,955 L
    ok = {i["id"]: i for i in checks.consistency(res(), P())}
    assert ok["volume"]["status"] == "ok" and ok["pv"]["status"] == "ok"
    assert ok["energia"]["status"] == "warn" or ok["energia"]["status"] == "ok"
    bad = {i["id"]: i for i in checks.consistency(res(eps_over_PVrho=0.2), P())}
    assert bad["energia"]["status"] == "fail"
    assert {i["id"]: i for i in checks.consistency(res(U_max=6.0), P())}["umax"]["status"] == "warn"


def test_quality_has_four_independent_dimensions_without_single_score(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", str(tmp_path / "q.db"))
    q = checks.quality(res(convergence=[dict(id="res", label="r", status="ok", detail="")]), P())
    assert set(q) == {"consistencia", "convergencia", "verificacao", "validacao"}
    assert q["verificacao"]["status"] == "na" and q["validacao"]["status"] == "na"      # honesto: nao avaliado


def test_mesh_verification_uses_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", str(tmp_path / "v.db"))
    p = P()
    for c, np_ in ((20, 5.5), (32, 5.62)):
        store.record("cfd", dict(p, cells_Dt=c), dict(Np=np_))
    it = checks.verification(p, {})[0]
    assert it["status"] == "ok" and "5.50" in it["detail"] or "5.5" in it["detail"]


def test_solver_history_parser(tmp_path):
    log = tmp_path / "log"
    log.write_text("\nTime = 1\nSolving for Ux, Initial residual = 0.5, Final residual = 1e-3, No Iterations 2\nSolving for p, Initial residual = 0.9, x\n"
                   "\nTime = 2\nSolving for Ux, Initial residual = 0.1, Final\nSolving for p, Initial residual = 0.2, x\n")
    h = checks.solver_history(str(log))
    assert h["it"] == [1.0, 2.0] and h["Ux"] == [0.5, 0.1] and h["p"] == [0.9, 0.2] and h["k"] == [None, None]


# ---------------------------------------------------------------- store / equipamento
def test_store_records_environment_and_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", str(tmp_path / "s.db"))
    rid = store.record("cfd", P(), dict(Np=5.0), dict(wall_s=12.0), "teste")
    r = store.get(rid)
    assert r["inputs_hash"] == store.inputs_hash(P()) and "openfoam" in r["meta"]["environment"] and r["label"] == "teste"
    assert store.inputs_hash(P(RPM=900.0)) != store.inputs_hash(P()) and store.inputs_hash(P(nproc=2)) == store.inputs_hash(P())


def test_equipment_library_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(equipment, "DIR", str(tmp_path / "eq"))
    names = [e["name"] for e in equipment.list_all()]
    assert len(names) == 3 and any("pás inclinadas" in n for n in names)
    equipment.save("meu vaso", P(Dt=0.2, Di=0.08), "x")
    assert next(e for e in equipment.list_all() if e["name"] == "meu vaso")["params"]["Dt"] == 0.2
    equipment.delete("meu vaso")
    assert len(equipment.list_all()) == 3


# ---------------------------------------------------------------- experimental / trajetoria / substituto
def test_experimental_parse_metrics_and_calibration():
    rows = experimental.parse_csv("RPM,vvm,V_L,P_W,kLa_h\n600,1.0,1.95,4.0,70\n800;1;1;1;1\n".replace("800;1;1;1;1\n", "800,1.0,1.95,9.0,100\n"))
    assert len(rows) == 2 and rows[0]["P_W"] == 4.0
    with pytest.raises(ValueError):
        experimental.parse_csv("vvm\n1\n")
    sets = [dict(name="a", rows=rows)]
    fit = experimental.fit_calibration(sets, P())
    assert set(fit["calib"]) >= {"Np", "kLa"}
    assert fit["after"]["Potência"]["mape_pct"] < fit["before"]["Potência"]["mape_pct"]


def test_trajectory_oxygen_balance_and_volume_growth():
    p = P(thermo_model="bmgy_bmmy_medium", operation_mode="fed_batch", n_impellers=1, V0_L=1.2, Vf_L=1.9, biomass_gL=40.0, biomass_gL_f=100.0, methanol_wt=0.5, methanol_wt_f=1.0, T_C=28.0)
    r = trajectory.evaluate(p, n=6)
    rows = r["rows"]
    assert rows[0]["V_L"] == pytest.approx(1.2) and rows[-1]["V_L"] == pytest.approx(1.9)
    assert rows[-1]["mu_cP"] > rows[0]["mu_cP"]                              # biomassa aumenta a viscosidade
    assert rows[-1]["OUR"] == pytest.approx(3.0 * 100.0) and rows[0]["OTR"] > 0
    assert 6.5 < trajectory.o2_sat_mgL(30.0) < 8.0


def test_surrogate_recovers_trend_and_refuses_extrapolation(tmp_path):
    rng = np.random.default_rng(0)
    runs = []
    for rpm in (400, 500, 600, 700, 800, 900, 1000):
        p = P(RPM=float(rpm))
        runs.append(dict(params=p, results=dict(P_V=3000 * (rpm / 800) ** 3 * (1 + 0.01 * rng.standard_normal()), V_working_L=cfg.geom_report(p)["V_working_L"],
                                                kLa_h=100 * (rpm / 800) ** 1.2, gamma_dot=1000 * (rpm / 800) ** 1.5, theta95=2 * 800 / rpm, Np=5.0)))
    ok = surrogate.predict(P(RPM=750.0), runs)
    assert ok["status"] == "ok" and ok["predictions"]["P_V"]["value"] == pytest.approx(3000 * (750 / 800) ** 3, rel=0.06)
    assert ok["models"]["P_V"]["loo_mape_pct"] < 10
    assert surrogate.predict(P(RPM=1600.0), runs)["status"] == "extrapolation"
    assert surrogate.predict(P(), runs[:3])["status"] == "insufficient"


def test_tracer_parse_theta95(tmp_path):
    case = tmp_path
    n = 4
    vol = np.ones(n)
    for t, T in ((0.1, [1, 0, 0, 0]), (0.2, [0.6, 0.2, 0.1, 0.1]), (0.3, [0.30, 0.26, 0.24, 0.20]), (0.4, [0.251, 0.250, 0.249, 0.250])):
        d = case / f"{t}"
        d.mkdir()
        (d / "T").write_bytes(b"FoamFile{}\ninternalField   nonuniform List<scalar> \n4\n(" + struct.pack("<4d", *T) + b")\n;")
    r = mixing._parse(str(case), vol)
    assert r["converged"] and r["theta95"] == pytest.approx(0.4) and r["mass_drift_pct"] < 1e-6


# ---------------------------------------------------------------- API
def test_api_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    monkeypatch.setattr(store, "DB", str(tmp_path / "api.db"))
    monkeypatch.setattr(equipment, "DIR", str(tmp_path / "eq"))
    c = TestClient(server.app)
    meta = c.get("/api/meta").json()
    assert len(meta["presets"]) == 3 and "cfd" in meta["origins"] and "kLa_h" in meta["kpi"]
    g = c.post("/api/geometry", json=dict(HL=0.0905, C1=0.03, C2=0.073)).json()
    assert g["report"]["V_working_L"] == pytest.approx(1.2, abs=0.06) and g["errors"] == []
    assert c.post("/api/geometry", json=dict(HL=0.0905)).json()["errors"]      # C2 = 105 mm fica acima do nivel de 1,2 L
    assert c.post("/api/geometry", json=dict(Di=0.2)).json()["errors"]
    a = c.post("/api/analytic", json=dict(params=dict(vvm=1.0), level=2)).json()
    assert {i["key"] for i in a["items"]} >= {"Re", "P_tot", "theta95", "kLa"}
    assert c.post("/api/thermo", json=dict(thermo_model="high_cell_broth", biomass_gL=100.0, T_C=28.0)).json()["mu_cP"] > 2
    s = c.post("/api/sensitivity", json=dict(params={}, variable="RPM", lo=400, hi=1000, n=5)).json()
    assert len(s["rows"]) == 5 and s["rows"][-1]["P_V"] > s["rows"][0]["P_V"]
    t = c.post("/api/trajectory", json=dict(params=dict(operation_mode="fed_batch"), n=4)).json()
    assert len(t["rows"]) == 4
    assert c.post("/api/experimental/upload", json=dict(name="x", csv="RPM,P_W\n800,9\n")).status_code == 200
    assert c.post("/api/experimental/upload", json=dict(name="x", csv="foo\n1\n")).status_code == 422
    assert c.post("/api/jobs", json=dict(kind="compare", params=dict(operation_mode="batch"))).status_code == 422
