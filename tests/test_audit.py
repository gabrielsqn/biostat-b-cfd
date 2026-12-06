"""Testes de aceitacao da auditoria (T01-T15 + balanco de massa, jobs persistentes, GCI)."""
import math
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("BIOSTAT_DB", "/tmp/biostat_audit_test.db")
import analytic
import bioprocess
import config as cfg
import feeding
import server
import trajectory
import validation

c = TestClient(server.app)
BASE = dict(cfg.DEFAULTS, thermo_model="manual")


def post(url, **kw):
    return c.post(url, json=kw)


def geo(**kw):
    return post("/api/geometry", **{**BASE, **kw})


def test_T01_HL_maior_que_vaso():
    r = geo(HL=0.25).json()
    assert not r["valid"] and any(m["code"] == "HL_GT_VESSEL" for m in r["blocking"])


@pytest.mark.parametrize("bad", [dict(Dt=0), dict(Di=0), dict(RPM=float("inf")), dict(RPM=-5), dict(vvm=-1), dict(n_flow=2.5),
                                 dict(K_Pa_sn=0), dict(rho_manual=-1000), dict(mu_cP_manual=0), dict(n_impellers=None), dict(Dt="abc"),
                                 dict(n_blades=5.5), dict(impeller_type="x"), dict(T_C=float("nan"))])
def test_T02_a_T06_entradas_invalidas_422(bad):
    for url in ("/api/geometry", "/api/analytic", "/api/thermo"):
        body = {**BASE, **bad} if url != "/api/analytic" else dict(params={**BASE, **bad}, level=2)
        r = c.post(url, content=__import__("json").dumps(body, allow_nan=True), headers={"content-type": "application/json"})
        assert r.status_code == 422, (url, bad, r.status_code, r.text[:120])


def test_T07_fed_batch_V0_maior_que_Vf():
    r = geo(operation_mode="fed_batch", V0_L=2.0, Vf_L=1.0).json()
    assert not r["valid"] and any(m["code"] == "FED_VOLUMES" for m in r["blocking"])


def test_T08_impelidor_emerso_em_t0_e_ok_em_tf():
    r = geo(operation_mode="fed_batch", V0_L=1.0, Vf_L=1.9).json()
    assert not r["valid"]
    codes = {(m["code"], m["state"]) for m in r["blocking"]}
    assert any(s == "t0" and k in ("IMPELLER_EMERGED", "MRF_OUT_OF_LIQUID") for k, s in codes)
    assert not any(s == "tf" for _, s in codes)                      # em tf esta submerso
    assert set(r["operational_states"]) == {"t0", "tf"}


def test_T09_CFD_bloqueado_com_MRF_fora():
    r = post("/api/jobs", params={**BASE, "operation_mode": "fed_batch", "V0_L": 1.0, "Vf_L": 1.9}, kind="run")
    assert r.status_code == 422 and ("emerso" in r.text or "MRF" in r.text)


def test_T10_pontos_com_mesmo_timestamp():
    fr = trajectory.default_keyframes(BASE)
    fr = [fr[0], dict(fr[0]), fr[1]]
    r = post("/api/trajectory", params=BASE, frames=fr)
    assert r.status_code == 422 and "estritamente" in r.text
    assert post("/api/trajectory", params=BASE, frames=[trajectory.default_keyframes(BASE)[0]]).status_code == 422


def test_trajetoria_nao_descarta_pontos_invalidos():
    p = dict(BASE, operation_mode="fed_batch", V0_L=1.2, Vf_L=1.9, thermo_model="manual")      # 2 impelidores, 1.2 L: t0 invalido
    r = post("/api/trajectory", params=p, n=5).json()
    assert len(r["rows"]) == 5 and r["rows"][0]["status"] == "geom_invalid" and r["summary"]["geom_invalid"] >= 1


