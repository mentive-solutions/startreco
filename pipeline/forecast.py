"""Previsão diária de inundação do StarTreco.

1. Chuva diária prevista (Open-Meteo, 16 dias) numa grade grossa sobre o Brasil (só pontos em terra),
   em lotes, interpolada para a grade de 30".
2. Para cada dia: chuva acumulada nos 5 dias até ele (os 4 dias anteriores a hoje vêm do past_days do Open-Meteo) -> escoamento SCS (curva-número pelo grupo
   hidrológico do solo e pela cobertura) -> volume por trecho de rio (bacia a montante) -> nível que
   cabe no volume (camada física) -> profundidade.
3. Classe da ameaça = pixels que a água alcança (lâmina >= 30 cm) × suscetibilidade da U-Net (ONNX).
   Sem modelo, a suscetibilidade sai do HAND e o manifest marca provisional = true. Com modelo, a previsão
   também fica provisional = true até a validação (validate-latest/results.json) dizer que a U-Net + física
   supera o HAND numa mancha observada completa; o motivo vai em provisional_reason.
4. Saída em out/forecast/: um PNG RGBA por dia, um resumo JSON por dia (estados e municípios) e
   manifest.json (formato em docs/manifest.md).

Uso: python pipeline/forecast.py --static out/static --physics out/physics --model out/model --out out/forecast
"""
import argparse, datetime as dt, json, logging, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from scipy import ndimage as ndi
from startreco.grid import GRID
from startreco import physics

log = logging.getLogger("forecast")
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
IBGE_MALHAS = "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR"
COARSE = 0.75         # graus; ~1,5 mil pontos em terra (0,5° dava ~5 mil e estourava o limite por hora/minuto)
BATCH = 50            # coordenadas por chamada; o Open-Meteo conta cada coordenada como uma chamada
PAUSE = 8.0           # segundos entre lotes: ~50 pontos × peso ~1,5 a cada 8 s ≈ 560/min, abaixo das 600/min da API gratuita
ACC_DAYS = 5          # janela de chuva acumulada para o escoamento
PERIOD_DAYS = 10      # resumo fixo dos próximos 10 dias (navegação por estado, região e cidade)
STORE_FRAC = 0.25     # fração do escoamento a montante que vira volume de inundação (calibrar)
PAST_DAYS = ACC_DAYS - 1  # dias observados recentes (past_days do Open-Meteo) para o acumulado do 1º dia
WATER_MAX = 0.5       # pixel com mais que esta fração de água permanente (WorldCover) não recebe ameaça
COLORS = {1: (0xfd, 0xe6, 0x8a, 200), 2: (0xf5, 0x9e, 0x0b, 220), 3: (0xb9, 0x1c, 0x1c, 235)}
# curva-número (USDA TR-55) por cobertura e grupo hidrológico A, B, C, D
CN = {
    "tree": (30, 55, 70, 77), "shrub_grass": (39, 61, 74, 80), "crop": (67, 78, 85, 89),
    "built": (77, 85, 90, 92), "bare": (77, 86, 91, 94), "water": (98, 98, 98, 98), "wetland": (85, 85, 85, 85),
}


# ---------- chuva ----------
def coarse_points(dem, step=COARSE, grid=GRID):
    """Centros de uma grade grossa com algum pixel em terra."""
    k = int(round(step / grid.res))
    H, W = dem.shape
    land = np.isfinite(dem)
    pts = []
    lats = grid.north - (np.arange(0, H, k) + k / 2) * grid.res
    lons = grid.west + (np.arange(0, W, k) + k / 2) * grid.res
    for a, lat in enumerate(lats):
        for b, lon in enumerate(lons):
            if land[a * k:(a + 1) * k, b * k:(b + 1) * k].any():
                pts.append((a, b, round(float(lat), 3), round(float(lon), 3)))
    return pts, lats, lons


def _retry_after(r, default):
    """Segundos do cabeçalho Retry-After, se vier; senão o padrão."""
    try:
        return max(float((getattr(r, "headers", None) or {}).get("Retry-After")), 0.0)
    except (TypeError, ValueError):
        return default


