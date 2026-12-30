"""Rótulos de cheia observada a 30 m, para o retreino (Fase 3 do Plano v3).

Cada etapa grava em --out e pode rodar num processo separado; a divisão e a água vêm antes dos eventos:
    python pipeline/labels_cheias.py divisao       treino, validação e teste, por sub-bacia
    python pipeline/labels_cheias.py agua          água permanente (JRC GSW) na grade da região e, no Guaíba, na da Bahia
    python pipeline/labels_cheias.py ufrgs_s2      maio/2024, Sentinel-2 validada à mão (o rótulo principal)
    python pipeline/labels_cheias.py ufrgs_planet  maio/2024, extensão máxima reconstruída (Planet/Skysat + FABDEM)
    python pipeline/labels_cheias.py emsr720       maio/2024, Copernicus EMS, vale do Taquari
    python pipeline/labels_cheias.py gfm_2017_06   e as outras cheias do GFM (Sentinel-1), listadas em GFM
    python pipeline/labels_cheias.py conferir      áreas contra a fonte, divisão, meta.json e figuras

Saída: um GeoTIFF por evento (uint8) na grade GRID_GUAIBA, ou GRID_BAHIA no evento de fora do RS:
    0 observado e seco    1 inundado    2 água permanente ou normal da época    255 não observado
"Não observado" é nuvem, fora da imagem ou área que o radar não enxerga: não quer dizer seco e não entra no treino
nem na medida. O meta.json traz fonte, data, licença e área observada de cada evento.
O GeoPackage da UFRGS é baixado à mão (endereço em data_static_30m.py); o resto o script baixa.
"""
import argparse, datetime as dt, glob, json, logging, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import numba
import numpy as np
import rasterio
from rasterio.features import rasterize
from data_static_30m import UFRGS, Medidor
from startreco import hydro30, io, regioes, sources30
from startreco.grid import GRID_BAHIA, GRID_GUAIBA

log = logging.getLogger("labels_cheias")
SECO, CHEIA, AGUA, SEM = 0, 1, 2, 255
FORA, TREINO, VALIDACAO, TESTE = 0, 1, 2, 3
PARTES = {TREINO: "treino", VALIDACAO: "validacao", TESTE: "teste"}
FONTES = "out/fontes30"
BACIAS_URL = "https://www.snirh.gov.br/arcgis/rest/services/Divisoes_bacias_hidrograficas/MapServer/2/query"
SUB_BACIAS = {"Taquari/Antas": TREINO, "Caí": TREINO, "Alto Jacuí": TREINO, "Baixo Jacuí": TREINO, "Vacacaí": TREINO,
              "Pardo (RS)": TREINO, "Sinos": VALIDACAO, "Gravataí": VALIDACAO, "Guaíba": TESTE}
MUNICIPIOS_TESTE = {"4314902": "Porto Alegre", "4304606": "Canoas", "4306767": "Eldorado do Sul"}
GUARDA_PX = 72        # ~2 km sem uso entre as partes: pixels vizinhos quase repetem o rótulo
OCORRENCIA_PERM = 75  # % do tempo com água no JRC, o mesmo corte da grade nacional
SCL_CLARO = (4, 5, 6, 7)  # vegetação, solo, água e sem classe; fora: nuvem, sombra, cirrus e borda
S2_MAIO = ("2024-05-06", "2024-05-08")
ANEL_PX = 100         # ~3 km em volta da mancha Planet/Skysat contam como observados
CC_BY = "CC BY 4.0"
CEMS = "Copernicus EMS: uso livre, inclusive comercial, com citação da fonte"

