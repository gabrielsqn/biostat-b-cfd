"""Origem de cada indicador. Toda grandeza exibida carrega uma destas categorias:

    cfd          campo resolvido pelo solver (U, p, k, epsilon, alpha) -- epsilon e nut vem do modelo de turbulencia (RANS)
    derivado     calculado a partir dos campos CFD (integral, media ponderada, percentil)
    correlacao   estimativa empirica externa (precisa de faixa de validade)
    analitico    equacao fundamental (definicao ou balanco)
"""
ORIGINS = {"modelo": "Modelo termodinâmico", "cfd": "CFD direto", "derivado": "Derivado do CFD", "correlacao": "Correlação empírica", "analitico": "Analítico"}

# chave de results.json -> (rotulo, unidade, origem, metodo)
KPI = {
    "Np": ("Número de potência (total)", "–", "derivado", "Np = P/(ρ N³ Di⁵) com P = |Mz|·ω; torque = pressão + cisalhamento viscoso integrados nas superfícies 'impellers'"),
    "P": ("Potência nos impelidores", "W", "derivado", "P = |Mz|·ω, Mz integrado na superfície dos impelidores (inclui eixo); é potência no fluido, não mecânica do motor"),
    "P_V": ("P/V", "W/m³", "derivado", "P dividido pelo volume de líquido da malha (V_mesh)"),
    "P_m": ("P/(ρV)", "W/kg", "derivado", "P/(ρ V_mesh)"),
    "Mz": ("Torque total", "N·m", "derivado", "Pressão + viscoso; sinal = sentido de rotação"),
    "U_max": ("|U| máximo (célula)", "m/s", "cfd", "Máximo global do campo absoluto no instante final (MRF: instantâneo congelado, não transiente)"),
    "U_p99": ("|U| percentil 99", "m/s", "derivado", "Percentil 99 sobre as células (não ponderado por volume)"),
    "U_mean": ("|U| médio volumétrico", "m/s", "derivado", "Média ponderada pelo volume"),
    "eps_avg": ("ε médio volumétrico", "m²/s³", "cfd", "ε do modelo k-ε (RANS); média ponderada pelo volume"),
    "eps_p90": ("ε percentil 90 (zona de descarga)", "m²/s³", "derivado", "Percentil 90 de ε ponderado por volume"),
    "theta95": ("Tempo de mistura θ95 (correlação)", "s", "correlacao", "Grenville & Nienow (2004), regime turbulento, H≈Dt"),
    "theta95_tracer": ("Tempo de mistura θ95 (traçador CFD)", "s", "derivado", "Traçador passivo em campo congelado: último instante com |C−C̄|/C̄ > 5 % em qualquer célula"),
    "theta95_vol": ("Tempo de mistura θ95 (95 % do volume)", "s", "derivado", "Traçador: 95 % do volume dentro de ±5 % da média (menos rigoroso que o critério global)"),
    "gamma_dot": ("γ̇ = √(ε̄/ν)", "1/s", "derivado", "Escala de taxa de deformação da turbulência; não é o cisalhamento local"),
    "eta_K_um": ("Escala de Kolmogorov (ε̄)", "µm", "derivado", "η = (ν³/ε̄)^¼; escala física, não critério de malha RANS"),
    "d32_discharge_mm": ("d32 de bolhas (descarga)", "mm", "correlacao", "Hinze (1955): d32 = 0,6·0,725 (σ/ρ)^0,6 ε^-0,4 com ε do p90 do CFD; sem aeração resolvida"),
    "d32_mean_mm": ("d32 de bolhas (médio)", "mm", "correlacao", "Hinze com ε local, ponderado por volume"),
    "kLa_h": ("kLa", "1/h", "correlacao", "Van't Riet (1979) com P/V e v_s; no modo bifásico substituído por Higbie local"),
    "kLa_higbie_h": ("kLa (Higbie, local)", "1/h", "derivado", "kL = 2√(D/π)(ε/ν)^¼, a = 6α_g/d32, integrado no volume; d32 constante"),
    "alpha_g_pct": ("Retenção gasosa global", "%", "cfd", "⟨α_g⟩ ponderado por volume (Euler-Euler)"),
    "t_micromix_ms": ("Micromistura no ponto de alimentação", "ms", "derivado", "t = 17,3 √(ν/ε) com ε local amostrado no ponto de alimentação"),
    "Ur_abs_mean": ("|U| radial médio", "m/s", "derivado", "Média volumétrica de |U_r| (componente cilíndrica)"),
    "Ut_abs_mean": ("|U| tangencial médio", "m/s", "derivado", "Média volumétrica de |U_θ|"),
    "Uz_abs_mean": ("|U| axial médio", "m/s", "derivado", "Média volumétrica de |U_z|"),
    "frac_U_lt_5pct_vtip": ("Volume com |U| < 5 % v_tip", "%", "derivado", "Fração do volume em baixa circulação (limiar arbitrário, comparar entre condições)"),
    "frac_U_lt_10pct_vtip": ("Volume com |U| < 10 % v_tip", "%", "derivado", "Fração do volume em baixa circulação"),
    "gamma_p50": ("γ̇ = √(ε/ν), mediana", "1/s", "derivado", "Percentil 50 ponderado por volume"),
    "gamma_p90": ("γ̇ = √(ε/ν), P90", "1/s", "derivado", "Percentil 90 ponderado por volume"),
    "gamma_p99": ("γ̇ = √(ε/ν), P99", "1/s", "derivado", "Percentil 99 ponderado por volume (exposição às zonas de alta dissipação)"),
    "eta_K_p99_um": ("Escala de Kolmogorov (ε P99)", "µm", "derivado", "η com ε no P99: menor escala sentida em ~1 % do volume"),
    "frac_vol_eps_gt_10x_mean": ("Volume com ε > 10·ε̄", "%", "derivado", "Fração do volume na zona de alta dissipação"),
    "eps_feed": ("ε no ponto de alimentação", "m²/s³", "cfd", "ε do k-ε amostrado em 8 azimutes"),
    "feed_duration_h": ("Duração da alimentação", "h", "analitico", "(Vf − V0)/F"),
    "kLa_vantriet_h": ("kLa de Van't Riet (referência)", "1/h", "correlacao", "Correlação com P/V do CFD, para comparação com Higbie"),
    "alpha_g_max_pct": ("α_g máximo (célula)", "%", "cfd", "Máximo local; dominado pelas células do aspersor"),
    "Nq": ("Número de bombeamento (CFD)", "–", "derivado", "Fluxo radial através de cilindro r = 1,05·Di/2 em torno do impelidor"),
}


def tag(key):
    return KPI.get(key, (key, "", "derivado", ""))[2]
