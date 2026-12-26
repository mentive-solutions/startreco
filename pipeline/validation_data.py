"""Dados de validação observados: manchas de inundação do Copernicus EMS e chuva observada do evento.

Eventos (docs/validacao.md):
- EMSR720: inundação do RS em maio/2024 (Porto Alegre, Canoas, Eldorado do Sul e demais AOIs).
- Segundo evento fora do RS: escolhido pela API pública do CEMS (activations com país Brasil e tipo
  inundação, exceto EMSR720, com AOI fora do RS). Se não houver, fica registrado em meta.json.

Para cada evento grava, na grade de 30" (recorte da caixa das AOIs):
- obs_<code>.tif: fração do pixel com água observada (camadas observedEvent / floodTrace), 0 a 1;
- aoi_<code>.tif: 1 onde o CEMS mapeou (fora disso a ausência de mancha não quer dizer seco);
- rain_<code>.json: chuva diária observada (Open-Meteo Historical/ERA5) nos pontos de 0,25° da caixa.

Uso: python pipeline/validation_data.py --out out/validation [--second EMSRxxx]
"""
import argparse, datetime as dt, io as _io, json, logging, os, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco.grid import GRID, Grid
from startreco import io

log = logging.getLogger("validation_data")
CEMS = "https://rapidmapping.emergency.copernicus.eu/backend/dashboard-api"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
RS_BOX = (-57.7, -33.8, -49.6, -27.0)  # caixa do Rio Grande do Sul (W S E N)
PORTO_ALEGRE = (-51.23, -30.03)  # lon, lat
EVENTS = {"EMSR720": dict(rain=("2024-04-15", "2024-05-10"), place="Rio Grande do Sul (Porto Alegre, Canoas, Eldorado do Sul)")}
OBS_KEYS = ("observedevent", "floodtrace", "flood_extent", "floodextent")
AOI_KEYS = ("areaofinterest",)  # "aoi" sozinho casava com toda camada (EMSR720_AOI03_..._builtUpA)


def get_json(url, params=None, tries=4):
    import requests
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=180); r.raise_for_status(); return r.json()
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(10 * (k + 1))


def activation(code):
    j = get_json(f"{CEMS}/public-activations/", dict(code=code))
    res = j.get("results") or []
    if not res:
        raise RuntimeError(f"{code}: ativação não encontrada na API do CEMS")
    return res[0]


def list_activations():
    url, out = f"{CEMS}/public-activations-info/?limit=100", []
    while url:
        j = get_json(url); out += j.get("results", []); url = j.get("next")
    return out


def _txt(x):
    return json.dumps(x, ensure_ascii=False).lower()


def pick_second(acts, exclude=("EMSR720",)):
    """Ativação de inundação no Brasil, mais recente, com alguma AOI fora do RS."""
    cands = []
    for a in acts:
        code = a.get("code", "")
        if code in exclude:
            continue
        t = _txt({k: a.get(k) for k in ("countries", "name", "category", "subCategory", "eventType")})
        if "brazil" in t and "flood" in t:
            cands.append(a)
    cands.sort(key=lambda a: a.get("eventTime") or a.get("activationTime") or "", reverse=True)
    for a in cands:
        try:
            det = activation(a["code"])
        except Exception:
            continue
        for aoi in det.get("aois", []):
            c = aoi_center(aoi)
            if c and not in_box(c, RS_BOX):
                return det
    return None


def aoi_center(aoi):
    ext = aoi.get("extent") or aoi.get("geometry") or aoi.get("bbox")
    try:
        if isinstance(ext, str) and ext.upper().startswith(("POLYGON", "MULTIPOLYGON")):
            nums = [float(v) for v in ext.replace("(", " ").replace(")", " ").replace(",", " ").split()[1:]]
            xs, ys = nums[0::2], nums[1::2]
        elif isinstance(ext, dict):
            b = geom_bounds([ext]); xs, ys = [b[0], b[2]], [b[1], b[3]]
        else:
            xs, ys = [ext[0], ext[2]], [ext[1], ext[3]]
        return (sum(xs) / len(xs), sum(ys) / len(ys))
    except Exception:
        return None


def in_box(p, box):
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


def iter_vectors(zbytes):
    """Percorre zips (aninhados) e devolve (nome, lista de geometrias GeoJSON) de .shp e .json/.geojson."""
    import shapefile
    with zipfile.ZipFile(_io.BytesIO(zbytes)) as z:
        names = z.namelist()
        for n in names:
            low = n.lower()
            if low.endswith(".zip"):
                yield from iter_vectors(z.read(n))
            elif low.endswith(".shp"):
                base = n[:-4]
                parts = {e: z.read(base + e) for e in (".shp", ".shx", ".dbf") if base + e in names}
                if ".shp" not in parts:
                    continue
                r = shapefile.Reader(shp=_io.BytesIO(parts[".shp"]), shx=_io.BytesIO(parts.get(".shx", b"")) if ".shx" in parts else None,
                                     dbf=_io.BytesIO(parts[".dbf"]) if ".dbf" in parts else None)
                yield n, [s.__geo_interface__ for s in r.shapes() if s.points]
            elif low.endswith((".json", ".geojson")):
                try:
                    j = json.loads(z.read(n))
                except Exception:
                    continue
                if isinstance(j, dict) and j.get("type") == "FeatureCollection":
                    yield n, [f["geometry"] for f in j["features"] if f.get("geometry")]


def classify(name):
    low = os.path.basename(name).lower().replace("_", "")
    if any(k.replace("_", "") in low for k in OBS_KEYS):
        return "obs"
    if any(k in low for k in AOI_KEYS):
        return "aoi"
    return None


