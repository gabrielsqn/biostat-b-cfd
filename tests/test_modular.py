"""Geometria modular, estado fed-batch, presets e dicionarios mono/bifasicos (sem OpenFOAM):  python3 -m pytest tests -q"""
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import build_mesh as bm
import config as cfg
import thermo
import twophase


def P(**kw):
    return {**cfg.DEFAULTS, **kw}


def surf(**kw):
    p = P(**kw)
    return bm.surfaces(p, bm.dims(p))


@pytest.mark.parametrize("typ", ["rushton", "pitched_blade"])
def test_second_impeller_adds_geometry(typ):
    one, two = (len(surf(n_impellers=n, impeller_type=typ)["impellers"]) for n in (1, 2))
    assert 0 < one < two


def test_blade_count_and_type_change_geometry():
    a, b = (len(surf(n_blades=k)["impellers"]) for k in (4, 8))
    assert b > a
    assert len(surf(impeller_type="pitched_blade")["impellers"]) < len(surf(impeller_type="rushton")["impellers"])   # sem discos


@pytest.mark.parametrize("nb", [0, 3, 4])
def test_baffles(nb):
    assert ("baffles" in surf(n_baffles=nb)) == (nb > 0)
    if nb:
        assert len(surf(n_baffles=nb)["baffles"]) == len(surf(n_baffles=4)["baffles"]) * nb // 4


def test_mrf_zone_spans_active_impellers():
    z = lambda s: [v[2] for t in s["mrfZone"] for v in t]
    one, two = surf(n_impellers=1), surf(n_impellers=2)
    assert max(z(two)) > max(z(one)) + 0.05          # C2 - C1 = 60 mm


def test_sparger_only_in_two_phase():
    assert "sparger" not in surf(physics_mode="single_phase")
    top, wall = surf(physics_mode="two_phase")["sparger"]
    assert top and wall
    zs = {round(v[2], 6) for t in top for v in t}
    assert zs == {0.02}                              # topo do anel na cota sparger_height_mm
    assert cfg.geom_of(P(physics_mode="two_phase"))["sparger_on"] and not cfg.geom_of(P())["sparger_on"]


def test_snappy_includes(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "ROOT", str(tmp_path))
    (tmp_path / "system").mkdir()
    for mode, snap, reg in (("single_phase", "true", False), ("two_phase", "false", True)):
        p = P(physics_mode=mode)
        bm.write_macros(p, bm.dims(p))
        sysd = tmp_path / "system"
        assert f"snap {snap};" in (sysd / "snappySteps").read_text()
        assert ("sparger_inlet" in (sysd / "snappyRefSurfaces").read_text()) == reg


def test_volume_height_and_fed_batch_state():
    assert abs(cfg.HL_from_V(0.13, 2.0) - 0.1507) < 1e-4
    assert abs(cfg.V_from_HL(0.13, cfg.HL_from_V(0.13, 1.3)) - 1.3) < 1e-9
    p = P(operation_mode="fed_batch", V0_L=1.2, Vf_L=1.9, biomass_gL=40, biomass_gL_f=100, methanol_wt=0.5, methanol_wt_f=1.0)
    t0, tf = cfg.state(p, "t0"), cfg.state(p, "tf")
    assert t0["HL"] < tf["HL"] and t0["biomass_gL"] == 40 and tf["biomass_gL"] == 100 and tf["methanol_wt"] == 1.0
    assert cfg.state(P())["HL"] == 0.150


def test_validate():
    assert not [e for e in cfg.validate(P()) if "termodin" not in e]
    for bad in (dict(n_impellers=3), dict(impeller_type="x"), dict(n_blades=5), dict(n_baffles=2), dict(physics_mode="x"),
                dict(operation_mode="fed_batch", V0_L=2.0, Vf_L=1.0), dict(physics_mode="two_phase", sparger_diameter_mm=200.0)):
        assert cfg.validate(P(**bad)), bad


def test_presets_compute():
    assert len(thermo.PRESETS) == 3
    for pr in thermo.PRESETS.values():
        r = thermo.compute(pr["thermo_model"], {**cfg.DEFAULTS, **pr})
        assert 990 < r["rho"] < 1100 and r["mu_cP"] > 0.5
    names = list(thermo.PRESETS.values())
    assert names[0]["operation_mode"] == "batch" and names[1]["operation_mode"] == names[2]["operation_mode"] == "fed_batch"
    assert (names[0]["V0_L"], names[1]["V0_L"], names[2]["V0_L"]) == (1.8, 1.2, 1.9)


