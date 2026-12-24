"""Gera as camadas estáticas do Brasil na grade de 30" e grava em out/static/.

Uso: python pipeline/data_static.py [--out out/static] [--bbox W S E N]
Fontes: Copernicus DEM GLO-90, ESA WorldCover 2021, ISRIC SoilGrids 2.0 (1 km).
"""
import argparse, datetime as dt, logging, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco.grid import GRID, Grid
from startreco import sources, hydro, io

log = logging.getLogger("data_static")


def hydrologic_group(clay, sand):
    """Grupo hidrológico do solo (USDA) aproximado pela textura: 1=A (drena bem) ... 4=D (drena mal)."""
    g = np.full(clay.shape, np.nan, np.float32)
    c, s = clay / 10.0, sand / 10.0  # g/kg -> %
    g[(s >= 70) & (c < 10)] = 1
    g[(c >= 10) & (c < 20)] = 2
    g[(c >= 20) & (c < 40)] = 3
    g[c >= 40] = 4
    g[np.isnan(g) & np.isfinite(c)] = 2
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/static")
    ap.add_argument("--bbox", nargs=4, type=float, help="recorte para teste: W S E N")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    grid = GRID
    if a.bbox:
        w, s, e, n = a.bbox
        grid = Grid(west=w, north=n, width=int(round((e - w) * 120)), height=int(round((n - s) * 120)))
    meta = dict(grid=dict(west=grid.west, north=grid.north, res=grid.res, width=grid.width, height=grid.height),
                generated_at=dt.datetime.utcnow().isoformat() + "Z", layers={}, warnings=[])
    t = time.time()
    dem = sources.copernicus_dem(grid=grid)
    log.info("DEM pronto em %.0fs", time.time() - t)
    names, lc = sources.worldcover_fractions(grid=grid)
    log.info("WorldCover pronto em %.0fs", time.time() - t)
    soil = {}
    for v in ("clay", "sand", "bdod"):
        try:
            soil[v] = sources.soilgrids(v, grid=grid)
        except Exception as e:  # o pipeline segue sem a camada, e o meta registra
            log.warning("SoilGrids %s falhou: %s", v, e)
            meta["warnings"].append(f"SoilGrids {v} indisponível: {e}")
            soil[v] = np.full(dem.shape, np.nan, np.float32)
    log.info("Solo pronto em %.0fs", time.time() - t)
    built = lc[names.index("built")]
    h = hydro.derive(dem, extra={"built": built, "clay": soil["clay"], "tree": lc[names.index("tree")]}, grid=grid)
    log.info("Drenagem pronta em %.0fs", time.time() - t)
    layers = {k: v for k, v in h.items() if k not in ("fdir", "stream")}
    layers["stream"] = h["stream"].astype(np.uint8)
    layers["fdir"] = h["fdir"].astype(np.int16)
    for k, nm in enumerate(names):
        layers[f"lc_{nm}"] = lc[k]
    layers.update({f"soil_{k}": v for k, v in soil.items()})
    layers["soil_hsg"] = hydrologic_group(soil["clay"], soil["sand"])
    layers["area_km2"] = hydro.pixel_area_km2(grid)
    for k, v in layers.items():
        io.save(f"{a.out}/{k}.tif", v, grid=grid)
        vv = v.astype(np.float32)
        meta["layers"][k] = dict(p5=float(np.nanpercentile(vv, 5)), p50=float(np.nanpercentile(vv, 50)),
                                 p95=float(np.nanpercentile(vv, 95)), nan_frac=float(np.isnan(vv).mean()))
    meta["sources"] = {
        "dem": "Copernicus DEM GLO-90 (ESA, AWS Open Data), média para 30\"",
        "landcover": "ESA WorldCover 2021 v200, fração por classe",
        "soil": "ISRIC SoilGrids 2.0, agregado 1 km, média 0-30 cm",
        "hydro": "pysheds: depressões preenchidas, D8, HAND com rios de >= 50 km²",
    }
    io.write_meta(f"{a.out}/meta.json", meta)
    log.info("Fim em %.0fs", time.time() - t)


if __name__ == "__main__":
    main()
