"""Gera as camadas estáticas de 30 m de uma região de startreco/regioes.py (as mesmas 18 da grade nacional).

Cada etapa grava em --out e pode rodar num processo separado; relevo, cobertura e solo não dependem uma da
outra, e a drenagem precisa das três. --regiao escolhe a bacia (sem ela, a do Guaíba):
    python pipeline/data_static_30m.py fontes      limite da bacia e rios da ANA (só nas regiões com código da ANA)
    python pipeline/data_static_30m.py relevo      dem, slope, bacia
    python pipeline/data_static_30m.py cobertura   lc_* (7 classes)
    python pipeline/data_static_30m.py solo        soil_clay, soil_sand, soil_hsg
    python pipeline/data_static_30m.py drenagem    fdir, log_acc, stream, hand, up_*
    python pipeline/data_static_30m.py predios     altura média das construções (usa bacia e cobertura)
    python pipeline/data_static_30m.py conferir    buracos, área da bacia, rios da ANA e figuras

Saída: GeoTIFF em blocos de 512 px na grade da região (EPSG:4326, 1") e um meta_<etapa>.json com fontes,
estatísticas, tempo e pico de memória. Uso com recorte de teste: --bbox W S E N --out out/teste30
Fontes: ANADEM v1.0 (UFRGS/ANA, CC BY 4.0; reserva: Copernicus GLO-30), ESA WorldCover 2021, SoilGrids 2.0
(250 m), limite da bacia e rios da ANA. No Guaíba, o limite é o da SEMA-RS (base da UFRGS no Zenodo) e os rios são os da
BHO 6: os dois GeoPackages são baixados à mão para out/fontes30/; os endereços estão em startreco/regioes.py.
"""
import argparse, datetime as dt, json, logging, os, sys, threading, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
import rasterio
from startreco import hydro30, io, regioes, sources30
from startreco.grid import BLOCO, Grid
from data_static import hydrologic_group
from dataset import CHANNELS

log = logging.getLogger("data_static_30m")
UFRGS = regioes.GUAIBA.limite[0]
GUIA_M = 3.0  # rebaixo nos rios da ANA e na água do WorldCover, só para a direção do fluxo


class Medidor:
    """Tempo e pico de memória do processo, para o registro em docs/ESTADO.md."""

    def __enter__(self):
        import psutil
        self.t, self.pico, self.fim = time.time(), 0, False
        p = psutil.Process()

        def olhar():
            while not self.fim:
                self.pico = max(self.pico, p.memory_info().rss); time.sleep(0.5)
        self.th = threading.Thread(target=olhar, daemon=True); self.th.start()
        return self

    def __exit__(self, *a):
        self.fim = True; self.th.join()

    def info(self):
        return dict(segundos=round(time.time() - self.t), pico_ram_gb=round(self.pico / 2**30, 1))


def save(out, name, a, grid):
    """Grava uma camada e devolve as estatísticas do meta."""
    p = grid.profile(dtype="float32" if a.dtype.kind == "f" else str(a.dtype))
    if a.dtype.kind == "f":
        p.update(predictor=3)
    p.update(num_threads="ALL_CPUS", zlevel=6)
    with rasterio.open(f"{out}/{name}.tif", "w", **p) as dst:
        dst.write(a.astype(p["dtype"], copy=False), 1)
    v = a[::7, ::7].astype(np.float32)
    nan = float(np.mean([np.isnan(a[r:r + 1024]).mean() for r in range(0, a.shape[0], 1024)])) if a.dtype.kind == "f" else 0.0
    st = dict(p5=float(np.nanpercentile(v, 5)), p50=float(np.nanpercentile(v, 50)), p95=float(np.nanpercentile(v, 95)),
              nan_frac=nan)
    log.info("%s: %s", name, st)
    return st


def fontes(out, grid, a):
    """Limite da bacia e rios, da ANA, para qualquer lugar do Brasil."""
    if not a.reg.otto:
        return dict(arquivos=[a.bacia, a.bho], fontes={})
    os.makedirs(os.path.dirname(a.bacia), exist_ok=True)
    b = sources30.bacia_ana(*a.reg.otto); b.to_file(a.bacia, driver="GPKG"); r = sources30.rios_ana(grid.bounds); r.to_file(a.bho, driver="GPKG")
    return dict(arquivos=[a.bacia, a.bho], codigo=a.reg.otto[0], area_ana_km2=round(float(b.wts_gm_area.iloc[0])), trechos_de_rio=len(r),
                fontes=dict(bacia="ANA, BHO 6, bacias de Otto Pfafstetter", rios="ANA, BHO 2017 5K (rios com 5 km² ou mais de bacia)"))


