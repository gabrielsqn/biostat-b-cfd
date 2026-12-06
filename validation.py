"""Validacao na fronteira: entradas numericas, geometria por estado operacional (t0/tf) e finitude das saidas.

    check_inputs(raw)        -> (params_coerced, errors)   rejeita NaN/Inf/None/negativos/fora de faixa/tipo errado
    geometry_report(p)       -> dict(valid, blocking, warnings, info, states)   severidades por estado (t0, tf)
    assert_finite(obj)       -> levanta ValueError se houver float nao finito
Severidades: BLOCKING (impossivel/incompativel com o modelo), WARNING (possivel, fora do recomendado), INFO.
"""
import math

import config as cfg

# (minimo, maximo, minimo_exclusivo) em unidades de DEFAULTS (SI, exceto mm/cP/rpm/L onde o nome diz).
RANGES = dict(
    Dt=(0.02, 1.0, False), HL=(0.0, 2.0, True), Di=(0.0, 0.5, True), C1=(0.0, 2.0, True), C2=(0.0, 2.0, True),
    RPM=(0.0, 5000.0, True), vvm=(0.0, 5.0, False), endTime=(1, 100000, False), nproc=(1, 256, False), cells_Dt=(8, 128, False),
    n_impellers=(1, 2, False), n_blades=(3, 8, False), n_baffles=(0, 4, False),
    sparger_diameter_mm=(0.0, 500.0, True), sparger_height_mm=(0.0, 1000.0, True), H_vessel_mm=(10.0, 2000.0, False),
    blade_length_mm=(0.0, 200.0, True), blade_height_mm=(0.0, 200.0, True), blade_thickness_mm=(0.0, 50.0, True),
    shaft_diameter_mm=(0.0, 100.0, True), disc_diameter_mm=(0.0, 500.0, True), disc_thickness_mm=(0.0, 50.0, True),
    baffle_width_mm=(0.0, 200.0, False), baffle_thickness_mm=(0.0, 50.0, False),
    K_Pa_sn=(0.0, 1e4, True), n_flow=(0.0, 2.0, True), tau0_Pa=(0.0, 1e4, False),
    bubble_d_mm=(0.0, 50.0, False), endTime_2p=(0.0, 100.0, True),
    V0_L=(0.0, 100.0, True), Vf_L=(0.0, 100.0, True), F_feed_mLh=(0.0, 1e6, False),
    methanol_wt_f=(0.0, 100.0, False), biomass_gL_f=(0.0, 400.0, False),
    T_C=(0.0, 100.0, False), P_bar=(0.1, 20.0, True), glycerol_wt=(0.0, 100.0, False), methanol_wt=(0.0, 100.0, False),
    salts_gL=(0.0, 400.0, False), biomass_gL=(0.0, 400.0, False), sigma_mNm=(0.0, 100.0, False),
    rho_manual=(0.0, 3000.0, True), mu_cP_manual=(0.0, 1e6, True),
)
INTS = ("n_impellers", "n_blades", "n_baffles", "nproc", "cells_Dt", "endTime")
CHOICES = dict(
    impeller_type=("rushton", "pitched_blade"), physics_mode=("single_phase", "two_phase"), drag_model=("SchillerNaumann", "Tomiyama"),
    operation_mode=("batch", "fed_batch"), feed_point=("top_surface", "impeller_discharge"), fedbatch_state=("t0", "tf"),
    rheology=("newtonian", "power_law", "herschel_bulkley"), prop_source=("modelo", "medida", "assumida"),
    coalescence=("auto", "coalescente", "parcial", "nao_coalescente"))
FILL_WARN = 0.85                                     # recomendacao operacional (headspace), nao limite fisico


def _num(k, v, errs):
    if isinstance(v, bool) or v is None or not isinstance(v, (int, float, str)):
        errs.append(f"{k}: valor numérico obrigatório (recebido {v!r})")
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        errs.append(f"{k}: não numérico ({v!r})")
        return None
    if not math.isfinite(x):
        errs.append(f"{k}: valor não finito")
        return None
    return x


