"""Pré-calcula a parte da física a 30 m que não depende da chuva: trechos de rio, barreira e curva cota × volume.

Tudo é calculado na bacia inteira, para a água poder cruzar o limite dos blocos.
O chão é o ANADEM menos os prédios: ele só desconta a vegetação, e numa cidade densa mede quase no telhado.
Uso: python pipeline/physics_30m.py [--regiao chopim]
Saída: barreira.tif (uint16, cm acima do rio; 65535 = a água não chega), trecho.tif (int32), trechos.npz (por trecho:
seguinte, comprimento, área a montante, curva-número média a montante, cota do leito, centro da bacia local, água
permanente se for lago, curva cota × volume por km) e meta.json. Na região com córregos, também barreira_corrego.tif e corrego.tif, e os
trechos deles vêm depois dos rios no trechos.npz (rios: onde começam; incl: inclinação; pico: quantas vezes o pico passa da média do dia).
"""
import argparse, datetime as dt, json, logging, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from data_static_30m import Medidor, save
from forecast import CN, curve_number
from startreco import hydro30, io, physics30, regioes, vazao30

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


def corregos(dem, d8, acc, rio, limite, km2, grid, cn, primeiro):
    """A camada dos córregos da bacia: de km2 de área a montante até virar rio. A água sai pelo caminho de menor barreira, e o chão que ela
    alcança primeiro a partir de um rio fica com o rio. Devolve (B, R, tabela), com os trechos numerados a partir de primeiro."""
    flw = hydro30.raster(d8, grid); fio = (acc >= km2) & ~rio & limite; todos = fio | rio
    leito = hydro30.river_profile(d8, dem, todos, grid)
    hand = hydro30._hand(flw.idxs_ds, flw.idxs_seq, todos.ravel(), leito.ravel()).reshape(dem.shape); hand[~np.isfinite(dem)] = np.nan
    lab, prox, km = physics30._trechos(flw.idxs_ds, flw.idxs_seq, fio.ravel(), _passo_km(flw, grid), physics30.MAX_KM)
    n = len(prox); i = np.flatnonzero(fio); alto, baixo = np.full(n, -np.inf), np.full(n, np.inf)
    np.maximum.at(alto, lab[i], leito.ravel()[i]); np.minimum.at(baixo, lab[i], leito.ravel()[i]); alto[0] = baixo[0] = 0
    lab[rio.ravel()] = n  # todos os rios num trecho só, que disputa o chão com os córregos e depois sai
    bacia = physics30._bacias(flw.idxs_ds, flw.idxs_seq, lab).reshape(dem.shape); lab = lab.reshape(dem.shape)
    B, R = physics30.barreira(hand, lab, int(physics30.HMAX_CORREGO * 100))
    t, _ = tabela(lab, bacia, np.append(prox, 0).astype(prox.dtype), np.append(km, 1).astype(km.dtype), cn, np.where(todos, leito, 0), B, R, grid)
    t = {k: v[1:n] for k, v in t.items()}
    t.update(incl=physics30.inclinacao_dos_corregos(prox, km, alto, baixo)[1:], pico=physics30.pico_do_dia(t["area_km2"]))
    t["prox"] = np.where(t["prox"] > 0, t["prox"] + primeiro - 1, 0)
    fora = (R == n) | (R == 0) | ~limite; R = np.where(fora, 0, R + primeiro - 1).astype(np.int32); B[fora] = physics30.SEM_B
    log.info("%d trechos de córrego", n - 1)
    return B, R, t


def com_corregos(t, c):
    """A tabela dos rios com a dos córregos no fim. O fim de um córrego não deságua em ninguém: a água dele já está na conta do rio."""
    t = dict(t, incl=vazao30.inclinacao(t), pico=np.ones(len(t["prox"])))
    return {**{k: np.concatenate((v, c[k].astype(v.dtype))) for k, v in t.items()}, "rios": np.int64(len(t["prox"]))}


def _passo_km(flw, grid):
    """Distância (km) de cada pixel até o seguinte."""
    ds = flw.idxs_ds; W = grid.width; i = np.arange(ds.size, dtype=ds.dtype)
    dr = np.abs(ds // W - i // W).astype(np.float32); dc = np.abs(ds % W - i % W).astype(np.float32)
    _, lat = grid.lonlat(); m = grid.res * 111.32
    dc *= np.repeat((m * np.cos(np.deg2rad(lat))).astype(np.float32), W)
    return np.hypot(dr * np.float32(m), dc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--com-predios", action="store_true", help="usa o relevo como ele vem, sem tirar os prédios")
    a = regioes.argumentos(ap, static="static30", labels="labels30", out="fisica30")  # labels: a água permanente (agua_<região>.tif)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    os.makedirs(a.out, exist_ok=True); g = a.reg.grid
    rd = lambda n: io.load(f"{a.static}/{n}.tif")
    with Medidor() as med:
        agua = io.load(f"{a.labels}/agua_{a.reg.nome}.tif") == 1 if a.reg.lago else None  # sem lago com régua, represa é rio
        dem = rd("dem") if a.com_predios else chao(rd("dem"), rd("predios"))
        d8, rio, limite, cn = rd("fdir"), rd("stream") > 0, rd("bacia") > 0, curva_numero(a.static)
        B, R, t = calcula(dem, d8, rio, g, cn, agua, limite); n_rios, rios_km = len(t["prox"]), float(t["km"].sum())
        save(a.out, "barreira", B, g); save(a.out, "trecho", R, g)
        if a.reg.corregos:
            Bc, Rc, c = corregos(dem, d8, 10 ** np.nan_to_num(rd("log_acc"), nan=-9), rio, limite, a.reg.corregos, g, cn, n_rios); t = com_corregos(t, c)
            save(a.out, "barreira_corrego", Bc, g); save(a.out, "corrego", Rc, g)
        np.savez_compressed(f"{a.out}/trechos.npz", **t, **({"calha": np.array(a.reg.calha)} if a.reg.calha else {}))
    meta = dict(generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **med.info(),
                trechos=n_rios - 1, corregos_km2=a.reg.corregos, trechos_de_corrego=len(t["prox"]) - n_rios, max_km=physics30.MAX_KM, hmax_m=physics30.HMAX, passo_m=physics30.PASSO_M, suave=physics30.SUAVE,
                predio=None if a.com_predios else PREDIO, rios_km2=hydro30.STREAM_KM2, comprimento_km=round(rios_km),
                alcance_frac=round(float((R > 0).mean()), 3), maior_area_km2=round(float(t["area_km2"].max())))
    io.write_meta(f"{a.out}/meta.json", meta)
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