# Cheias com mais de 150 mm em 10 dias na bacia (ERA5) e fora da irrigação do arroz (outubro a março), quando o
# radar toma lavoura alagada por enchente. gfm_2024_05 serve para cruzar com a UFRGS.
GFM = {
    "gfm_2017_06": ("2017-05-30", "2017-06-11"), "gfm_2020_07": ("2020-07-08", "2020-07-13"),
    "gfm_2023_09": ("2023-09-07", "2023-09-14"), "gfm_2024_05": ("2024-05-04", "2024-05-11"),
    "gfm_2025_06": ("2025-06-21", "2025-06-23"), "gfm_2026_07": ("2026-07-25", "2026-08-01"),
    "gfm_bahia_2021_12": ("2021-12-09", "2022-01-09"),
}
FIGURAS = {"rmpa": (-51.45, -30.20, -50.70, -29.62), "taquari": (-52.15, -29.80, -51.70, -29.10)}


def grade(evento):
    return GRID_BAHIA if "bahia" in evento else GRID_GUAIBA


def rotulo(cheia, visto, agua):
    """Junta as máscaras no código do arquivo. A água permanente vale mais que a cheia, vista ou não na imagem; o que
    não foi visto e não tem mancha fica sem dado."""
    y = np.full(cheia.shape, SEM, np.uint8)
    y[visto] = SECO
    y[cheia] = CHEIA
    y[agua] = AGUA
    return y


def pinta(geoms, grid):
    """Pixels com o centro dentro dos polígonos."""
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return np.zeros((grid.height, grid.width), bool)
    return rasterize(((g, 1) for g in geoms), out_shape=(grid.height, grid.width), transform=grid.transform,
                     fill=0, dtype="uint8").astype(bool)


def km2_raster(m, grid):
    return float((m.sum(1) * hydro30.cell_area_km2(grid)).sum())


def km2_poligonos(geoms):
    """Área geodésica da união dos polígonos (km²)."""
    import pyproj, shapely
    geoms = shapely.make_valid(np.array([g for g in geoms if g is not None], dtype=object))
    u = shapely.union_all(shapely.force_2d(geoms))
    geod = pyproj.Geod(ellps="WGS84")
    return sum(abs(geod.geometry_area_perimeter(p)[0]) for p in getattr(u, "geoms", [u]) if "Polygon" in p.geom_type) / 1e6


def camada(nome):
    import pyogrio
    return pyogrio.read_dataframe(UFRGS, layer=nome).to_crs("EPSG:4326")


def grava(out, nome, a, grid):
    p = grid.profile(dtype="uint8", nodata=None if nome == "divisao" else SEM)
    p.update(num_threads="ALL_CPUS", zlevel=6)
    os.makedirs(out, exist_ok=True)
    with rasterio.open(f"{out}/{nome}.tif", "w", **p) as d:
        d.write(a.astype(np.uint8, copy=False), 1)


def sub_bacias():
    """Nove sub-bacias da RH Guaíba na Divisão Hidrográfica Nacional (IBGE e ANA, 1:250.000)."""
    import geopandas as gpd, requests
    p = f"{FONTES}/ana/sub_bacias_guaiba.geojson"
    if not os.path.exists(p):
        r = requests.get(BACIAS_URL, params=dict(where="DMI_DME_CD='10943'", outFields="DMI_NM,DMI_AR_KM2", outSR=4326,
                                                 returnGeometry="true", f="geojson"), timeout=120)
        r.raise_for_status(); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(r.text)
    g = gpd.read_file(p)
    assert set(g.DMI_NM) == set(SUB_BACIAS), f"sub-bacias inesperadas: {sorted(g.DMI_NM)}"
    return g


def com_guarda(base, px=GUARDA_PX):
    """Tira do treino a faixa perto da validação e do teste, e da validação a faixa perto do teste."""
    from scipy import ndimage as ndi
    perto = lambda m: ndi.maximum_filter(m.astype(np.uint8), 2 * px + 1) > 0
    out = base.copy()
    out[(base == TREINO) & perto(base >= VALIDACAO)] = FORA
    out[(base == VALIDACAO) & perto(base == TESTE)] = FORA
    return out