def check_inputs(raw):
    """Aplica DEFAULTS, converte tipos e valida faixas. Devolve (params, erros); erros vazio = valido."""
    errs, p = [], dict(cfg.DEFAULTS)
    for k, v in (raw or {}).items():
        if k in cfg.DEFAULTS:
            p[k] = v
    for k, d in cfg.DEFAULTS.items():
        v = p[k]
        if k == "geom_status":
            if not isinstance(v, dict):
                errs.append("geom_status: objeto esperado")
                p[k] = {}
            continue
        if isinstance(d, str):
            if not isinstance(v, str):
                errs.append(f"{k}: texto esperado")
            elif k in CHOICES and v not in CHOICES[k]:
                errs.append(f"{k}: '{v}' inválido (opções: {', '.join(CHOICES[k])})")
            continue
        x = _num(k, v, errs)
        if x is None:
            continue
        if k in INTS:
            if x != int(x):
                errs.append(f"{k}: deve ser inteiro")
            x = int(x)
        if k in RANGES:
            lo, hi, excl = RANGES[k]
            if x < lo or (excl and x == lo) or x > hi:
                errs.append(f"{k} = {x:g} fora da faixa {'(' if excl else '['}{lo:g}; {hi:g}]")
        p[k] = x
    if p.get("thermo_model") not in __import__("thermo").MODELS:
        errs.append(f"thermo_model: '{p.get('thermo_model')}' desconhecido")
    return p, errs


def _msg(sev, code, text, state=None):
    return dict(severity=sev, code=code, message=text, state=state)


def _state_issues(q, label):
    """Restricoes de UM estado operacional (q = parametros com HL do estado)."""
    out, Dt, HL, Di = [], q["Dt"], q["HL"], q["Di"]
    Hv = q["H_vessel_mm"] * 1e-3
    if HL > Hv:
        out.append(_msg("BLOCKING", "HL_GT_VESSEL", f"HL = {HL*1e3:.0f} mm excede a altura interna do vaso ({Hv*1e3:.0f} mm)", label))
    elif HL > FILL_WARN * Hv:
        out.append(_msg("WARNING", "FILL_HIGH", f"enchimento {100*HL/Hv:.0f} % > {FILL_WARN*100:.0f} % (recomendação de headspace, não limite físico)", label))
    zs = cfg.impeller_heights(q)
    top_blade = max(zs) + q["blade_height_mm"] * 5e-4
    if top_blade >= HL:
        out.append(_msg("BLOCKING", "IMPELLER_EMERGED", f"impelidor superior emerso ou na superfície (topo da pá {top_blade*1e3:.0f} mm ≥ HL {HL*1e3:.0f} mm)", label))
    elif max(zs) + 0.3 * Di >= HL:
        out.append(_msg("BLOCKING", "MRF_OUT_OF_LIQUID", f"zona MRF (±0,3·Di) sai do líquido: {(max(zs)+0.3*Di)*1e3:.0f} mm ≥ HL {HL*1e3:.0f} mm", label))
    if zs[0] - 0.3 * Di <= 0:
        out.append(_msg("BLOCKING", "MRF_BELOW_BOTTOM", "zona MRF da turbina inferior atravessa o fundo", label))
    if q["physics_mode"] == "two_phase":
        hs = q["sparger_height_mm"] * 1e-3
        if hs >= HL:
            out.append(_msg("BLOCKING", "SPARGER_OUT_OF_LIQUID", f"aspersor ({hs*1e3:.0f} mm) fora do líquido (HL {HL*1e3:.0f} mm)", label))
    return out


