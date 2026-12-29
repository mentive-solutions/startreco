"""Monta o dataset de treino da U-Net a 30 m (Fase 3 do Plano v3).

Entradas: as 18 camadas de dataset.CHANNELS em out/static30, normalizadas com a média e o desvio do treino.
Alvo: cheia de maio/2024 vista pelo Sentinel-2 (labels_cheias.py). 0 seco, 1 inundado, 255 fora da perda: água
permanente, não observado, fora da divisão e, só no treino, onde outra fonte de maio/2024 viu cheia e a Sentinel-2
não (a imagem é de dias depois do pico no Taquari, e o "seco" dela ali não é confiável).
O alvo "todas" também conta como cheia, só no treino, o que o CEMS e o GFM viram; a validação e o teste são sempre a
Sentinel-2 pura.
Recortes de 256 × 256 px: passo de 192 no treino; na validação sem sobreposição, para o IoU não contar pixel repetido.

Uso: python pipeline/dataset_30m.py --out out/dataset30
Saída: x.npy (C × H × W, float16, a grade inteira), y_s2.npy e y_todas.npy (H × W, uint8), norm.json, tiles.json
e meta.json. O train.py lê os recortes direto desses arquivos.
"""
import argparse, datetime as dt, json, logging, os, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from dataset import CHANNELS, tile_origins, transform
from data_static_30m import Medidor
from labels_cheias import CHEIA, GFM, SECO, SEM, TREINO, VALIDACAO
from startreco import io
from startreco.grid import GRID_GUAIBA

log = logging.getLogger("dataset_30m")
TILE, PASSO = 256, 192
MIN_VALIDO = 0.05  # parte mínima do recorte com alvo
MAIO = ("ufrgs_planet", "emsr720", "gfm_2024_05")  # outras fontes da mesma cheia
OBSERVADAS = ("emsr720", *[e for e in GFM if "bahia" not in e])  # cheias vistas por satélite; a Planet é reconstrução


def alvo(s2, outras_maio, divisao, extras=()):
    """Alvo do treino: s2 é o rótulo; outras_maio só tiram pixels da perda; extras (opcional) contam como cheia."""
    y = np.where((s2 == SECO) | (s2 == CHEIA), s2, SEM).astype(np.uint8)
    treino = divisao == TREINO
    for o in outras_maio:
        y[treino & (y == SECO) & (o == CHEIA)] = SEM
    for o in extras:
        y[treino & (s2 != 2) & (o == CHEIA)] = CHEIA
    y[divisao == 0] = SEM
    return y


def normalizacao(a, nome, tipo, onde, n=2_000_000, seed=0):
    v = a[onde]; v = v[np.isfinite(v)]
    if v.size > n:
        v = np.random.default_rng(seed).choice(v, n, replace=False)
    sd = float(v.std(dtype=np.float64))
    return dict(name=nome, transform=tipo, mean=float(v.mean(dtype=np.float64)), std=sd if sd > 1e-6 else 1.0)


def normaliza(a, n):
    """A conta de dataset.apply_norm em faixas, para não triplicar a memória da grade de 30 m."""
    out = np.empty(a.shape, np.float16)
    for r in range(0, a.shape[0], 1024):
        z = (transform(a[r:r + 1024], n["transform"]) - n["mean"]) / n["std"]
        out[r:r + 1024] = np.clip(np.nan_to_num(z, nan=0.0, posinf=0.0, neginf=0.0), -10, 10)
    return out


def recortes(y, divisao, parte, passo, size=TILE, min_valido=MIN_VALIDO):
    """Origens (linha, coluna) dos recortes com alvo suficiente na parte."""
    ok = (y != SEM) & (divisao == parte)
    s = np.zeros((ok.shape[0] + 1, ok.shape[1] + 1), np.int32)  # soma acumulada: conta os válidos de cada recorte
    np.cumsum(np.cumsum(ok, 0, dtype=np.int32), 1, out=s[1:, 1:])
    return [(r, c) for r, c in tile_origins(*ok.shape, size, passo)
            if s[r + size, c + size] - s[r, c + size] - s[r + size, c] + s[r, c] >= min_valido * size * size]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static30")
    ap.add_argument("--labels", default="out/labels30")
    ap.add_argument("--out", default="out/dataset30")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True)
    os.environ.setdefault("GDAL_NUM_THREADS", "4")
    g = GRID_GUAIBA; forma = (g.height, g.width)
    with Medidor() as med:
        rl = lambda n: io.load(f"{a.labels}/{n}.tif")
        div, s2 = rl("divisao"), rl("ufrgs_s2")
        maio = [rl(n) for n in MAIO]
        ys = dict(s2=alvo(s2, maio, div), todas=alvo(s2, maio, div, [rl(n) for n in OBSERVADAS]))
        del maio, s2
        for n, y in ys.items():
            np.save(f"{a.out}/y_{n}.npy", np.where(div == 0, SEM, y).astype(np.uint8))
        tiles = dict(treino=recortes(ys["s2"], div, TREINO, PASSO), validacao=recortes(ys["s2"], div, VALIDACAO, TILE))
        np.save(f"{a.out}/divisao.npy", div)
        px = {n: {p: dict(inundado=int(((y == CHEIA) & (div == k)).sum()), seco=int(((y == SECO) & (div == k)).sum()))
                  for p, k in (("treino", TREINO), ("validacao", VALIDACAO))} for n, y in ys.items()}
        log.info("recortes: %s; pixels: %s", {k: len(v) for k, v in tiles.items()}, px)
        onde = np.zeros(forma, bool); onde[::7, ::7] = ((ys["s2"] != SEM) & (div == TREINO))[::7, ::7]
        del ys
        x = np.lib.format.open_memmap(f"{a.out}/x.npy", "w+", np.float16, (len(CHANNELS), *forma))

        def canal(k):
            nome, tipo = CHANNELS[k]
            v = io.load(f"{a.static}/{nome}.tif")
            assert v.shape == forma, f"{nome}: fora da grade regional"
            t = transform(v[onde], tipo)
            n = normalizacao(t, nome, tipo, np.ones(t.shape, bool))
            x[k] = normaliza(v, n)
            log.info("%s: média %.3f, desvio %.3f", nome, n["mean"], n["std"])
            return n
        with ThreadPoolExecutor(3) as ex:
            norm = list(ex.map(canal, range(len(CHANNELS))))
        x.flush()
    with open(f"{a.out}/norm.json", "w") as f:
        json.dump(dict(channels=norm, target="cheia observada (Sentinel-2, maio/2024)"), f, indent=2)
    with open(f"{a.out}/tiles.json", "w") as f:
        json.dump(dict(size=TILE, **tiles), f)
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **med.info(), tile=TILE,
                passo=dict(treino=PASSO, validacao=TILE), channels=[n for n, _ in CHANNELS], pixels=px,
                recortes={k: len(v) for k, v in tiles.items()}, fora_da_perda=list(MAIO), cheias_extras_todas=list(OBSERVADAS))
    io.write_meta(f"{a.out}/meta.json", meta)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