def divisao(out):
    g = sub_bacias(); grid = GRID_GUAIBA
    base = np.zeros((grid.height, grid.width), np.uint8)
    for nome, parte in SUB_BACIAS.items():
        base[pinta(g[g.DMI_NM == nome].geometry, grid)] = parte
    m = camada("rs_crise_municipios_20240527"); m = m[m.cd_mun.astype(str).isin(MUNICIPIOS_TESTE)]
    assert len(m) == len(MUNICIPIOS_TESTE)
    base[pinta(m.geometry, grid)] = TESTE  # os três municípios ficam no teste mesmo onde a sub-bacia é outra
    d = com_guarda(base); grava(out, "divisao", d, grid)
    return dict(km2={n: round(km2_raster(d == k, grid)) for k, n in PARTES.items()},
                faixa_de_guarda_km2=round(km2_raster((base > 0) & (d == 0), grid)), guarda_px=GUARDA_PX,
                sub_bacias={PARTES[k]: [n for n, v in SUB_BACIAS.items() if v == k] for k in PARTES},
                municipios_no_teste=list(MUNICIPIOS_TESTE.values()),
                fonte="Divisão Hidrográfica Nacional (IBGE e ANA), nível micro; municípios da base da UFRGS")


def agua(out, reg=regioes.GUAIBA):
    res = {}
    for nome, grid in ((reg.nome, reg.grid), *((("bahia", GRID_BAHIA),) if reg is regioes.GUAIBA else ())):
        oc = sources30.gsw_occurrence(grid)
        m = np.where(np.isfinite(oc), oc > OCORRENCIA_PERM, True)  # sem dado é mar aberto
        grava(out, f"agua_{nome}", m, grid); res[nome] = round(km2_raster(m, grid))
    return dict(km2=res, corte_ocorrencia=OCORRENCIA_PERM,
                fonte="JRC Global Surface Water v1.4, 1984-2021 (Pekel et al. 2016), Copernicus, uso livre com citação")


def _agua(out, nome="guaiba"):
    return io.load(f"{out}/agua_{nome}.tif") == 1


def ufrgs_s2(out):
    """Água e lama no Sentinel-2 de 06/05 e água no de 08/05 (Sinos e Gravataí, fora da imagem do dia 6)."""
    grid = GRID_GUAIBA; perm = _agua(out)
    camadas = ("rhguaiba_sentinel2_agua_obs_06052024_validada", "rhguaiba_sentinel2_lama_obs_20240506",
               "rhguaiba-sinosgravatai_sentinel2_agua_obs_08052024_validada")
    geo = {c: camada(c) for c in camadas}
    masc = {c: pinta(g.geometry, grid) for c, g in geo.items()}
    cheia = masc[camadas[0]] | masc[camadas[1]] | masc[camadas[2]]
    bacias = sub_bacias(); bacia = pinta(bacias.geometry, grid)
    leste = pinta(bacias[bacias.DMI_NM.isin(["Sinos", "Gravataí"])].geometry, grid)
    scl6, cenas6 = sources30.sentinel2_scl(grid, S2_MAIO[0]); scl8, cenas8 = sources30.sentinel2_scl(grid, S2_MAIO[1])
    visto = (np.isin(scl6, SCL_CLARO) & bacia) | (np.isin(scl8, SCL_CLARO) & leste)
    # água na imagem que a UFRGS não mapeou e o JRC não dá como permanente (açude, arroz, borda do rio): em dúvida
    duvida = (((scl6 == 6) & bacia) | ((scl8 == 6) & leste)) & ~cheia & ~perm
    visto &= ~duvida
    y = rotulo(cheia, visto, perm); grava(out, "ufrgs_s2", y, grid)
    conf = {c: dict(fonte_km2=round(km2_poligonos(g.geometry), 1), grade_km2=round(km2_raster(masc[c], grid), 1))
            for c, g in geo.items()}
    conf[camadas[0]]["informada_km2"] = round(float(geo[camadas[0]].area_km2.sum()), 1)
    return dict(conferencia=conf, agua_em_duvida_km2=round(km2_raster(duvida, grid), 1), cenas=cenas6 + cenas8,
                datas=list(S2_MAIO), licenca=CC_BY,
                metodo="NDWI (água) e BSI (lama) no Sentinel-2; a água foi conferida à mão pelos autores",
                fonte="UFRGS, base da cheia de 2024 (Possantti et al.), doi 10.5281/zenodo.14617475, v1.4",
                observado="pixels sem nuvem, sombra ou borda na classificação de cena do Sentinel-2 L2A")


