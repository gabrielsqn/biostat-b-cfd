#!/usr/bin/env python3
"""
Pos-processamento: Numero de Potencia (Np) total a partir do torque (FO 'forces').

  Np = P / (rho N^3 Di^5),   P = 2 pi N |M|,   M = torque total (tanque inteiro)

O caso resolve um setor de 180 graus (2 chicanas, 3 pas/impelidor)  ->  M_total = 2 * M_setor.
Le postProcessing/forces/<tempo>/moment.dat (tempo mais recente) e, se existir,
postProcessing/epsilonIntegral para uma checagem cruzada P_eps = rho * 2 * int(eps dV)
(so dissipacao turbulenta modelada: tende a ficar abaixo de P).

Uso: python3 post_np.py [casedir]
"""
import glob
import math
import os
import re
import sys

RHO = 995.6            # kg/m3
RPM = 800.0
DI = 0.053             # m
SECTOR_FACTOR = 2.0    # 360 / 180 graus
NP_MIN, NP_MAX = 8.5, 10.0
N_AVG = 10             # amostras finais usadas na media


def latest_file(case, fo, fname):
    cands = glob.glob(os.path.join(case, "postProcessing", fo, "*", fname))
    if not cands:
        return None

    def key(p):
        try:
            return float(os.path.basename(os.path.dirname(p)))
        except ValueError:
            return -1.0
    return max(cands, key=key)


def read_rows(path):
    """Linhas numericas (parenteses removidos) + cabecalho '# Time ...' (se houver)."""
    header, rows = "", []
    with open(path) as f:
        for line in f:
            if line.startswith("#"):
                if "Time" in line:
                    header = line
                continue
            vals = [float(x) for x in re.sub(r"[()]", " ", line).split()
                    if re.fullmatch(r"[-+0-9.eE]+", x.strip("()"))]
            if vals:
                rows.append(vals)
    return header, rows


def torque_z(header, row):
    """Mz total a partir de uma linha do moment.dat (v1812+: total,pressure,viscous)."""
    v = row[1:]
    if "total" in header or len(v) == 9:      # total(3) pressure(3) viscous(3)
        return v[2]
    # formato antigo: pressure, viscous[, porous]
    return sum(v[2::3])


def main():
    case = sys.argv[1] if len(sys.argv) > 1 else "."
    path = latest_file(case, "forces", "moment.dat")
    if path is None:
        sys.exit("moment.dat nao encontrado em postProcessing/forces/*/ (simulacao rodou?)")
    header, rows = read_rows(path)
    if not rows:
        sys.exit(f"{path}: sem dados")

    N = RPM / 60.0
    denom = RHO * N ** 2 * DI ** 5

    def np_of(mz):
        return 2.0 * math.pi * abs(SECTOR_FACTOR * mz) / denom

    t_last, mz_last = rows[-1][0], torque_z(header, rows[-1])
    tail = rows[-N_AVG:]
    mz_avg = sum(torque_z(header, r) for r in tail) / len(tail)
    mz_all = [torque_z(header, r) for r in tail]
    spread = (max(mz_all) - min(mz_all)) / abs(mz_avg) * 100.0 if mz_avg else float("nan")

    P = 2.0 * math.pi * N * abs(SECTOR_FACTOR * mz_avg)
    npv = np_of(mz_avg)

    print("=" * 62)
    print(f" arquivo            : {path}")
    print(f" iteracao final     : {t_last:g}   (amostras na media: {len(tail)})")
    print(f" N = {N:.4f} rps ({RPM:.0f} rpm)   Di = {DI*1e3:.1f} mm   rho = {RHO} kg/m3")
    print(f" torque setor (Mz)  : {mz_last:+.5e} N.m (ultimo)  {mz_avg:+.5e} N.m (media)")
    print(f" torque total       : {SECTOR_FACTOR*abs(mz_avg):.5e} N.m  (x{SECTOR_FACTOR:g})")
    print(f" potencia P         : {P:.4f} W")
    print(f" Np (ultimo valor)  : {np_of(mz_last):.3f}")
    print(f" Np (media {len(tail)} amostras): {npv:.3f}   [oscilacao pico-a-pico: {spread:.2f} %]")
    ok = NP_MIN <= npv <= NP_MAX
    print(f" alvo teorico       : {NP_MIN}-{NP_MAX}  ->  {'DENTRO' if ok else 'FORA'} da faixa")

    pe = latest_file(case, "epsilonIntegral", "volFieldValue.dat")
    if pe:
        _, er = read_rows(pe)
        if er and len(er[-1]) >= 2:
            p_eps = RHO * SECTOR_FACTOR * er[-1][1]
            print(f" P_eps = rho*2*int(eps dV) : {p_eps:.4f} W  ({100*p_eps/P:.0f} % de P; so parte turbulenta)")
    pa = latest_file(case, "epsilonAvg", "volFieldValue.dat")
    if pa:
        _, ar = read_rows(pa)
        if ar and len(ar[-1]) >= 2:
            print(f" <epsilon> volumetrico (setor): {ar[-1][1]:.4f} m2/s3")
    pm = latest_file(case, "epsilonAvgMRF", "volFieldValue.dat")
    if pm:
        _, mr = read_rows(pm)
        if mr and len(mr[-1]) >= 2:
            print(f" <epsilon> zona MRF           : {mr[-1][1]:.4f} m2/s3")
    print("=" * 62)


if __name__ == "__main__":
    main()
