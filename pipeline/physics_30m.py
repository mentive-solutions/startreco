"""Pré-calcula a parte da física a 30 m que não depende da chuva: trechos de rio, barreira e curva cota × volume.

Tudo é calculado na bacia inteira, para a água poder cruzar o limite dos blocos.
O chão é o ANADEM menos os prédios: ele só desconta a vegetação, e numa cidade densa mede quase no telhado.
Uso: python pipeline/physics_30m.py --static out/static30 --out out/fisica30
Saída: barreira.tif (uint16, cm acima do rio; 65535 = a água não chega), trecho.tif (int32), trechos.npz (por trecho:
seguinte, comprimento, área a montante, curva-número média a montante, cota do leito, centro da bacia local, água
permanente se for lago, curva cota × volume por km) e meta.json.
"""
import argparse, datetime as dt, json, logging, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from data_static_30m import Medidor, save
from forecast import CN, curve_number
from startreco import hydro30, io, physics30
from startreco.grid import GRID_GUAIBA

log = logging.getLogger("physics_30m")
PREDIO = 0.6        # parte da altura do prédio que aparece no ANADEM (docs/validacao.md)
PREDIO_SIGMA = 2.0  # pixels: o radar que gerou o relevo enxerga borrado


def chao(dem, predios):
    """Relevo sem os prédios. predios: altura média das construções no pixel (m; 0 = nada construído)."""
    from scipy import ndimage as ndi
    return dem - np.float32(PREDIO) * ndi.gaussian_filter(np.nan_to_num(predios), PREDIO_SIGMA)


def curva_numero(static, passo=2048):
    """Curva-número (30 m) em faixas: as sete coberturas de uma vez não cabem na memória."""
    import rasterio
    fontes = {n: rasterio.open(f"{static}/lc_{n}.tif") for n in CN}
    solo = rasterio.open(f"{static}/soil_hsg.tif")
    H, W = solo.shape; out = np.zeros((H, W), np.float32)
    for r in range(0, H, passo):
        w = ((r, min(r + passo, H)), (0, W))
        out[r:r + passo] = curve_number({n: d.read(1, window=w) for n, d in fontes.items()}, solo.read(1, window=w))
    return out


def tabela(lab, bacia, prox, km, cn, leito, B, R, grid, agua=None, limite=None):
    """Atributos por trecho (a posição 0 não é trecho nenhum) e o novo número de cada um, com os lagos unidos."""
    n = len(prox); area = hydro30.cell_area_km2(grid); lon, lat = grid.lonlat()
    H, W = lab.shape; soma = np.zeros((4, n)); cota = np.zeros(n); px = np.zeros(n)
    for i in range(H):  # por linha: um bincount na grade toda pediria 2 GB por atributo
        b = bacia[i]; a = np.bincount(b, minlength=n) * area[i]
        soma[0] += a; soma[1] += np.bincount(b, cn[i], n) * area[i]
        soma[2] += np.bincount(b, lon, n) * area[i]; soma[3] += a * lat[i]
        r = lab[i]; cota += np.bincount(r, leito[i], n); px += np.bincount(r, minlength=n)
    novo = np.arange(n, dtype=np.int32); curva = physics30.curva_volume(B, R, area, n); lago_km2 = np.zeros(n)
    if agua is not None:
        lago = physics30.acha_lagos(lab, agua, n, limite)
        novo, prox, km = physics30.une_lagos(prox, km, physics30.soma_a_montante(prox, soma[0]), lago)
        n = len(prox); junta = lambda v: np.bincount(novo, v, n)
        soma = np.stack([junta(s) for s in soma]); cota, px = junta(cota), junta(px)
        curva = np.stack([junta(c) for c in curva.T], 1); lago_km2 = np.zeros(n); e_lago = np.zeros(n, bool); e_lago[novo[lago > 0]] = True
        for i in range(H):
            lago_km2 += np.bincount(novo[R[i][agua[i]]], minlength=n) * area[i]
        lago_km2[~e_lago] = 0; lago_km2[0] = 0
        log.info("%d trechos dentro de %d lagos; ficam %d", int((lago > 0).sum()), len(np.unique(lago[lago > 0])), n - 1)
    local = soma[0]; seguro = np.maximum(local, 1e-9); mont = physics30.soma_a_montante(prox, local)
    cota = (cota / np.maximum(px, 1)).astype(np.float32); princ = physics30.principal(prox, mont)
    curva = physics30.represada(curva, prox, princ, cota, physics30.PASSO_M)
    return dict(prox=prox, km=km, local_km2=local, area_km2=mont,
                cn=physics30.soma_a_montante(prox, soma[1]) / np.maximum(mont, 1e-9),
                lon=soma[2] / seguro, lat=soma[3] / seguro, cota=cota, lago_km2=lago_km2,
                curva=physics30.suaviza(curva, km, prox, princ).astype(np.float32)), novo