def ufrgs_planet(out):
    from scipy import ndimage as ndi
    grid = GRID_GUAIBA; nome = "rhguaiba_planet-skysat_inundacao_obs_20240506"
    g = camada(nome); cheia = pinta(g.geometry, grid)
    visto = (ndi.maximum_filter(cheia.astype(np.uint8), 2 * ANEL_PX + 1) > 0) & pinta(sub_bacias().geometry, grid)
    grava(out, "ufrgs_planet", rotulo(cheia, visto, _agua(out)), grid)
    return dict(conferencia={nome: dict(fonte_km2=round(km2_poligonos(g.geometry), 1), grade_km2=round(km2_raster(cheia, grid), 1))},
                datas=["2024-05-06"], licenca=CC_BY,
                fonte="UFRGS (Oliveira e Eckhardt), doi 10.5281/zenodo.14617475, v1.4",
                metodo="limites lidos em Planet e Skysat e cota de inundação interpolada sobre o relevo FABDEM: é reconstrução, "
                       "não observação pura; não usar no teste nem para comparar relevos",
                observado=f"faixa de {ANEL_PX} px (~3 km) em volta da mancha; a base não informa a área examinada")


def emsr720(out):
    """Todos os produtos do CEMS: área inundada e marca de cheia; os deslizamentos ficam sem dado."""
    import requests, shapely.geometry as sg, zipfile
    from concurrent.futures import ThreadPoolExecutor
    import validation_data as vd
    grid = GRID_GUAIBA; pasta = f"{FONTES}/emsr720"; os.makedirs(pasta, exist_ok=True)
    det = vd.activation("EMSR720")
    prods = [(a["name"], p) for a in det["aois"] for p in a["products"] if p.get("downloadPath")]
    with ThreadPoolExecutor(4) as ex:
        arq = list(ex.map(lambda x: sources30._baixa(x[1]["downloadPath"], pasta), prods))
    cheia, desliza, aoi, conf, datas = [], [], [], {}, set()
    for (nome, p), f in zip(prods, arq):
        inund = []
        with zipfile.ZipFile(f) as z:
            for n in z.namelist():
                low = n.lower()
                if low.endswith(".json") and "areaofinteresta" in low:
                    aoi += [sg.shape(q["geometry"]) for q in json.loads(z.read(n))["features"]]
                elif low.endswith(".json") and "observedeventa" in low:
                    a, b, d = separa_cems(json.loads(z.read(n))["features"])
                    inund += a; cheia += a + b; desliza += d
        datas |= {i["acquisitionTime"][:10] for i in p.get("images", []) if i.get("acquisitionTime")}
        inf = ((p.get("stats") or {}).get("Flooded area") or {}).get("None", {}).get("total")
        if inf:
            conf[os.path.basename(f)[:-4]] = dict(informada_km2=round(inf / 100, 2), fonte_km2=round(km2_poligonos(inund), 2),
                                                  grade_km2=round(km2_raster(pinta(inund, grid), grid), 2))
    c = pinta(cheia, grid)
    conf["uniao"] = dict(fonte_km2=round(km2_poligonos(cheia), 2), grade_km2=round(km2_raster(c, grid), 2))
    grava(out, "emsr720", rotulo(c, pinta(aoi, grid) & ~(pinta(desliza, grid) & ~c), _agua(out)), grid)
    return dict(conferencia=conf, datas=sorted(datas), licenca=CEMS, fonte="Copernicus EMS Rapid Mapping, ativação EMSR720",
                metodo="fotointerpretação e radar, dias depois do pico: 'Flooded area' e 'Flood trace'; 'Landslide' fica sem dado",
                observado="áreas de interesse mapeadas")


