"""Fontes públicas na grade regional de 30 m (1"), usadas pelo data_static_30m.py.

Como em sources.py, tudo é lido por HTTP só na janela da bacia, sem baixar os arquivos inteiros.
"""
import logging, os
from concurrent.futures import ThreadPoolExecutor
import numba
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from rasterio.windows import Window
from .sources import WORLDCOVER, _ew, _ns

log = logging.getLogger(__name__)
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.vrt,.zip",
           GDAL_HTTP_MAX_RETRY="6", GDAL_HTTP_RETRY_DELAY="2", GDAL_HTTP_TIMEOUT="120", VSI_CACHE="TRUE")
ANADEM = "/vsicurl/https://metadados.snirh.gov.br/files/anadem_v1_tiles/anadem_v1_{t}.tif"
GLO30 = "/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{n}/{n}.tif"
FABDEM = "/vsizip//vsicurl/https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/{z}_FABDEM_V1-2.zip/{t}_FABDEM_V1-2.tif"
WC_URL = ("/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
          "ESA_WorldCover_10m_2021_v200_{la}{lo}_Map.tif")
WC_DEG = 12000   # pixels por grau do WorldCover (10 m)
SOIL250 = "/vsicurl/https://files.isric.org/soilgrids/latest/data/{v}/{v}_{d}_mean.vrt"
GSW = "/vsicurl/https://storage.googleapis.com/global-surface-water/downloads2021/occurrence/occurrence_{lo}_{la}v1_4_2021.tif"
S2_STAC = "https://earth-search.aws.element84.com/v1/search"
GFM_STAC = "https://stac.eodc.eu/api/v1/search"
BHO6 = "/vsicurl/https://metadados.snirh.gov.br/files/32e309da-a8c1-443f-90ac-0cd79ce6a33d/"  # bacias da ANA, Brasil inteiro
RIOS_ANA = "https://www.snirh.gov.br/arcgis/rest/services/SPR/BHO2017_5K_TRECHODRENAGEM/FeatureServer/0/query"
PREDIOS = "https://storage.googleapis.com/open-buildings-temporal-data/"
PREDIOS_LISTA = "https://storage.googleapis.com/storage/v1/b/open-buildings-temporal-data/o"


def _blocks(h, w, size=1024):
    return [(r, c, min(size, h - r), min(size, w - c)) for r in range(0, h, size) for c in range(0, w, size)]


def _warp_tiles(urls, grid, workers, resampling=Resampling.bilinear, missing_ok=False, onde=None):
    """Reprojeta os arquivos para a grade, em blocos e em paralelo; o primeiro com dado vale. Com a máscara onde,
    só lê os blocos que têm pixels marcados."""
    out = np.full((grid.height, grid.width), np.nan, np.float32)

    def one(url, b):
        r, c, h, w = b
        with rasterio.Env(**ENV):
            with rasterio.open(url) as src, WarpedVRT(src, crs="EPSG:4326", transform=grid.transform, width=grid.width,
                                                      height=grid.height, resampling=resampling, nodata=-9999,
                                                      dtype="float32") as v:
                return b, v.read(1, window=Window(c, r, w, h))

    for url in urls:
        try:
            with rasterio.Env(**ENV), rasterio.open(url) as src:
                x0, y0, x1, y1 = transform_bounds(src.crs, "EPSG:4326", *src.bounds, densify_pts=50)
        except rasterio.errors.RasterioIOError:
            if missing_ok:  # oceano: o tile não existe
                continue
            raise
        r0, r1, c0, c1 = grid.window(x0, y0, x1, y1)
        bl = [(r0 + r, c0 + c, h, w) for r, c, h, w in _blocks(r1 - r0, c1 - c0)]
        if onde is not None:
            bl = [b for b in bl if onde[b[0]:b[0] + b[2], b[1]:b[1] + b[3]].any()]
        bl = [b for b in bl if np.isnan(out[b[0]:b[0] + b[2], b[1]:b[1] + b[3]]).any()]  # o que falta preencher
        with ThreadPoolExecutor(workers) as ex:
            for (r, c, h, w), a in ex.map(lambda b: one(url, b), bl):
                dst = out[r:r + h, c:c + w]
                m = np.isnan(dst) & (a > -9000) & np.isfinite(a)
                dst[m] = a[m]
        log.info("%s: %d blocos", "/".join(url.split("/")[-2:]), len(bl))
    return out


