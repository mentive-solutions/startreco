"""Regiões do mapa de 30 m: tudo que muda de uma bacia para outra fica aqui, e o resto do pipeline é o mesmo para todas.

Uma região é uma bacia fechada: toda a água que chega a uma cidade dela cai dentro dela. Para criar uma, é preciso:
1. o código da bacia na ANA (Otto Pfafstetter) e um ponto dentro dela; o limite e os rios vêm da ANA para qualquer lugar do Brasil;
2. a grade: a caixa da bacia com pelo menos 0,2 grau de margem, em blocos de 512 pixels e com a origem num múltiplo de 1/3600 grau;
3. a foz: um ponto no rio principal, longe o bastante do rio seguinte para não o confundir com ele;
4. os postos da ANA com vazão diária e, se houver, a régua do lago.
Cada região trabalha na pasta dela (out/<nome>/...); a do Guaíba, a primeira, ficou direto em out/.
"""
from dataclasses import dataclass, field
from .grid import BLOCO, GRID_GUAIBA, Grid


@dataclass(frozen=True)
class Regiao:
    nome: str
    titulo: str               # como aparece no site
    grid: Grid
    estados: tuple            # códigos do IBGE dos estados que ela toca
    foz: tuple                # longitude e latitude da saída da bacia
    raio_foz_km: float = 2.0  # onde procurar o pixel de maior área em volta da foz
    otto: tuple = None        # (código da bacia, longitude, latitude de um ponto dela); None: limite e rios em arquivos próprios
    limite: tuple = None      # (arquivo, camada) do limite, quando não é o da ANA
    rios: str = None          # arquivo dos rios, quando não são os do serviço da ANA
    anadem: tuple = ("22J",)  # quadros do ANADEM (zona e faixa UTM), na ordem de preferência
    # mapa (physics30.py e validate_30m.py)
    calha: tuple = None       # (a, b, teto): altura da calha acima do rio do relevo, em m, a x cheia comum^b até o teto; None: zero
    corregos: float = None    # km² de bacia a partir dos quais um córrego entra no mapa, no máximo em laranja; None: só os rios (10 km²)
    unet: bool = True         # a U-Net, treinada no Guaíba, vale aqui? Se não, o mapa é o da física em toda a bacia
    risco: dict = field(default_factory=dict)    # {cidade: (zip, arquivo dentro dele)}: áreas de risco mapeadas pelo Serviço Geológico (rigeo.sgb.gov.br)
    figuras: dict = field(default_factory=dict)  # nome: caixa W S E N das figuras de conferência
    exemplos: dict = field(default_factory=dict)  # {cidade: código do IBGE}, para as conferências da exportação
    evento: str = None        # a cheia (de eventos) usada nessas conferências
    fontes: str = ""          # créditos próprios da região, além dos que valem para todas (export_areas.FONTES)
    # vazão (vazao_30m.py e previsao_30m.py)
    chuva: tuple = None       # caixa W S E N da chuva da NASA POWER, com pelo menos 2 graus de lado
    chuva_vezes: float = 1.0  # quanto multiplicar a chuva da NASA para ela ter o volume da do Open-Meteo, que é a da previsão diária
    postos: dict = field(default_factory=dict)   # postos da ANA com série diária de vazão: {código: (nome, latitude, longitude, km²)}
    ao_vivo: dict = None      # postos que transmitem hoje, no mesmo formato, quando não são os mesmos
    lago: tuple = None        # (latitude, longitude, km²) do trecho do lago, se houver um com régua
    regua: str = None         # código da régua do lago com série longa (nível em cm)
    rio_acima: tuple = ()     # postos que medem o que chega ao lago
    pares: tuple = ()         # (posto de cima, posto seguinte no mesmo rio), para medir a velocidade da onda
    eventos: dict = field(default_factory=dict)  # cheias de estudo: {nome: (início, fim)}
    param: dict = None        # ajuste da vazão (vazao30.PARAM) próprio da região; None: o do Guaíba
    pesos: dict = field(default_factory=dict)    # {código do posto: peso no ajuste}; os outros valem 1, e o lago 2
    faixas: dict = field(default_factory=dict)   # faixas de procura do ajuste, além das de vazao_30m.FAIXAS ou no lugar delas

    def pasta(self, nome):
        return f"out/{nome}" if self.nome == "guaiba" else f"out/{self.nome}/{nome}"


