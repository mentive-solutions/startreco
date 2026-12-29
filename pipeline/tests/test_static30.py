"""Grade regional de 30 m, fração do WorldCover e drenagem com o pyflwdir (dados sintéticos, sem rede)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest
from startreco import hydro, hydro30, sources30
from startreco.grid import BLOCO, GRID, GRID_GUAIBA, Grid

BACIA = (-54.549, -30.807, -49.920, -28.139)  # caixa da RH Guaíba (SEMA-RS)


def _grid(h, w):
    return Grid(west=-52.0, north=-29.0, res=1 / 3600, width=w, height=h)


def test_grade_regional_cobre_a_bacia_em_blocos():
    w, s, e, n = GRID_GUAIBA.bounds
    assert w <= BACIA[0] - 0.2 and s <= BACIA[1] - 0.2 and e >= BACIA[2] + 0.2 and n >= BACIA[3] + 0.2
    assert GRID_GUAIBA.width % BLOCO == 0 and GRID_GUAIBA.height % BLOCO == 0
    assert GRID_GUAIBA.res == 1 / 3600
    p = GRID_GUAIBA.profile()
    assert (p["blockxsize"], p["blockysize"], p["crs"]) == (BLOCO, BLOCO, "EPSG:4326")


def test_grade_nacional_nao_mudou():
    assert (GRID.width, GRID.height, GRID.res, GRID.west, GRID.north) == (4800, 4740, 1 / 120, -74.0, 5.5)


def test_percentual_por_classe_e_exato():
    """Compara com a conta direta: cada pixel do WorldCover vira 3 × 3 e cada pixel de 1" soma 10 × 10."""
    rng = np.random.default_rng(0)
    H, W = 6, 9
    wc = rng.choice([0, 10, 50, 80], size=(20, 30)).astype(np.uint8)
    lut = np.full(256, -1, np.int8); lut[10], lut[50], lut[80] = 0, 1, 2
    pct, val = sources30._class_percent(wc, lut, 3, H, W)
    fino = np.kron(wc, np.ones((3, 3), np.uint8))
    soma = lambda m: m.reshape(H, 10, W, 10).sum((1, 3))
    for k, v in enumerate((10, 50, 80)):
        assert np.array_equal(pct[k], soma(fino == v))
    assert np.array_equal(val, soma(fino > 0)) and np.array_equal(pct.sum(0), val)


def test_buraco_recebe_o_vizinho_mais_proximo():
    a = np.array([[1.0, np.nan, np.nan, 9.0]], np.float32)
    f, frac = sources30.fill_nearest(a)
    assert f.tolist() == [[1.0, 1.0, 9.0, 9.0]] and frac == 0.5


def test_declividade_igual_a_da_grade_nacional():
    """A conta em faixas tem de dar o mesmo que o np.gradient da camada inteira, inclusive na emenda."""
    g = _grid(1100, 40)
    dem = np.random.default_rng(1).normal(100, 5, (1100, 40)).astype(np.float32)
    _, lat = g.lonlat()
    gy, gx = np.gradient(dem)
    m = g.res * 111320
    ref = np.degrees(np.arctan(np.hypot(gx / (m * np.cos(np.deg2rad(lat)))[:, None], gy / m)))
    assert np.allclose(hydro30.slope_deg(dem, g), ref, atol=1e-3)


