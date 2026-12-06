"""Modulo 4 - dados experimentais: leitura de CSV, comparacao com modelo/CFD, metricas de erro e calibracao do nivel 3."""
import csv
import io
import math

import analytic
import config as cfg

COLS = ("RPM", "vvm", "V_L", "T_C", "P_W", "Np", "torque_Nm", "kLa_h", "theta_mix_s", "holdup_pct")
# coluna experimental -> (chave analitica, chave de results.json do CFD, rotulo)
MAP = dict(P_W=("P_tot", "P", "Potência"), Np=(None, "Np", "Np"), kLa_h=("kLa", "kLa_h", "kLa"),
           theta_mix_s=("theta95", "theta95_tracer", "θ95"), holdup_pct=("holdup", "alpha_g_pct", "Retenção gasosa"))


def parse_csv(text):
    rd = csv.DictReader(io.StringIO(text.strip()))
    rows = []
    for r in rd:
        row = {}
        for k, v in r.items():
            k = (k or "").strip()
            if k in COLS and (v or "").strip() != "":
                row[k] = float(v.replace(",", "."))
        if "RPM" not in row:
            raise ValueError("coluna 'RPM' obrigatória em cada linha")
        rows.append(row)
    if not rows:
        raise ValueError("CSV vazio; colunas aceitas: " + ", ".join(COLS))
    return rows


def _state(p, row):
    q = dict(p, RPM=row["RPM"], vvm=row.get("vvm", p["vvm"]), T_C=row.get("T_C", p["T_C"]))
    if "V_L" in row:
        q["HL"] = cfg.HL_from_V(p["Dt"], row["V_L"])
    return q


def analytic_vs_experiment(sets, p, calib=None):
    """Prediz cada ponto experimental com a calculadora (nivel 2 ou 3) -> pares, metricas por grandeza."""
    pairs = []
    for s in sets:
        for row in s["rows"]:
            q = _state(p, row)
            v = analytic.values(analytic.evaluate(q, 3 if calib else 2, calib))
            for col, (ak, _, lab) in MAP.items():
                if col in row:
                    sim = (v["P_tot"] / (cfg.derived(q)["rho"] * cfg.derived(q)["N"] ** 3 * q["Di"] ** 5)) if col == "Np" else v.get(ak)
                    if sim:
                        pairs.append(dict(set=s["name"], quantity=lab, col=col, RPM=row["RPM"], vvm=q["vvm"], sim=sim, exp=row[col],
                                          err_pct=(sim - row[col]) / row[col] * 100))
    return pairs, metrics(pairs)


def metrics(pairs):
    out = {}
    for lab in sorted({x["quantity"] for x in pairs}):
        e = [x for x in pairs if x["quantity"] == lab]
        r = [x["sim"] - x["exp"] for x in e]
        out[lab] = dict(n=len(e), bias_pct=sum(x["err_pct"] for x in e) / len(e), mape_pct=sum(abs(x["err_pct"]) for x in e) / len(e),
                        rmse=math.sqrt(sum(v * v for v in r) / len(r)),
                        ci95_pct=(1.96 * _sd([x["err_pct"] for x in e]) / math.sqrt(len(e))) if len(e) > 1 else None)
    return out


def _sd(v):
    m = sum(v) / len(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def fit_calibration(sets, p):
    """Fatores multiplicativos (media geometrica exp/modelo) por grandeza -> dict para analytic.evaluate(level=3)."""
    pairs, _ = analytic_vs_experiment(sets, p)
    f = {}
    for col, key in (("Np", "Np"), ("P_W", "Np"), ("kLa_h", "kLa"), ("theta_mix_s", "theta95"), ("holdup_pct", "holdup")):
        r = [math.log(x["exp"] / x["sim"]) for x in pairs if x["col"] == col and x["exp"] > 0 and x["sim"] > 0]
        if r:
            f.setdefault(key, []).extend(r)
    calib = {k: math.exp(sum(v) / len(v)) for k, v in f.items()}
    after, m_after = analytic_vs_experiment(sets, p, calib) if calib else (pairs, {})
    return dict(calib=calib, before=metrics(pairs), after=m_after, n_points=len(pairs))


def compare_all(sets, res, p):
    """Compara um results.json do CFD com pontos experimentais na mesma condicao (RPM +-5 %, vvm +-0,15, volume +-10 %)."""
    pairs = []
    Vw = res.get("V_working_L")
    for s in sets:
        for row in s["rows"]:
            if abs(row["RPM"] / res.get("RPM", p["RPM"]) - 1) > 0.05 or abs(row.get("vvm", res.get("vvm", 0)) - res.get("vvm", 0)) > 0.15:
                continue
            if "V_L" in row and Vw and abs(row["V_L"] / Vw - 1) > 0.10:
                continue
            for col, (_, rk, lab) in MAP.items():
                if col in row and res.get(rk):
                    pairs.append(dict(set=s["name"], quantity=lab, sim=res[rk], exp=row[col], err_pct=(res[rk] - row[col]) / row[col] * 100))
    return dict(pairs=pairs, metrics=metrics(pairs))