def bacia(grid, path, camada=None):
    """Limite da bacia rasterizado na grade."""
    import pyogrio
    from rasterio.features import rasterize
    g = pyogrio.read_dataframe(path, **(dict(layer=camada) if camada else {})).to_crs("EPSG:4326")
    return rasterize([(x, 1) for x in g.geometry], out_shape=(grid.height, grid.width), transform=grid.transform,
                     fill=0, dtype="uint8")


def relevo(out, grid, a):
    dem = sources30.anadem(grid, a.reg.anadem)
    falta = float(np.isnan(dem).mean())
    log.info("ANADEM sem dado em %.4f%% da grade", 100 * falta)
    if falta:
        m = np.isnan(dem)
        dem[m] = sources30.glo30(grid, onde=m)[m]
    layers = dict(dem=save(out, "dem", dem, grid), slope=save(out, "slope", hydro30.slope_deg(dem, grid), grid),
                  bacia=save(out, "bacia", bacia(grid, a.bacia, a.reg.limite and a.reg.limite[1]), grid))
    return dict(layers=layers, anadem_sem_dado=falta, fontes=dict(
        dem='ANADEM v1.0 (UFRGS/ANA, CC BY 4.0, doi 10.5069/G9736P4G), bilinear para 1"; onde falta, Copernicus GLO-30',
        bacia="ANA, BHO 6, bacia de código " + a.reg.otto[0] if a.reg.otto else "rhguaiba_bacia (SEMA-RS), base da UFRGS no Zenodo, 10.5281/zenodo.14617475, CC BY 4.0"))


def cobertura(out, grid, a):
    names, pct, val = sources30.worldcover_percent(grid)
    layers = {}
    for k, nm in enumerate(names):
        with np.errstate(invalid="ignore", divide="ignore"):
            layers[f"lc_{nm}"] = save(out, f"lc_{nm}", pct[k] / val.astype(np.float32), grid)  # sem dado = NaN
    return dict(layers=layers, fontes=dict(landcover="ESA WorldCover 2021 v200 (CC BY 4.0), fração exata por pixel de 1\""))


def solo(out, grid, a):
    clay, f1 = sources30.soilgrids250("clay", grid)
    sand, f2 = sources30.soilgrids250("sand", grid)
    layers = dict(soil_clay=save(out, "soil_clay", clay, grid), soil_sand=save(out, "soil_sand", sand, grid),
                  soil_hsg=save(out, "soil_hsg", hydrologic_group(clay, sand), grid))
    return dict(layers=layers, preenchido_250m=dict(clay=f1, sand=f2),
                fontes=dict(soil="ISRIC SoilGrids 2.0 (CC BY 4.0), 250 m, média 0-30 cm; água e cidade com o vizinho mais próximo"))


def rios_ana(grid, path, min_km2):
    """Área a montante (km²) nos pixels dos rios da ANA com pelo menos min_km2; 0 fora deles."""
    import pyogrio
    from rasterio.features import rasterize
    g = pyogrio.read_dataframe(path, columns=["nuareamont"], bbox=grid.bounds, where=f"nuareamont >= {min_km2}")
    g = g.to_crs("EPSG:4326").sort_values("nuareamont")  # na confluência vale o rio maior
    return rasterize(zip(g.geometry, g.nuareamont), out_shape=(grid.height, grid.width), transform=grid.transform,
                     fill=0, dtype="float32")


