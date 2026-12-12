# Auditoria de metodologia de construção do simulador CFD (Biostat B 2 L)

Escopo: a *sequência de construção* (geometria → domínio → zona MRF → malha → camada limite/y+ → turbulência → CC/CI → esquemas e relaxação → convergência → pós-processamento/KPIs → independência de malha), se cada passo decorre do anterior e tem critério objetivo de verificação. Não se comparam resultados com valores de referência (Np etc.) e nada foi executado (sem OpenFOAM). Somente leitura do repositório; este é o único arquivo criado.

## 0. O que foi (e o que não foi) lido

| fonte | lido | observação |
|---|---|---|
| PDF 1 (artigo, hidrociclone, ANSYS CFX, 20 p.) | p. 1–20 integralmente | metodologia = p. 6–12; resultados p. 12–16 |
| PDF 2 (dissertação, autoclave LDPE, ANSYS Fluent, 142 p.) | p. 9–14 (listas), p. 44–79 integralmente (modelagem, MRF, turbulência, geometria, malha, GCI, condições, pós-processamento, início dos resultados) | p. 1–8, 15–43 e 80–142 **não foram lidas página a página**; para elas só houve busca por palavras-chave no texto extraído (y+, resíduo, relaxação, iteração, esquema, MRF, malha, GCI), sem outras ocorrências relevantes |
| Repositório | `build_mesh.py`, `config.py`, `runner.py`, `checks.py`, `validation.py`, `post_process.py` (l. 1–260 completo, resto só `kpis`/torque), `system/*`, `constant/*`, `0/*`, `readme`, `params.json`; artefatos já gravados (`log.checkMesh`, `log.snappyHexMesh`, `log.solver`, `log.simpleFoam`, `mesh_meta.json`, `results.json`) | `twophase.py`, `mixing.py`, `analytic.py`, `thermo.py`, `store.py`, `server.py`, UI e testes só por busca pontual (grep) |

Números marcados "(estimativa do auditor)" são contas à mão a partir de `params.json`, não saídas do simulador.

---

## 1. Checklist extraído dos PDFs (ordem de decisão, critério dos autores, página)

Legenda: **G** = transferível a impelidor/tanque agitado; **E** = específico da geometria/processo deles. "Critério" é o que os autores *efetivamente* mostram; "não declarado" significa que não há no texto lido.

### 1.1 PDF 1 (artigo, hidrociclone)