def anadem(grid, tiles=("22J", "21J"), workers=12):
    """ANADEM v1.0 (UFRGS/ANA, CC BY 4.0): terreno sem o viés da vegetação, EGM2008, bilinear para a grade."""
    return _warp_tiles([ANADEM.format(t=t) for t in tiles], grid, workers)


def glo30(grid, workers=12, onde=None):
    """Copernicus DEM GLO-30, a reserva do ANADEM. Já vem em 1"."""
    w, s, e, n = grid.bounds
    names = [f"Copernicus_DSM_COG_10_{_ns(la)}_00_{_ew(lo)}_00_DEM" for la in range(int(np.floor(s)), int(np.ceil(n)))
             for lo in range(int(np.floor(w)), int(np.ceil(e)))]
    return _warp_tiles([GLO30.format(n=x) for x in names], grid, workers, missing_ok=True, onde=onde)


def fabdem(grid, pasta):
    """FABDEM V1-2 (Bristol, CC BY-NC-SA 4.0), só para comparar com o ANADEM: nada derivado dele é publicado. Copia para
    pasta os quadros de 1°, de dentro dos pacotes de 10° (~0,8 GB) e sem baixar o pacote."""
    w, s, e, n = np.round(grid.bounds, 3); os.makedirs(pasta, exist_ok=True)

    def quadro(la, lo):
        t = f"{_ns(la)}{_ew(lo)}"; f = f"{pasta}/{t}.tif"; a, b = la // 10 * 10, lo // 10 * 10
        if not os.path.exists(f):
            with rasterio.Env(**ENV), rasterio.open(FABDEM.format(z=f"{_ns(a)}{_ew(b)}-{_ns(a + 10)}{_ew(b + 10)}", t=t)) as src:
                v = src.read(1)  # de uma vez: ler aos pedaços descompacta o quadro de novo a cada pedaço
                with rasterio.open(f + ".tmp", "w", driver="GTiff", height=src.height, width=src.width, count=1, dtype=v.dtype,
                                   crs=src.crs, transform=src.transform, nodata=src.nodata, tiled=True, compress="deflate") as d:
                    d.write(v, 1)
            os.replace(f + ".tmp", f)
        return f
    with ThreadPoolExecutor(4) as ex:
        urls = list(ex.map(lambda q: quadro(*q), [(la, lo) for la in range(int(np.floor(s)), int(np.ceil(n)))
                                                  for lo in range(int(np.floor(w)), int(np.ceil(e)))]))
    return _warp_tiles(urls, grid, 12)


# ---------- rios e bacias da ANA ----------
def _bho(arquivo, sql):
    """Consulta a um arquivo nacional da BHO 6, pela rede: só as páginas usadas são lidas."""
    import pyogrio
    pyogrio.set_gdal_config_options(dict(CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".gpkg", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_CHUNK_SIZE="16384",
                                         CPL_VSIL_CURL_CACHE_SIZE="200000000", GDAL_HTTP_MAX_RETRY="6", GDAL_HTTP_RETRY_DELAY="2", GDAL_HTTP_TIMEOUT="60"))
    return pyogrio.read_dataframe(BHO6 + arquivo + ".gpkg", sql=sql, sql_dialect="SQLITE")


