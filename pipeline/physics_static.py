"""Pré-calcula a parte estática da camada física (barreira, trechos, rios de origem) para a grade inteira.

A previsão diária só carrega o resultado (Release physics-v2), em vez de recalcular todo dia.
Uso: python pipeline/physics_static.py --static out/static --out out/physics
Saída: physics.npz (B float16 em m, R int32 trecho, src uint8, up_km2 float32) e meta.json.
"""
import argparse, datetime as dt, json, logging, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco import physics

log = logging.getLogger("physics_static")


SEG_PX = 30  # trechos de 0,25° (30 pixels de 30"); physics-v1 tinha um trecho por rede conectada


def compute(hand, log_acc, water, seg_px=SEG_PX):
    src = physics.river_sources(log_acc, water)
    B, R = physics.barrier_height(hand, src, seg_px)
    B[B > 1e8] = np.nan
    up = np.power(10.0, np.nan_to_num(log_acc, nan=-3)).astype(np.float32)
    return B, R, src, up


def main():
    import rasterio
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static")
    ap.add_argument("--out", default="out/physics")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    rd = lambda n: rasterio.open(f"{a.static}/{n}.tif").read(1).astype(np.float32)
    t = time.time()
    B, R, src, up = compute(rd("hand"), rd("log_acc"), rd("lc_water"))
    log.info("barreira pronta em %.0fs", time.time() - t)
    os.makedirs(a.out, exist_ok=True)
    np.savez_compressed(f"{a.out}/physics.npz", B=B.astype(np.float16), R=R.astype(np.int32),
                        src=src.astype(np.uint8), up_km2=up)
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                seg_px=SEG_PX, n_reaches=int(len(np.unique(R[R > 0]))), src_frac=float(src.mean()),
                reach_frac=float(np.isfinite(B).mean()), seconds=round(time.time() - t))
    json.dump(meta, open(f"{a.out}/meta.json", "w"), indent=2)
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