| # | decisão | critério de verificação usado | pág. | G/E |
|---|---|---|---|---|
| A1 | Definir o problema físico e o regime (turbulento, incompressível, isotérmico, permanente) | declarado como premissa | 6, 8 | G |
| A2 | Geometria ancorada em equipamento experimental de referência (Marins, 2007); simplificações explícitas (2 entradas tangenciais retangulares no lugar das câmaras convergentes) | justificativa por precedente (Barbosa 2011, Raposo 2008); sem teste do efeito da simplificação | 6–7 | G (princípio), E (simplificação) |
| A3 | Lista de hipóteses do modelo (não-deslizamento, gravidade, rugosidade 0,045 mm, sem quebra/coalescência, Cd = 0,44, sem transferência de massa) | lista explícita | 8 | G |
| A4 | Malha hexaédrica estruturada (283 mil elementos) | **não declarado**: sem estudo de malha, sem y+ | 7 | E |
| A5 | Escolha do modelo de turbulência (RNG k-ε) e suas constantes | constantes tabeladas; **sem justificativa da escolha** frente a alternativas | 9–10 | G (tabelar constantes), E (RNG) |
| A6 | Condições de contorno em tabela única (velocidade de entrada, 1 atm nas saídas, rugosidade, não-deslizamento) | tabela | 11 | G |
| A7 | Definir *antes dos resultados* as fórmulas dos KPIs (G', Rf, G) | equações 14–16 | 11–12 | G |
| A8 | Propriedades e condições operacionais em tabela, com valores usados | tabelas 2 e 3 | 12 | G |
| A9 | Resultados: campos + KPI; comparação só qualitativa com a literatura (Grady 2003) | nenhum critério numérico de convergência, independência de malha ou validação quantitativa | 12–16 | — |

Conclusão sobre o PDF 1: fornece **ordem lógica de apresentação** (problema → hipóteses → modelo → CC → KPI → propriedades → resultados), mas é **omisso** em malha, y+, resíduos, relaxação, esquemas. Não serve como fonte de critérios de verificação.

### 1.2 PDF 2 (dissertação, reator autoclave agitado, Fluent)

| # | decisão | critério de verificação usado | pág. | G/E |
|---|---|---|---|---|
| B1 | Objetivos incluem explicitamente "metodologia de soluções numéricas estáveis e convergentes" e "virtualização e discretização do domínio" (texto extraído, cap. 1) | declarado como objetivo; os critérios de estabilidade/convergência **não aparecem** nas páginas lidas nem na busca | 19–20 (texto extraído; página aproximada) | G |
| B2 | Equações governantes e CC genéricas: não-deslizamento em paredes e impelidores; entrada por vazão de alimentação; saída por pressão de operação | descrição; coerência com condições da Tab. 3.4 | 45 | G |
| B3 | Escolha de MRF por equilíbrio custo × parâmetros disponíveis × predição de turbulência; volume dividido em zonas rotativas em torno dos impelidores e zona estacionária; transformação de velocidades (eq. 3.5–3.8) | justificativa qualitativa; **regra de dimensionamento da zona (raio/altura) não declarada** | 46–49, Fig. 3.1 | G |
| B4 | Modelo k-ε padrão, escolhido "pela maior frequência de uso em trabalhos semelhantes"; constantes em quadro (Cε1 1,44; Cε2 1,92; Cμ 0,09; σk 1,0; σε 1,3; Prt 0,9) | precedente na literatura; constantes tabeladas | 50–51 | G |
| B5 | Domínio: variáveis de projeto vindas de literatura (Quadro 3.2), esquema dimensionado (Fig. 3.2) | origem citada | 58–59 | E (valores), G (tabelar) |
| B6 | Malha poly-hexcore, ~1,8 milhão de elementos, variando com a complexidade do projeto | contagem; sem detalhe de refino local ou y+ | 60 | G |
| B7 | **Independência de malha por GCI** (Roache/Celik): 3 malhas, razão de refino r, ordem aparente p, GCI(fina) = 1,25·e_a/(r^p − 1), extrapolação de Richardson (eq. 3.59–3.71); aplicado a cada configuração de reator, variável = velocidade média na saída | Quadro 3.3: 385 175 / 881 455 / 1 892 572 elementos, r = 1,32 e 1,29, p = 11,26, GCI = 0,0587 % | 60–63 | G (método); a variável escolhida é E |
| B8 | Condições de operação, propriedades e constantes com **fonte citada para cada valor** | referência por linha | 64–66 | G (rastreabilidade) |
| B9 | Software/infra declarados (Fluent 23.2, cluster) | declarado | 66 | G |
| B10 | Pós-processamento definido: mapas de contorno, médias por plano ao longo do reator (script), mudanças de projeto aplicadas depois | descrição | 67 | G |
| B11 | Estudos paramétricos mantendo constantes os demais parâmetros | declarado | 70 | G |

Observações do auditor sobre o PDF 2 (julgamento próprio, não dos autores): (i) a ordem aparente p = 11,26 é incomum (> 6) e normalmente exige cautela; (ii) a velocidade média na saída é pouco sensível à malha por construção (fixada por conservação de massa); (iii) não aparecem y+, resíduos, relaxação, esquemas, passo de pseudo-tempo, nem justificativa do tamanho da zona MRF.

### 1.3 Itens canônicos que os PDFs *não* trazem (acrescentados pelo auditor, prática geral de CFD/MRF, não extraídos dos PDFs)

C1. Interface MRF posicionada onde os gradientes são baixos (afastada da ponta da pá e do jato) e coerente com refino/chicanas, com teste de sensibilidade ao raio. C2. Altura da primeira célula derivada de y+ alvo calculado a partir de RPM/ν (e verificação *a posteriori* do y+ obtido). C3. Critério de convergência com resíduos **e** monitores de KPI (torque/Np, ε̄) estáveis em janela. C4. Critérios de qualidade de malha como bloqueio. C5. Verificação de esquemas (1ª × 2ª ordem em k/ε) em ao menos uma grandeza-alvo. O GCI (B7) é a única referência do PDF 2 que o próprio texto cita (Celik et al., 2008, p. 61).

---

## 2. Cadeia real de decisões do simulador (como está no código)

Fluxo: `config.validate` → `build_mesh.build` → `runner._solve` → `post_process.kpis` → `checks.*`.

1. **Entradas** (`config.py:19-63`, `params.json`): Dt = 0,130 m, HL = 0,150 m, Di = 0,053 m, C1 = 0,045, C2 = 0,105, RPM = 800, fluido `manual` (ρ = 995,6; μ = 0,89 cP), `cells_Dt = 32`, `endTime = 1000`. Dimensões internas (pá, disco, eixo, chicana) são valores **absolutos em mm** (`config.py:38-45`), marcadas "assumida" (`config.py:73-78`).
2. **Validação geométrica** (`config.py:167-199`, `validation.py:214-274`): Di ∈ [0,25; 0,5]·Dt; zona MRF "±0,3·Di" dentro do líquido; C2 − C1 ≥ 0,8·Di.
3. **Domínio/background** (`build_mesh.py:103,199-209`, `blockMeshDict`): caixa cúbica com h0 = Dt/cells_Dt (4,06 mm); topo em HL (`slip`).
4. **Superfícies STL** (`build_mesh.py:139-166`): parede, 4 chicanas (largura Dt/10 por defeito), impelidores + eixo, **`mrfZone` = cilindro r = 0,6·Di, de C1 − 0,3·Di a C2 + 0,3·Di** (`:109`, `:163`).
5. **Refino** (`build_mesh.py:212-225`): parede nível 1, chicanas nível 2, impelidores nível 3, MRF nível 1; regiões `core` (r = 0,58·Di, ±0,15·Di, nível 2) e `jet` (r = min(1,06·Di; 0,92·R), ±0,265·Di, nível 1) por impelidor (`:208,:222`).
6. **snappyHexMesh**: castellated + snap + **2 camadas** só em parede e chicanas (`snappyHexMeshDict:62-82`; relativeSizes, expansão 1,2, finalLayer 0,9); comentário "y+ alvo 30-100" (`:61`) sem cálculo nem medição.
7. **Qualidade** (`build_mesh.py:295-308`): `checkMesh` com `check=False`; extrai não-ortogonalidade máxima e nº de faces com tetraedros ruins; `meshOK = nonOrtho < 70 and nbad <= 25`; só `nbad > 50` aborta.
8. **Propriedades/CI** (`build_mesh.py:237-252`): ω = 2πN; ν = μ/ρ; k0 = 0,01·v_tip²; ε0 = 0,09·k0²/(280·ν) (nut0 ≈ 280ν) escritos por regex nos dicionários. Conferi: com `params.json` os valores em `MRFProperties`/`0/U` (ω = 83,775804), `transportProperties` (ν = 8,939333e-7), `0/k` (0,0492866), `0/epsilon` (0,873448) são consistentes (estimativa do auditor).
9. **Turbulência/paredes**: `realizableKE` (`constant/turbulenceProperties`); `nutkWallFunction`, `kqRWallFunction`, `epsilonWallFunction` em wall/baffles/impellers; impelidores com `rotatingWallVelocity` (`0/U:26-33`).
10. **Esquemas** (`fvSchemes`): estacionário; U `bounded Gauss linearUpwind limitedGrad`; k e ε `bounded Gauss upwind`; laplaciano/snGrad `limited corrected 0.5`.
11. **Solução** (`fvSolution`): SIMPLE, `momentumPredictor no`, `consistent no`, p 0,3 e U/k/ε 0,7; `residualControl` p 1e-4, U 1e-5, k/ε 1e-4; GAMG em p; `endTime` 1000 (`controlDict:24`).
12. **Convergência pós-fato** (`checks.py:367-388`): alvo de resíduo inicial final < 1e-3 e ≥ 500 iterações; resultado só vira rótulo.
13. **KPIs** (`post_process.py:72-225`): torque por pressão + cisalhamento reconstruído em Python sobre o patch `impellers` (inclui o eixo), P = |Mz|·ω, Np, P/V, ε̄, Nq, estatísticas.
14. **Verificação de malha** (`checks.py:395-443`): comparação entre execuções **já existentes** no banco com `cells_Dt` diferentes; GCI se ≥ 3; senão "na".

---

## 3. Tabela de conformidade por item

Status: **OK** = presente e justificado; **ARB** = presente mas arbitrário (número mágico sem derivação/teste); **AUS** = ausente; **ORD** = fora de ordem / dependência não derivada.

| # | item (checklist) | status | evidência (arquivo:linha) |
|---|---|---|---|
| 1 | Hipóteses/regime declarados (A1, A3) | OK | `build_mesh.py:1-6`, `readme` "Limitações conhecidas"; permanente, MRF, newtoniano, superfície plana |
| 2 | Geometria ancorada em equipamento, com procedência | OK | `config.py:71-78` (informada/estimada/assumida), `GEOM_STATUS` |
| 3 | Dimensões internas derivadas de Di/Dt | **ORD** | `config.py:38-45` guardam mm absolutos ("Di/4", "0.22 Di"...) em vez de derivar; `build_mesh.py:318` permite `--set Di=…` e a pá/disco/eixo não acompanham; validação só checa disco ≤ Di e eixo < Di (`validation.py:257-260`) |
| 4 | Domínio (caixa, topo, h0) | ARB | `build_mesh.py:103,201-209`: folga "2 células", `zt = HL + 2·h0`; sem critério; superfície livre `slip` (`0/U:34`) é hipótese não discutida |
| 5 | **Zona MRF (rz = 0,6·Di, hz = 0,3·Di)** | **ARB** | `build_mesh.py:109`; ver §4.1 |
| 6 | Consistência MRF × baffles × geometria | OK parcial | folga ao anel de chicanas: r_chicana_interna = 52 mm vs rz = 31,8 mm (estimativa do auditor) — não há checagem automática; `validation` só testa "MRF dentro do líquido" (`validation.py:226-229`, `config.py:173`) |
| 7 | MRF × refino (core/jet) | **ARB** | `build_mesh.py:208,222`: 0,58·Di, 1,06·Di, 0,15·Di, 0,265·Di independentes de rz/hz; ver §4.1 |
| 8 | Refino por escala (Kolmogorov/escala da pá) | ARB | `snappyHexMeshDict:18` e `build_mesh.py:212-216`: níveis 1/2/3 fixos; sem critério "células por espessura/altura de pá"; η_K calculado só como KPI (`post_process.py:119`) |
| 9 | Camadas/y+: derivação do 1º elemento | **AUS** | `snappyHexMeshDict:61-68`; sem cálculo de uτ; sem y+ medido (nenhuma ocorrência de yPlus em `*.py`, `system/`, `controlDict`) |
| 10 | Tratamento de parede coerente com y+ obtido | **AUS/ORD** | wall functions padrão sem verificação; malha reutilizada entre RPM (`runner.py:38-42,100-109`, `GEOM_KEYS` exclui RPM/fluido) |
| 11 | Escolha do modelo de turbulência | ARB | `realizableKE` sem justificativa no repo; (PDF 2 também justifica só por precedente, p. 50) |
| 12 | CI de k, ε, U | ARB | `build_mesh.py:240-241` ("partida amortecida"); sem teste de insensibilidade à inicialização |
| 13 | CC coerentes com o modelo | OK parcial | `0/*`: paredes com funções de parede, `rotatingWallVelocity` no eixo/pás (coerente: acima da zona MRF o eixo é real), `p` zeroGradient + `pRefCell` (sistema fechado); `top slip` sem discussão |
| 14 | Esquemas numéricos | ARB | `fvSchemes:32-35`: ε/k em 1ª ordem; sem teste; `limited corrected 0.5` |
| 15 | Relaxação | ARB (mas com histórico) | `fvSolution:61-65`; mudança motivada por divergência documentada em `readme:116-123`; comentário `fvSolution:60` ("SIMPLEC... 0.8") contradiz os valores |
| 16 | Critério de convergência — resíduos | **ARB/ineficaz** | `residualControl` U 1e-5 nunca é avaliado: `momentumPredictor no` ⇒ 0 ocorrências de "Solving for Ux" em `log.solver`; p fica em ~1,3e-2 após 1000 it (`results.json`); três limiares distintos: 1e-4/1e-5 (`fvSolution:52-57`), 1e-3 (`checks.py:384`), `endTime` fixo (`config.py:27`) |
| 17 | Critério de convergência — monitores de KPI (Np, torque, ε̄) | **AUS** | `controlDict:18-19,27` sem functionObjects e `writeInterval = endTime` ⇒ só o último tempo; Np estável é verificado à mão (`readme:108`) |
| 18 | Gate de qualidade de malha (checkMesh) | **ARB (aviso)** | `build_mesh.py:295,304-308`; `meshOK` nunca é consumido (único uso é a atribuição, linha 304) |
| 19 | Independência de malha como etapa automática | **AUS** | `checks.py:419` ("na" se < 2 malhas); `runner.py` não varre `cells_Dt`; `rpm_sweep` varre RPM, não malha |
| 20 | Critério de independência (tolerâncias, GCI) | ARB | `checks.py:391-392` (5/10/15 %), `:430` r geométrico sem exigir r constante; UI limita `cells_Dt` a 16–48 (`web/app.js:358`) |
| 21 | Definição a priori dos KPIs (A7) | OK parcial | docstring `post_process.py:1-10`; mas Np inclui torque do eixo (`:95`, patch único) e torque é reconstruído (`:80-91`), sem segunda via independente além de `eps_over_PVrho` (`checks.py:342-347`) |
| 22 | Unidades e consistência params.json → dicionários | OK | `config.py:159-164` (cP→Pa·s, mm→m), `build_mesh.py:242-246`; conferido numericamente; pendências baixas em §5 |
| 23 | Rastreabilidade (versão OpenFOAM, hash, commit) | OK | `store.py`, `provenance.py` (leitura parcial) |
| 24 | Superfície (surrogate) usa só execuções válidas | AUS (grep) | `surrogate.py` não filtra por convergência/malha (busca por "converg"/"quality" sem ocorrência) |

---

## 4. Verificações pedidas em especial

### 4.1 Zona MRF (rz = 0,6·Di, hz = 0,3·Di)

Fatos (estimativas do auditor com Di = 53 mm, Rushton de pá 13,25 × 10,6 mm):
- rz = 31,8 mm = **1,2·R_pá**: a interface radial fica ~5,3 mm (0,1·Di) além da ponta da pá. É a faixa mais próxima do que se usa em MRF, e o jato radial de um Rushton **atravessa essa superfície** (região de alto gradiente), que é onde o MRF perde fidelidade.
- hz = 0,3·Di = 15,9 mm: a interface axial fica a 10,6 mm (0,2·Di) acima/abaixo da pá; a banda de refino `jet` vai até ±0,265·Di, sobrando ~0,035·Di (≈1,9 mm, 1 célula de nível 1) entre a banda refinada e a interface.
- `coreR = 0,58·Di` (30,7 mm) termina **1,1 mm antes** da interface (rz = 31,8 mm): a mudança de nível de refino 2→1 praticamente coincide com a interface MRF, onde se aplica a transformação de referencial. Não há relação derivada entre `rz` e `coreR` (`build_mesh.py:208` vs `:109`).
- Duas zonas fundidas numa só (`build_mesh.py:163`): coerente enquanto C2 − C1 ≥ 0,8·Di (`config.py:175`), mas a zona inclui o fluido e o eixo entre turbinas; não há justificativa nem teste do efeito disso.
- `0,3·Di` está **duplicado** como constante em `config.py:173,186` e `validation.py:226-228`, sem ser lido de `build_mesh.dims()`; mudar `hz` em um lugar não atualiza a validação.
- Sensibilidade ao raio/altura da zona: **nenhuma** (nem no código nem no readme). O PDF 2 também não dá regra (p. 46–49), portanto não há amparo nos PDFs; o amparo viria de literatura de MRF (item C1).
- Coerência com chicanas: não há interseção (chicana a partir de r = 52 mm), mas essa folga não é verificada em código.

Veredito: **presente mas arbitrário**; consequência lógica: o Np (derivado de torque na pá) depende de uma interface não verificada.

### 4.2 Refino × escala (Kolmogorov / y+)

- Escalas (estimativa do auditor): Re ≈ 4,2·10⁴; com Np ≈ 5 por turbina, ε̄ ≈ 2,5 W/kg ⇒ η_K ≈ 23 µm (média) e da ordem de 10 µm na descarga. Células: 4,06 mm (fundo), 2,03 / 1,02 / 0,51 mm (níveis 1/2/3). A razão h/η é 20–400: **normal em RANS** (Kolmogorov não é critério de malha RANS). O critério adequado seria "N células por espessura/altura da pá" e independência de Np/ε; o código tem esse efeito implícito (pá de 2,12 mm em nível 3 de 0,51 mm ≈ 4 células, 10,6 mm ≈ 21 células) mas **não declarado nem verificado**.
- A base empírica da escolha dos níveis é o histórico em `readme:112`: pás em nível 2 → Np 7,6; nível 3 → Np 8,5 (≈ 12 % de diferença) e "~350k células com pás em nível 3 produziu tetraedros ruins que divergiram" (`readme:113-114`). Ou seja, a malha do caso base **foi escolhida por tentativa e erro**, não por critério.

### 4.3 Parede (wall functions × y+)

- Funções de parede ligadas (`0/nut:25`, `0/k:26`, `0/epsilon:26`), alvo "y+ 30-100" só em comentário (`snappyHexMeshDict:61`); **o y+ obtido nunca é medido** (sem `yPlus`, sem `wallShearStress`; `post_process.py` não calcula).
- Estimativa do auditor (grosseira, uτ ≈ 0,05·U com U ≈ 0,25·v_tip na parede; centro da 1ª célula ≈ 0,76 mm a partir de `finalLayerThickness 0,9`, `expansionRatio 1,2`, h = 2,03 mm): y+ ≈ 20 na parede do tanque, **abaixo do alvo 30–100 declarado**, e desconhecido nas pás (sem camadas, h = 0,51 mm). É ordem de grandeza, não medida; o ponto lógico é que não há cálculo que ligue camadas → y+ alvo.
- Dependência não derivada: y+ ∝ uτ ∝ RPM; mas `GEOM_KEYS` (`config.py:65-67`) exclui RPM e fluido, `mesh_ready` reutiliza a malha (`runner.py:38-42`) e `rpm_sweep` (`runner.py:24,100-109`: 400–1000 rpm) roda tudo na malha de 800 rpm. Também `thermo_model = high_cell_broth` muda ν sem remalhar. **Parâmetro que deveria ser derivado (altura da 1ª célula) depende de uma variável que o fluxo trata como "não exige remalhar" (`build_mesh.py:238`).**
- Pós-processamento do torque viscoso reconstrói τ_w como ρ(ν+ν_t,parede)·ΔU_t/dist (`post_process.py:87-91`) com `dist` = distância centro-célula/face: coerente com função de parede só dentro da faixa log; sem y+ não se sabe se vale.
- Confusão de variáveis no estudo de malha: como as camadas são relativas ao tamanho local (`relativeSizes true`), refinar `cells_Dt` muda y+ junto com h.

### 4.4 CC/CI coerentes com o modelo

- Coerentes: sistema fechado com `pRefCell`; `rotatingWallVelocity` em eixo/pás (`0/U:26-33`, correto no trecho do eixo fora da MRF); `noSlip` nas chicanas; `k0 = 0,01·v_tip²` (≈ 8 % de intensidade turbulenta equivalente, estimativa do auditor); ν_t0 ≈ 280 ν.
- Arbitrários: o fator 0,01 e o 280 ("partida amortecida", `build_mesh.py:240`) não são justificados; ε0 usa Cμ = 0,09 enquanto `realizableKE` calcula Cμ variável (só afeta a inicialização); `internalField U = 0` (`0/U:19`) com MRF girando; nenhum teste de que o estado estacionário independe da inicialização.
- `bounding k` aparece em 75 das 1000 iterações do log gravado (`log.solver`) e não é monitorado.
- Comentário obsoleto em `constant/transportProperties:23` ("rho entra via rhoInf do FO forces"): não existe FO `forces` (`controlDict:18-19`).

### 4.5 Relaxação e convergência

- Relaxação foi baixada **depois** de uma divergência (SIMPLEC 0,8 → SIMPLE 0,3/0,7, `readme:116-123`): decisão baseada em evidência, mas sem teste de sensibilidade nem critério de escolha (por que 0,3/0,7).
- `residualControl` não pode ser atingido como configurado: U não é resolvido (momentumPredictor no) e p estaciona em ~1,3e-2 (`results.json`, status `fail`; no log: p ≈ 8,8e-2 na it. 200, 2,6e-2 na 500, 1,3e-2 na 1000, ainda decrescendo ~7 % por 100 it.). O caso acaba por `endTime`, não por convergência.
- Não há monitor de Np/torque/ε̄ por iteração (`controlDict`); `writeInterval = endTime`; o único registro de estabilidade de Np é manual (`readme:108`, "oscila 8,45–8,64 entre 400 e 1000 iterações"). `runner.py:75` grava `iterations = endTime` mesmo que o solver pare antes.
- Os limiares divergem entre si (1e-4/1e-5 no dicionário; 1e-3 em `checks.py:384`; nenhum para KPI); o "fail" não bloqueia nada, e o `surrogate` aceita a execução assim mesmo.
- Há dois logs com contagens diferentes (`log.simpleFoam`: 2000 it.; `log.solver`: 1000 it.): `Allrun:10` escreve `log.simpleFoam`, enquanto `runner.py:50` e `checks.py:77` leem `log.solver` ⇒ via `Allrun` a convergência sai "indisponível" (`checks.py:88`).

### 4.6 Independência de malha

- **Não é etapa automática.** `checks.verification` só compara execuções que o usuário já tenha feito com `cells_Dt` distintos e devolve "na" caso contrário (`checks.py:419`). `runner.py` não tem rotina de 3 malhas.
- O próprio repositório registra dependência de malha acima do critério de 5 % (`checks.py:391`): Np 7,6 → 8,5 entre níveis 2 e 3 (`readme:112`); no benchmark documentado 3,88 → 4,46 entre 32 e 48 células/Dt (`readme:127-131`) com a recomendação "para Np use ≥ 48" (`readme:133`) — mas o **padrão continua `cells_Dt = 32`** (`config.py:29`, `params.json`) e a UI limita a 48 (`web/app.js:358`), ou seja, não há margem para a terceira malha de um GCI com r ≥ 1,3.
- O refino por `cells_Dt` não é sistemático: o nível das pás (3) e o tamanho dos triângulos do STL (`h0/2`) acompanham h0, mas núcleos/jatos, camadas e snap mudam de forma não controlada; r deve ser constante para a fórmula usada (`checks.py:397-407`), e o código usa r geométrico de dois passos (`:430`).
- Comparação com o PDF 2 (B7): lá há 3 malhas, r e p reportados, GCI(fina) e extrapolação; aqui a infra de cálculo existe (`checks.gci`) e é correta para r constante, mas falta o procedimento que a alimenta.

### 4.7 checkMesh: bloqueio ou aviso?

- Aviso. Evidência no log gravado (`log.checkMesh:99-123`): "Failed 3 mesh checks" — assimetria máx. 8,28 com 88 faces muito assimétricas, **10 faces com tetraedros ruins**, **28 563 células côncavas**; não-ortogonalidade máx. 66,4° (`mesh_meta.json`).
- Limiares inconsistentes entre si: snappy `maxNonOrtho 65` (`snappyHexMeshDict:86`) e relaxado 75 (`:89`); `meshOK` usa 70 e 25 tetraedros (`build_mesh.py:304`); aborta só com > 50 (`:305`); o comentário diz que "10 → roda bem; ~100 → diverge (observado)" (`:302`). Os valores são empíricos, sem critério.
- `meshOK` é gravado em `mesh_meta.json` mas **nenhum código o consome** (busca em `*.py` e `web/*.js`), e `run_case` continua com malha reprovada em checks do OpenFOAM.

### 4.8 Unidades e consistência params.json → dicionários

- Conferido: ω, ν, k0, ε0, `transportProperties`, `MRFProperties`, `0/U` coerentes com `params.json` (estimativa do auditor). Conversões explícitas (cP → Pa·s `config.py:162`; mm → m; raio = diâmetro·5e-4).
- Pendências: (i) valores gravados por regex (`config.set_line`) em seis arquivos, sem verificação cruzada pós-escrita (falha só se a chave não existe); (ii) `DEFAULTS` usam `water_iapws` (`config.py:24`) enquanto `params.json` usa `manual` — o readme descreve o padrão como ν = 8,0e-7 (`readme`, seção termodinâmica) e o caso validado como 0,89 cP; (iii) dimensões proporcionais guardadas como absolutas (item 3 da tabela).

---

## 5. Lacunas lógicas priorizadas

### ALTA

**H1. Convergência sem critério operante e sem monitores de KPI.**
Problema: U não tem resíduo (momentumPredictor no), p não chega a 1e-4 (≈ 1,3e-2 em 1000 it.), o caso termina por `endTime` fixo, nenhuma série de Np/torque/ε̄; "fail" não bloqueia nem exclui do surrogate.
Correção: (a) ligar `momentumPredictor yes` ou remover o critério de U e declarar quais campos governam; (b) habilitar um monitor de torque por iteração (functionObject `forces`/`solverInfo`, ou `postProcess` offline se o erro "sha1" persistir, ou gravar em tempos intermediários `writeInterval` menor para o Python calcular Np por janela); (c) critério composto: resíduos abaixo de X **e** variação de Np/ε̄ < Y % numa janela de N iterações; limites unificados em um único lugar (dicionário ↔ `checks.py`); (d) gravar o número real de iterações; (e) filtrar do `surrogate` e do `verification` execuções com convergência "fail".
Verificação objetiva: relatório automático com Np(it) e desvio relativo na janela final (< 1 %), resíduos finais por campo, e teste unitário que falha se `residualControl` referenciar campo que não é resolvido.

**H2. Independência de malha ausente como etapa; padrão contradiz a recomendação do próprio repositório.**
Problema: `cells_Dt = 32` por defeito, enquanto `readme:133` recomenda ≥ 48 para Np; dependência de 12–15 % registrada; GCI sem rotina que o alimente; UI limita a 48.
Correção: rotina `mesh_study(p)` em `runner.py` com 3 malhas de r constante (por exemplo, cells_Dt = 24/36/54 ou o equivalente definido pelas razões de volume), liberar `cells_Dt` além de 48 quando o estudo for pedido, gravar GCI e extrapolação de Np, ε̄, P/V, |U|; critério de aceitação fixo (por exemplo, GCI(fina) < 5 %, p ∈ [0,5; 4]) e **bloquear o rótulo "verificado"** sem ele; recalcular o refino das pás junto (nível de pá relativo a Di/pá, não só h0).
Verificação: tabela de 3 malhas com r, p, GCI e extrapolado, como no Quadro 3.3 do PDF 2 (p. 62), emitida em `results.json`.

**H3. Qualidade de malha não bloqueia; limiares inconsistentes e sem fundamento.**
Problema: `Failed 3 mesh checks` mas `meshOK = True`; limiares 65/70/75 e 25/50 divergem; `meshOK` não é usado.
Correção: uma única tabela de limiares (não-ortogonalidade, assimetria, nº de faces e células ruins, concavidade), definida a partir de `meshQualityControls`; `run_case` deve falhar (ou exigir confirmação explícita) quando `meshOK` for falso; distinguir "faces ruins" do núcleo/MRF das de parede (usar os sets `lowQualityTetFaces`, `skewFaces`, `concaveCells` já escritos pelo checkMesh e verificar se caem na interface MRF/pá).
Verificação: teste que injeta um `log.checkMesh` com falhas e confirma o bloqueio; relatório da localização dos sets.

**H4. Zona MRF e refino local sem derivação nem teste de sensibilidade.**
Problema: rz = 0,6·Di (interface cortando o jato, 0,1·Di da ponta) e hz = 0,3·Di arbitrários; `coreR`, `jetR`, ±0,15·Di, ±0,265·Di independentes; o refino 2→1 coincide com a interface; constante 0,3·Di duplicada em três arquivos.
Correção: parametrizar `rz`, `hz` (e `coreR`, `jetR`, alturas) em **um único** lugar (`dims()`), com regras explícitas (por exemplo, rz = fator·Di com refino ≥ nível 2 até rz + 2 células; hz a partir da altura da pá + margem de N células); validação lendo as mesmas constantes; estudo de sensibilidade de Np e ε̄ para pelo menos 3 valores de rz (por exemplo, 0,6/0,75/0,9·Di) e 2 de hz.
Verificação: variação de Np < tolerância entre rz vizinhos (critério de plateau) ou documentação do viés; teste unitário `validate` ↔ `dims` consistentes.

**H5. Parede: y+ declarado e nunca medido; malha reutilizada entre RPM e fluidos.**
Problema: alvo 30–100 em comentário, camadas fixas independentes de RPM/ν, y+ estimado ≈ 20 na parede (ordem de grandeza) e desconhecido nas pás; `rpm_sweep` e troca de fluido reutilizam a malha.
Correção: calcular uτ e y+ alvo a partir de RPM/ν no `build_mesh` e derivar `finalLayerThickness`/nº de camadas; exportar y+ por patch (`yPlus` via `postProcess` ou cálculo em Python de ν_t/ν e dist) em `results.json` com histograma e fração de células na faixa; incluir RPM/ν (ou o y+ alvo) em `GEOM_KEYS` ou emitir aviso quando o y+ medido ficar fora de [30,100] (ou fora de [~11, ~300] no mínimo).
Verificação: y+ mínimo/médio/máximo por patch no relatório; teste que falha se o y+ médio da parede estiver fora da faixa declarada.

### MÉDIA

**M1. Esquemas e relaxação sem teste.** k/ε em upwind 1ª ordem; relaxação 0,3/0,7 só por episódio de divergência; comentário obsoleto em `fvSolution:60`. Correção: ao menos um teste 2ª ordem em k/ε na malha final e registro da decisão no próprio dicionário. Verificação: Δ de Np/ε̄ entre esquemas < tolerância.

**M2. Torque/Np: definição e cálculo.** O patch único `impellers` inclui o eixo; o torque viscoso é reconstruído em Python (`post_process.py:80-91`) e a atribuição à turbina é por distância em z; não há segunda via independente (o balanço ε̄ × P/(ρV) fica em 0,58 no resultado gravado, "warn" pelos limites 0,7–1,15 arbitrários em `checks.py:344`). Correção: separar eixo e pás em patches distintos, comparar com `wallShearStress`/`forces` quando disponível e documentar a definição de Np (com ou sem eixo). Verificação: diferença entre as duas vias < 2 %.

**M3. Dependências não derivadas na geometria.** Dimensões internas em mm absolutos (`config.py:38-45`) não acompanham Di/Dt. Correção: guardar razões (pá/Di, disco/Di, eixo/Di, chicana/Dt) e derivar em `dims()`; manter "assumida" no `geom_status`. Verificação: teste que muda Di e confere as proporções.

**M4. Independência de inicialização e superfície livre.** k0, ν_t0 e U = 0 sem justificativa; topo `slip` plano. Correção: rodar duas inicializações (k0 dobrado/metade) e comparar KPI; registrar a hipótese de superfície plana (com Froude como indicador). Verificação: Δ KPI < 1 %.

**M5. Surrogate/banco aceitam execuções não verificadas.** Correção: filtro por convergência + malha + verificação (item H1/H2/H3). Verificação: contagem de execuções excluídas reportada.

**M6. Fluxo `Allrun` × `runner`.** `Allrun:10` escreve `log.simpleFoam`, `runner.py` e `checks.py` leem `log.solver`; dois logs com 2000 e 1000 iterações coexistem. Correção: nome único. Verificação: `checks.convergence` não retorna "indisponível" após `Allrun`.

### BAIXA

**L1.** `transportProperties:23` cita FO `forces` inexistente; `fvSolution:60` comenta SIMPLEC com 0,8 (valores reais SIMPLE 0,3/0,7). Corrigir comentários.
**L2.** Padrão de `DEFAULTS` (`water_iapws`) difere do caso gravado (`manual`, 0,89 cP) e do que o readme descreve; explicitar qual é o caso de referência.
**L3.** `bounding k` sem monitor; registrar contagem no log de convergência.
**L4.** Modo `two_phase` desliga snap e camadas (`build_mesh.py:229-231`): a verificação feita em monofásico não se transfere; rotular.
**L5.** `iterations` gravado como `endTime` (`runner.py:75`); gravar o real.
**L6.** `GEOM_KEYS` não inclui parâmetros que mudam as camadas/refino quando os dicionários forem editados à mão; `mesh_ready` não detecta edição de `snappyHexMeshDict`. Considerar hash dos dicionários de malha.

---

## 6. Limitações desta auditoria

- Nada foi executado; afirmações sobre o comportamento do OpenFOAM vêm dos logs/artefatos já presentes (`log.solver`, `log.checkMesh`, `log.snappyHexMesh`, `results.json`) e do texto dos dicionários. Esses artefatos podem não corresponder à última versão do código (há dois logs de solver com contagens de iteração diferentes).
- Cálculos de y+, η_K e folgas geométricas são estimativas do auditor, não medições.
- PDFs: o PDF 2 foi lido integralmente apenas em p. 9–14 e 44–79; o restante foi pesquisado por palavra-chave. As afirmações "não declarado" valem para o que foi lido/pesquisado. O número de página para B1 é aproximado (texto extraído).
- Itens da §1.3 (C1–C5) vêm do conhecimento geral do auditor, não dos PDFs; foram marcados como tal.
- Não foram auditados em profundidade: `twophase.py`, `mixing.py`, `analytic.py`, `thermo.py`, `store.py`, `server.py`, UI e testes.