def bacia_ana(codigo, lon, lat):
    """Limite de uma bacia pelo código de Otto Pfafstetter, da BHO 6 da ANA: o nível é o número de algarismos (1 a 7). lon e lat:
    um ponto perto dela, porque só o índice espacial evita ler o arquivo nacional inteiro."""
    n = f"geoft_bho_ach_otto_nivel_{len(codigo):02d}"; d = 0.02
    i = _bho(n, f"SELECT id FROM rtree_{n}_geom WHERE maxx >= {lon - d} AND minx <= {lon + d} AND maxy >= {lat - d} AND miny <= {lat + d}")["id"]
    g = _bho(n, f"SELECT * FROM {n} WHERE fid IN ({','.join(map(str, i))})"); g = g[g.wts_cd_pfafstetterbasin == codigo]; assert len(g) == 1, f"bacia {codigo} não encontrada perto do ponto"
    return g.to_crs("EPSG:4326")


def rios_ana(caixa, lote=250):
    """Rios com 5 km² ou mais de bacia que tocam a caixa (W S E N), com a área a montante de cada trecho: BHO 2017 5K, do serviço de
    mapas da ANA. A BHO 6 tem os mesmos rios com mais detalhe, mas só num arquivo nacional de 4 GB em ordem embaralhada."""
    import geopandas as gpd, requests, time
    from shapely.geometry import MultiLineString

    def pede(**k):
        erro = None
        for t in range(5):
            try:
                r = requests.post(RIOS_ANA, data=dict(k, f="json"), timeout=60); j = r.json(); erro = j.get("error")
                if not erro:
                    return j
            except (requests.RequestException, ValueError) as e:
                erro = e
            time.sleep(2 * t + 1)
        raise RuntimeError(f"serviço de rios da ANA: {erro}")
    ids = sorted(pede(where="1=1", geometry=",".join(map(str, caixa)), geometryType="esriGeometryEnvelope", inSR=4326, spatialRel="esriSpatialRelIntersects", returnIdsOnly="true")["objectIds"])
    with ThreadPoolExecutor(4) as ex:
        fs = [f for x in ex.map(lambda i: pede(objectIds=",".join(map(str, ids[i:i + lote])), outFields="COTRECHO,COBACIA,NORIOCOMP,NUAREAMONT", outSR=4326)["features"], range(0, len(ids), lote)) for f in x]
    assert len(fs) == len(ids) > 0, "a leitura dos rios da ANA veio incompleta"
    return gpd.GeoDataFrame([{k.lower(): v for k, v in f["attributes"].items()} for f in fs], geometry=[MultiLineString(f["geometry"]["paths"]) for f in fs], crs="EPSG:4326")