def geom_bounds(geoms):
    xs, ys = [], []
    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for v in c:
                walk(v)
    for g in geoms:
        walk(g["coordinates"])
    return min(xs), min(ys), max(xs), max(ys)


def subgrid(box, pad=0.05):
    w, s, e, n = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    r0, r1, c0, c1 = GRID.window(w, s, e, n)
    g = Grid(west=GRID.west + c0 * GRID.res, north=GRID.north - r0 * GRID.res, width=c1 - c0, height=r1 - r0)
    return g, (r0, r1, c0, c1)


def frac_raster(geoms, grid, sub=10):
    """Fração de cada pixel coberta pelas geometrias (rasteriza 10× mais fino e faz a média)."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    if not geoms:
        return np.zeros((grid.height, grid.width), np.float32)
    fine = rasterize(((g, 1) for g in geoms), out_shape=(grid.height * sub, grid.width * sub),
                     transform=from_origin(grid.west, grid.north, grid.res / sub, grid.res / sub), fill=0, dtype="uint8")
    return fine.reshape(grid.height, sub, grid.width, sub).mean((1, 3)).astype(np.float32)


def rain_points(box, start, end, step=0.25):
    lats = np.arange(box[1], box[3] + 1e-9, step); lons = np.arange(box[0], box[2] + 1e-9, step)
    pts = [(round(float(la), 3), round(float(lo), 3)) for la in lats for lo in lons]
    out = dict(start=start, end=end, source="Open-Meteo Historical Weather (ERA5)", points=[])
    for k in range(0, len(pts), 100):
        ch = pts[k:k + 100]
        j = get_json(ARCHIVE, dict(latitude=",".join(str(p[0]) for p in ch), longitude=",".join(str(p[1]) for p in ch),
                                   start_date=start, end_date=end, daily="precipitation_sum", timezone="America/Sao_Paulo"))
        j = j if isinstance(j, list) else [j]
        for p, item in zip(ch, j):
            out.setdefault("dates", item["daily"]["time"])
            out["points"].append(dict(lat=p[0], lon=p[1], mm=[v or 0.0 for v in item["daily"]["precipitation_sum"]]))
        time.sleep(1)
    mm = np.array([p["mm"] for p in out["points"]])
    out["mean_daily_mm"] = mm.mean(0).round(2).tolist(); out["mean_total_mm"] = float(mm.sum(1).mean().round(1))
    return out


def build_event(det, out, rain_window=None):
    import requests
    code = det["code"]
    obs, aoi = [], []
    zips = [p.get("downloadPath") for a in det.get("aois", []) for p in a.get("products", []) if p.get("downloadPath")]
    if not zips and det.get("productsPath"):
        zips = [det["productsPath"]]
    for url in zips:
        try:
            b = requests.get(url, timeout=600).content
            for n, gs in iter_vectors(b):
                k = classify(n)
                if k == "obs":
                    obs += gs
                elif k == "aoi":
                    aoi += gs
        except Exception as e:
            log.warning("%s: falhou %s (%s)", code, url, e)
    if not obs:
        raise RuntimeError(f"{code}: nenhuma camada de mancha observada nos produtos")
    # caixa = AOIs e manchas juntas: só as AOIs cortava manchas de fora delas (validation-v1 perdeu Porto Alegre)
    b1 = geom_bounds(obs); b0 = geom_bounds(aoi) if aoi else b1
    box = (min(b0[0], b1[0]), min(b0[1], b1[1]), max(b0[2], b1[2]), max(b0[3], b1[3]))
    g, win = subgrid(box)
    o = frac_raster(obs, g); m = (frac_raster(aoi, g) > 0) if aoi else np.ones_like(o, bool)
    io.save(f"{out}/obs_{code}.tif", o, grid=g); io.save(f"{out}/aoi_{code}.tif", m.astype(np.uint8), grid=g)
    pa = PORTO_ALEGRE
    info = dict(code=code, name=det.get("name"), event_time=det.get("eventTime"), n_products=len(zips),
                contains_porto_alegre=bool(box[0] <= pa[0] <= box[2] and box[1] <= pa[1] <= box[3]),
                n_obs_polygons=len(obs), bbox=[round(v, 4) for v in box], window=list(win),
                flooded_km2_aprox=float((o * 0.86 * 0.86).sum().round(1)))
    if not rain_window:
        t = (det.get("eventTime") or "")[:10]
        if t:
            d = dt.date.fromisoformat(t)
            rain_window = ((d - dt.timedelta(days=20)).isoformat(), (d + dt.timedelta(days=5)).isoformat())
    if rain_window:
        try:
            r = rain_points(box, *rain_window)
            json.dump(r, open(f"{out}/rain_{code}.json", "w")); info["rain_total_mm"] = r["mean_total_mm"]
        except Exception as e:
            info["rain_error"] = str(e)
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/validation")
    ap.add_argument("--second", help="código EMSR do segundo evento (senão, escolhe pela API)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), events=[], warnings=[])
    meta["events"].append(build_event(activation("EMSR720"), a.out, EVENTS["EMSR720"]["rain"]))
    try:
        det = activation(a.second) if a.second else pick_second(list_activations())
        if det is None:
            meta["warnings"].append("nenhuma ativação de inundação no Brasil fora do RS encontrada na API do CEMS")
        else:
            meta["events"].append(build_event(det, a.out))
    except Exception as e:
        meta["warnings"].append(f"segundo evento: {e}")
    json.dump(meta, open(f"{a.out}/meta.json", "w"), ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
