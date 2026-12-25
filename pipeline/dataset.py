"""Monta o dataset de treino da U-Net a partir das Releases data-static-v1 e labels-v1.

Entradas: camadas estáticas normalizadas (ordem em CHANNELS, mesma de docs/model.md).
Alvo: gsw_episodic (fração do pixel com água às vezes, 0 a 1).
Máscara: pixel com dado (DEM e rótulo finitos) e fora da água permanente (gsw_permanent <= 0,5).
Recortes 128x128 com sobreposição; divisão treino/validação por bacia (HydroBASINS nível 4), com a
bacia que contém Porto Alegre reservada (split "guaiba") para a validação de maio/2024.

Uso: python pipeline/dataset.py --static out/static --labels out/labels --out out/dataset
Saída: train.npz, val.npz, guaiba.npz (x float16 N×C×128×128, y float16 N×1×128×128, m uint8),
       norm.json (transformação, média e desvio por canal), tiles.json e meta.json.
"""
import argparse, datetime as dt, json, logging, os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco.grid import GRID

log = logging.getLogger("dataset")

# (nome da camada, transformação antes da normalização)
CHANNELS = [
    ("dem", "none"), ("hand", "log1p"), ("slope", "log1p"), ("log_acc", "none"),
    ("up_slope", "log1p"), ("up_built", "none"), ("up_clay", "none"), ("up_tree", "none"),
    ("lc_tree", "none"), ("lc_shrub_grass", "none"), ("lc_crop", "none"), ("lc_built", "none"),
    ("lc_bare", "none"), ("lc_water", "none"), ("lc_wetland", "none"),
    ("soil_clay", "none"), ("soil_sand", "none"), ("soil_hsg", "none"),
]
TARGET = "gsw_episodic"
PORTO_ALEGRE = (-51.23, -30.03)  # lon, lat
HYBAS_URL = "https://data.hydrosheds.org/file/hydrobasins/standard/hybas_sa_lev04_v1c.zip"
GUAIBA_BOX = (-54.5, -31.0, -49.5, -27.5)  # reserva se o HydroBASINS não baixar (W S E N)


def transform(a, kind):
    a = a.astype(np.float32)
    if kind == "log1p":
        return np.log1p(np.clip(a, 0, None))
    return a


def apply_norm(a, n):
    """Aplica a normalização de um canal de norm.json a uma camada crua (uso na previsão)."""
    z = (transform(a, n["transform"]) - n["mean"]) / n["std"]
    z[~np.isfinite(z)] = 0.0  # sem dado = média
    return np.clip(z, -10, 10)


def tile_origins(h, w, size=128, stride=96):
    rows = list(range(0, max(h - size, 0) + 1, stride))
    cols = list(range(0, max(w - size, 0) + 1, stride))
    if rows[-1] != h - size and h > size:
        rows.append(h - size)
    if cols[-1] != w - size and w > size:
        cols.append(w - size)
    return [(r, c) for r in rows for c in cols]


def block_basins(h, w, res=GRID.res, deg=3.0):
    """Pseudo-bacias em blocos de deg graus (reserva se o HydroBASINS falhar)."""
    k = int(round(deg / res))
    r = np.arange(h)[:, None] // k
    c = np.arange(w)[None, :] // k
    return (r * 1000 + c + 1).astype(np.int32)


def hydrobasins(grid=GRID, url=HYBAS_URL):
    """Rasteriza o HydroBASINS nível 4 (América do Sul) na grade. Devolve (ids, origem)."""
    import requests, shapefile
    from rasterio.features import rasterize
    with tempfile.TemporaryDirectory() as tmp:
        f = os.path.join(tmp, "hybas.zip")
        with requests.get(url, stream=True, timeout=180) as r:
            r.raise_for_status()
            with open(f, "wb") as fh:
                for b in r.iter_content(1 << 22):
                    fh.write(b)
        with zipfile.ZipFile(f) as z:
            z.extractall(tmp)
        shp = [os.path.join(tmp, n) for n in os.listdir(tmp) if n.endswith(".shp")][0]
        sf = shapefile.Reader(shp)
        fields = [x[0] for x in sf.fields[1:]]
        ih = fields.index("HYBAS_ID")
        shapes = [(sr.shape.__geo_interface__, k + 1) for k, sr in enumerate(sf.iterShapeRecords())]
        hyb = {k + 1: int(rec[ih]) for k, rec in enumerate(sf.records())}
    ids = rasterize(shapes, out_shape=(grid.height, grid.width), transform=grid.transform, fill=0, dtype="int32")
    return ids, hyb


def pixel_of(lon, lat, grid=GRID):
    return int((grid.north - lat) / grid.res), int((lon - grid.west) / grid.res)


def split_basins(basin_ids, holdout, val_frac=0.2, seed=0):
    """Sorteia bacias de validação (semente fixa); a bacia reservada vai para 'guaiba'."""
    ids = sorted(int(b) for b in np.unique(basin_ids) if b > 0 and b != holdout)
    rng = np.random.default_rng(seed)
    val = set(rng.choice(ids, max(1, int(round(val_frac * len(ids)))), replace=False).tolist()) if ids else set()
    def which(b):
        if b == holdout:
            return "guaiba"
        return "val" if b in val else "train"
    return which


def tile_basin(basin, r, c, size, mask):
    b = basin[r:r + size, c:c + size][mask[r:r + size, c:c + size]]
    b = b[b > 0]
    if b.size == 0:
        return 0
    v, n = np.unique(b, return_counts=True)
    return int(v[np.argmax(n)])