def celula_s2(lat, lon):
    """Número de 64 bits da menor célula S2 (a divisão do globo usada pelo Google) em cada ponto. lat e lon: vetores em graus."""
    la, lo = np.deg2rad(np.atleast_1d(np.asarray(lat, np.float64))), np.deg2rad(np.atleast_1d(np.asarray(lon, np.float64)))
    p = np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)]); eixo = np.abs(p).argmax(0); x, y, z = p
    face = eixo + 3 * (np.take_along_axis(p, eixo[None], 0)[0] < 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        u = np.choose(face, [y / x, -x / y, -x / z, z / x, z / y, -y / z]); v = np.choose(face, [z / x, z / y, -y / z, y / x, -x / y, -x / z])
    ij = [np.clip(np.floor(np.where(w >= 0, 0.5 * np.sqrt(1 + 3 * np.maximum(w, 0)), 1 - 0.5 * np.sqrt(1 - 3 * np.minimum(w, 0))) * 2 ** 30), 0, 2 ** 30 - 1).astype(np.int64) for w in (u, v)]
    ordem = np.array([[0, 1, 3, 2], [0, 3, 1, 2], [2, 3, 1, 0], [2, 1, 3, 0]]); gira = np.array([1, 0, 0, 3])  # curva de Hilbert
    o = face & 1; c = face.astype(np.uint64)
    for b in range(29, -1, -1):
        q = ordem[o, 2 * (ij[0] >> b & 1) + (ij[1] >> b & 1)]; c = c << np.uint64(2) | q.astype(np.uint64); o = o ^ gira[q]
    return c << np.uint64(1) | np.uint64(1)


def _predios_quadros(grid, ano, ex):
    """Arquivos do Open Buildings 2.5D que tocam a grade, com o limite (W S E N) de cada um. Cada pasta é uma célula S2: lista
    as que contêm algum ponto de uma malha de 0,02 grau sobre a grade."""
    import requests

    def lista(**k):
        itens, pastas, tok = [], [], None
        while True:
            r = requests.get(PREDIOS_LISTA, params=dict(k, maxResults=1000, **({"pageToken": tok} if tok else {})), timeout=60)
            r.raise_for_status(); j = r.json(); tok = j.get("nextPageToken")
            itens += [i["name"] for i in j.get("items", []) if i["name"].endswith(".tif")]; pastas += j.get("prefixes", [])
            if not tok:
                return itens, pastas

    def limite(n):
        with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + PREDIOS + n) as s:
            return n, transform_bounds(s.crs, "EPSG:4326", *s.bounds)

    w, s, e, n = grid.bounds; k = max(int(np.ceil(max(e - w, n - s) / 0.02)), 1) + 1
    LO, LA = np.meshgrid(np.linspace(w, e, k), np.linspace(s, n, k)); pontos = np.unique(celula_s2(LA.ravel(), LO.ravel()))
    comeco = sorted({f"{int(c):016x}"[:2] for c in pontos})

    def dentro(p):
        c = int(p.split("/")[2].split("_")[0].ljust(16, "0"), 16); meia = (c & -c) - 1
        return np.searchsorted(pontos, np.uint64(c + meia), "right") > np.searchsorted(pontos, np.uint64(c - meia))
    pastas = [p for x in ex.map(lambda c: lista(prefix=f"v1/geotiffs/{c}", delimiter="/")[1], comeco) for p in x if ano in p and dentro(p)]
    todos = [i for x, _ in ex.map(lambda p: lista(prefix=p), pastas) for i in x]
    return [(i, b) for i, b in ex.map(limite, todos) if b[0] < e and b[2] > w and b[1] < n and b[3] > s]


