"""Modulo 3 - modelo substituto (Gaussian Process, numpy puro) treinado nas execucoes CFD do banco (store.runs).

Entradas: log RPM, vvm, volume de liquido [L], log viscosidade [cP], rho. Alvos (log): P/V, kLa, gamma, theta95 (se existirem).
Salvaguardas: minimo de pontos; validacao cruzada leave-one-out (LOO) exata; recusa extrapolar (fora da caixa de treino +10 %
ou distancia normalizada ao vizinho mais proximo acima do limite) -> pede nova simulacao CFD em vez de devolver precisao falsa."""
import math

import numpy as np

import store

MIN_POINTS = 5
TARGETS = ("P_V", "kLa_h", "gamma_dot", "theta95", "Np")
FEATURES = ("log_RPM", "vvm", "V_L", "log_mu", "rho")


def features(p, res=None):
    import config as cfg
    d = cfg.derived(p)
    V = (res or {}).get("V_working_L") or cfg.geom_report(p)["V_working_L"]
    return np.array([math.log(p["RPM"]), p["vvm"], V, math.log(d["mu_cP"]), d["rho"]])


class GP:
    def __init__(self, X, y, noise=1e-4):
        self.mu_x, self.sd_x = X.mean(0), np.where(X.std(0) > 1e-12, X.std(0), 1.0)
        self.Xn = (X - self.mu_x) / self.sd_x
        self.m, self.s = y.mean(), y.std() if y.std() > 1e-12 else 1.0
        self.yn = (y - self.m) / self.s
        d2 = ((self.Xn[:, None] - self.Xn[None]) ** 2).sum(-1)
        nz = d2[np.triu_indices(len(X), 1)]
        self.ell2 = float(np.median(nz[nz > 0])) if (nz > 0).any() else 1.0          # comprimento: heuristica da mediana
        K = np.exp(-d2 / (2 * self.ell2)) + noise * np.eye(len(X))
        self.Ki = np.linalg.inv(K)
        self.alpha = self.Ki @ self.yn
        self.lo, self.hi = X.min(0), X.max(0)
        self.dmin = float(np.sqrt(np.median(np.sort(d2 + 1e9 * np.eye(len(X)), axis=1)[:, 0])))

    def predict(self, x):
        xn = (x - self.mu_x) / self.sd_x
        k = np.exp(-((self.Xn - xn) ** 2).sum(-1) / (2 * self.ell2))
        mean = float(k @ self.alpha) * self.s + self.m
        var = max(1.0 - float(k @ self.Ki @ k), 0.0) * self.s ** 2
        return mean, math.sqrt(var), float(np.sqrt(((self.Xn - xn) ** 2).sum(-1)).min())

    def loo(self):
        """Residuos leave-one-out (formula fechada): e_i = alpha_i / Ki_ii (no espaco normalizado)."""
        return (self.alpha / np.diag(self.Ki)) * self.s


def training_set(runs=None):
    runs = runs if runs is not None else store.runs(5000, "cfd")
    return [r for r in runs if r["params"].get("physics_mode") == "single_phase" and r["results"].get("P_V")]


def fit(runs=None):
    rs = training_set(runs)
    out = dict(n=len(rs), min_points=MIN_POINTS, models={}, ready=len(rs) >= MIN_POINTS)
    if not out["ready"]:
        return out, {}
    X = np.array([features(r["params"], r["results"]) for r in rs])
    gps = {}
    for t in TARGETS:
        y = [r["results"].get(t) for r in rs]
        if any(v is None or v <= 0 for v in y):
            continue
        yl = np.log(np.array(y, float))
        g = GP(X, yl)
        e = g.loo()
        gps[t] = g
        out["models"][t] = dict(loo_rmse_log=float(np.sqrt((e ** 2).mean())), loo_mape_pct=float(np.mean(np.abs(np.expm1(-e))) * 100),
                                range=[float(np.exp(yl.min())), float(np.exp(yl.max()))])
    out["domain"] = {f: [float(a), float(b)] for f, a, b in zip(FEATURES, X.min(0), X.max(0))}
    return out, gps


def predict(p, runs=None):
    info, gps = fit(runs)
    if not info["ready"]:
        return dict(info, status="insufficient", message=f"{info['n']} execuções CFD no banco; mínimo {MIN_POINTS}. Execute varreduras CFD (módulo 2).")
    x = features(p)
    res, outside = {}, []
    for t, g in gps.items():
        span = g.hi - g.lo
        tol = np.maximum(0.1 * span, 0.03 * np.abs(g.hi))          # 10 % da faixa ou 3 % do valor (caracteristica constante)
        out = [f for f, v, lo, hi, t_ in zip(FEATURES, x, g.lo, g.hi, tol) if v < lo - t_ or v > hi + t_]
        m, sd, dist = g.predict(x)
        res[t] = dict(value=math.exp(m), low=math.exp(m - 1.96 * sd), high=math.exp(m + 1.96 * sd), dist=dist)
        outside = sorted(set(outside) | set(out))
        if dist > 3 * g.dmin:
            outside = sorted(set(outside) | {"vizinho_distante"})
    if outside:
        return dict(info, status="extrapolation", outside=outside,
                    message="Condição fora do domínio coberto pelas simulações (" + ", ".join(outside) + "): execute CFD nesta condição.")
    return dict(info, status="ok", predictions=res)
