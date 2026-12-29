"""Drenagem na grade de 30 m com o pyflwdir (o pysheds do hydro.py não aguenta 235 milhões de pixels).

Mesmas camadas do hydro.py: área a montante, HAND, declividade e médias a montante. Diferenças: o fluxo
atravessa aterros e pontes pelo fundo do vale e pode ser guiado por rios mapeados; o HAND é medido no relevo
original, contra o perfil do rio ajustado para só descer. No relevo com as depressões preenchidas, tudo que
fica acima de um aterro ou ponte teria HAND zero.
"""
import logging
import numba
import numpy as np

log = logging.getLogger(__name__)
NODATA = -9999.0
D8_NODATA = 247
STREAM_KM2 = 10.0  # área a montante mínima de um rio (na grade nacional são 50 km²)


def cell_area_km2(grid):
    """Área de cada linha de pixels (km²), com a mesma conta do hydro.pixel_area_km2."""
    _, lat = grid.lonlat()
    return ((grid.res * 111.32) ** 2 * np.cos(np.deg2rad(lat))).astype(np.float64)


def slope_deg(dem, grid):
    """Declividade em graus, em faixas para não triplicar a memória."""
    _, lat = grid.lonlat()
    mx = (grid.res * 111320 * np.cos(np.deg2rad(lat))).astype(np.float32); my = np.float32(grid.res * 111320)
    out = np.full(dem.shape, np.nan, np.float32)
    for r in range(0, dem.shape[0], 1024):
        r0, r1 = max(r - 1, 0), min(r + 1025, dem.shape[0])
        gy, gx = np.gradient(dem[r0:r1])
        s = np.degrees(np.arctan(np.hypot(gx / mx[r0:r1, None], gy / my))).astype(np.float32)
        n = min(1024, dem.shape[0] - r)
        out[r:r + n] = s[r - r0:r - r0 + n]
    return out


@numba.njit(cache=True)
def _d8_carve(z, land):
    """Direção de fluxo por busca a partir das saídas, sempre pelo pixel mais baixo já alcançado.

    z: cota em centímetros (int32, >= 0). Cada pixel escoa para o vizinho que o alcançou primeiro. Como a
    ordem usa a cota original (sem preencher), a busca entra numa depressão, desce até o fundo e sobe pelo
    vale: o rio atravessa um aterro ou ponte pelo fundo do vale. É a ideia do r.watershed (GRASS) e do
    "carving" de Soille et al. (2003). Fila por balde de 1 cm, com ordem de chegada nos empates (planos)."""
    H, W = z.shape
    di = np.array([0, 1, 0, -1, 1, 1, -1, -1]); dj = np.array([1, 0, -1, 0, 1, -1, -1, 1])  # retos antes das diagonais
    volta = np.array([16, 64, 1, 4, 32, 128, 2, 8], np.uint8)  # do vizinho para o pixel, no padrão ESRI
    d8 = np.full((H, W), np.uint8(255))
    nb = int(z.max()) + 1
    ini = np.full(nb, -1, np.int32); fim = np.full(nb, -1, np.int32); prox = np.full(H * W, -1, np.int32)
    k = nb
    for i in range(H):
        for j in range(W):
            if not land[i, j]:
                d8[i, j] = 247
                continue
            borda = i == 0 or j == 0 or i == H - 1 or j == W - 1
            if not borda:
                for d in range(8):
                    if not land[i + di[d], j + dj[d]]:
                        borda = True
                        break
            if borda:  # saída: borda da grade ou do continente
                d8[i, j] = 0
                q = z[i, j]; x = i * W + j
                if ini[q] < 0:
                    ini[q] = x
                else:
                    prox[fim[q]] = x
                fim[q] = x
                k = min(k, q)
    while k < nb:
        x = ini[k]
        if x < 0:
            k += 1
            continue
        ini[k] = prox[x]
        i = x // W; j = x - i * W
        for d in range(8):
            a = i + di[d]; b = j + dj[d]
            if a < 0 or b < 0 or a >= H or b >= W or d8[a, b] != 255:
                continue
            d8[a, b] = volta[d]
            q = z[a, b]; y = a * W + b
            if ini[q] < 0:
                ini[q] = y
            else:
                prox[fim[q]] = y
            fim[q] = y
            if q < k:
                k = q
    return d8


def flow(dem, grid, guia=None):
    """Direção de fluxo D8. Devolve (FlwdirRaster, d8 uint8 no padrão ESRI, 0 = saída, 247 = sem dado).
    guia: metros a rebaixar nos rios mapeados, só para decidir a direção (na planície o relevo não define o leito)."""
    land = np.isfinite(dem)
    z = np.where(land, dem, 0.0).astype(np.float32)
    if guia is not None:
        z -= guia
    z -= z.min(); z *= 100
    d8 = _d8_carve(np.rint(z, out=z).astype(np.int32), land)
    return raster(d8, grid), d8


def raster(d8, grid):
    import pyflwdir
    return pyflwdir.from_array(d8, ftype="d8", check_ftype=False, transform=grid.transform, latlon=True)


def accumulate(flw, values, area_row, land):
    """Soma a montante de values × área (km²); values = None soma só a área."""
    w = np.where(land, area_row[:, None], 0.0)
    if values is not None:
        w *= np.nan_to_num(values, nan=0.0)
    return flw.accuflux(w, nodata=NODATA)


@numba.njit(cache=True)
def _hand(ds, seq, stream, z):
    """Altura acima do primeiro rio no caminho da água (ou da saída, se não houver rio). seq vai da foz para a nascente."""
    base = np.zeros(z.size, np.float32)
    out = np.full(z.size, np.float32(np.nan))
    for i in seq:
        base[i] = z[i] if stream[i] or ds[i] == i else base[ds[i]]
        out[i] = max(z[i] - base[i], np.float32(0))
    return out


def river_profile(d8, dem, stream, grid):
    """O relevo com a cota dos rios ajustada para só descer até a foz."""
    sub = raster(np.where(stream, d8, np.uint8(D8_NODATA)), grid)  # só os rios
    z = np.where(np.isfinite(dem), dem, 0.0).astype(np.float32)
    adj = sub.dem_adjust(z)
    z[stream] = adj[stream]
    return z


def hand(flw, d8, dem, stream, grid):
    """Altura (m) de cada pixel acima do rio em que ele deságua, no relevo original."""
    z = river_profile(d8, dem, stream, grid)
    return _hand(flw.idxs_ds, flw.idxs_seq, stream.ravel(), z.ravel()).reshape(dem.shape)


def outlet(acc, grid, lon, lat, raio_km=8.0):
    """Pixel de maior área a montante perto de um ponto (o exutório da bacia)."""
    d = raio_km / 111.0
    r0, r1, c0, c1 = grid.window(lon - d, lat - d, lon + d, lat + d)
    k = int(np.argmax(acc[r0:r1, c0:c1]))
    r, c = divmod(k, c1 - c0)
    return r0 + r, c0 + c


def upstream_mask(flw, r, c, shape):
    """Bacia (bool) a montante de um pixel."""
    return flw.basins(idxs=np.array([r * shape[1] + c])) > 0
