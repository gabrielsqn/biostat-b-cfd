"""Propriedades do fluido por modelos intercambiaveis.

    compute("water_iapws", {"T_C": 30})  ->  {"rho", "mu_cP", "nu", "sigma", "summary"}
    unidades: rho [kg/m3], mu [cP = mPa.s], nu [m2/s], sigma [N/m]; T em graus C.
P_bar e aceito mas nao altera rho/mu/sigma (liquido incompressivel nesta faixa).
"""
import math

INPUTS = dict(T_C=30.0, P_bar=1.013, glycerol_wt=0.0, methanol_wt=0.0, salts_gL=0.0, biomass_gL=0.0,
              sigma_mNm=0.0,                      # 0 = automatico; > 0 sobrescreve a tensao superficial
              rho_manual=995.6, mu_cP_manual=0.89)

M_W, M_M = 18.015, 32.042                         # massas molares agua, metanol [g/mol]
V_CELL = 3.6e-3                                   # volume celular umido por g/L de massa seca [L/g] (Pichia)
RHO_CELL, PHI_MAX = 1100.0, 0.64                  # densidade celular [kg/m3], empacotamento maximo


def water(T):
    """Agua pura: (rho, mu_cP, sigma). Kell (1975), VTF, IAPWS (1994)."""
    rho = (999.83952 + 16.945176 * T - 7.9870401e-3 * T**2 - 46.170461e-6 * T**3
           + 105.56302e-9 * T**4 - 280.54253e-12 * T**5) / (1 + 16.87985e-3 * T)
    mu = 0.02414 * 10 ** (247.8 / (T + 273.15 - 140))
    tau = 1 - (T + 273.15) / 647.096
    return rho, mu, 0.2358 * tau**1.256 * (1 - 0.625 * tau)


def _mu_glycerol_mix(T, w, mu_w):
    """Cheng (2008): mu = mu_w^a * mu_g^(1-a); w = fracao massica de glicerol."""
    mu_g = 12100 * math.exp((-1233 + T) * T / (9900 + 70 * T))
    a = 0.705 - 0.0017 * T
    b = (4.9 + 0.036 * T) * a**2.5
    al = 1 - w + a * b * w * (1 - w) / (a * w + b * (1 - w))
    return mu_w**al * mu_g ** (1 - al)


def _methanol_mix(T, w, mu_w, sig_w):
    """Agua + metanol: (mu, sigma). Grunberg-Nissan com G12(x) de 3 termos ajustado a valores aproximados
    tipo Mikhail & Kimel a 20 C (pico ~1.85 cP em ~40 % m/m, +-3 %); sigma por Szyszkowski (queda forte
    ja com poucos % de metanol). A dependencia de G12 com T e ignorada."""
    x = (w / M_M) / (w / M_M + (1 - w) / M_W)
    mu_m = 3.45e-3 * math.exp(1509 / (T + 273.15))
    z = 1 - 2 * x
    mu = math.exp((1 - x) * math.log(mu_w) + x * math.log(mu_m) + x * (1 - x) * (2.586 + 2.099 * z + 1.447 * z * z))
    return mu, max(sig_w - 0.0189 * math.log(1 + x / 0.04), 0.0221)


def _medium(i):
    """BMGY (glicerol) / BMMY (metanol) + solutos do meio (tampao fosfato, YNB, peptona, extrato)."""
    T, wg, wm, s = i["T_C"], i["glycerol_wt"] / 100, i["methanol_wt"] / 100, i["salts_gL"]
    if not (0 <= T <= 95 and 0 <= wg and 0 <= wm and wg + wm < 0.9 and s >= 0):
        raise ValueError("T_C em [0, 95], fracoes de glicerol/metanol em [0, 90) % e sais >= 0")
    rho_w, mu_w, sig_w = water(T)
    mu_g = _mu_glycerol_mix(T, wg, mu_w) if wg else mu_w
    mu_m, sig = _methanol_mix(T, wm, mu_w, sig_w) if wm else (mu_w, sig_w)
    mu = mu_w * (mu_g / mu_w) * (mu_m / mu_w)                               # efeitos multiplicativos
    sig = sig * (1 - wg) + 0.0634 * wg                                     # glicerol: mistura linear
    rho = 1 / ((1 - wg - wm) / rho_w + wg / (1273.3 - 0.612 * T) + wm / (809.9 - 0.93 * T))
    rho, mu = rho + 0.65 * s, mu * (1 + 8e-4 * s)                          # sais: +0.65 kg/m3 e +0.08 % mu por g/L
    sig = max(sig - 8e-5 * s, 0.0221)                                      # solutos tensoativos: -0.08 mN/m por g/L
    return rho, mu, sig