def _get_json(s, params, tries=6, wait=30.0):
    """GET no Open-Meteo com novas tentativas em 429 (limite), 5xx e falha de rede; espera crescente.
    Num 429, espera pelo menos a janela de 1 minuto da API (ou o Retry-After). Depois da última
    tentativa, erro com o motivo (antes, um 429 repetido virava erro de JSON)."""
    import requests
    last = None
    for tent in range(tries):
        pausa = wait * (tent + 1)
        try:
            r = s.get(OPEN_METEO, params=params, timeout=120)
            if r.status_code == 429:
                last = "HTTP 429"
                pausa = max(pausa, _retry_after(r, 2 * wait + 5))
            elif r.status_code >= 500:
                last = f"HTTP {r.status_code}"
            else:
                r.raise_for_status()
                return r.json()
        except (requests.ConnectionError, requests.Timeout) as e:
            last = f"{type(e).__name__}: {e}"
        log.warning("Open-Meteo: %s (tentativa %d de %d, nova tentativa em %.0f s)", last, tent + 1, tries, pausa)
        if tent + 1 < tries:
            time.sleep(pausa)
    raise RuntimeError(f"Open-Meteo falhou {tries} vezes: {last}")


def fetch_rain(pts, days=16, batch=BATCH, pause=PAUSE, session=None, past_days=0, wait=30.0):
    """Chuva diária (mm) por ponto: devolve (datas, matriz pontos × dias). Com past_days, as primeiras
    colunas são os dias recentes (estimativa do Open-Meteo), antes de hoje."""
    import requests
    s = session or requests.Session()
    out = np.zeros((len(pts), past_days + days), np.float32); dates = None
    for k in range(0, len(pts), batch):
        chunk = pts[k:k + batch]
        params = dict(latitude=",".join(str(p[2]) for p in chunk), longitude=",".join(str(p[3]) for p in chunk),
                      daily="precipitation_sum", forecast_days=days, past_days=past_days,
                      timezone="America/Sao_Paulo")
        j = _get_json(s, params, wait=wait)
        j = j if isinstance(j, list) else [j]
        for i, item in enumerate(j):
            v = [x if x is not None else 0.0 for x in item["daily"]["precipitation_sum"]]
            out[k + i, :len(v)] = v
            dates = dates or item["daily"]["time"]
        if k + batch < len(pts):
            time.sleep(pause)
    return dates, out


def to_fine(values, pts, nlat, nlon, shape, step=COARSE, grid=GRID):
    """Campo grosso (com buracos no mar) -> grade de 30", bilinear."""
    a = np.full((nlat, nlon), np.nan, np.float32)
    for (i, j, _, _), v in zip(pts, values):
        a[i, j] = v
    if np.isnan(a).any():  # preenche o mar com o vizinho mais próximo, para a interpolação não puxar zero
        idx = ndi.distance_transform_edt(np.isnan(a), return_distances=False, return_indices=True)
        a = a[tuple(idx)]
    k = step / grid.res
    r = (np.arange(shape[0]) + 0.5) / k - 0.5
    c = (np.arange(shape[1]) + 0.5) / k - 0.5
    R, C = np.meshgrid(r, c, indexing="ij")
    return ndi.map_coordinates(a, [R, C], order=1, mode="nearest").astype(np.float32)


# ---------- escoamento ----------
def curve_number(lc, hsg):
    """CN médio do pixel, ponderado pelas frações de cobertura; lc = {classe: fração}."""
    g = np.clip(np.nan_to_num(hsg, nan=2).astype(int), 1, 4) - 1
    num = np.zeros(g.shape, np.float32); den = np.zeros(g.shape, np.float32)
    for name, cns in CN.items():
        f = np.nan_to_num(lc.get(name, 0.0)) if name in lc else 0.0
        if np.isscalar(f) and f == 0.0:
            continue
        num += f * np.take(np.array(cns, np.float32), g); den += f
    return np.where(den > 0, num / np.maximum(den, 1e-6), 75.0).astype(np.float32)


def scs_runoff(p_mm, cn):
    s = 25400.0 / np.clip(cn, 1, 100) - 254.0
    ia = 0.2 * s
    return np.where(p_mm > ia, (p_mm - ia) ** 2 / (p_mm + 0.8 * s), 0.0).astype(np.float32)


