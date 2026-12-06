"""Camada de bioprocesso: organismos, sistemas de expressao, meios e consumo especifico de O2.

Separa identidade biologica (organismo + sistema de expressao) do meio (modelo de propriedades em thermo.py) e do estado
operacional. Todos os parametros cineticos abaixo sao ORDENS DE GRANDEZA ASSUMIDAS para dar um ponto de partida e DEVEM ser
substituidos por dados do cultivo (modalidade 'experimental'): origem marcada em cada entrada.
"""
import math

ORGANISMS = {
    "k_phaffii": dict(name="Komagataella phaffii (Pichia)", T_range=(25, 30), pH_range=(5.0, 6.5), media=["bmgy_bmmy_medium", "high_cell_broth"],
                      qO2={"glycerol": 4.0, "methanol": 3.0, "default": 3.0}, qO2_unit="mmol O2/(g·h)", origin="assumido",
                      note="ordem de grandeza; varia com µ, indução e estado fisiológico"),
    "e_coli": dict(name="Escherichia coli", T_range=(30, 37), pH_range=(6.5, 7.5), media=["manual", "bmgy_bmmy_medium"],
                   qO2={"glucose": 12.0, "glycerol": 8.0, "default": 10.0}, qO2_unit="mmol O2/(g·h)", origin="assumido",
                   note="ordem de grandeza; varia fortemente com µ e acetato"),
}
SYSTEMS = {
    "aox1_methanol": dict(name="AOX1 / metanol", organism="k_phaffii", inducer="methanol", note="indução por metanol; co-alimentação com glicerol possível"),
    "t7_iptg": dict(name="T7 / IPTG", organism="e_coli", inducer="IPTG", note="indução por IPTG (não altera propriedades físicas relevantes)"),
    "t7_lactose": dict(name="T7 / lactose", organism="e_coli", inducer="lactose", note="auto-indução; lactose entra como substrato"),
}
SUBSTRATES = ("glycerol", "methanol", "glucose", "lactose")


def qO2(organism="k_phaffii", substrate="default", mode="constant", value=3.0, X=None, mu=None, DO_pct=None, K_DO=0.02):
    """Consumo especifico de O2 [mmol/(g·h)].
    mode: 'constant' (informado), 'organism' (tabela assumida do registro), 'experimental' (= value, ajustado a dados).
    Limitacao de O2 (Monod em DO): q = q_max · DO/(K_DO + DO) quando DO_pct e dado (K_DO em fracao da saturacao)."""
    if mode in ("constant", "experimental"):
        q = float(value)
    elif mode == "organism":
        tab = ORGANISMS[organism]["qO2"]
        q = tab.get(substrate, tab["default"])
    else:
        raise ValueError(f"modo de qO2 desconhecido: {mode}")
    if q <= 0 or not math.isfinite(q):
        raise ValueError("qO2 deve ser positivo e finito")
    if DO_pct is not None:
        f = DO_pct / 100.0
        q *= f / (K_DO + f)
    return q


def o2_saturation_mmolL(T_C, P_bar=1.013, y_O2=0.2095, salts_gL=0.0):
    """C* [mmol/L]: ar a 1 atm em agua (Benson & Krause 1984) x pressao total x fracao de O2 no gas. Henry linear.
    Sais/organicos NAO sao corrigidos (sem dado de Setschenow do meio): reportado em 'caveats'."""
    T = T_C + 273.15                                          # Benson & Krause (1984), ar umido a 1 atm [mg/L]; reproduz as tabelas padrao (7,56 mg/L a 30 C)
    c_air = math.exp(-139.34411 + 1.575701e5 / T - 6.642308e7 / T ** 2 + 1.243800e10 / T ** 3 - 8.621949e11 / T ** 4)
    cstar = c_air / 32.0 * (P_bar / 1.01325) * (y_O2 / 0.2095)
    return cstar


def registry():
    return dict(organisms=ORGANISMS, systems=SYSTEMS, substrates=list(SUBSTRATES))