def _vale(h=80, w=61):
    """Vale em V que desce para o sul, com o rio na coluna do meio."""
    r, c = np.mgrid[0:h, 0:w]
    return (200.0 - 0.5 * r + 1.0 * np.abs(c - w // 2)).astype(np.float32)


def test_drenagem_do_vale():
    pytest.importorskip("pyflwdir")
    dem = _vale(); g = _grid(*dem.shape); land = np.isfinite(dem)
    flw, d8 = hydro30.flow(dem, g)
    area = hydro30.cell_area_km2(g)
    assert np.allclose(area[:, None], hydro.pixel_area_km2(g), rtol=1e-5)
    acc = hydro30.accumulate(flw, None, area, land)
    assert int(np.argmax(acc[-2])) == 30  # o rio fica no fundo do vale
    stream = acc >= 0.2 * acc.max()
    h = hydro30.hand(flw, d8, dem, stream, g)
    assert h[stream].max() == 0 and h.min() >= 0
    # o vizinho mais baixo é o da diagonal: 10 colunas (10 m) e 10 linhas (5 m) até o rio
    assert abs(h[60, 40] - 15.0) < 1e-3
    media = hydro30.accumulate(flw, np.full(dem.shape, 7.0, np.float32), area, land) / acc
    assert np.allclose(media, 7.0, atol=1e-6)


def test_aterro_nao_zera_o_hand_a_montante():
    """Um aterro de 5 m cruza o rio. No relevo preenchido, o vale acima dele viraria um plano de HAND zero."""
    pytest.importorskip("pyflwdir")
    dem = _vale(); g = _grid(*dem.shape)
    dem[60, :] = np.maximum(dem[60, :], dem[60, 30] + 5.0)
    flw, d8 = hydro30.flow(dem, g)
    acc = hydro30.accumulate(flw, None, hydro30.cell_area_km2(g), np.isfinite(dem))
    h = hydro30.hand(flw, d8, dem, acc >= 0.2 * acc.max(), g)
    rio = acc >= 0.2 * acc.max()
    assert rio[40:79, 30].all() and rio[40:79].sum() == 39  # o rio não sai do fundo do vale
    assert h[56, 34] >= 4.0  # 4 colunas (4 m) ao lado do rio, logo acima do aterro


def test_guia_leva_o_rio_ao_leito_mapeado_sem_mudar_o_hand():
    """Numa planície lisa o relevo não diz onde é o leito: vale o rio mapeado. O rebaixo não entra na cota."""
    pytest.importorskip("pyflwdir")
    r, c = np.mgrid[0:80, 0:61]
    dem = (50.0 - 0.1 * r).astype(np.float32); g = _grid(*dem.shape)
    guia = np.zeros_like(dem); guia[:, 20] = 3.0
    flw, d8 = hydro30.flow(dem, g, guia)
    acc = hydro30.accumulate(flw, None, hydro30.cell_area_km2(g), np.isfinite(dem))
    rio = acc >= 0.2 * acc.max()
    assert rio[40:79, 20].all() and rio[40:79].sum() == 39
    h = hydro30.hand(flw, d8, dem, rio, g)
    assert h[60, 10:31].max() <= 1.0 + 1e-3  # 10 colunas em diagonal descem 1 m; com o rebaixo dariam 4 m


def test_mar_fica_sem_dado_e_bacia_fecha_no_exutorio():
    pytest.importorskip("pyflwdir")
    dem = _vale(); dem[70:, :] = np.nan
    g = _grid(*dem.shape); land = np.isfinite(dem); area = hydro30.cell_area_km2(g)
    flw, d8 = hydro30.flow(dem, g)
    acc = hydro30.accumulate(flw, None, area, land)
    assert np.isnan(hydro30.hand(flw, d8, dem, (acc > 0.01) & land, g)[70:]).all()
    lon, lat = g.lonlat()
    r, c = hydro30.outlet(np.where(land, acc, 0), g, lon[30], lat[69], raio_km=0.2)
    m = hydro30.upstream_mask(flw, r, c, dem.shape)
    assert abs((m * area[:, None]).sum() - acc[r, c]) < 1e-6 and not m[70:].any()


def test_celula_s2_de_lugares_conhecidos():
    """Códigos públicos das células S2: Nova York 89c25, Paris 47e66, Londres 48760, São Francisco 80858."""
    pytest.importorskip("rasterio")
    from startreco import sources30
    c = sources30.celula_s2([40.7128, 48.8566, 51.5074, 37.7749], [-74.0060, 2.3522, -0.1278, -122.4194])
    assert [f"{int(x):016x}"[:5] for x in c] == ["89c25", "47e66", "48760", "80858"]
    assert {f"{int(x):016x}"[0] for x in sources30.celula_s2([-30.03, -8.05, -12.97], [-51.23, -34.9, -38.5])} <= {"0", "8", "9"}