# ---------- suscetibilidade ----------
def susceptibility_onnx(model_dir, static_layers, tile=512, pad=32):
    """Roda a U-Net (ONNX) na grade inteira em janelas com borda; devolve probabilidade 0..1."""
    import onnxruntime as ort
    import dataset
    norm = json.load(open(os.path.join(model_dir, "norm.json")))["channels"]
    x = np.stack([dataset.apply_norm(static_layers[c["name"]], c) for c in norm]).astype(np.float32)
    sess = ort.InferenceSession(os.path.join(model_dir, "model.onnx"), providers=["CPUExecutionProvider"])
    C, H, W = x.shape
    out = np.zeros((H, W), np.float32)
    for r in range(0, H, tile):
        for c in range(0, W, tile):
            r0, c0 = max(r - pad, 0), max(c - pad, 0)
            r1, c1 = min(r + tile + pad, H), min(c + tile + pad, W)
            hh, ww = r1 - r0, c1 - c0
            ph, pw = (-hh) % 16, (-ww) % 16  # 4 níveis de pooling
            win = np.pad(x[:, r0:r1, c0:c1], ((0, 0), (0, ph), (0, pw)), mode="edge")[None]
            lo = sess.run(None, {"x": win})[0][0, 0, :hh, :ww]
            p = 1 / (1 + np.exp(-lo))
            out[r:min(r + tile, H), c:min(c + tile, W)] = p[r - r0:r - r0 + min(tile, H - r), c - c0:c - c0 + min(tile, W - c)]
    return out


def susceptibility_hand(hand):
    """Reserva sem modelo: perto da drenagem = mais suscetível."""
    return np.clip(1.0 - np.nan_to_num(hand, nan=99) / 10.0, 0, 1).astype(np.float32)


# ---------- regiões ----------
def region_rasters(grid=GRID):
    """Rasteriza estados e municípios (malhas do IBGE). Devolve {tipo: (raster int32, {id: código})}."""
    import requests
    from rasterio.features import rasterize
    out = {}
    for tipo, intra in (("estados", "UF"), ("regioes_intermediarias", "regiao-intermediaria"), ("municipios", "municipio")):
        try:
            j = requests.get(IBGE_MALHAS, params=dict(formato="application/vnd.geo+json", intrarregiao=intra,
                                                       qualidade="minima"), timeout=180).json()
            codes = {}
            shapes = []
            for k, f in enumerate(j["features"], start=1):
                codes[k] = str(f["properties"].get("codarea"))
                shapes.append((f["geometry"], k))
            ras = rasterize(shapes, out_shape=(grid.height, grid.width), transform=grid.transform, fill=0, dtype="int32")
            out[tipo] = (ras, codes)
        except Exception as e:
            log.warning("malha %s indisponível: %s", tipo, e)
    return out


UF_SIGLA = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA", "22": "PI",
            "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE", "29": "BA", "31": "MG", "32": "ES",
            "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}


def summarize(cls, area_km2, regions):
    res = {}
    for tipo, (ras, codes) in regions.items():
        ids = np.arange(1, len(codes) + 1)
        tot = ndi.sum(area_km2, ras, ids)
        thr = ndi.sum(area_km2 * (cls > 0), ras, ids)
        d = {}
        for i, t, a in zip(ids, tot, thr):
            key = codes[int(i)]
            if tipo == "estados":
                key = UF_SIGLA.get(key, key)
            # municípios sem área com ameaça ficam fora (o site lê ausente como zero): o resumo do dia cai
            # de ~220 kB para ~40 kB
            if t > 0 and (tipo != "municipios" or a > 0):
                d[key] = dict(area_km2=round(float(a), 2), frac=round(float(a / t), 6))
        res[tipo] = d
    return res


# ---------- imagem ----------
def to_png(cls, path):
    from PIL import Image
    rgba = np.zeros(cls.shape + (4,), np.uint8)
    for k, col in COLORS.items():
        rgba[cls == k] = col
    Image.fromarray(rgba, "RGBA").save(path, optimize=True)


def to_png_parts(cls, prefix, grid=GRID, n=2):
    """Mesma imagem em n×n partes (cada uma < 4096 px, limite de textura de muitos celulares).
    Devolve [{image, bounds}] com bounds = [oeste, sul, leste, norte]."""
    H, W = cls.shape
    rs = np.linspace(0, H, n + 1).astype(int); cs = np.linspace(0, W, n + 1).astype(int)
    parts = []
    for a in range(n):
        for b in range(n):
            name = f"{prefix}_{a}{b}.png"
            to_png(cls[rs[a]:rs[a + 1], cs[b]:cs[b + 1]], name)
            parts.append(dict(image=os.path.basename(name),
                              bounds=[grid.west + cs[b] * grid.res, grid.north - rs[a + 1] * grid.res,
                                      grid.west + cs[b + 1] * grid.res, grid.north - rs[a] * grid.res]))
    return parts