GUAIBA = Regiao(
    nome="guaiba", titulo="bacia do Guaíba", grid=GRID_GUAIBA, estados=("43",),
    foz=(-51.11, -30.39),  # canal em frente à ponta de Itapuã, onde o lago Guaíba encontra a Lagoa dos Patos
    limite=("out/fontes30/ufrgs/cheias_rhguaiba_2024_db_v14.gpkg", "rhguaiba_bacia"),  # https://zenodo.org/records/14617475
    rios="out/fontes30/ana/geoft_bho_trecho_drenagem_bh_rs.gpkg",                      # metadados.snirh.gov.br, registro fad3c6a7
    chuva=(-54.75, -31.0, -49.75, -28.0),
    postos={"86510000": ("Taquari em Muçum", -29.1672, -51.8686, 16000), "87380000": ("Sinos em Campo Bom", -29.6917, -51.0461, 2900),
            "87170000": ("Caí em Barca do Caí", -29.59, -51.3833, 3030), "87160000": ("Caí em Nova Palmira", -29.3356, -51.1889, 2030),
            "85900000": ("Jacuí em Rio Pardo", -29.995, -52.3756, 38700), "85642000": ("Jacuí em Passo São Lourenço", -30.0078, -53.0156, 27300),
            "85400000": ("Jacuí em Dona Francisca", -29.6269, -53.3528, 14000)},
    regua="87450005", lago=(-30.25, -51.2, 85000),    # Guaíba em Porto Alegre
    rio_acima=("85900000", "86510000", "87380000"),   # Jacuí, Taquari e Sinos: 67% da área que chega ao Guaíba, medidos desde 1940
    pares=(("85400000", "85642000"), ("85642000", "85900000"), ("87160000", "87170000")),
    eventos={"2020-07": ("2020-06-28", "2020-07-20"), "2023-09": ("2023-08-30", "2023-09-20"), "2024-05": ("2024-04-25", "2024-06-10"),
             "2025-02 (sem cheia)": ("2025-02-01", "2025-02-20"), "2025-06": ("2025-06-10", "2025-06-30")},
    anadem=("22J", "21J"), figuras={"porto_alegre": (-51.35, -30.15, -51.00, -29.85), "lajeado": (-52.10, -29.60, -51.80, -29.35)},
    exemplos={"Porto Alegre": "4314902", "Lajeado": "4311403"}, evento="2024-05", fontes="- Limite da bacia: SEMA-RS, na base da UFRGS, Zenodo 14617475, CC BY 4.0.\n")

