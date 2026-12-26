"""Valida o StarTreco contra cheia observada (Release validation-v1) e calibra a fração do escoamento.

Para cada evento de validation-v1: roda a U-Net (último model-*) na janela do evento, com borda; aplica a
camada física com a chuva observada (máxima soma de ACC_DAYS dias da série do evento); compara com a mancha
observada do Copernicus EMS só dentro da AOI.

Métricas (dentro da AOI, mancha observada = fração > OBS_THR):
- U-Net sem física (prob >= limiar do modelo), U-Net + física (classe > 0), só física (profundidade >= 30 cm)
  e HAND <= 5 m (referência simples);
- IoU, acerto em área construída (lc_built > 0,1), área prevista e observada (km²);
- U-Net + física para cada fração do escoamento em STORE_FRACS (calibração do STORE_FRAC da previsão).
Referência: v7, IoU 0,68 em Porto Alegre, maio/2024.

Uso: python pipeline/validate.py --static out/static --physics out/physics --model out/model
                                 --validation out/validation --out out/validate
Saída: results.json, fig_<code>.png e results.md (tabela para docs/validacao.md).
"""
import argparse, json, logging, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco.grid import GRID
from startreco import physics
import forecast as fc

log = logging.getLogger("validate")
OBS_THR = 0.3
STORE_FRACS = (0.05, 0.1, 0.25, 0.5, 1.0)
PAD = 64  # pixels de borda para a U-Net ver o entorno
V7_IOU = 0.68


def event_rain(rain_json, acc_days=fc.ACC_DAYS):
    """Chuva acumulada do evento por ponto: a maior soma de acc_days dias seguidos (mm)."""
    pts = rain_json["points"]
    out = []
    for p in pts:
        mm = np.asarray(p["mm"], np.float32)
        k = min(acc_days, len(mm))
        s = np.convolve(mm, np.ones(k, np.float32), "valid").max() if len(mm) else 0.0
        out.append((p["lat"], p["lon"], float(s)))
    return out


def rain_field(points, shape, grid=GRID):
    """Campo de chuva na grade inteira: vizinho mais próximo dos pontos do evento perto deles e a média
    dos pontos no resto do Rio Grande do Sul (a bacia a montante passa da caixa do evento)."""
    from scipy.spatial import cKDTree
    lat = np.array([p[0] for p in points]); lon = np.array([p[1] for p in points]); v = np.array([p[2] for p in points])
    H, W = shape
    field = np.zeros(shape, np.float32)
    w, s, e, n = (-57.7, -33.8, -49.6, -27.0)
    r0, r1, c0, c1 = grid.window(w, s, e, n)
    rr, cc = np.mgrid[r0:r1, c0:c1]
    plat = grid.north - (rr + 0.5) * grid.res; plon = grid.west + (cc + 0.5) * grid.res
    d, i = cKDTree(np.c_[lat, lon]).query(np.c_[plat.ravel(), plon.ravel()])
    vals = np.where(d < 0.25, v[i], v.mean()).reshape(rr.shape)
    field[r0:r1, c0:c1] = vals
    return field


def metrics(pred, obs, aoi, built, area):
    p = pred & aoi; o = obs & aoi
    inter = float((area * (p & o)).sum()); union = float((area * (p | o)).sum())
    bi = float((area * (p & o & built)).sum()); bu = float((area * ((p | o) & built)).sum())
    return dict(iou=round(inter / union, 3) if union else None, iou_built=round(bi / bu, 3) if bu else None,
                pred_km2=round(float((area * p).sum()), 1), obs_km2=round(float((area * o).sum()), 1))


def figure(path, obs, prob_cls, phys_cls, aoi, title):
    from PIL import Image, ImageDraw
    H, W = obs.shape; s = max(1, int(600 / max(H, W)))
    def panel(mask_obs, mask_pred):
        rgb = np.full((H, W, 3), 245, np.uint8)
        rgb[~aoi] = (210, 210, 210)
        rgb[mask_obs & ~mask_pred] = (59, 130, 246)    # só observada: azul
        rgb[mask_pred & ~mask_obs] = (245, 158, 11)    # só prevista: laranja
        rgb[mask_obs & mask_pred] = (22, 101, 52)      # acerto: verde
        return Image.fromarray(rgb).resize((W * s, H * s), Image.NEAREST)
    from PIL import ImageFont
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 14)
    except OSError:
        font = None
    a, b = panel(obs, prob_cls), panel(obs, phys_cls)
    img = Image.new("RGB", (a.width * 2 + 30, a.height + 60), "white")
    img.paste(a, (10, 50)); img.paste(b, (a.width + 20, 50))
    d = ImageDraw.Draw(img)
    d.text((10, 5), title, fill="black", font=font)
    d.text((10, 25), "U-Net sem camada física", fill="black", font=font)
    d.text((a.width + 20, 25), "U-Net + camada física", fill="black", font=font)
    img.save(path)


