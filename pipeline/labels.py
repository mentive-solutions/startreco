"""Rótulos de treino e níveis de chuva por período de retorno, na grade de 30".

1. Mapas de ameaça de inundação do JRC (Global flood hazard maps, 30", períodos de retorno
   10 a 500 anos): profundidade (m) por pixel -> out/labels/jrc_rp{T}.tif
2. Chuva extrema: máximas anuais de chuva acumulada em 1, 3, 5 e 10 dias (CHIRPS 2.0, 0,25°,
   2001-2024), ajuste de Gumbel por pixel (método dos momentos) -> gumbel_mu_{D}d.tif e
   gumbel_beta_{D}d.tif; chuva média anual -> map.tif.
   Nível de retorno: x_T = mu - beta * ln(-ln(1 - 1/T)).

Uso: python pipeline/labels.py [--out out/labels] [--years 2001 2024] [--skip-jrc] [--skip-rain]
"""
import argparse, datetime as dt, logging, os, re, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
import requests
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from scipy import ndimage as ndi
from startreco.grid import GRID
from startreco import io

log = logging.getLogger("labels")
RPS = (10, 20, 50, 100, 200, 500)
DURS = (1, 3, 5, 10)
JRC_BASE = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/FLOODS/GlobalMaps/"
CHIRPS = "https://data.chc.ucsb.edu/products/CHIRPS-2.0/global_daily/netcdf/p25/chirps-v2.0.{y}.days_p25.nc"


def download(url, path, chunk=1 << 22):
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for b in r.iter_content(chunk):
                f.write(b)
    return path


def jrc_url(rp):
    """Endereço do mapa do JRC para o período de retorno; procura na listagem se o nome mudou."""
    direct = f"{JRC_BASE}floodMapGL_rp{rp}y.zip"
    if requests.head(direct, timeout=60).ok:
        return direct
    html = requests.get(JRC_BASE, timeout=60).text
    cands = re.findall(r'href="([^"]*rp0*%dy?[^"]*\.(?:zip|tif))"' % rp, html, flags=re.I)
    if not cands:
        raise RuntimeError(f"JRC: não achei o arquivo do RP{rp} em {JRC_BASE}")
    return requests.compat.urljoin(JRC_BASE, cands[0])


def jrc_depth(rp, tmp, grid=GRID):
    url = jrc_url(rp)
    f = download(url, os.path.join(tmp, os.path.basename(url)))
    if f.endswith(".zip"):
        with zipfile.ZipFile(f) as z:
            tif = [n for n in z.namelist() if n.lower().endswith(".tif")][0]
            z.extract(tif, tmp); os.remove(f); f = os.path.join(tmp, tif)
    with rasterio.open(f) as src, WarpedVRT(src, crs="EPSG:4326", transform=grid.transform, width=grid.width,
                                            height=grid.height, resampling=Resampling.average) as v:
        a = v.read(1).astype(np.float32)
        nod = src.nodata
    os.remove(f)
    if nod is not None:
        a[a == nod] = 0
    a[~np.isfinite(a) | (a < 0)] = 0
    return a, url


def rain_extremes(years, tmp):
    """Máximas anuais por duração na grade do CHIRPS (Brasil), mais a chuva média anual."""
    import xarray as xr
    w, s, e, n = GRID.bounds
    maxima = {d: [] for d in DURS}; totals = []
    lat = lon = None
    for y in years:
        f = os.path.join(tmp, f"chirps_{y}.nc")
        download(CHIRPS.format(y=y), f)
        with xr.open_dataset(f) as ds:
            da = ds["precip"].sel(latitude=slice(s - 0.5, n + 0.5), longitude=slice(w - 0.5, e + 0.5)).load()
        os.remove(f)
        p = np.nan_to_num(da.values.astype(np.float32), nan=0.0)  # (dias, lat, lon)
        lat, lon = da.latitude.values, da.longitude.values
        c = np.cumsum(np.concatenate([np.zeros_like(p[:1]), p]), 0)
        for d in DURS:
            maxima[d].append((c[d:] - c[:-d]).max(0))
        totals.append(p.sum(0))
        log.info("CHIRPS %d ok", y)
    return lat, lon, {d: np.stack(v) for d, v in maxima.items()}, np.mean(totals, 0)


def to_grid(a, lat, lon, grid=GRID):
    """Interpola bilinear um campo da grade do CHIRPS para a grade de 30"."""
    glon, glat = grid.lonlat()
    lat = np.asarray(lat); lon = np.asarray(lon)
    if lat[0] > lat[-1]:
        lat = lat[::-1]; a = a[::-1]
    ri = np.interp(glat, lat, np.arange(len(lat)))
    ci = np.interp(glon, lon, np.arange(len(lon)))
    R, C = np.meshgrid(ri, ci, indexing="ij")
    return ndi.map_coordinates(a.astype(np.float32), [R, C], order=1, mode="nearest").astype(np.float32)


def gumbel(x):
    m, sd = x.mean(0), x.std(0, ddof=1)
    beta = sd * np.sqrt(6) / np.pi
    return m - 0.5772 * beta, beta


def return_level(mu, beta, T):
    return mu - beta * np.log(-np.log(1 - 1.0 / T))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/labels")
    ap.add_argument("--years", nargs=2, type=int, default=(2001, 2024))
    ap.add_argument("--skip-jrc", action="store_true")
    ap.add_argument("--skip-rain", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    meta = dict(generated_at=dt.datetime.utcnow().isoformat() + "Z", rps=RPS, durations=DURS, sources={}, layers={})
    with tempfile.TemporaryDirectory() as tmp:
        if not a.skip_jrc:
            for rp in RPS:
                d, url = jrc_depth(rp, tmp)
                io.save(f"{a.out}/jrc_rp{rp}.tif", d)
                meta["sources"][f"jrc_rp{rp}"] = url
                meta["layers"][f"jrc_rp{rp}"] = dict(flooded_frac=float((d > 0).mean()), p99=float(np.percentile(d, 99)))
                log.info("JRC RP%d ok (%.3f%% inundado)", rp, 100 * (d > 0).mean())
        if not a.skip_rain:
            years = range(a.years[0], a.years[1] + 1)
            lat, lon, mx, mapp = rain_extremes(years, tmp)
            io.save(f"{a.out}/map.tif", to_grid(mapp, lat, lon))
            for d in DURS:
                mu, beta = gumbel(mx[d])
                io.save(f"{a.out}/gumbel_mu_{d}d.tif", to_grid(mu, lat, lon))
                io.save(f"{a.out}/gumbel_beta_{d}d.tif", to_grid(beta, lat, lon))
                meta["layers"][f"rl_{d}d_rp100_median_mm"] = float(np.median(return_level(mu, beta, 100)))
            meta["sources"]["chirps"] = f"CHIRPS 2.0 diário 0,25°, {a.years[0]}-{a.years[1]}"
    io.write_meta(f"{a.out}/meta.json", meta)


if __name__ == "__main__":
    main()
