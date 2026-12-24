"""Leitura das fontes públicas direto para a grade do StarTreco.

Todas as fontes aqui são COGs servidos por HTTP com visões reduzidas (overviews), então
lemos só a resolução de que precisamos, sem baixar os arquivos inteiros.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import rasterio
from rasterio.enums import Resampling
from .grid import GRID

log = logging.getLogger(__name__)
PX = int(round(1 / GRID.res))  # pixels por grau (120)
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
           GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2", VSI_CACHE="TRUE")


def _tiles(step, grid=GRID):
    w, s, e, n = grid.bounds
    lats = range(int(np.floor(s / step) * step), int(np.ceil(n)), step)
    lons = range(int(np.floor(w / step) * step), int(np.ceil(e)), step)
    return [(la, lo) for la in lats for lo in lons]


def _place(out, block, lat0, lon0, size_deg, grid=GRID):
    """Coloca um bloco (canto sudoeste lat0, lon0) na matriz da grade."""
    r0 = int(round((grid.north - (lat0 + size_deg)) / grid.res)); c0 = int(round((lon0 - grid.west) / grid.res))
    h, w = block.shape[-2:]
    rr0, cc0 = max(r0, 0), max(c0, 0)
    rr1, cc1 = min(r0 + h, grid.height), min(c0 + w, grid.width)
    if rr1 <= rr0 or cc1 <= cc0:
        return
    out[..., rr0:rr1, cc0:cc1] = block[..., rr0 - r0:rr1 - r0, cc0 - c0:cc1 - c0]


def _ns(v):
    return f"{'N' if v >= 0 else 'S'}{abs(v):02d}"


def _ew(v):
    return f"{'E' if v >= 0 else 'W'}{abs(v):03d}"


def copernicus_dem(workers=16, grid=GRID):
    """Copernicus DEM GLO-90 (AWS Open Data), média para 30". Oceano = NaN."""
    out = np.full((grid.height, grid.width), np.nan, np.float32)

    def one(t):
        la, lo = t
        name = f"Copernicus_DSM_COG_30_{_ns(la)}_00_{_ew(lo)}_00_DEM"
        url = f"/vsicurl/https://copernicus-dem-90m.s3.amazonaws.com/{name}/{name}.tif"
        try:
            with rasterio.Env(**ENV), rasterio.open(url) as src:
                return t, src.read(1, out_shape=(PX, PX), resampling=Resampling.average).astype(np.float32)
        except rasterio.errors.RasterioIOError:
            return t, None  # oceano: o tile não existe

    with ThreadPoolExecutor(workers) as ex:
        n = 0
        for (la, lo), blk in ex.map(one, _tiles(1, grid)):
            if blk is not None:
                _place(out, blk, la, lo, 1, grid); n += 1
    log.info("Copernicus DEM: %d tiles", n)
    return out


WORLDCOVER = {"tree": [10], "shrub_grass": [20, 30], "crop": [40], "built": [50], "bare": [60],
              "water": [80], "wetland": [90, 95]}


def worldcover_fractions(workers=12, sub=4, grid=GRID):
    """ESA WorldCover 2021 (10 m), fração de cada classe em cada pixel de 30" (amostra sub×sub)."""
    names = list(WORLDCOVER)
    out = np.full((len(names), grid.height, grid.width), np.nan, np.float32)

    def one(t):
        la, lo = t
        url = (f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
               f"ESA_WorldCover_10m_2021_v200_{_ns(la)}{_ew(lo)}_Map.tif")
        n = 3 * PX
        try:
            with rasterio.Env(**ENV), rasterio.open(url) as src:
                a = src.read(1, out_shape=(n * sub, n * sub), resampling=Resampling.nearest)
        except rasterio.errors.RasterioIOError:
            return t, None
        valid = a > 0
        fr = np.zeros((len(names), n, n), np.float32)
        cnt = valid.reshape(n, sub, n, sub).sum((1, 3)).astype(np.float32)
        for k, nm in enumerate(names):
            m = np.isin(a, WORLDCOVER[nm])
            fr[k] = m.reshape(n, sub, n, sub).sum((1, 3)) / np.maximum(cnt, 1)
        fr[:, cnt == 0] = np.nan
        return t, fr

    with ThreadPoolExecutor(workers) as ex:
        for (la, lo), blk in ex.map(one, _tiles(3, grid)):
            if blk is not None:
                _place(out, blk, la, lo, 3, grid)
    return names, out