# ---------- dia a dia ----------
def class_thresholds(t):
    """Limiares de baixa, média e alta a partir do limiar de decisão do modelo (metrics.json "threshold")."""
    t = float(min(max(t, 0.01), 0.9))
    return (round(t, 3), round(t + (1 - t) / 3, 3), round(t + 2 * (1 - t) / 3, 3))


def model_info(model_dir):
    """Versão, Release, limiar e métricas do modelo baixado (metrics.json e release.txt do workflow)."""
    info = dict(version="unet", release=None, threshold=0.3)
    mpath = os.path.join(model_dir, "metrics.json")
    if os.path.exists(mpath):
        m = json.load(open(mpath))
        info.update(version=m.get("model_version", "unet"), threshold=m.get("threshold", 0.3),
                    val_iou=(m.get("val") or {}).get("iou"), guaiba_iou=(m.get("guaiba") or {}).get("iou"))
    rpath = os.path.join(model_dir, "release.txt")
    if os.path.exists(rpath):
        info["release"] = open(rpath).read().strip() or None
    return info


def check_norm(model_dir):
    """O norm.json da Release do modelo tem de ter os mesmos canais, na mesma ordem, que o metrics.json."""
    norm = [c["name"] for c in json.load(open(os.path.join(model_dir, "norm.json")))["channels"]]
    mpath = os.path.join(model_dir, "metrics.json")
    if os.path.exists(mpath):
        ch = json.load(open(mpath)).get("channels")
        if ch and ch != norm:
            raise SystemExit(f"norm.json e metrics.json do modelo não batem: {norm} x {ch}")
    return norm


def validation_status(path):
    """Lê o results.json da última validação (Release validate-latest). Devolve (validada, motivo).
    Sem arquivo ou sem resumo, a previsão fica provisória."""
    if not path or not os.path.exists(path):
        return False, "sem validação contra cheia observada"
    try:
        sm = json.load(open(path)).get("summary") or {}
    except (OSError, ValueError):
        return False, "resultado da validação ilegível"
    if sm.get("validated"):
        return True, None
    return False, "; ".join(sm.get("reasons") or ["validação sem resumo"])


def water_mask(lc_water, max_frac=WATER_MAX):
    """Pixels de água permanente (rio, lago, represa): ficam fora da ameaça, como ficaram fora do treino."""
    return np.nan_to_num(lc_water, nan=0.0) > max_frac


class PeriodMax:
    """Junta as classes dos primeiros `n` dias: cada pixel fica com a maior classe que teve no período
    (onde a água chega em algum dos próximos n dias)."""
    def __init__(self, n=PERIOD_DAYS):
        self.n, self.cls, self.dates = n, None, []

    def add(self, date, cls):
        if len(self.dates) >= self.n:
            return
        self.cls = cls.copy() if self.cls is None else np.maximum(self.cls, cls)
        self.dates.append(date)


def run_days(dates, rain_fine_fn, ndays, prob, cn, ph, area_km2, thresholds=(0.3, 0.5, 0.7), warmup=0, water=None):
    """Gera (data, classe, profundidade) por dia. rain_fine_fn(d) -> chuva do dia d na grade fina.
    Os primeiros `warmup` dias (chuva recente) só entram no acumulado e não são devolvidos.
    `water` (bool) zera a classe na água permanente."""
    B, R, src, up = ph["B"].astype(np.float32), ph["R"], ph["src"].astype(bool), ph["up_km2"]
    reaches = physics.Reaches(B, R, area_km2)
    hist = []
    for d in range(ndays):
        hist.append(rain_fine_fn(d))
        p = np.sum(hist[-ACC_DAYS:], axis=0)
        q = scs_runoff(p, cn)
        V = physics.volume_by_reach(R, src, up, q, frac=STORE_FRAC)
        levels = reaches.level_for_volume(V)
        if d < warmup:
            continue
        cls, depth = physics.apply(prob, B, reaches, levels, thresholds=thresholds)
        if water is not None:
            cls[water] = 0
        yield dates[d], cls, depth