def _out(rho, mu, sigma, i, txt):
    sigma = i["sigma_mNm"] * 1e-3 if i["sigma_mNm"] > 0 else sigma
    return dict(rho=rho, mu_cP=mu, nu=mu * 1e-3 / rho, sigma=sigma,
                summary=f"{txt}: rho={rho:.1f} kg/m3, mu={mu:.3f} cP, nu={mu * 1e-3 / rho:.3e} m2/s, sigma={sigma * 1e3:.1f} mN/m")


def water_iapws(i):
    return _out(*water(i["T_C"]), i, f"Agua pura {i['T_C']:g} C")


def bmgy_bmmy_medium(i):
    return _out(*_medium(i), i, f"Meio BMGY/BMMY {i['T_C']:g} C, gly {i['glycerol_wt']:g}%, MeOH {i['methanol_wt']:g}%")


def high_cell_broth(i):
    """Meio base + celulas: Krieger-Dougherty (Einstein-Roscoe: [eta]=2.5, phi_max=0.64), Newtoniano equivalente."""
    rho, mu, sig = _medium(i)
    phi = i["biomass_gL"] * V_CELL
    if not 0 <= phi < PHI_MAX:
        raise ValueError(f"biomassa {i['biomass_gL']:g} g/L => phi={phi:.2f} fora de [0, {PHI_MAX})")
    mu_r = (1 - phi / PHI_MAX) ** (-2.5 * PHI_MAX)
    return _out((1 - phi) * rho + phi * RHO_CELL, mu * mu_r, sig, i,
                f"Caldo {i['biomass_gL']:g} g/L (phi={phi:.2f}, mu_rel={mu_r:.2f}) {i['T_C']:g} C")


def manual(i):
    return _out(i["rho_manual"], i["mu_cP_manual"], 0.072, i, "Manual")


MODELS = dict(water_iapws=water_iapws, bmgy_bmmy_medium=bmgy_bmmy_medium, high_cell_broth=high_cell_broth, manual=manual)
_MEDIUM_KEYS = ["T_C", "glycerol_wt", "methanol_wt", "salts_gL", "sigma_mNm"]
FIELDS = dict(water_iapws=["T_C", "sigma_mNm"], bmgy_bmmy_medium=_MEDIUM_KEYS,       # entradas relevantes por modelo (UI)
              high_cell_broth=_MEDIUM_KEYS + ["biomass_gL"], manual=["rho_manual", "mu_cP_manual", "sigma_mNm"])
UI = dict(T_C=("Temperatura [°C]", 0.0, 60.0, 0.5), glycerol_wt=("Glicerol [% m/m]", 0.0, 40.0, 0.1),
          methanol_wt=("Metanol [% m/m]", 0.0, 60.0, 0.1), salts_gL=("Sais/solutos do meio [g/L]", 0.0, 100.0, 1.0),
          biomass_gL=("Biomassa seca [g/L]", 0.0, 120.0, 5.0), sigma_mNm=("σ manual [mN/m] (0 = auto)", 0.0, 80.0, 0.5),
          rho_manual=("ρ [kg/m³]", 500.0, 1500.0, 1.0), mu_cP_manual=("μ [cP]", 0.1, 500.0, 0.05))


def compute(model, params):
    """Roda MODELS[model] com INPUTS preenchidos por 'params' (aceita o dict de parametros inteiro)."""
    return MODELS[model]({k: params.get(k, v) for k, v in INPUTS.items()})


# ---- presets de cultivo (Komagataella phaffii): so dados, aplicados pela UI sobre os parametros ---------
PRESETS = {
    "1 · Batch BMGY (30 °C, 4 % glicerol, 1,8 L)": dict(
        operation_mode="batch", thermo_model="bmgy_bmmy_medium", T_C=30.0, glycerol_wt=4.0, methanol_wt=0.0,
        salts_gL=40.0, biomass_gL=0.0, V0_L=1.8),
    "2 · Fed-Batch BMMY, início da indução (28 °C, 0,5 % MeOH, 40 g/L, 1,2 L)": dict(
        operation_mode="fed_batch", thermo_model="high_cell_broth", T_C=28.0, glycerol_wt=0.0, methanol_wt=0.5,
        salts_gL=40.0, biomass_gL=40.0, V0_L=1.2, Vf_L=1.9, methanol_wt_f=1.0, biomass_gL_f=100.0),
    "3 · Fed-Batch BMMY alta densidade (28 °C, 1,0 % MeOH, 100 g/L, 1,9 L)": dict(
        operation_mode="fed_batch", thermo_model="high_cell_broth", T_C=28.0, glycerol_wt=0.0, methanol_wt=1.0,
        salts_gL=40.0, biomass_gL=100.0, V0_L=1.9, Vf_L=1.9, methanol_wt_f=1.0, biomass_gL_f=100.0),
}