def main():
    import rasterio
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static")
    ap.add_argument("--physics", default="out/physics")
    ap.add_argument("--model", default="out/model")
    ap.add_argument("--validation", default="out/validation")
    ap.add_argument("--out", default="out/validate")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    rd = lambda n: rasterio.open(f"{a.static}/{n}.tif").read(1).astype(np.float32)
    meta = json.load(open(os.path.join(a.validation, "meta.json")))
    area, hand, hsg = rd("area_km2"), rd("hand"), rd("soil_hsg")
    lc = {n: rd(f"lc_{n}") for n in fc.CN}
    cn = fc.curve_number(lc, hsg)
    built_full = rd("lc_built") > 0.1
    ph = dict(np.load(os.path.join(a.physics, "physics.npz")))
    B, R, src, up = ph["B"].astype(np.float32), ph["R"], ph["src"].astype(bool), ph["up_km2"]
    reaches = physics.Reaches(B, R, area)
    has_model = os.path.exists(os.path.join(a.model, "model.onnx"))
    info = fc.model_info(a.model) if has_model else dict(version="fisica-hand", threshold=0.3)
    thresholds = fc.class_thresholds(info["threshold"])
    names = fc.check_norm(a.model) if has_model else []
    results = dict(model=info, obs_thr=OBS_THR, store_fracs=list(STORE_FRACS), v7_iou_porto_alegre=V7_IOU, events=[])
    for ev in meta["events"]:
        code = ev["code"]
        r0, r1, c0, c1 = ev["window"]
        R0, R1 = max(r0 - PAD, 0), min(r1 + PAD, GRID.height); C0, C1 = max(c0 - PAD, 0), min(c1 + PAD, GRID.width)
        sl = (slice(r0, r1), slice(c0, c1))
        obs = rasterio.open(f"{a.validation}/obs_{code}.tif").read(1) > OBS_THR
        aoi = rasterio.open(f"{a.validation}/aoi_{code}.tif").read(1) > 0
        if has_model:
            layers = {n: rd(n)[R0:R1, C0:C1] for n in names}
            pw = fc.susceptibility_onnx(a.model, layers)
            prob = np.zeros(B.shape, np.float32); prob[R0:R1, C0:C1] = pw
        else:
            prob = fc.susceptibility_hand(hand)
        rain = rain_field(event_rain(json.load(open(f"{a.validation}/rain_{code}.json"))), B.shape)
        q = fc.scs_runoff(rain, cn)
        er = dict(code=code, name=ev.get("name"), rain_acc_mm_mean=round(float(rain[sl][aoi].mean()), 1), by_frac={})
        best = None
        for f in STORE_FRACS:
            V = physics.volume_by_reach(R, src, up, q, frac=f)
            cls, depth = physics.apply(prob, B, reaches, reaches.level_for_volume(V), thresholds=thresholds)
            m = metrics(cls[sl] > 0, obs, aoi, built_full[sl], area[sl])
            mp = metrics(depth[sl] >= physics.MIN_DEPTH, obs, aoi, built_full[sl], area[sl])
            er["by_frac"][str(f)] = dict(unet_fisica=m, so_fisica=mp)
            if best is None or (m["iou"] or 0) > (er["by_frac"][str(best)]["unet_fisica"]["iou"] or 0):
                best, best_cls = f, cls[sl] > 0
        er["best_store_frac"] = best
        er["unet_sem_fisica"] = metrics(prob[sl] >= thresholds[0], obs, aoi, built_full[sl], area[sl])
        er["hand_5m"] = metrics(np.nan_to_num(hand[sl], nan=99) <= 5, obs, aoi, built_full[sl], area[sl])
        er["unet_fisica"] = er["by_frac"][str(best)]["unet_fisica"]
        er["unet_fisica_frac_atual"] = er["by_frac"][str(fc.STORE_FRAC)]["unet_fisica"] if str(fc.STORE_FRAC) in er["by_frac"] else None
        figure(f"{a.out}/fig_{code}.png", obs & aoi, (prob[sl] >= thresholds[0]) & aoi, best_cls & aoi, aoi,
               f"{code} - mancha observada (azul), prevista (laranja), acerto (verde) - modelo {info['version']}")
        results["events"].append(er)
        log.info("%s: U-Net %s | U-Net+física (frac %s) %s", code, er["unet_sem_fisica"], best, er["unet_fisica"])
    json.dump(results, open(f"{a.out}/results.json", "w"), ensure_ascii=False, indent=2)
    lines = ["| Evento | Método | IoU | IoU área construída | Prevista (km²) | Observada (km²) |", "| --- | --- | --- | --- | --- | --- |"]
    for er in results["events"]:
        for nome, k in (("U-Net sem física", "unet_sem_fisica"), (f"U-Net + física (frac {er['best_store_frac']})", "unet_fisica"),
                        ("HAND <= 5 m", "hand_5m")):
            m = er[k]
            lines.append(f"| {er['code']} | {nome} | {m['iou']} | {m['iou_built']} | {m['pred_km2']} | {m['obs_km2']} |")
    open(f"{a.out}/results.md", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