@pytest.fixture
def case(tmp_path, monkeypatch):
    mesh = tmp_path / "root" / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    (mesh / "boundary").write_text("{}")
    monkeypatch.setattr(twophase, "ROOT", str(tmp_path / "root"))
    monkeypatch.setattr(twophase, "CASE2P", str(tmp_path / "2p"))
    return tmp_path / "2p"


def read(c, f):
    return (c / f).read_text()


@pytest.mark.parametrize("drag,model", [("SchillerNaumann", "SchillerNaumann"), ("Tomiyama", "TomiyamaCorrelated")])
def test_two_phase_dictionaries(case, drag, model):
    p = P(physics_mode="two_phase", drag_model=drag, vvm=1.0, bubble_d_mm=3.0, HL=0.15, T_C=30.0)
    meta = twophase.write_case(p)
    assert model in read(case, "constant/phaseProperties")
    assert "d 0.003" in read(case, "constant/phaseProperties")
    Q = 1.0 * (3.14159265 / 4 * 0.13 ** 2 * 0.15) / 60
    assert abs(meta["Q_m3s"] - Q) / Q < 1e-4 and f"{Q:.4g}"[:3] in read(case, "0/U.air")
    assert "sparger_inlet" in read(case, "0/U.air") and "pressureInletOutletVelocity" in read(case, "0/U.air")
    assert "twoPhaseEulerFoam" in read(case, "system/controlDict") and "MRF1" in read(case, "constant/MRFProperties")
    assert os.path.exists(case / "meta.json") and (case / "constant/polyMesh/boundary").exists()


def test_hinze_d32_default(case):
    meta = twophase.write_case(P(physics_mode="two_phase", bubble_d_mm=0.0))
    assert 0.5 < meta["d32_mm"] < 6
    rushton = twophase.write_case(P(physics_mode="two_phase", n_impellers=2))["d32_mm"]
    single = twophase.write_case(P(physics_mode="two_phase", n_impellers=1))["d32_mm"]
    assert rushton < single                            # mais potencia -> bolhas menores


def test_solver_command():
    assert cfg.solver_cmd(P()).endswith("simpleFoam -parallel")
    assert cfg.solver_cmd(P(), "twoPhaseEulerFoam").endswith("twoPhaseEulerFoam -parallel")


def test_hl_from_working_volume_roundtrip():
    p = dict(cfg.DEFAULTS, n_impellers=1)
    for V in (0.5, 1.2, 1.95):
        HL = cfg.HL_from_Vworking(p, V)
        assert cfg.geom_report(dict(p, HL=HL))["V_working_L"] == pytest.approx(V, rel=1e-6)
    with pytest.raises(ValueError):
        cfg.HL_from_Vworking(p, 50.0)
    with pytest.raises(ValueError):
        cfg.HL_from_Vworking(p, 0.0)


def test_api_volume_endpoint():
    from fastapi.testclient import TestClient
    import server
    c = TestClient(server.app)
    r = c.post("/api/volume", json=dict(params=dict(cfg.DEFAULTS), V_working_L=1.2))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["V_working_L"] == pytest.approx(1.2, rel=1e-6) and j["V_capacity_L"] > j["V_working_L"] and j["V_headspace_L"] > 0
    assert c.post("/api/volume", json=dict(params=dict(cfg.DEFAULTS), V_working_L=999)).status_code == 422
    assert c.post("/api/volume", json=dict(params=dict(cfg.DEFAULTS), V_working_L="x")).status_code == 422


def test_of_preflight_names_what_is_missing(monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda x: None)
    assert "bash" in cfg.of_preflight() and "WSL2" in cfg.of_preflight()
    monkeypatch.setattr(shutil, "which", lambda x: "/bin/bash" if x == "bash" else None)
    monkeypatch.setattr(cfg, "OF_BASHRC", "/inexistente/bashrc")
    msg = cfg.of_preflight()
    assert "blockMesh" in msg and "/inexistente/bashrc" in msg
    with pytest.raises(RuntimeError, match="blockMesh"):
        cfg.popen_of("true", "log.x")