def predios(grid, onde, ano="2022_06_30", passo=32, workers=24):
    """Altura média das construções em cada pixel (m; 0 = nada construído), do Google Open Buildings 2.5D (CC BY 4.0).
    onde: máscara do que interessa; só lê os quadros que a tocam. passo: lê a visão geral de 0,5 m x passo."""
    from rasterio.warp import reproject
    out = np.zeros((grid.height, grid.width), np.float32); lido = np.zeros(out.shape, np.float32)

    def um(q):
        n, b = q; r0, r1, c0, c1 = grid.window(*b)
        with rasterio.Env(**ENV), rasterio.open("/vsicurl/" + PREDIOS + n) as s:
            h, p = s.read((2, 3), out_shape=(2, s.height // passo, s.width // passo)); ok = p > -90  # -99 = sem dado
            t = s.transform * s.transform.scale(s.width / h.shape[1], s.height / h.shape[0]); v = []
            for x in (np.where(ok, np.maximum(h, 0), 0), ok):
                y = np.zeros((r1 - r0, c1 - c0), np.float32)
                reproject(x.astype(np.float32), y, src_transform=t, src_crs=s.crs, dst_crs="EPSG:4326", resampling=Resampling.average,
                          dst_transform=rasterio.transform.from_origin(grid.west + c0 * grid.res, grid.north - r0 * grid.res, grid.res, grid.res))
                v.append(np.nan_to_num(y))
        return (slice(r0, r1), slice(c0, c1)), v

    with ThreadPoolExecutor(workers) as ex:
        qs = []
        for q in _predios_quadros(grid, ano, ex):
            r0, r1, c0, c1 = grid.window(*q[1])
            if onde[r0:r1, c0:c1].any():
                qs.append(q)
        log.info("Open Buildings: %d quadros com construção", len(qs))
        for j, (h, k) in ex.map(um, qs):
            m = k > lido[j]; out[j][m] = h[m]; lido[j][m] = k[m]
    return out, float((lido[onde] > 0).mean()), len(qs)


@numba.njit(parallel=True, cache=True)
def _class_percent(wc, lut, n, H, W):
    """Percentual exato de cada classe por pixel de 1". Cada pixel de saída cobre 10/3 pixels do WorldCover:
    em terços de pixel, 10 unidades de saída contra 3 de entrada, e os pesos somam 100."""
    out = np.zeros((n, H, W), np.uint8)
    val = np.zeros((H, W), np.uint8)
    for i in numba.prange(H):
        ui = 10 * i
        for j in range(W):
            uj = 10 * j
            for a in range(ui // 3, (ui + 9) // 3 + 1):
                wa = min(3 * a + 3, ui + 10) - max(3 * a, ui)
                for b in range(uj // 3, (uj + 9) // 3 + 1):
                    v = wc[a, b]
                    if v == 0:
                        continue
                    p = wa * (min(3 * b + 3, uj + 10) - max(3 * b, uj))
                    val[i, j] += p
                    k = lut[v]
                    if k >= 0:
                        out[k, i, j] += p
    return out, val


def worldcover_percent(grid, workers=12):
    """ESA WorldCover 2021 (10 m) em percentual por classe (0 a 100, uint8) e o percentual com dado."""
    names = list(WORLDCOVER)
    w, s, e, n = grid.bounds
    c0, r0 = round((w + 180) * WC_DEG), round((90 - n) * WC_DEG)  # origem em pixels globais do WorldCover
    H, W = -(-grid.height * 10 // 3), -(-grid.width * 10 // 3)
    wc = np.zeros((H, W), np.uint8)
    jobs = []
    for la in range(int(np.floor(s / 3) * 3), int(np.ceil(n)), 3):
        for lo in range(int(np.floor(w / 3) * 3), int(np.ceil(e)), 3):
            tr, tc = (90 - (la + 3)) * WC_DEG, (lo + 180) * WC_DEG  # canto noroeste do tile
            a0, a1 = max(r0, tr) - tr, min(r0 + H, tr + 3 * WC_DEG) - tr
            b0, b1 = max(c0, tc) - tc, min(c0 + W, tc + 3 * WC_DEG) - tc
            if a1 <= a0 or b1 <= b0:
                continue
            url = WC_URL.format(la=_ns(la), lo=_ew(lo))
            for a in range(a0 // 2048 * 2048, a1, 2048):  # alinhado aos blocos do COG
                for b in range(b0 // 2048 * 2048, b1, 2048):
                    x0, x1, y0, y1 = max(a, a0), min(a + 2048, a1), max(b, b0), min(b + 2048, b1)
                    jobs.append((url, x0, x1, y0, y1, x0 + tr - r0, y0 + tc - c0))

    def one(j):
        url, x0, x1, y0, y1, dr, dc = j
        with rasterio.Env(**ENV), rasterio.open(url) as src:
            wc[dr:dr + x1 - x0, dc:dc + y1 - y0] = src.read(1, window=Window(y0, x0, y1 - y0, x1 - x0))

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, jobs))
    log.info("WorldCover: %d blocos lidos", len(jobs))
    lut = np.full(256, -1, np.int8)
    for k, nm in enumerate(names):
        lut[WORLDCOVER[nm]] = k
    pct, val = _class_percent(wc, lut, len(names), grid.height, grid.width)
    return names, pct, val


def fill_nearest(a):
    """Preenche os buracos com o vizinho válido mais próximo; devolve (camada, fração preenchida)."""
    from scipy import ndimage as ndi
    bad = ~np.isfinite(a)
    if not bad.any():
        return a, 0.0
    idx = ndi.distance_transform_edt(bad, return_distances=False, return_indices=True)
    return a[tuple(idx)], float(bad.mean())


def soilgrids250(var, grid, depths=("0-5cm", "5-15cm", "15-30cm"), pad=0.1):
    """SoilGrids 2.0 (250 m), média de 0 a 30 cm ponderada pela espessura, bilinear para a grade.
    O SoilGrids não tem dado em água e em parte das cidades: usa o vizinho mais próximo, ainda a 250 m."""
    from rasterio.warp import reproject
    from rasterio.windows import from_bounds
    thick = {"0-5cm": 5, "5-15cm": 10, "15-30cm": 15}
    w, s, e, n = grid.bounds

    def janela(src):
        b = transform_bounds("EPSG:4326", src.crs, w - pad, s - pad, e + pad, n + pad)
        return from_bounds(*b, transform=src.transform).round_offsets().round_lengths()

    with rasterio.Env(**ENV), rasterio.open(SOIL250.format(v=var, d=depths[0])) as src:
        win = janela(src); tr, crs = src.window_transform(win), src.crs
    lay = {d: np.zeros((win.height, win.width), np.float32) for d in depths}

    def one(j):  # o VRT aponta para milhares de arquivos pequenos: em fila, a espera da rede domina
        d, (r, c, h, k) = j
        with rasterio.Env(**ENV), rasterio.open(SOIL250.format(v=var, d=d)) as src:
            lay[d][r:r + h, c:c + k] = src.read(1, window=Window(win.col_off + c, win.row_off + r, k, h))

    with ThreadPoolExecutor(12) as ex:
        list(ex.map(one, [(d, b) for d in depths for b in _blocks(win.height, win.width, 450)]))
    acc = 0.0
    for d in depths:
        a = lay[d]; a[a <= 0] = np.nan
        acc = acc + a * thick[d]
    src250, filled = fill_nearest(acc / sum(thick[d] for d in depths))
    out = np.full((grid.height, grid.width), np.nan, np.float32)
    reproject(src250, out, src_transform=tr, src_crs=crs, dst_transform=grid.transform, dst_crs="EPSG:4326",
              resampling=Resampling.bilinear, src_nodata=np.nan, dst_nodata=np.nan, num_threads=8)
    return out, filled


def gsw_occurrence(grid, workers=12):
    """JRC Global Surface Water 1984-2021: % do tempo com água (0 a 100); NaN onde não há dado (mar aberto)."""
    w, s, e, n = grid.bounds
    urls = [GSW.format(lo=_ew(lo).lstrip("EW0") + _ew(lo)[0], la=_ns(la).lstrip("NS0") + _ns(la)[0])
            for la in range(int(np.ceil(n / 10) * 10), int(np.floor(s / 10) * 10), -10)
            for lo in range(int(np.floor(w / 10) * 10), int(np.ceil(e / 10) * 10), 10)]
    a = _warp_tiles(urls, grid, workers, Resampling.nearest)
    a[a > 100] = np.nan
    return a


def _stac(url, colecao, grid, inicio, fim):
    import requests
    out, corpo = [], dict(collections=[colecao], bbox=list(grid.bounds), limit=200,
                          datetime=f"{inicio}T00:00:00Z/{fim}T23:59:59Z")
    while url:
        r = requests.post(url, json=corpo, timeout=120); r.raise_for_status(); j = r.json()
        out += j["features"]
        prox = [x for x in j.get("links", []) if x["rel"] == "next"] if j["features"] else []
        url = prox[0]["href"] if prox else None
        if prox:
            corpo = {**corpo, **prox[0].get("body", {})}
    return out


def sentinel2_scl(grid, dia, workers=12):
    """Classificação de cena do Sentinel-2 L2A (nuvem, sombra, água...) de um dia; 0 = sem imagem."""
    itens = _stac(S2_STAC, "sentinel-2-l2a", grid, dia, dia)
    a = _warp_tiles(["/vsicurl/" + f["assets"]["scl"]["href"] for f in itens], grid, workers, Resampling.nearest)
    return np.nan_to_num(a).astype(np.uint8), [f["id"] for f in itens]


def _baixa(url, pasta):
    """Baixa um arquivo pequeno para a pasta, uma vez só."""
    import requests
    p = os.path.join(pasta, url.split("/")[-1])
    for k in range(4):
        if os.path.exists(p):
            return p
        try:
            r = requests.get(url, timeout=(15, 90)); r.raise_for_status()
            with open(p + ".tmp", "wb") as f:
                f.write(r.content)
            os.replace(p + ".tmp", p)
        except requests.RequestException:
            if k == 3:
                raise
    return p


def gfm(grid, inicio, fim, pasta):
    """Copernicus GFM (Sentinel-1, 20 m): cheia, água normal e área observada de todas as passagens do período.

    Devolve (cheia, agua, visto, info). A cheia já vem sem a água permanente e sazonal; visto exclui a máscara em que
    o radar não enxerga água (cidade, mata densa, encosta). info traz a área de cheia no arquivo de origem e na
    grade, somando as cenas, para a conferência. Poucas conexões de propósito: o servidor da EODC fica lento."""
    from rasterio.warp import transform
    os.makedirs(pasta, exist_ok=True)
    camadas = ("ensemble_flood_extent", "exclusion_mask", "ensemble_water_extent")
    itens = sorted(_stac(GFM_STAC, "GFM", grid, inicio, fim), key=lambda f: f["id"])
    with ThreadPoolExecutor(4) as ex:
        arq = list(ex.map(lambda u: _baixa(u, pasta), [f["assets"][c]["href"] for f in itens for c in camadas]))
    forma = (grid.height, grid.width)
    cheia, agua, visto = (np.zeros(forma, bool) for _ in range(3))
    km2 = ((grid.res * 111.32) ** 2 * np.cos(np.deg2rad(grid.lonlat()[1])))
    w, s, e, n = grid.bounds

    def uma(k):
        fs = arq[3 * k:3 * k + 3]
        with rasterio.open(fs[0]) as a, rasterio.open(fs[1]) as b:
            z = a.read(1); m = (z == 1) & (b.read(1) == 0)
            if not (z != 255).any():
                return None
            r, c = np.nonzero(m); x, y = a.transform * (c + 0.5, r + 0.5)
            lo, la = (np.array(v) for v in transform(a.crs, "EPSG:4326", x, y)) if len(r) else (np.empty(0), np.empty(0))
            orig = float(((lo >= w) & (lo < e) & (la > s) & (la <= n)).sum() * abs(a.transform.a * a.transform.e) / 1e6)
            jan = grid.window(*transform_bounds(a.crs, "EPSG:4326", *a.bounds, densify_pts=50))
        del z, m
        r0, r1, c0, c1 = jan; v = []
        for f in fs:
            with rasterio.open(f) as d, WarpedVRT(d, crs="EPSG:4326", transform=grid.transform, width=grid.width,
                                                  height=grid.height, resampling=Resampling.nearest, nodata=255) as q:
                v.append(q.read(1, window=Window(c0, r0, c1 - c0, r1 - r0)))
        ok = (v[0] != 255) & (v[1] == 0)
        return (slice(r0, r1), slice(c0, c1)), ok, ok & (v[0] == 1), (v[2] == 1) & (v[0] != 1), orig

    info = dict(cenas=[], cheia_km2_origem=0.0, cheia_km2_grade=0.0)
    with ThreadPoolExecutor(3) as ex:
        for f, t in zip(itens, ex.map(uma, range(len(itens)))):
            if t is None:
                continue
            j, ok, ch, ag, orig = t
            visto[j] |= ok; cheia[j] |= ch; agua[j] |= ag
            info["cenas"].append(f["id"]); info["cheia_km2_origem"] += orig
            info["cheia_km2_grade"] += float((ch.sum(1) * km2[j[0]]).sum())
    info["passagens"] = sorted({c.split("_")[2][:8] for c in info["cenas"]})
    return cheia, agua & ~cheia, visto, info