SOILGRIDS = "https://files.isric.org/soilgrids/latest/data_aggregated/1000m/{v}/{v}_{d}_mean_1000.tif"


def soilgrids(var, depths=("0-5cm", "5-15cm", "15-30cm"), grid=GRID):
    """SoilGrids 2.0 agregado a 1 km (projeção Homolosine), reprojetado para a grade.
    Retorna a média das camadas pedidas, em unidades do SoilGrids (g/kg para argila e areia)."""
    from rasterio.vrt import WarpedVRT
    acc, n = None, 0
    for d in depths:
        url = "/vsicurl/" + SOILGRIDS.format(v=var, d=d)
        with rasterio.Env(**ENV), rasterio.open(url) as src, WarpedVRT(
                src, crs="EPSG:4326", transform=grid.transform, width=grid.width, height=grid.height,
                resampling=Resampling.average) as vrt:
            a = vrt.read(1).astype(np.float32)
            a[a <= 0] = np.nan
        acc = a if acc is None else acc + a; n += 1
    return acc / n


GSW = ("https://storage.googleapis.com/global-surface-water/downloads2021/occurrence/"
       "occurrence_{lon}_{lat}v1_4_2021.tif")


def gsw_occurrence(workers=8, sub=4, episodic_max=75, grid=GRID):
    """JRC Global Surface Water 1984-2021 (ocorrência da água, 30 m), agregado para 30".

    Retorna (episodic, permanent, mean): fração de cada pixel com água às vezes (1..episodic_max %),
    fração com água quase sempre (> episodic_max %) e ocorrência média (%). Água "às vezes" é o
    sinal observado de área inundável que usamos como rótulo da U-Net."""
    out = np.full((3, grid.height, grid.width), np.nan, np.float32)
    w, s, e, n = grid.bounds
    tiles = [(la, lo) for la in range(int(np.floor(s / 10) * 10), int(np.ceil(n / 10) * 10), 10)
             for lo in range(int(np.floor(w / 10) * 10), int(np.ceil(e / 10) * 10), 10)]

    def one(t):
        la, lo = t  # canto sudoeste
        top = la + 10
        name = GSW.format(lon=f"{abs(lo)}{'W' if lo < 0 else 'E'}", lat=f"{abs(top)}{'S' if top < 0 else 'N'}")
        m = 10 * PX
        try:
            with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + name) as src:
                a = src.read(1, out_shape=(m * sub, m * sub), resampling=Resampling.nearest)
        except rasterio.errors.RasterioIOError:
            return t, None
        valid = a <= 100
        cnt = valid.reshape(m, sub, m, sub).sum((1, 3)).astype(np.float32)
        ep = ((a >= 1) & (a <= episodic_max)).reshape(m, sub, m, sub).sum((1, 3)) / np.maximum(cnt, 1)
        pm = ((a > episodic_max) & valid).reshape(m, sub, m, sub).sum((1, 3)) / np.maximum(cnt, 1)
        mean = np.where(valid, a, 0).reshape(m, sub, m, sub).sum((1, 3)) / np.maximum(cnt, 1)
        blk = np.stack([ep, pm, mean]).astype(np.float32)
        blk[:, cnt == 0] = np.nan
        return t, blk

    with ThreadPoolExecutor(workers) as ex:
        for (la, lo), blk in ex.map(one, tiles):
            if blk is not None:
                _place(out, blk, la, lo, 10, grid)
    return out
