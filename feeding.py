"""Perfis de alimentacao e balanco de massa do fed-batch (independente da trajetoria de estado).

    simulate(feeds, V0, S0, X_of_t, qS, t_end, dt) -> series com V(t), F_i(t), massa acumulada alimentada e S_i(t)

Balanco: dV/dt = sum_i F_i(t);   d(S_j V)/dt = sum_{i: sub_i=j} F_i(t) Sf_i - qS_j X(t) V.
Cada alimentacao: dict(substrate, strategy, F0 [mL/h], Sf [g/L], t_start, t_end, ...) com estrategias
constant | ramp (F0 + a·t, a em mL/h²; a<0 = decrescente) | exp (F0·exp(k·t), k em 1/h; k<0 = decrescente) | pulses (lista de {t, V_mL}).
Pulsos sao eventos discretos (adicao instantanea) -- o volume salta, nao e interpolado.
Integracao RK4 com passos limitados pelos eventos; S nao negativo (consumo limitado ao disponivel).
"""
import math

STRATEGIES = ("constant", "ramp", "exp", "pulses")


def validate_feed(f):
    s = f.get("strategy", "constant")
    if s not in STRATEGIES:
        raise ValueError(f"estratégia de alimentação desconhecida: {s}")
    for k in ("F0", "Sf"):
        v = f.get(k, 0.0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError(f"alimentação: {k} deve ser finito e ≥ 0")
    for k in ("a", "k"):
        if k in f and (not isinstance(f[k], (int, float)) or not math.isfinite(f[k])):
            raise ValueError(f"alimentação: {k} não finito")
    ts, te = f.get("t_start", 0.0), f.get("t_end")
    if te is not None and te <= ts:
        raise ValueError("alimentação: t_end deve ser > t_start")
    if s == "pulses":
        for pl in f.get("pulses", []):
            if not (math.isfinite(pl.get("t", math.nan)) and pl.get("V_mL", -1) >= 0 and pl["t"] >= 0):
                raise ValueError("pulso inválido (t ≥ 0, V_mL ≥ 0)")
    return f


def rate_mLh(f, t):
    """Vazao instantanea [mL/h] da alimentacao f no tempo t [h] (pulsos tem vazao 0: sao eventos)."""
    ts, te = f.get("t_start", 0.0), f.get("t_end")
    if t < ts or (te is not None and t >= te):
        return 0.0
    s, x = f.get("strategy", "constant"), t - ts
    if s == "constant":
        return f["F0"]
    if s == "ramp":
        return max(f["F0"] + f.get("a", 0.0) * x, 0.0)
    if s == "exp":
        return f["F0"] * math.exp(f.get("k", 0.0) * x)
    return 0.0


def events(feeds):
    return sorted((pl["t"], i, pl["V_mL"]) for i, f in enumerate(feeds) if f.get("strategy") == "pulses" for pl in f.get("pulses", []))


def simulate(feeds, V0_L, S0=None, X_of_t=None, qS=None, t_end=10.0, n=60, Vmax_L=None):
    """S0 {substrato: g/L}; X_of_t(t)->g/L; qS {substrato: g/(g·h)}. Devolve dict de listas (t, V_L, F_mLh, S[...], fed_g[...])."""
    feeds = [validate_feed(dict(f)) for f in feeds]
    subs = sorted({f.get("substrate", "methanol") for f in feeds} | set(S0 or {}))
    S0, qS, X_of_t = S0 or {}, qS or {}, X_of_t or (lambda t: 0.0)
    if V0_L <= 0 or t_end <= 0:
        raise ValueError("V0 e duração devem ser positivos")
    ev = events(feeds)
    out = dict(t=[], V_L=[], F_mLh=[], S={s: [] for s in subs}, fed_g={s: [] for s in subs}, events=[])
    m = {s: S0.get(s, 0.0) * V0_L for s in subs}            # massa de substrato no reator [g]
    fed = {s: 0.0 for s in subs}
    V, t = V0_L, 0.0
    brk = {x for f in feeds for x in (f.get("t_start", 0.0), f.get("t_end")) if x is not None and 0 < x < t_end}      # descontinuidades da vazao
    grid = sorted({t_end * i / (n - 1) for i in range(n)} | {e[0] for e in ev if e[0] <= t_end} | brk)
    ei = 0

    win = [0.0, 0.0]                                             # subpasso corrente [a, b]: vazao avaliada no INTERIOR (limite lateral), nunca na descontinuidade

    def rate(f, tt):
        eps = 1e-9 * (win[1] - win[0])
        return rate_mLh(f, min(max(tt, win[0] + eps), win[1] - eps))

    def deriv(tt, V_, m_):
        dV = sum(rate(f, tt) for f in feeds) * 1e-3
        dm = {s: 0.0 for s in subs}
        for f in feeds:
            dm[f.get("substrate", "methanol")] += rate(f, tt) * 1e-3 * f.get("Sf", 0.0)
        for s in subs:
            dm[s] -= qS.get(s, 0.0) * X_of_t(tt) * V_
        return dV, dm

    def record(tt):
        out["t"].append(tt)
        out["V_L"].append(V)
        out["F_mLh"].append(sum(rate_mLh(f, tt) for f in feeds))     # vazao pontual (no instante registrado)
        for s in subs:
            out["S"][s].append(max(m[s], 0.0) / V)
            out["fed_g"][s].append(fed[s])

    record(0.0)
    for tn in grid[1:]:
        h_tot = tn - t
        k = max(1, int(math.ceil(h_tot / 0.05)))
        h = h_tot / k
        for _ in range(k):                                       # RK4 por subpasso
            win[0], win[1] = t, t + h
            k1 = deriv(t, V, m)
            k2 = deriv(t + h / 2, V + h / 2 * k1[0], {s: m[s] + h / 2 * k1[1][s] for s in subs})
            k3 = deriv(t + h / 2, V + h / 2 * k2[0], {s: m[s] + h / 2 * k2[1][s] for s in subs})
            k4 = deriv(t + h, V + h * k3[0], {s: m[s] + h * k3[1][s] for s in subs})
            V += h / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
            for s in subs:
                dm = h / 6 * (k1[1][s] + 2 * k2[1][s] + 2 * k3[1][s] + k4[1][s])
                m[s] = max(m[s] + dm, 0.0)
            for f in feeds:                                      # massa alimentada acumulada (trapezio da vazao)
                s = f.get("substrate", "methanol")
                fed[s] += 0.5 * (rate(f, t) + rate(f, t + h)) * h * 1e-3 * f.get("Sf", 0.0)
            t += h
        if ei < len(ev) and ev[ei][0] <= tn + 1e-12:
            record(tn)                                           # valor antes do salto (degrau explicito na serie)
        while ei < len(ev) and ev[ei][0] <= tn + 1e-12:         # eventos (pulsos) no instante tn: salto de V e de massa
            _, i, vml = ev[ei]
            f, s = feeds[i], feeds[i].get("substrate", "methanol")
            V += vml * 1e-3
            m[s] += vml * 1e-3 * f.get("Sf", 0.0)
            fed[s] += vml * 1e-3 * f.get("Sf", 0.0)
            out["events"].append(dict(t=tn, V_mL=vml, substrate=s))
            ei += 1
        if Vmax_L is not None and V > Vmax_L * (1 + 1e-9):
            out.setdefault("warnings", []).append(f"volume excede a capacidade ({Vmax_L:.2f} L) em t = {tn:.2f} h")
        record(tn)
    return out