def separa_cems(features):
    """Geometrias de um observedEvent do CEMS: (água, marca de cheia, movimento de massa)."""
    import shapely.geometry as sg
    a, b, d = [], [], []
    for q in features:
        p = q["properties"]; g = sg.shape(q["geometry"])
        if "flood" not in str(p.get("event_type", "")).lower():
            d.append(g)
        elif "trace" in str(p.get("notation", "")).lower():
            b.append(g)
        else:
            a.append(g)
    return a, b, d


def gfm(out, nome):
    grid = grade(nome); ini, fim = GFM[nome]
    cheia, normal, visto, info = sources30.gfm(grid, ini, fim, f"{FONTES}/gfm/tif")
    perm = _agua(out, "bahia" if "bahia" in nome else "guaiba")
    if grid is GRID_GUAIBA:
        visto &= pinta(sub_bacias().geometry, grid); cheia &= visto
    grava(out, nome, rotulo(cheia, visto, perm | normal), grid)
    return dict(conferencia=dict(soma_das_cenas=dict(fonte_km2=round(info["cheia_km2_origem"], 1),
                                                     grade_km2=round(info["cheia_km2_grade"], 1))),
                datas=[f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in info["passagens"]], cenas=info["cenas"], licenca=CEMS,
                fonte="Copernicus EMS, Global Flood Monitoring (GFM), catálogo STAC da EODC",
                metodo="radar Sentinel-1 a 20 m, consenso de três algoritmos; maior extensão entre as passagens",
                observado="fora da máscara de exclusão do GFM (cidade, mata densa, encosta e sombra de radar)")


@numba.njit(cache=True)
def _tabela(y, d, area):
    """Área (km²) por classe do rótulo (0, 1, 2, 255) e parte da divisão (0 a 3)."""
    t = np.zeros((4, 4))
    for i in range(y.shape[0]):
        for j in range(y.shape[1]):
            v = y[i, j]
            t[3 if v == 255 else v, d[i, j]] += area[i]
    return t


def compara(a, b, area, d):
    """Concordância entre dois rótulos onde os dois observaram, fora da água permanente."""
    m = (a <= CHEIA) & (b <= CHEIA) & (d > 0)
    s = lambda x: float((x.sum(1) * area).sum())
    ia, ib = m & (a == CHEIA), m & (b == CHEIA); inter = s(ia & ib)
    return dict(observada_pelos_dois_km2=round(s(m)), iou=round(inter / max(s(ia | ib), 1e-9), 3),
                b_dentro_de_a=round(inter / max(s(ib), 1e-9), 3), a_dentro_de_b=round(inter / max(s(ia), 1e-9), 3))


