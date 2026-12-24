"""Drenagem a partir do relevo: direção de fluxo, área de contribuição, HAND e atributos da bacia
a montante de cada pixel (o "tipo de bacia" que a U-Net recebe)."""
import numpy as np
from scipy import ndimage as ndi
from .grid import GRID

if not hasattr(np, "in1d"):  # pysheds ainda usa np.in1d, removido no NumPy 2.x
    np.in1d = np.isin

DIRMAP = (64, 128, 1, 2, 4, 8, 16, 32)  # D8 padrão do pysheds/ESRI


def _pgrid(dem, grid):
    from pysheds.grid import Grid as PGrid
    from pysheds.sview import Raster, ViewFinder
    from affine import Affine
    t = grid.transform
    vf = ViewFinder(affine=Affine(*t[:6]), shape=dem.shape, nodata=np.float32(-9999))
    r = Raster(np.where(np.isfinite(dem), dem, -9999).astype(np.float32), viewfinder=vf)
    return PGrid(viewfinder=vf), r, vf


def pixel_area_km2(grid=GRID):
    _, lat = grid.lonlat()
    dy = grid.res * 111.32
    dx = grid.res * 111.32 * np.cos(np.deg2rad(lat))
    return np.repeat((dx * dy)[:, None], grid.width, 1).astype(np.float32)


def condition(dem, grid=GRID):
    """Preenche depressões e resolve áreas planas; devolve (grade pysheds, dem condicionado, fdir)."""
    pg, r, vf = _pgrid(dem, grid)
    filled = pg.fill_pits(r)
    filled = pg.fill_depressions(filled)
    inflated = pg.resolve_flats(filled)
    fdir = pg.flowdir(inflated, dirmap=DIRMAP)
    return pg, inflated, fdir


def derive(dem, extra=None, stream_km2=50.0, grid=GRID):
    """Camadas hidrológicas. `extra` = {nome: array} para médias a montante (ex.: argila, construído).

    Saída: dict com log_acc (log10 km² a montante), hand (m), slope (graus), stream (bool),
    up_<nome> (média a montante ponderada pela área) e fdir (D8)."""
    land = np.isfinite(dem)
    pg, cond, fdir = condition(dem, grid)
    area = pixel_area_km2(grid) * land
    from pysheds.sview import Raster
    acc = np.asarray(pg.accumulation(fdir, weights=Raster(area, viewfinder=fdir.viewfinder), dirmap=DIRMAP), np.float32)
    stream = (acc >= stream_km2) & land
    hand = np.asarray(pg.compute_hand(fdir, cond, Raster(stream, viewfinder=fdir.viewfinder), dirmap=DIRMAP), np.float32)
    hand[~land] = np.nan
    gy, gx = np.gradient(np.where(land, dem, np.nanmean(dem)).astype(np.float32))
    _, lat = grid.lonlat()
    mx = grid.res * 111320 * np.cos(np.deg2rad(lat))[:, None]; my = grid.res * 111320
    slope = np.degrees(np.arctan(np.hypot(gx / mx, gy / my))).astype(np.float32)
    out = dict(dem=dem.astype(np.float32), log_acc=np.log10(np.maximum(acc, 1e-3)).astype(np.float32),
               hand=hand, slope=slope, stream=stream, fdir=np.asarray(fdir))
    weights = dict(slope=slope, **(extra or {}))
    for k, v in weights.items():
        w = np.nan_to_num(v, nan=0.0) * area
        s = np.asarray(pg.accumulation(fdir, weights=Raster(w.astype(np.float64), viewfinder=fdir.viewfinder),
                                       dirmap=DIRMAP), np.float32)
        u = s / np.maximum(acc, 1e-6)
        u[~land] = np.nan
        out[f"up_{k}"] = u
    return out