def build(x, y, mask, basin, holdout, size=128, stride=96, min_valid=0.3, pos_thr=0.05, pos_frac=0.002,
          neg_ratio=1.0, max_tiles=4000, seed=0):
    """x: (C,H,W) normalizado; y: (H,W) 0..1; mask: (H,W) bool. Devolve dict split -> (X, Y, M) e lista de recortes."""
    rng = np.random.default_rng(seed)
    which = split_basins(basin, holdout, seed=seed)
    cand = []
    for r, c in tile_origins(*mask.shape, size, stride):
        m = mask[r:r + size, c:c + size]
        if m.mean() < min_valid:
            continue
        yy = y[r:r + size, c:c + size]
        pos = float(((yy > pos_thr) & m).mean())
        b = tile_basin(basin, r, c, size, mask)
        cand.append(dict(r=r, c=c, basin=b, split=which(b), pos=pos, positive=pos >= pos_frac))
    keep = []
    for sp in ("train", "val", "guaiba"):
        cs = [t for t in cand if t["split"] == sp]
        if sp == "guaiba":
            keep += cs  # a bacia reservada vai inteira
            continue
        p = [t for t in cs if t["positive"]]
        n = [t for t in cs if not t["positive"]]
        nn = min(len(n), int(round(neg_ratio * len(p))))
        if nn:
            n = [n[i] for i in rng.choice(len(n), nn, replace=False)]
        else:
            n = []
        sel = p + n
        cap = max_tiles if sp == "train" else max(1, max_tiles // 4)
        if len(sel) > cap:
            sel = [sel[i] for i in rng.choice(len(sel), cap, replace=False)]
        keep += sel
    out = {}
    for sp in ("train", "val", "guaiba"):
        ts = [t for t in keep if t["split"] == sp]
        X = np.zeros((len(ts), x.shape[0], size, size), np.float16)
        Y = np.zeros((len(ts), 1, size, size), np.float16)
        M = np.zeros((len(ts), 1, size, size), np.uint8)
        for k, t in enumerate(ts):
            r, c = t["r"], t["c"]
            X[k] = x[:, r:r + size, c:c + size]
            Y[k, 0] = np.nan_to_num(y[r:r + size, c:c + size])
            M[k, 0] = mask[r:r + size, c:c + size]
        out[sp] = (X, Y, M)
    return out, keep


def main():
    import rasterio
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static")
    ap.add_argument("--labels", default="out/labels")
    ap.add_argument("--out", default="out/dataset")
    ap.add_argument("--max-tiles", type=int, default=4000)
    ap.add_argument("--no-hydrobasins", action="store_true", help="usar blocos de 3° em vez do HydroBASINS")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    rd = lambda p: rasterio.open(p).read(1)
    raw = [transform(rd(f"{a.static}/{n}.tif"), k) for n, k in CHANNELS]
    dem = rd(f"{a.static}/dem.tif")
    y = rd(f"{a.labels}/{TARGET}.tif").astype(np.float32)
    perm = rd(f"{a.labels}/gsw_permanent.tif").astype(np.float32)
    assert all(r.shape == y.shape == (GRID.height, GRID.width) for r in raw), "camadas fora da grade"
    mask = np.isfinite(dem) & np.isfinite(y) & ~(np.nan_to_num(perm) > 0.5)
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), target=TARGET, tile=128, stride=96,
                channels=[n for n, _ in CHANNELS], mask_frac=float(mask.mean()), warnings=[])
    norm = []
    for (n, k), arr in zip(CHANNELS, raw):
        v = arr[mask]; v = v[np.isfinite(v)]
        if v.size > 2_000_000:
            v = np.random.default_rng(0).choice(v, 2_000_000, replace=False)
        sd = float(v.std()) if v.size else 1.0
        norm.append(dict(name=n, transform=k, mean=float(v.mean()) if v.size else 0.0, std=sd if sd > 1e-6 else 1.0))
    x = np.stack([np.clip(np.nan_to_num((r - nn["mean"]) / nn["std"]), -10, 10).astype(np.float16)
                  for r, nn in zip(raw, norm)])
    del raw
    try:
        if a.no_hydrobasins:
            raise RuntimeError("desligado por --no-hydrobasins")
        basin, hyb = hydrobasins()
        r, c = pixel_of(*PORTO_ALEGRE)
        holdout = int(basin[r, c])
        meta["split"] = dict(method="HydroBASINS nível 4", holdout_hybas_id=hyb.get(holdout), holdout_raster_id=holdout)
    except Exception as e:  # rede fora: blocos de 3° e a caixa do Guaíba como reserva
        log.warning("HydroBASINS indisponível (%s); usando blocos de 3°", e)
        meta["warnings"].append(f"HydroBASINS indisponível: {e}")
        basin = block_basins(*mask.shape)
        w, s, e_, n = GUAIBA_BOX
        r0, c0 = pixel_of(w, n); r1, c1 = pixel_of(e_, s)
        basin[r0:r1, c0:c1] = 999999
        holdout = 999999
        meta["split"] = dict(method="blocos de 3° (reserva)", holdout_box=GUAIBA_BOX)
    out, tiles = build(x, y, mask, basin, holdout, max_tiles=a.max_tiles)
    for sp, (X, Y, M) in out.items():
        np.savez_compressed(f"{a.out}/{sp}.npz", x=X, y=Y, m=M)
        meta[f"n_{sp}"] = int(len(X))
        meta[f"pos_{sp}"] = float((Y[M > 0] > 0.05).mean()) if M.any() else 0.0
        log.info("%s: %d recortes", sp, len(X))
    with open(f"{a.out}/norm.json", "w") as f:
        json.dump(dict(channels=norm, target=TARGET), f, indent=2)
    with open(f"{a.out}/tiles.json", "w") as f:
        json.dump(tiles, f)
    with open(f"{a.out}/meta.json", "w") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