def main():
    import rasterio
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static")
    ap.add_argument("--physics", default="out/physics")
    ap.add_argument("--model", default="out/model")
    ap.add_argument("--out", default="out/forecast")
    ap.add_argument("--days", type=int, default=16)
    ap.add_argument("--validation", default="out/validate/results.json",
                    help="results.json da Release validate-latest; sem ele a previsão fica provisória")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    rd = lambda n: rasterio.open(f"{a.static}/{n}.tif").read(1).astype(np.float32)
    dem, hand, hsg, area = rd("dem"), rd("hand"), rd("soil_hsg"), rd("area_km2")
    lc = {n: rd(f"lc_{n}") for n in CN}
    cn = curve_number(lc, hsg)
    provisional, version, info, thresholds = True, "fisica-hand", None, (0.3, 0.5, 0.7)
    if os.path.exists(os.path.join(a.model, "model.onnx")):
        import dataset
        names = check_norm(a.model)
        layers = {n: rd(n) for n in names}
        prob = susceptibility_onnx(a.model, layers); del layers
        info = model_info(a.model)
        version = info["version"]
        thresholds = class_thresholds(info["threshold"])
        ok, reason = validation_status(a.validation)
        provisional = not ok
        provisional_reason = reason
    else:
        prob = susceptibility_hand(hand)
        provisional_reason = "sem modelo treinado: só relevo e camada física"
    log.info("suscetibilidade pronta (%s, limiares %s)", version, thresholds)
    ph = dict(np.load(os.path.join(a.physics, "physics.npz")))
    pts, lats, lons = coarse_points(dem)
    log.info("%d pontos de chuva", len(pts))
    dates, rain = fetch_rain(pts, a.days, past_days=PAST_DAYS)
    water = water_mask(lc["water"])
    fine = lambda d: to_fine(rain[:, d], pts, len(lats), len(lons), dem.shape)
    regions = region_rasters()
    days = []
    period = PeriodMax()
    for date, cls, depth in run_days(dates, fine, len(dates), prob, cn, ph, area, thresholds,
                                     warmup=PAST_DAYS, water=water):
        period.add(date, cls)
        to_png(cls, f"{a.out}/{date}.png")
        parts = to_png_parts(cls, f"{a.out}/{date}")
        summ = summarize(cls, area, regions)
        summ["brasil"] = dict(area_km2=round(float((area * (cls > 0)).sum()), 2),
                              chuva_max_mm=round(float(rain[:, dates.index(date)].max()), 1))
        json.dump(summ, open(f"{a.out}/{date}.json", "w"), ensure_ascii=False, separators=(",", ":"))
        days.append(dict(date=date, image=f"{date}.png", parts=parts, summary=f"{date}.json"))
        log.info("%s: %.1f km² com ameaça", date, summ["brasil"]["area_km2"])
    period_info = None
    if period.cls is not None:
        to_png(period.cls, f"{a.out}/{PERIOD_DAYS}dias.png")
        pparts = to_png_parts(period.cls, f"{a.out}/{PERIOD_DAYS}dias")
        psumm = summarize(period.cls, area, regions)
        psumm["brasil"] = dict(area_km2=round(float((area * (period.cls > 0)).sum()), 2))
        json.dump(psumm, open(f"{a.out}/{PERIOD_DAYS}dias.json", "w"), ensure_ascii=False, separators=(",", ":"))
        period_info = dict(days=len(period.dates), start=period.dates[0], end=period.dates[-1],
                           image=f"{PERIOD_DAYS}dias.png", parts=pparts, summary=f"{PERIOD_DAYS}dias.json")
        log.info("%d dias: %.1f km² com ameaça em algum dia", len(period.dates), psumm["brasil"]["area_km2"])
    w, s, e, n = GRID.bounds[0], GRID.bounds[1], GRID.bounds[2], GRID.bounds[3]
    manifest = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    model_version=version, provisional=provisional, provisional_reason=provisional_reason, bounds=[w, s, e, n], days=days,
                    params=dict(acc_days=ACC_DAYS, past_days=PAST_DAYS, water_max=WATER_MAX, store_frac=STORE_FRAC, coarse_deg=COARSE,
                                class_thresholds=list(thresholds)))
    if period_info:
        manifest["period"] = period_info
    if info:
        manifest["model"] = {k: v for k, v in info.items() if v is not None}
    json.dump(manifest, open(f"{a.out}/manifest.json", "w"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