def drenagem(out, grid, a):
    rd = lambda n: io.load(f"{out}/{n}.tif")
    t = time.time(); layers = {}
    dem = rd("dem"); land = np.isfinite(dem)
    guia = GUIA_M * np.minimum(2 * np.nan_to_num(rd("lc_water")), 1).astype(np.float32)
    guia[rios_ana(grid, a.bho, hydro30.STREAM_KM2) > 0] += GUIA_M
    flw, d8 = hydro30.flow(dem, grid, guia); del guia
    log.info("direção de fluxo em %.0fs", time.time() - t)
    layers["fdir"] = save(out, "fdir", d8, grid)
    area = hydro30.cell_area_km2(grid)
    acc = hydro30.accumulate(flw, None, area, land)
    log.info("área a montante em %.0fs", time.time() - t)
    la = np.log10(np.maximum(acc, 1e-4)).astype(np.float32); la[~land] = np.nan
    layers["log_acc"] = save(out, "log_acc", la, grid); del la
    stream = (acc >= hydro30.STREAM_KM2) & land
    layers["stream"] = save(out, "stream", stream.astype(np.uint8), grid)
    layers["hand"] = save(out, "hand", hydro30.hand(flw, d8, dem, stream, grid), grid)
    log.info("HAND em %.0fs", time.time() - t)
    r, c = hydro30.outlet(acc, grid, *a.reg.foz, raio_km=a.reg.raio_foz_km) if not a.bbox else np.unravel_index(int(np.argmax(acc)), acc.shape)
    layers["bacia_d8"] = save(out, "bacia_d8", hydro30.upstream_mask(flw, int(r), int(c), dem.shape).astype(np.uint8), grid)
    lon, lat = grid.lonlat()
    ex = dict(lon=float(lon[c]), lat=float(lat[r]), area_km2=float(acc[r, c]))
    del dem, stream, d8
    for nome, src in (("up_slope", "slope"), ("up_built", "lc_built"), ("up_clay", "soil_clay"), ("up_tree", "lc_tree")):
        u = (hydro30.accumulate(flw, rd(src), area, land) / np.maximum(acc, 1e-9)).astype(np.float32)
        u[~land] = np.nan
        layers[nome] = save(out, nome, u, grid)
        log.info("%s em %.0fs", nome, time.time() - t)
    return dict(layers=layers, exutorio=ex, stream_km2=hydro30.STREAM_KM2, guia_m=GUIA_M, fontes=dict(
        hydro="D8 pelo fundo do vale (carving, Soille et al. 2003), guiado pelos rios da ANA e pela água do "
              "WorldCover; acúmulo com pyflwdir; HAND no relevo original contra o perfil do rio ajustado"))


def predios(out, grid, a):
    """Altura das construções, para tirar os prédios do relevo na física (o ANADEM só tira a vegetação)."""
    onde = (io.load(f"{out}/bacia.tif") > 0) & (np.nan_to_num(io.load(f"{out}/lc_built.tif")) > 0.1)
    h, coberto, quadros = sources30.predios(grid, onde)
    return dict(layers=dict(predios=save(out, "predios", h, grid)), coberto_na_cidade=round(coberto, 4), quadros=quadros,
                fontes=dict(predios="Google Open Buildings 2.5D Temporal v1, 30/06/2022 (CC BY 4.0), média por pixel de 1\""))


def compara_bho(out, grid, path, min_km2=(10, 100, 1000), tol_px=3):
    """Rios calculados contra os da ANA, dentro da bacia: quanto de cada rede fica a até tol_px pixels da
    outra e quanto da rede da ANA tem área a montante parecida (até 10%, no maior rio a 300 m). O fluxo é guiado
    por esses mesmos rios, então isto mede se a guia funcionou; a conferência independente é a água do WorldCover."""
    from scipy import ndimage as ndi
    b = io.load(f"{out}/bacia.tif") > 0
    acc = 10 ** np.nan_to_num(io.load(f"{out}/log_acc.tif"), nan=-9)
    ana = rios_ana(grid, path, min(min_km2)) * b
    agua = np.nan_to_num(io.load(f"{out}/lc_water.tif")) > 0
    maior = ndi.maximum_filter(acc.astype(np.float32), 21); res = {}
    perto = lambda m: ndi.maximum_filter(m.astype(np.uint8), 2 * tol_px + 1) > 0
    for k in min_km2:
        ref = ana >= k
        calc = (acc >= k) & b
        # rios largos: a linha da ANA e a do D8 correm em lados diferentes do mesmo canal
        res[str(k)] = dict(ana_perto_do_calculado=round(float(perto(calc)[ref].mean()), 3),
                           calculado_perto_da_ana=round(float(perto(ref)[calc].mean()), 3),
                           area_a_ate_10pct=round(float((np.abs(maior[ref] / ana[ref] - 1) < 0.1).mean()), 3),
                           calculado_sobre_agua=round(float(agua[calc].mean()), 3),
                           px_ana=int(ref.sum()), px_calculado=int(calc.sum()))
        log.info("rios >= %d km²: %s", k, res[str(k)])
    return res