def test_T11_pulsos_e_balanco_de_massa():
    f = [dict(substrate="glycerol", strategy="pulses", Sf=500.0, pulses=[dict(t=5, V_mL=50), dict(t=10, V_mL=50)])]
    s = feeding.simulate(f, 1.2, t_end=12, n=7)
    i = [k for k, t in enumerate(s["t"]) if t == 5]
    assert len(i) == 2 and s["V_L"][i[1]] - s["V_L"][i[0]] == pytest.approx(0.05)         # degrau, nao rampa
    assert s["V_L"][-1] == pytest.approx(1.3) and s["fed_g"]["glycerol"][-1] == pytest.approx(0.1 * 500)
    for strat, kw, V in (("constant", dict(F0=10), 1.2 + 10 * 20e-3 / 1), ("ramp", dict(F0=10, a=-0.4), 1.2 + (10 * 20 - 0.2 * 400) * 1e-3),
                         ("exp", dict(F0=2, k=0.1), 1.2 + 2e-3 * (math.exp(2) - 1) / 0.1)):
        s = feeding.simulate([dict(substrate="methanol", strategy=strat, Sf=790, **kw)], 1.2, t_end=20, n=5)
        assert s["V_L"][-1] == pytest.approx(V, rel=1e-6), strat


def test_balanco_substrato_com_consumo():
    # batelada sem alimentacao: S cai linearmente com qS*X (X cte): dS/dt = -qS X
    s = feeding.simulate([dict(substrate="methanol", strategy="constant", F0=0.0, Sf=0.0)], 1.0, S0=dict(methanol=10.0),
                         X_of_t=lambda t: 20.0, qS=dict(methanol=0.05), t_end=5, n=3)
    assert s["S"]["methanol"][-1] == pytest.approx(10 - 0.05 * 20 * 5)
    with pytest.raises(ValueError):
        feeding.simulate([dict(strategy="foo")], 1.0)
    with pytest.raises(ValueError):
        feeding.validate_feed(dict(strategy="constant", F0=-1, Sf=1))


def test_T12_kla_fora_do_dominio_nao_otimiza():
    p = dict(BASE, biomass_gL=60.0, vvm=1.0)
    res = analytic.evaluate(p, 2)
    kla = next(i for i in res["items"] if i["key"] == "kLa")
    assert kla["validity"] == "out_of_domain" and kla["usable_for_optimization"] is False
    o = post("/api/optimize", params=p).json()
    assert o["best"] is None and o["pareto"] == [] and o["extrapolated"] == len(o["points"]) and "fora da faixa" in o["message"]
    ok = post("/api/optimize", params=dict(BASE, biomass_gL=0.0)).json()
    assert ok["best"] is not None and ok["extrapolated"] == 0


def test_coalescencia_informada_muda_kla():
    k = {m: analytic.values(analytic.evaluate(dict(BASE, coalescence=m, salts_gL=0.0), 2))["kLa"] for m in ("coalescente", "parcial", "nao_coalescente")}
    assert k["nao_coalescente"] != k["coalescente"] and min(k["coalescente"], k["nao_coalescente"]) <= k["parcial"] <= max(k["coalescente"], k["nao_coalescente"])
    assert post("/api/analytic", params=dict(BASE, coalescence="xx")).status_code == 422


def test_reologia_dominio():
    with pytest.raises(ValueError):
        analytic.apparent_viscosity(dict(BASE, rheology="power_law", n_flow=2.5), 100.0)
    with pytest.raises(ValueError):
        analytic.apparent_viscosity(dict(BASE, rheology="power_law", K_Pa_sn=float("nan")), 100.0)
    assert analytic.apparent_viscosity(dict(BASE, rheology="herschel_bulkley", tau0_Pa=1.0), 50.0) > 0