def calcula(dem, d8, stream, grid, cn, agua=None, limite=None):
    """Trechos, barreira e tabela a partir do relevo e do fluxo. agua: água permanente, para achar os lagos; limite:
    a bacia, que separa o Guaíba da Lagoa dos Patos. Devolve (B, R, tabela)."""
    flw = hydro30.raster(d8, grid)
    leito = hydro30.river_profile(d8, dem, stream, grid)
    hand = hydro30._hand(flw.idxs_ds, flw.idxs_seq, stream.ravel(), leito.ravel()).reshape(dem.shape)
    hand[~np.isfinite(dem)] = np.nan
    lab, prox, km = physics30._trechos(flw.idxs_ds, flw.idxs_seq, stream.ravel(), _passo_km(flw, grid), physics30.MAX_KM)
    bacia = physics30._bacias(flw.idxs_ds, flw.idxs_seq, lab).reshape(dem.shape); lab = lab.reshape(dem.shape)
    log.info("%d trechos", len(prox) - 1)
    B, R = physics30.barreira(hand, lab, int(physics30.HMAX * 100))
    log.info("barreira pronta: a água pode chegar a %.1f%% da grade", 100 * float((R > 0).mean()))
    t, novo = tabela(lab, bacia, prox, km, cn, np.where(stream, leito, 0), B, R, grid, agua, limite)
    return B, novo[R], t


def _passo_km(flw, grid):
    """Distância (km) de cada pixel até o seguinte."""
    ds = flw.idxs_ds; W = grid.width; i = np.arange(ds.size, dtype=ds.dtype)
    dr = np.abs(ds // W - i // W).astype(np.float32); dc = np.abs(ds % W - i % W).astype(np.float32)
    _, lat = grid.lonlat(); m = grid.res * 111.32
    dc *= np.repeat((m * np.cos(np.deg2rad(lat))).astype(np.float32), W)
    return np.hypot(dr * np.float32(m), dc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", default="out/static30")
    ap.add_argument("--labels", default="out/labels30", help="de onde vem a água permanente (agua_guaiba.tif)")
    ap.add_argument("--out", default="out/fisica30")
    ap.add_argument("--com-predios", action="store_true", help="usa o relevo como ele vem, sem tirar os prédios")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True); g = GRID_GUAIBA
    rd = lambda n: io.load(f"{a.static}/{n}.tif")
    with Medidor() as med:
        agua = io.load(f"{a.labels}/agua_guaiba.tif") == 1
        dem = rd("dem") if a.com_predios else chao(rd("dem"), rd("predios"))
        B, R, t = calcula(dem, rd("fdir"), rd("stream") > 0, g, curva_numero(a.static), agua, rd("bacia") > 0)
        save(a.out, "barreira", B, g); save(a.out, "trecho", R, g)
        np.savez_compressed(f"{a.out}/trechos.npz", **t)
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **med.info(),
                trechos=len(t["prox"]) - 1, max_km=physics30.MAX_KM, hmax_m=physics30.HMAX, passo_m=physics30.PASSO_M, suave=physics30.SUAVE,
                predio=None if a.com_predios else PREDIO, rios_km2=hydro30.STREAM_KM2, comprimento_km=round(float(t["km"].sum())),
                alcance_frac=round(float((R > 0).mean()), 3), maior_area_km2=round(float(t["area_km2"].max())))
    io.write_meta(f"{a.out}/meta.json", meta)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