def figura(out, grid, nome, box, path_bho):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pyogrio
    r0, r1, c0, c1 = grid.window(*box)
    rd = lambda n: rasterio.open(f"{out}/{n}.tif").read(1, window=((r0, r1), (c0, c1)))
    dem, h, acc = rd("dem"), rd("hand"), rd("log_acc")
    ext = (box[0], box[2], box[1], box[3])
    fig, ax = plt.subplots(1, 2, figsize=(15, 7.5), constrained_layout=True)
    i0 = ax[0].imshow(dem, extent=ext, cmap="terrain", vmin=np.percentile(dem, 1), vmax=np.percentile(dem, 99))
    fig.colorbar(i0, ax=ax[0], shrink=0.7, label="relevo ANADEM (m)")
    i1 = ax[1].imshow(np.clip(h, 0, 30), extent=ext, cmap="viridis_r")
    fig.colorbar(i1, ax=ax[1], shrink=0.7, label="HAND (m, cortado em 30)")
    from scipy import ndimage as ndi
    rios = ndi.grey_dilation(np.nan_to_num(acc, nan=-9), size=3)
    rios = np.ma.masked_less(rios, 1.0)
    ax[0].imshow(rios, extent=ext, cmap="cool", vmin=1, vmax=5, interpolation="nearest")
    if path_bho and os.path.exists(path_bho):
        g = pyogrio.read_dataframe(path_bho, columns=["nuareamont"], bbox=box, where="nuareamont >= 10")
        g.plot(ax=ax[0], color="black", linewidth=0.6, aspect=None)
    for x in ax:
        x.set_xlim(box[0], box[2]); x.set_ylim(box[1], box[3]); x.set_xlabel("longitude"); x.set_ylabel("latitude")
    ax[0].set_title("Relevo, rios calculados (rosa e azul) e rios da ANA (preto)"); ax[1].set_title("HAND")
    fig.suptitle(f"{nome.replace('_', ' ').title()} - rios com 10 km² ou mais a montante")
    fig.savefig(f"{out}/fig_{nome}.png", dpi=90); plt.close(fig)


def conferir(out, grid, a):
    rd = lambda n: io.load(f"{out}/{n}.tif")
    b = rd("bacia") > 0
    buracos = {}
    for n, _ in CHANNELS:
        with rasterio.open(f"{out}/{n}.tif") as d:
            ok = d.crs.to_epsg() == 4326 and d.shape == (grid.height, grid.width) and d.block_shapes[0] == (BLOCO, BLOCO)
            assert ok, f"{n}: fora da grade regional"
            buracos[n] = int((~np.isfinite(d.read(1)) & b).sum())
        log.info("%s: %d pixels sem dado na bacia", n, buracos[n])
    area = hydro30.cell_area_km2(grid)[:, None]
    d8 = rd("bacia_d8") > 0
    km2 = lambda m: float((m * area).sum())
    res = dict(buracos_na_bacia=buracos, completas=not any(buracos.values()), area_bacia_km2=round(km2(b)),
               area_bacia_d8_km2=round(km2(d8)), iou_bacia=round(km2(b & d8) / km2(b | d8), 4))
    log.info("bacia: %s", {k: v for k, v in res.items() if k != "buracos_na_bacia"})
    if os.path.exists(a.bho):
        res["rios_ana"] = compara_bho(out, grid, a.bho)
    w, s, e, n = grid.bounds
    for nome, box in a.reg.figuras.items():
        if not (w <= box[0] and s <= box[1] and box[2] <= e and box[3] <= n):
            continue  # recorte de teste que não contém a cidade
        figura(out, grid, nome, box, a.bho)
    return res


ETAPAS = dict(fontes=fontes, relevo=relevo, cobertura=cobertura, solo=solo, drenagem=drenagem, predios=predios, conferir=conferir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS))
    ap.add_argument("--bacia", help="arquivo com o limite da bacia, no lugar do da região")
    ap.add_argument("--bho", help="arquivo com os trechos de rio da ANA, no lugar do da região")
    ap.add_argument("--bbox", nargs=4, type=float, help="recorte para teste: W S E N")
    a = regioes.argumentos(ap, out="static30"); a.bacia = a.bacia or (a.reg.limite[0] if a.reg.limite else a.reg.pasta("fontes") + "/bacia.gpkg"); a.bho = a.bho or a.reg.rios or a.reg.pasta("fontes") + "/rios.gpkg"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    grid = a.reg.grid
    if a.bbox:
        w, s, e, n = a.bbox
        grid = Grid(west=w, north=n, res=grid.res, width=round((e - w) * 3600), height=round((n - s) * 3600))
    os.makedirs(a.out, exist_ok=True)
    with Medidor() as m:
        meta = ETAPAS[a.etapa](a.out, grid, a)
    meta.update(etapa=a.etapa, **m.info(), generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                grid=dict(west=grid.west, north=grid.north, res=grid.res, width=grid.width, height=grid.height))
    io.write_meta(f"{a.out}/meta_{a.etapa}.json", meta)
    print(json.dumps({k: v for k, v in meta.items() if k not in ("layers", "grid", "fontes")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