# Rio Chopim, no sudoeste do Paraná, das nascentes em Palmas até o Iguaçu (7.479 km²). O rio Marrecas passa por Francisco Beltrão e
# deságua no Santana, que deságua no Chopim. A caixa da bacia é W -53,29 S -26,60 E -51,51 N -25,57
CHOPIM = Regiao(
    nome="chopim", titulo="bacia do rio Chopim", grid=Grid(west=-53.5, north=-25.3, res=1 / 3600, width=16 * BLOCO, height=11 * BLOCO), estados=("41", "42"),
    foz=(-53.0932, -25.5897), raio_foz_km=1.0,  # 3,5 km antes do Iguaçu
    otto=("8622", -53.06, -26.08), chuva=(-53.75, -27.0, -51.25, -25.0),
    chuva_vezes=1.15,  # Open-Meteo sobre NASA POWER: 1,17 na previsão de 2022 a 2025 e 1,12 no ERA5 de 2006 a 2025
    # Sem o 65948000 (Marmeleiro): nele 86% da chuva viraria rio, contra 59 a 66% nos outros, e a cheia de 2022 daria 255 mm num dia
    postos={"65950200": ("Marrecas em Francisco Beltrão", -26.0817, -53.0739, 336), "65955000": ("Santana na Balsa do Santana", -25.915, -52.8494, 1720),
            "65925000": ("Chopim em Salto Claudelino", -26.2781, -52.2956, 1660), "65927000": ("Chopim em Porto Palmeirinha", -26.0294, -52.6283, 3390), "65960001": ("Chopim em Águas do Verê", -25.7739, -52.9244, 6700)},
    ao_vivo={"65950200": ("Marrecas em Francisco Beltrão", -26.0817, -53.0739, 336), "65956000": ("Santana na PCH Arturo Andreoli", -25.8831, -52.8631, 2342),
             "65927001": ("Chopim em Porto Palmeirinha", -26.0289, -52.6281, 3390), "65960001": ("Chopim em Águas do Verê", -25.7739, -52.9244, 6700)},
    pares=(("65925000", "65927000"), ("65925000", "65960001"), ("65927000", "65960001")),
    eventos={"2014-06": ("2014-06-20", "2014-07-10"), "2022-10": ("2022-10-05", "2022-10-20"), "2023-10": ("2023-10-20", "2023-11-10"),
             "2024-12": ("2024-12-01", "2024-12-15"), "2025-02 (sem cheia)": ("2025-02-01", "2025-02-20")},
    # A encosta e o rio são ajustados juntos: só com a encosta, o atraso que serve ao Chopim apaga as cheias do Marrecas, que duram um
    # dia. Beltrão vale por três: é a cidade que mais alaga e a única grande cujo rio tem posto
    pesos={"65950200": 3.0}, faixas=dict(encosta_dias=(0.05, 40), onda_kmh=(0.3, 14), onda_exp=(0.05, 1.5), onda_min=(0.1, 5)),
    param=dict(solo=1.7, perda=0.214, lencol=0.0126, lencol_dias=5.66, encosta_dias=0.32, encosta_exp=0.286, evapo=0.7, onda_kmh=1.76, onda_exp=0.263,
               onda_min=0.307),  # vazao_30m.py calibrar
    # O Marrecas corre num vale encaixado: na régua de Beltrão a cheia comum fica 4 m acima do nível normal. Valores escolhidos com o
    # estudo de Farias e Mendonça (2019), HEC-RAS com curvas de nível de 1 m: a água no centro a 544 m na cheia de 2 anos e a 545,5 m na de
    # 10. O expoente é o da literatura (Moody e Troutman, 2002)
    calha=(0.73, 0.39, 6.0),
    corregos=0.5,  # dois dos oito setores de risco de Beltrão ficam em córregos de 0,7 e 1,7 km²
    risco={"Francisco Beltrão": ("https://rigeo.sgb.gov.br/bitstreams/9261d4b4-c0ea-40b7-815d-705e1a5d4e0e/download", "Shapes/PR_FB_SR_CPRM_atualizado.shp")},  # handle doc/20126
    unet=False,  # ela só conhece a planície e os vales do Guaíba: aqui apagaria 90% da área que alaga em Beltrão
    figuras={"francisco_beltrao": (-53.13, -26.16, -52.97, -26.00), "marmeleiro": (-53.08, -26.20, -52.96, -26.10), "pato_branco": (-52.76, -26.30, -52.58, -26.14)},
    exemplos={"Francisco Beltrão": "4108403", "Pato Branco": "4118501"}, evento="2022-10", fontes="- Limite da bacia: ANA, Bacias Hidrográficas Otto, BHO 6.\n")

REGIOES = {r.nome: r for r in (GUAIBA, CHOPIM)}


def argumentos(ap, **pastas):
    """Acrescenta --regiao e uma opção para cada pasta de trabalho (sem ela, vale a da região) e lê a linha de comando. A região
    fica em a.reg."""
    ap.add_argument("--regiao", default="guaiba", choices=list(REGIOES))
    for n, v in pastas.items():
        ap.add_argument(f"--{n}", help=f"no lugar de {v} da região")
    a = ap.parse_args(); a.reg = REGIOES[a.regiao]
    for n, v in pastas.items():
        if getattr(a, n) is None:
            setattr(a, n, a.reg.pasta(v))
    return a