def geometry_report(p):
    """Validacao geometrica por estado. Fed-batch: t0 e tf separadamente (impelidor submerso em tf pode estar emerso em t0)."""
    msgs, states = [], {}
    if p["operation_mode"] == "fed_batch":
        if not 0 < p["V0_L"] <= p["Vf_L"]:
            msgs.append(_msg("BLOCKING", "FED_VOLUMES", "fed-batch: 0 < V0 ≤ Vf (sem estratégia de retirada)"))
        for w in ("t0", "tf"):
            q = cfg.state(p, w)
            states[w] = dict(HL_mm=q["HL"] * 1e3, V_L=p["V0_L"] if w == "t0" else p["Vf_L"], report=cfg.geom_report(q))
            msgs += _state_issues(q, w)
    else:
        states["batch"] = dict(HL_mm=p["HL"] * 1e3, V_L=cfg.V_from_HL(p["Dt"], p["HL"]), report=cfg.geom_report(p))
        msgs += _state_issues(p, "batch")
    Dt, Di = p["Dt"], p["Di"]
    if not Di < Dt:
        msgs.append(_msg("BLOCKING", "DI_GE_DT", "Di deve ser menor que Dt"))
    elif not 0.25 * Dt <= Di <= 0.5 * Dt:
        msgs.append(_msg("BLOCKING", "DI_RATIO", "Di deve estar entre 0,25·Dt e 0,5·Dt (faixa do modelo/malha)"))
    if int(p["n_impellers"]) == 2 and p["C2"] - p["C1"] < 0.8 * Di:
        msgs.append(_msg("BLOCKING", "IMPELLER_SPACING", "C2 − C1 < 0,8·Di: turbinas muito próximas"))
    if p["disc_diameter_mm"] * 1e-3 > Di and p["impeller_type"] == "rushton":
        msgs.append(_msg("BLOCKING", "DISC_GT_DI", "disco maior que o diâmetro do impelidor"))
    if p["shaft_diameter_mm"] * 1e-3 >= Di:
        msgs.append(_msg("BLOCKING", "SHAFT_GE_DI", "eixo maior ou igual ao diâmetro do impelidor"))
    if p["baffle_width_mm"] * 1e-3 >= Dt / 2:
        msgs.append(_msg("BLOCKING", "BAFFLE_GE_RADIUS", "chicana com largura ≥ raio do vaso"))
    if p["Di"] > 0 and p["baffle_width_mm"] * 1e-3 + Di / 2 >= Dt / 2:
        msgs.append(_msg("BLOCKING", "BAFFLE_HITS_IMPELLER", "chicana interfere com o impelidor (Di/2 + largura ≥ Dt/2)"))
    if p["rheology"] != "newtonian":
        msgs.append(_msg("INFO", "RHEOLOGY_NEWTONIAN_EQUIV", "CFD usa viscosidade newtoniana equivalente (γ̇ = ks·N); reologia completa só na camada analítica"))
    # regras legadas de cfg.validate nao cobertas acima (aspersor, enumeracoes, termodinamica) -> bloqueantes
    known = ("zona MRF", "C2 - C1", "Di deve", "HL > 85", "fed-batch:")
    for e in cfg.validate(p):
        if not any(e.startswith(k) or k in e for k in known) and not any(m["message"] == e for m in msgs):
            msgs.append(_msg("BLOCKING", "CONFIG", e))
    blocking = [m for m in msgs if m["severity"] == "BLOCKING"]
    return dict(valid=not blocking, blocking=blocking, warnings=[m for m in msgs if m["severity"] == "WARNING"],
                info=[m for m in msgs if m["severity"] == "INFO"], errors=[m["message"] for m in blocking], states=states)


def blocking_errors(p):
    """Mensagens bloqueantes para executar (CFD/analitico) -- unica fonte de verdade da pre-validacao."""
    return sorted({e for e in geometry_report(p)["errors"]})


def assert_finite(obj, path="resultado"):
    """Rejeita recursivamente float NaN/Inf (saida de modelos)."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"{path}: resultado numérico não finito")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            assert_finite(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            assert_finite(v, f"{path}[{i}]")
    return obj
