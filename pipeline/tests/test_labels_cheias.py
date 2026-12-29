"""Rótulos de cheia a 30 m: código das classes, área, divisão por sub-bacia e leitura das fontes (sem rede)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
import labels_cheias as lc
from startreco import hydro30, sources30
from startreco.grid import BLOCO, GRID_BAHIA, Grid


def _grid(h, w, west=-51.5, north=-29.9):
    return Grid(west=west, north=north, res=1 / 3600, width=w, height=h)


def test_codigo_do_rotulo():
    """Sem imagem não é seco; a mancha vale mesmo sob nuvem; a água permanente vale mais que tudo."""
    cheia = np.array([[0, 1, 1, 0, 0, 1]], bool)
    visto = np.array([[1, 1, 0, 0, 0, 1]], bool)
    agua = np.array([[0, 0, 0, 0, 1, 1]], bool)
    assert lc.rotulo(cheia, visto, agua).tolist() == [[lc.SECO, lc.CHEIA, lc.CHEIA, lc.SEM, lc.AGUA, lc.AGUA]]


def test_area_na_grade_igual_a_do_poligono():
    sg = pytest.importorskip("shapely.geometry"); pytest.importorskip("pyproj")
    g = _grid(400, 500)
    p = [sg.Polygon([(-51.48, -29.92), (-51.40, -29.915), (-51.38, -29.99), (-51.47, -29.98)]),
         sg.Polygon([(-51.47, -29.93), (-51.42, -29.93), (-51.42, -29.96), (-51.47, -29.96)])]  # dentro do primeiro
    fonte, grade = lc.km2_poligonos(p), lc.km2_raster(lc.pinta(p, g), g)
    assert fonte > 50 and abs(grade / fonte - 1) < 0.01  # a parte repetida conta uma vez só
    assert not lc.pinta([None, sg.Polygon()], g).any()


def test_faixa_de_guarda_protege_o_teste():
    base = np.zeros((40, 100), np.uint8)
    base[:, :40], base[:, 40:70], base[:, 70:] = lc.TREINO, lc.VALIDACAO, lc.TESTE
    d = lc.com_guarda(base, px=5)
    assert (d[:, :35] == lc.TREINO).all() and (d[:, 35:40] == lc.FORA).all()
    assert (d[:, 40:65] == lc.VALIDACAO).all() and (d[:, 65:70] == lc.FORA).all()
    assert (d[:, 70:] == lc.TESTE).all()  # o teste fica inteiro


def test_divisao_do_plano():
    partes = {v: {k for k, x in lc.SUB_BACIAS.items() if x == v} for v in lc.PARTES}
    assert {"Taquari/Antas", "Caí", "Alto Jacuí", "Baixo Jacuí"} <= partes[lc.TREINO]
    assert partes[lc.VALIDACAO] == {"Sinos", "Gravataí"} and partes[lc.TESTE] == {"Guaíba"}
    assert set(lc.MUNICIPIOS_TESTE.values()) == {"Porto Alegre", "Canoas", "Eldorado do Sul"}


def test_deslizamento_nao_e_cheia():
    """Os produtos GRA do CEMS misturam deslizamentos na mesma camada da inundação."""
    pytest.importorskip("shapely")
    quad = lambda x: dict(type="Polygon", coordinates=[[(x, 0), (x + 1, 0), (x + 1, 1), (x, 0)]])
    fs = [dict(geometry=quad(0), properties=dict(event_type="5-Flood", notation="Flooded area")),
          dict(geometry=quad(2), properties=dict(event_type="5-Flood", notation="Flood trace")),
          dict(geometry=quad(4), properties=dict(event_type="6-Mass Movement", notation="Not Applicable"))]
    agua, marca, desliza = lc.separa_cems(fs)
    assert [x[0].bounds[0] for x in (agua, marca, desliza)] == [0, 2, 4]


def test_tabela_e_comparacao():
    y = np.array([[0, 1, 2, 255], [1, 1, 0, 0]], np.uint8); d = np.array([[1, 1, 1, 1], [3, 3, 3, 0]], np.uint8)
    t = lc._tabela(y, d, np.array([1.0, 2.0]))
    assert t[1].tolist() == [0, 1, 0, 4] and t[0].tolist() == [2, 1, 0, 2] and t[2, 1] == 1 and t[3, 1] == 1
    b = np.array([[1, 1, 1, 1], [0, 1, 0, 1]], np.uint8)
    c = lc.compara(y, b, np.array([1.0, 2.0]), d)  # vale onde os dois viram, dentro da divisão
    assert c["observada_pelos_dois_km2"] == 8 and c["iou"] == round(3 / 6, 3)
    assert c["b_dentro_de_a"] == 0.75 and c["a_dentro_de_b"] == 0.6


def test_grade_da_bahia_em_blocos():
    w, s, e, n = GRID_BAHIA.bounds
    assert GRID_BAHIA.width % BLOCO == 0 and GRID_BAHIA.height % BLOCO == 0 and GRID_BAHIA.res == 1 / 3600
    assert w <= -39.75 and e >= -39.1 and s <= -18.0 and n >= -16.5
    assert lc.grade("gfm_bahia_2021_12") is GRID_BAHIA and lc.grade("gfm_2023_09") is not GRID_BAHIA


def _tif(path, a, crs, tr, nodata):
    with rasterio.open(path, "w", driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype=a.dtype, crs=crs,
                       transform=tr, nodata=nodata) as d:
        d.write(a, 1)
    return str(path)


def test_leitura_de_fonte_em_utm(tmp_path):
    """O Sentinel-2 vem em UTM: os limites em metros não podem ser lidos como graus (a máscara saía vazia)."""
    from rasterio.warp import transform_bounds
    g = _grid(300, 300)
    x0, y0, x1, y1 = transform_bounds("EPSG:4326", "EPSG:32722", *g.bounds)
    w, h = int((x1 - x0) / 20) + 20, int((y1 - y0) / 20) + 20
    a = np.full((h, w), 4, np.uint8); a[: h // 2] = 6
    p = _tif(tmp_path / "scl.tif", a, "EPSG:32722", from_origin(x0 - 200, y1 + 200, 20, 20), 0)
    out = sources30._warp_tiles([p], g, 2, rasterio.enums.Resampling.nearest)
    assert np.isfinite(out).all() and set(np.unique(out)) == {4.0, 6.0} and out[5, 150] == 6 and out[-5, 150] == 4


def test_gfm_junta_passagens_e_respeita_a_mascara(tmp_path, monkeypatch):
    g = _grid(200, 200); tr = from_origin(g.west - 0.01, g.north + 0.01, 1 / 5400, 1 / 5400); n = 400
    base = np.zeros((n, n), np.uint8)
    ch1, ch2, excl, agua = base.copy(), base.copy(), base.copy(), base.copy()
    ch1[100:150, 100:150] = 1; ch2[200:260, 100:150] = 1  # uma mancha em cada passagem
    excl[140:150, 100:150] = 1; agua[300:310, :] = 1
    vazio = np.full((n, n), 255, np.uint8)
    itens = []
    for k, (c, x, w) in enumerate(((ch1, excl, agua), (ch2, base, agua), (vazio, vazio, vazio))):
        nomes = dict(ensemble_flood_extent=c, exclusion_mask=x, ensemble_water_extent=np.maximum(w, c))
        itens.append(dict(id=f"ENSEMBLE_FLOOD_2023090{k + 1}T000000_VV", assets={
            q: dict(href=_tif(tmp_path / f"{q}_{k}.tif", v, "EPSG:4326", tr, 255)) for q, v in nomes.items()}))
    monkeypatch.setattr(sources30, "_stac", lambda *a: itens)
    monkeypatch.setattr(sources30, "_baixa", lambda url, pasta: url)
    cheia, normal, visto, info = sources30.gfm(g, "2023-09-01", "2023-09-03", str(tmp_path / "x"))
    assert info["passagens"] == ["20230901", "20230902"]  # a cena vazia não conta
    area = lambda m: lc.km2_raster(m, g)
    px = (1 / 5400 * 111.32) ** 2 * np.cos(np.deg2rad(29.93))
    assert abs(area(cheia) / ((40 * 50 + 60 * 50) * px) - 1) < 0.05
    assert visto.all() and normal.any() and not (normal & cheia).any()


def test_baixa_uma_vez_e_tenta_de_novo(tmp_path, monkeypatch):
    import requests
    chamadas = []

    class R:
        content = b"abc"
        def raise_for_status(self): pass

    def get(url, timeout):
        chamadas.append(url)
        if len(chamadas) == 1:
            raise requests.ConnectionError
        return R()
    monkeypatch.setattr(requests, "get", get)
    p = sources30._baixa("https://exemplo/a.tif", str(tmp_path))
    assert open(p, "rb").read() == b"abc" and len(chamadas) == 2
    sources30._baixa("https://exemplo/a.tif", str(tmp_path))
    assert len(chamadas) == 2 and os.listdir(tmp_path) == ["a.tif"]