def figura(out, nome, box, eventos, grid):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch
    r0, r1, c0, c1 = grid.window(*box); cores = ["#f2efe6", "#1f5fbf", "#9ecae1", "#8c8c8c"]
    n = len(eventos); col = min(n, 3); lin = -(-n // col)
    fig, ax = plt.subplots(lin, col, figsize=(6 * col, 5.4 * lin), constrained_layout=True, squeeze=False)
    for x, e in zip(ax.ravel(), eventos):
        with rasterio.open(f"{out}/{e}.tif") as d:
            a = d.read(1, window=((r0, r1), (c0, c1)))
        x.imshow(np.where(a == SEM, 3, a), cmap=ListedColormap(cores), vmin=-0.5, vmax=3.5, interpolation="nearest",
                 extent=(box[0], box[2], box[1], box[3]))
        x.set_title(e)
    for x in ax.ravel()[n:]:
        x.axis("off")
    fig.legend(handles=[Patch(color=c, label=t) for c, t in zip(cores, ("seco", "inundado", "água normal", "não observado"))],
               loc="outside lower center", ncol=4)
    fig.savefig(f"{out}/fig_{nome}.png", dpi=80); plt.close(fig)


def conferir(out):
    metas = {}
    for p in glob.glob(f"{out}/meta_*.json"):
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        metas[m["etapa"]] = m
    faltam = [e for e in ETAPAS if e not in metas and e != "conferir"]
    assert not faltam, f"rode antes: {faltam}"
    d = io.load(f"{out}/divisao.tif"); area = hydro30.cell_area_km2(GRID_GUAIBA)
    eventos, uniao, pior = {}, None, 0.0
    base = io.load(f"{out}/ufrgs_s2.tif")
    for e in EVENTOS:
        g = grade(e); m = metas[e]
        with rasterio.open(f"{out}/{e}.tif") as f:
            assert f.crs.to_epsg() == 4326 and f.shape == (g.height, g.width) and f.transform.almost_equals(g.transform), e
            y = f.read(1)
        assert set(np.unique(y)) <= {SECO, CHEIA, AGUA, SEM}, e
        fora = g is not GRID_GUAIBA
        assert (y == CHEIA).any() and (y == SECO).any(), f"{e}: sem cheia ou sem área observada"
        t = _tabela(y, np.full(y.shape, TESTE, np.uint8) if fora else d, hydro30.cell_area_km2(g))
        for c in m["conferencia"].values():
            c["diferenca_pct"] = round(100 * (c["grade_km2"] / c["fonte_km2"] - 1), 2) if c["fonte_km2"] else None
            if c["fonte_km2"] >= 1:
                pior = max(pior, abs(c["diferenca_pct"]))
        eventos[e] = {k: v for k, v in m.items() if k not in ("etapa", "segundos", "pico_ram_gb", "generated_at")}
        eventos[e].update(grade="GRID_BAHIA" if fora else "GRID_GUAIBA", inundada_km2=round(t[1].sum(), 1),
                          observada_km2=round(t[:2].sum(), 1),
                          por_parte={n: dict(inundada_km2=round(t[1, k], 1), observada_km2=round(t[:2, k].sum(), 1))
                                     for k, n in PARTES.items() if t[:2, k].sum() > 0})
        if not fora and e != "ufrgs_s2":
            eventos[e]["contra_ufrgs_s2"] = compara(base, y, area, d)
        log.info("%s: %s", e, eventos[e]["por_parte"])
    meta = dict(codigo={"0": "observado e seco", "1": "inundado", "2": "água permanente ou normal da época", "255": "não observado"},
                divisao={k: v for k, v in metas["divisao"].items() if k != "etapa"}, agua_permanente=metas["agua"],
                maior_diferenca_de_area_pct=pior, eventos=eventos)
    io.write_meta(f"{out}/meta.json", meta)
    for nome, box in FIGURAS.items():
        figura(out, nome, box, [e for e in EVENTOS if grade(e) is GRID_GUAIBA], GRID_GUAIBA)
    figura(out, "bahia", (-39.75, -18.0, -39.05, -16.5), ["gfm_bahia_2021_12"], GRID_BAHIA)
    return dict(maior_diferenca_de_area_pct=pior,
                por_parte={e: v["por_parte"] for e, v in eventos.items()},
                contra_ufrgs_s2={e: v["contra_ufrgs_s2"] for e, v in eventos.items() if "contra_ufrgs_s2" in v})


EVENTOS = ["ufrgs_s2", "ufrgs_planet", "emsr720", *GFM]
ETAPAS = dict(divisao=divisao, agua=agua, ufrgs_s2=ufrgs_s2, ufrgs_planet=ufrgs_planet, emsr720=emsr720,
              **{k: (lambda out, k=k: gfm(out, k)) for k in GFM}, conferir=conferir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS))
    a = regioes.argumentos(ap, out="labels30"); assert a.etapa == "agua" or a.reg is regioes.GUAIBA, "fora do Guaíba só há a etapa agua"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    with Medidor() as m:
        meta = agua(a.out, a.reg) if a.etapa == "agua" else ETAPAS[a.etapa](a.out)
    meta.update(etapa=a.etapa, **m.info(), generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    if a.etapa != "conferir":
        io.write_meta(f"{a.out}/meta_{a.etapa}.json", meta)
    print(json.dumps({k: v for k, v in meta.items() if k != "cenas"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