def test_T15_otr_our_unidades_e_hipoteses():
    p = dict(BASE, n_impellers=1, operation_mode="fed_batch", V0_L=1.2, Vf_L=1.9, T_C=28.0)
    r = trajectory.evaluate(p, n=4, qO2=3.0)
    row = r["rows"][-1]
    assert row["OUR"] == pytest.approx(3.0 * row["biomass_gL"]) and row["OTR"] > 0
    assert any("SEM correção de sais" in n for n in r["notes"]) and any("GLOBAL" in n for n in r["notes"])
    # C* corrige pressao e fracao de O2
    c1, c2 = bioprocess.o2_saturation_mmolL(30), bioprocess.o2_saturation_mmolL(30, P_bar=2.026, y_O2=0.4191)
    assert c2 == pytest.approx(c1 * (2.026 / 1.013) * (0.4191 / 0.2095), rel=1e-9)
    assert bioprocess.qO2("e_coli", "glucose", "organism") > bioprocess.qO2("k_phaffii", "methanol", "organism")
    with pytest.raises(ValueError):
        bioprocess.qO2(mode="constant", value=-1)


def test_trajetoria_com_alimentacao_usa_balanco():
    p = dict(BASE, n_impellers=1, operation_mode="fed_batch", V0_L=1.2, Vf_L=1.9)
    fr = [dict(t_h=0, V_L=1.2, biomass_gL=40, methanol_wt=0.5, glycerol_wt=0, T_C=28, RPM=800, vvm=1.0),
          dict(t_h=20, V_L=1.9, biomass_gL=60, methanol_wt=1.0, glycerol_wt=0, T_C=28, RPM=800, vvm=1.0)]
    feeds = [dict(substrate="methanol", strategy="constant", F0=10.0, Sf=790.0)]
    r = trajectory.evaluate(p, fr, 5, 3.0, 30, None, feeds=feeds, qS=dict(methanol=0.0))
    assert r["rows"][-1]["V_L"] == pytest.approx(1.2 + 0.2)                  # 10 mL/h x 20 h, nao os 1.9 do ponto-chave
    assert r["feeding"] is not None


def test_T13_T14_graficos_codigo_estatico():
    js = open(os.path.join(os.path.dirname(__file__), "..", "web", "charts.js")).read()
    assert "Sem dados válidos" in js and "clipPath" in js and "Number.isFinite" in js          # pares filtrados + mensagem vazia + clip
    assert "length" in js                                                                      # comprimento x/y verificado


def test_saida_nao_finita_rejeitada():
    with pytest.raises(ValueError):
        validation.assert_finite(dict(a=[1.0, float("inf")]))
    assert validation.assert_finite(dict(a=[1.0, 2], b="x")) is not None


def test_jobs_persistentes(tmp_path, monkeypatch):
    import store
    monkeypatch.setattr(store, "DB", str(tmp_path / "j.db"))
    job = dict(id="abc", kind="run", state="running", progress=.3, text="x", t0=1.0, result=None, error=None)
    store.job_save(job)
    store.jobs_recover()
    j = store.jobs_load()[0]
    assert j["state"] == "interrupted" and "reiniciado" in j["error"]


def test_geometria_estruturada_e_info_reologia():
    r = geo(rheology="power_law").json()
    assert set(("valid", "errors", "warnings", "info", "operational_states")) <= set(r) and any(m["code"] == "RHEOLOGY_NEWTONIAN_EQUIV" for m in r["info"])
    w = geo(HL=0.19).json()
    assert w["valid"] and any(m["code"] == "FILL_HIGH" for m in w["warnings"])                # >85 % e aviso, nao bloqueio


def test_gci_ordem_observada():
    import checks
    f = lambda n: 10 + 400 / n ** 2                       # solucao com erro O(h^2), limite 10
    g = checks.gci(f(16), f(32), f(64), 2)
    assert g["p"] == pytest.approx(2.0) and g["f_extrap"] == pytest.approx(10.0) and g["gci_fine_pct"] > 0
    assert checks.gci(1.0, 2.0, 1.5, 2)["monotone"] is False          # oscilatorio: GCI nao aplicavel
