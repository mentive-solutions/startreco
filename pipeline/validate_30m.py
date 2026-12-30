"""Calibra e testa a previsão a 30 m contra a cheia observada de maio/2024 (Fase 3 do Plano v3).

Etapas, nesta ordem:
    python pipeline/vazao_30m.py comum         antes de tudo: cheia comum e vazão diária dos eventos
    python pipeline/validate_30m.py susc       U-Net na bacia inteira -> out/susc30/susc.tif, e conferência do ONNX
    python pipeline/validate_30m.py calibrar   escolhe fator e limiar SÓ nas sub-bacias de validação (Sinos e Gravataí)
    python pipeline/validate_30m.py testar     mede no teste reservado com a calibração gravada; não escolhe nada
    python pipeline/validate_30m.py relevos    ANADEM contra FABDEM, com o mesmo fluxo e o mesmo nível da água
    python pipeline/validate_30m.py faixas     quanto alaga em cada faixa do mapa (vermelho, laranja e amarelo), fora do teste
    python pipeline/validate_30m.py eventos    área prevista em outras cheias, em período sem cheia e em 200 mm em 2, 5 e 10 dias
    python pipeline/validate_30m.py risco      quanto o mapa cobre das áreas de risco de inundação do Serviço Geológico do Brasil

Com --regiao valem susc e risco. As outras medem contra a cheia de maio/2024, que só há no Guaíba.
Rótulo: Sentinel-2 (ufrgs_s2). Só contam os pixels observados e fora da água permanente. IoU pela área em km².
Comparados: U-Net + física, U-Net sozinha, só física, HAND <= 5 m e a mancha do HEC-RAS da UFRGS.
"""
import argparse, datetime as dt, json, logging, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import numba
import numpy as np
import rasterio
from data_static_30m import Medidor, save
from labels_cheias import CHEIA, SECO, TESTE, VALIDACAO, TREINO, camada, pinta
from physics_30m import chao
from dataset import CHANNELS
from dataset_30m import normaliza
from startreco import hydro30, io, physics30, regioes, sources30
from startreco.grid import BLOCO, GRID_GUAIBA, Grid

log = logging.getLogger("validate_30m")
G = GRID_GUAIBA
EVENTO, ATE = "2024-05", "2024-05-08"   # até a segunda imagem da Sentinel-2
ESCALA = 250          # suscetibilidade gravada em 1 byte: 0 a 250
FATORES = np.round(np.geomspace(0.25, 8, 21), 3)  # quanto a água da várzea anda mais devagar que 1 m/s num rio que cai 1 m por km
GFM = {"2020-07": "2020_07", "2023-09": "2023_09", "2024-05": "2024_05", "2025-06": "2025_06"}  # rótulo do radar em cada evento
LIMIARES = np.arange(5, 246, 5)  # em unidades de ESCALA (0,02 a 0,98)
MARGEM, MIN_KM2 = 0.02, 200.0    # critério de pronto da Fase 3
HECRAS = "rhguaiba_hecras_inundacao_simulada_550cm"
MUNICIPIOS = {"4314902": "Porto Alegre", "4304606": "Canoas", "4306767": "Eldorado do Sul"}
CAIXA_RELEVOS = (-52.0, -31.0, -50.0, -29.0)  # quatro quadros de 1°: validação inteira, Porto Alegre e Canoas
TAQUARI = (-52.10, -29.75, -51.75, -29.05)  # vale do Taquari, de Muçum a abaixo de Lajeado: rótulo do Copernicus EMS
BLOCO_PX = 180        # ~5 km: tamanho do bloco sorteado no intervalo de confiança
PARTES = {"treino": TREINO, "validacao": VALIDACAO, "teste": TESTE}


# ---------- vazão ----------
def vazao_do_evento(a, evento=EVENTO, ate=ATE):
    """Maior vazão diária de cada trecho no evento, até a data da imagem, e a da cheia comum (m³/s; nos lagos, o nível em m)."""
    z = np.load(f"{a.vazao}/eventos.npz"); d, q = z[f"d {evento}"], z[f"q {evento}"]
    return q[d <= np.datetime64(ate)].max(0) if ate else q.max(0), np.load(f"{a.vazao}/comum.npz")["q_comum"]


# ---------- U-Net na bacia ----------
def entrada(a):
    """As camadas da U-Net normalizadas: as do treino, na região dele; nas outras, com a média e o desvio do treino."""
    mn = json.load(open(f"{a.model}/norm.json"))
    if a.reg is regioes.GUAIBA:
        assert json.load(open(f"{a.data}/norm.json")) == mn, "o dataset mudou depois do treino"
        return np.load(f"{a.data}/x.npy", mmap_mode="r")
    assert [(n["name"], n["transform"]) for n in mn["channels"]] == list(CHANNELS)
    return np.stack([normaliza(io.load(f"{a.static}/{n['name']}.tif"), n) for n in mn["channels"]])


def susc(a):
    """Suscetibilidade em 1 byte (0 a 250; 255 = fora da bacia). Onde a U-Net não vale (regioes.py), a bacia toda fica com 250: quem
    decide é só a física. --unet a calcula mesmo assim, para comparar."""
    if not a.reg.unet and not a.unet:
        os.makedirs(a.susc, exist_ok=True); save(a.susc, "susc", np.where(io.load(f"{a.static}/bacia.tif") > 0, ESCALA, 255).astype(np.uint8), a.reg.grid)
        meta = dict(modelo="nenhum: só a física", escala=ESCALA, fora=255); io.write_meta(f"{a.susc}/meta.json", meta); return meta
    import onnxruntime as ort
    import torch
    from model import UNet
    m = json.load(open(f"{a.model}/metrics.json"))
    x = entrada(a); H, W = x.shape[1:]; colunas = a.reg.grid.width // BLOCO
    net = UNet(x.shape[0], m["base"], m["levels"]).eval()
    net.load_state_dict(torch.load(f"{a.model}/model.pt", map_location="cpu"))
    dev = "cuda" if torch.cuda.is_available() else "cpu"; net.to(dev)
    bacia = io.load(f"{a.static}/bacia.tif") > 0
    out = np.full((H, W), 255, np.uint8); T, P = 512, 64
    sess = ort.InferenceSession(f"{a.model}/model.onnx", providers=["CPUExecutionProvider"]); erro, conferidos = 0.0, 0
    with torch.no_grad():
        for r in range(0, H, T):
            for c in range(0, W, T):
                if not bacia[r:r + T, c:c + T].any():
                    continue
                r0, c0, r1, c1 = max(r - P, 0), max(c - P, 0), min(r + T + P, H), min(c + T + P, W)
                win = np.asarray(x[:, r0:r1, c0:c1], np.float32)[None]
                p = torch.sigmoid(net(torch.from_numpy(win).to(dev))).cpu().numpy()[0, 0]
                if (r // T * colunas + c // T) % (60 if colunas == 39 else 7) == 0:  # confere o ONNX em blocos espalhados
                    q = 1 / (1 + np.exp(-sess.run(None, {"x": win})[0][0, 0]))
                    erro = max(erro, float(np.abs(p - q).max())); conferidos += 1
                out[r:r + T, c:c + T] = np.rint(p[r - r0:r - r0 + T, c - c0:c - c0 + T] * ESCALA)
    out[~bacia] = 255
    assert conferidos and erro < 1e-2, f"o ONNX difere do PyTorch na bacia: {erro}"
    os.makedirs(a.susc, exist_ok=True); save(a.susc, "susc", out, a.reg.grid)
    meta = dict(modelo=m["model_version"], escala=ESCALA, fora=255, onnx_erro_max=erro, onnx_blocos_conferidos=conferidos,
                generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    io.write_meta(f"{a.susc}/meta.json", meta)
    return meta


# ---------- medidas ----------
class Amostra:
    """Pixels de uma parte da divisão que entram na conta, em vetores."""

    def __init__(self, a, parte, camadas=("susc", "barreira", "trecho", "hand", "lc_built")):
        div = io.load(f"{a.labels}/divisao.tif"); y = io.load(f"{a.labels}/ufrgs_s2.tif")
        self.onde = (div == PARTES[parte]) & ((y == SECO) | (y == CHEIA))
        self.y = y[self.onde] == CHEIA
        self.km2 = np.broadcast_to(hydro30.cell_area_km2(G)[:, None], y.shape)[self.onde]
        pasta = dict(susc=a.susc, barreira=a.fisica, trecho=a.fisica)
        for n in camadas:
            setattr(self, n, io.load(f"{pasta.get(n, a.static)}/{n}.tif")[self.onde])

    def profundidade(self, nivel):
        return np.where(self.trecho > 0, nivel[self.trecho] - self.barreira / np.float32(100), 0)

    def mede(self, prev):
        return medidas(prev, self.y, self.km2, self.lc_built > 0.1)


def medidas(prev, obs, km2, cidade):
    s = lambda m: float(km2[m].sum())
    i, u = s(prev & obs), s(prev | obs); ic, uc = s(prev & obs & cidade), s((prev | obs) & cidade)
    return dict(iou=round(i / u, 3) if u else None, acerto=round(i / max(s(obs), 1e-9), 3), precisao=round(i / max(s(prev), 1e-9), 3),
                iou_cidade=round(ic / uc, 3) if uc else None, prevista_km2=round(s(prev), 1), observada_km2=round(s(obs), 1))


@numba.njit(cache=True)
def _hist(p, molha, y, km2):
    h = np.zeros((2, 2, 256))
    for i in range(p.size):
        h[int(molha[i]), int(y[i]), p[i]] += km2[i]
    return h


def iou_por_limiar(p, molha, y, km2):
    """IoU de (p >= limiar e molhado) para todos os LIMIARES de uma vez."""
    h = _hist(p, molha, y, km2)
    acima = h[1, :, ::-1].cumsum(1)[:, ::-1]  # km² molhados com p >= k
    return acima[1, LIMIARES] / (h[:, 1].sum() + acima[0, LIMIARES])


def _tabela_trechos(a):
    return dict(np.load(f"{a.fisica}/trechos.npz"))


def calibrar(a):
    t = _tabela_trechos(a); q, qc = vazao_do_evento(a); s = Amostra(a, "validacao")
    seco = np.zeros(s.y.shape, bool)
    unet = iou_por_limiar(s.susc, ~seco, s.y, s.km2); linhas = []
    for f in FATORES:
        d = s.profundidade(physics30.niveis(t, q, qc, f)); molha = d >= physics30.MIN_DEPTH
        c = iou_por_limiar(s.susc, molha, s.y, s.km2); k = int(np.argmax(c))
        linhas.append(dict(fator=float(f), so_fisica=s.mede(molha)["iou"], unet_fisica=round(float(c[k]), 4),
                           limiar=float(LIMIARES[k] / ESCALA), molhada_km2=round(float(s.km2[molha].sum()), 1)))
        log.info("%s", linhas[-1])
    melhor = max(linhas, key=lambda l: l["unet_fisica"]); fis = max(linhas, key=lambda l: l["so_fisica"])
    hs = np.arange(0.5, 15.1, 0.5); hi = [s.mede(s.hand <= h)["iou"] for h in hs]
    cal = dict(parte="validacao", fator=melhor["fator"], limiar=melhor["limiar"], fator_so_fisica=fis["fator"],
               limiar_unet=float(LIMIARES[int(np.argmax(unet))] / ESCALA), hand_m=float(hs[int(np.argmax(hi))]),
               iou=dict(unet_fisica=melhor["unet_fisica"], so_fisica=fis["so_fisica"], unet=round(float(unet.max()), 4),
                        hand_5m=s.mede(s.hand <= 5)["iou"], hand_melhor=max(hi)),
               modelo=json.load(open(f"{a.susc}/meta.json", encoding="utf-8"))["modelo"], curva=linhas)
    io.write_meta(f"{a.out}/calibracao.json", cal)
    return {k: v for k, v in cal.items() if k != "curva"}


def intervalo(a, b, y, km2, bloco, n=2000, seed=0):
    """IoU de a menos IoU de b, com intervalo de 95% por sorteio de blocos (pixels vizinhos não são independentes)."""
    _, k = np.unique(bloco, return_inverse=True); m = k.max() + 1
    c = np.stack([np.bincount(k, km2 * x, m) for x in (a & y, a | y, b & y, b | y)])
    iou = lambda s: s[0] / s[1] - s[2] / s[3]
    i = np.random.default_rng(seed).integers(0, m, (n, m))
    d = iou(c[:, i].sum(2)); lo, hi = np.percentile(d, [2.5, 97.5])
    return dict(diferenca=round(float(iou(c.sum(1))), 3), ic95=[round(float(lo), 3), round(float(hi), 3)], blocos=int(m))


def municipios():
    """Número do município do teste em cada pixel (0 = outro), na ordem de MUNICIPIOS."""
    g = camada("rs_crise_municipios_20240527"); out = np.zeros((G.height, G.width), np.uint8)
    for k, cod in enumerate(MUNICIPIOS, start=1):
        out[pinta(g[g.cd_mun.astype(str) == cod].geometry, G)] = k
    return out


def testar(a):
    """Uma medida só, com o que a validação escolheu."""
    cal = json.load(open(f"{a.out}/calibracao.json", encoding="utf-8"))
    ms = json.load(open(f"{a.susc}/meta.json", encoding="utf-8"))["modelo"]
    assert cal["parte"] == "validacao" and cal["modelo"] == ms, "calibre de novo: a calibração é de outro modelo"
    t = _tabela_trechos(a); q, qc = vazao_do_evento(a); s = Amostra(a, "teste")
    h, hf = (physics30.niveis(t, q, qc, cal[k]) for k in ("fator", "fator_so_fisica")); lim = round(cal["limiar"] * ESCALA)
    metodos = {
        "U-Net + física": (s.susc >= lim) & (s.profundidade(h) >= physics30.MIN_DEPTH),
        "U-Net sozinha": s.susc >= round(cal["limiar_unet"] * ESCALA),
        "Só física": s.profundidade(hf) >= physics30.MIN_DEPTH,
        "HAND <= 5 m": s.hand <= 5,
        f"HAND <= {cal['hand_m']:g} m (melhor na validação)": s.hand <= cal["hand_m"],
        "HEC-RAS da UFRGS, lago a 5,50 m": pinta(camada(HECRAS).geometry, G)[s.onde],
    }
    r = {n: s.mede(m) for n, m in metodos.items()}
    i = np.flatnonzero(s.onde); bloco = i // G.width // BLOCO_PX * 1000 + i % G.width // BLOCO_PX
    prev, h5 = metodos["U-Net + física"], metodos["HAND <= 5 m"]
    dif = intervalo(prev, h5, s.y, s.km2, bloco); mun = municipios()[s.onde]
    por_mun = {nome: {n: medidas(m[mun == k], s.y[mun == k], s.km2[mun == k], s.lc_built[mun == k] > 0.1) for n, m in metodos.items()}
               for k, nome in enumerate(MUNICIPIOS.values(), start=1)}
    obs = r["HAND <= 5 m"]["observada_km2"]
    pronto = bool(obs >= MIN_KM2 and r["U-Net + física"]["iou"] - r["HAND <= 5 m"]["iou"] >= MARGEM)
    res = dict(modelo=ms, calibracao={k: v for k, v in cal.items() if k != "curva"}, teste=r, unet_fisica_menos_hand5=dif,
               por_municipio=por_mun, criterio=dict(min_km2=MIN_KM2, margem=MARGEM, observada_km2=obs, cumprido=pronto))
    io.write_meta(f"{a.out}/results.json", res)
    lin = ["| Método | IoU | Acerto | Precisão | IoU na cidade | Prevista (km²) |", "| --- | --- | --- | --- | --- | --- |"]
    lin += [f"| {n} | {m['iou']} | {m['acerto']} | {m['precisao']} | {m['iou_cidade']} | {m['prevista_km2']} |" for n, m in r.items()]
    with open(f"{a.out}/results.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lin).replace(".", ",") + "\n")
    figura(a, s.onde, s.y, {n: metodos[n] for n in ("U-Net + física", "HAND <= 5 m")})
    return {k: v for k, v in res.items() if k != "calibracao"}


def figura(a, onde, y, previsoes, box=(-51.45, -30.20, -50.95, -29.80)):
    """Mapa do acerto em Porto Alegre, Canoas e Eldorado do Sul."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch
    r0, r1, c0, c1 = G.window(*box); cores = ["#d9d9d9", "#f5f3ec", "#3b82f6", "#f59e0b", "#166534"]
    nomes = ["fora da conta (água, nuvem, outra parte)", "seco e previsto seco", "só observada", "só prevista", "acerto"]
    fig, ax = plt.subplots(1, len(previsoes), figsize=(8 * len(previsoes), 7.4), constrained_layout=True)
    for x, (n, p) in zip(ax, previsoes.items()):
        m = np.zeros(onde.shape, np.uint8); m[onde] = np.where(y & p, 4, np.where(p, 3, np.where(y, 2, 1)))
        x.imshow(m[r0:r1, c0:c1], cmap=ListedColormap(cores), vmin=-0.5, vmax=4.5, interpolation="nearest",
                 extent=(box[0], box[2], box[1], box[3]), aspect=1 / np.cos(np.deg2rad(30)))
        x.set_title(n)
    fig.legend(handles=[Patch(color=c, label=l) for c, l in zip(cores, nomes)], loc="outside lower center", ncol=5)
    fig.savefig(f"{a.out}/fig_teste.png", dpi=90, bbox_inches="tight"); plt.close(fig)


def relevos(a):
    """ANADEM, ANADEM sem os prédios e FABDEM: HAND e barreira de cada relevo com o mesmo fluxo, os mesmos rios e o mesmo nível da água."""
    r0, r1, c0, c1 = G.window(*CAIXA_RELEVOS); w = ((r0, r1), (c0, c1))
    g = Grid(west=G.west + c0 * G.res, north=G.north - r0 * G.res, res=G.res, width=c1 - c0, height=r1 - r0)
    rd = lambda p: rasterio.open(p).read(1, window=w)
    d8, rio, trecho = rd(f"{a.static}/fdir.tif"), rd(f"{a.static}/stream.tif") > 0, rd(f"{a.fisica}/trecho.tif")
    y, div = rd(f"{a.labels}/ufrgs_s2.tif"), rd(f"{a.labels}/divisao.tif"); mun = municipios()[r0:r1, c0:c1]
    ok = (y == SECO) | (y == CHEIA); area = np.broadcast_to(hydro30.cell_area_km2(g)[:, None], y.shape)
    cidade = rd(f"{a.static}/lc_built.tif") > 0.1; lab = np.where(rio, trecho, 0).astype(np.int32)
    cal = json.load(open(f"{a.out}/calibracao.json", encoding="utf-8")); t = _tabela_trechos(a)
    h = physics30.niveis(t, *vazao_do_evento(a), cal["fator_so_fisica"])
    partes = {"validação (Sinos e Gravataí)": ok & (div == VALIDACAO), "Porto Alegre": ok & (mun == 1), "Canoas": ok & (mun == 2)}
    flw = hydro30.raster(d8, g); res = {n: {} for n in partes}
    fab = sources30.fabdem(g, "out/fontes30/fabdem"); ana = rd(f"{a.static}/dem.tif"); falta = float(np.isnan(fab[ok]).mean()); fab = np.where(np.isfinite(fab), fab, ana)
    for nome, dem in (("ANADEM", ana), ("ANADEM sem prédios", chao(ana, rd(f"{a.static}/predios.tif"))), ("FABDEM", fab)):
        z = hydro30.river_profile(d8, dem, rio, g)
        hand = hydro30._hand(flw.idxs_ds, flw.idxs_seq, rio.ravel(), z.ravel()).reshape(dem.shape)
        B, R = physics30.barreira(hand, lab, int(physics30.HMAX * 100)); d = physics30.profundidade(B, R, h)
        for n, m in partes.items():
            f = lambda p: medidas(p[m], y[m] == CHEIA, area[m], cidade[m])["iou"]
            res[n][nome] = dict(hand_5m=f(hand <= 5), fisica=f(d >= physics30.MIN_DEPTH),
                                melhor_nivel_unico=max((f((R > 0) & (B <= 100 * x)), float(x)) for x in np.arange(0.5, 10.1, 0.5)))
        log.info("%s: %s", nome, {n: r[nome] for n, r in res.items()})
    out = dict(caixa=CAIXA_RELEVOS, fabdem_sem_dado=falta, resultado=res,
               diferenca_mediana_m=round(float(np.median((fab - ana)[ok & (div > 0)])), 2),
               licenca="FABDEM V1-2, CC BY-NC-SA 4.0: usado só nesta comparação")
    io.write_meta(f"{a.out}/relevos.json", out)
    return out


def faixas(a):
    """Quanto da cheia de maio/2024 cada faixa do mapa cobre e quanto de cada faixa alagou. Não usa o teste reservado."""
    cal = json.load(open(f"{a.out}/calibracao.json", encoding="utf-8")); lim = round(cal["limiar"] * ESCALA)
    h = physics30.niveis(_tabela_trechos(a), *vazao_do_evento(a), cal["fator"]); r, c = np.nonzero(io.load(f"{a.labels}/divisao.tif") == VALIDACAO)
    lugares = {"planície (Sinos e Gravataí)": ((max(r.min() - 40, 0), r.max() + 40, max(c.min() - 40, 0), c.max() + 40), VALIDACAO, "ufrgs_s2"),
               "vale do Taquari": (G.window(*TAQUARI), TREINO, "emsr720")}
    res = {}
    for nome, ((r0, r1, c0, c1), parte, rotulo) in lugares.items():
        rd = lambda p: rasterio.open(p).read(1, window=((r0, r1), (c0, c1)))
        B, R, P, y = rd(f"{a.fisica}/barreira.tif"), rd(f"{a.fisica}/trecho.tif"), rd(f"{a.susc}/susc.tif"), rd(f"{a.labels}/{rotulo}.tif")
        agua = rd(f"{a.labels}/agua_guaiba.tif") == 1; z = chao(rd(f"{a.static}/dem.tif"), rd(f"{a.static}/predios.tif"))
        d = physics30.profundidade(B, R, h); prev = (d >= physics30.MIN_DEPTH) & (P >= lim) & (P != 255) & ~agua
        lat = G.north - (r0 + r1) / 2 * G.res; m = G.res * 111320
        f = physics30.faixas(prev, agua, z, d, (m, m * np.cos(np.deg2rad(lat))))
        ok = (rd(f"{a.labels}/divisao.tif") == parte) & ((y == SECO) | (y == CHEIA)); area = np.broadcast_to(hydro30.cell_area_km2(G)[r0:r1, None], y.shape)[ok]
        cid = rd(f"{a.static}/lc_built.tif")[ok] > 0.1; bloco = np.add.outer(np.arange(r0, r1) // BLOCO_PX * 1000, np.arange(c0, c1) // BLOCO_PX)[ok]
        obs, prev, f = y[ok] == CHEIA, prev[ok], f[ok]; s = lambda k: float(area[k].sum()); o = {}
        for n, k in (("vermelho", physics30.VERMELHO), ("laranja", physics30.LARANJA), ("amarelo", physics30.AMARELO), ("fora", 0)):
            o[n] = dict(km2=round(s(f == k), 1), alagou=round(s((f == k) & obs) / s(f == k), 3), cheia_coberta_ate_aqui=round(s((f >= k) & obs) / s(obs), 3))
        res[nome] = dict(antes=medidas(prev, obs, area, cid), vermelho=medidas(f == physics30.VERMELHO, obs, area, cid),
                         vermelho_menos_antes=intervalo(f == physics30.VERMELHO, prev, obs, area, bloco), faixas=o)
        log.info("%s: %s", nome, o)
    io.write_meta(f"{a.out}/faixas.json", res)
    return res


@numba.njit(parallel=True, cache=True)
def _areas(B, R, nivel, P, lim, div, km2):
    """Área prevista (km²) em cada parte da divisão; a posição é o código da parte."""
    t = np.zeros((B.shape[0], 4))
    for i in numba.prange(B.shape[0]):
        for j in range(B.shape[1]):
            r = R[i, j]
            if r > 0 and P[i, j] >= lim and P[i, j] != 255 and nivel[r] - B[i, j] / np.float32(100) >= np.float32(physics30.MIN_DEPTH):
                t[i, div[i, j] & 3] += km2[i]
    out = np.zeros(4)
    for i in range(t.shape[0]):
        out += t[i]
    return out


def eventos(a):
    """Área prevista fora do teste (treino + validação) em cada evento, contra o que o radar viu, e nos exemplos de 200 mm."""
    cal = json.load(open(f"{a.out}/calibracao.json", encoding="utf-8")); t = _tabela_trechos(a); lim = round(cal["limiar"] * ESCALA)
    B, R, P, div = io.load(f"{a.fisica}/barreira.tif"), io.load(f"{a.fisica}/trecho.tif"), io.load(f"{a.susc}/susc.tif"), io.load(f"{a.labels}/divisao.tif")
    agua = io.load(f"{a.labels}/agua_guaiba.tif") == 1; P[agua] = 255; area = hydro30.cell_area_km2(G); qc = np.load(f"{a.vazao}/comum.npz")["q_comum"]
    km2 = lambda q: float(_areas(B, R, physics30.niveis(t, q, qc, cal["fator"]), P, lim, div, area)[[TREINO, VALIDACAO]].sum())
    z = np.load(f"{a.vazao}/eventos.npz"); fora = (div == TREINO) | (div == VALIDACAO); res = dict(eventos={}, exemplos={}, cheia_comum_km2=round(km2(qc)))
    for e in [k[2:] for k in z.files if k.startswith("q ")]:
        q = z[f"q {e}"]; r = dict(prevista_km2=round(km2(q.max(0))))
        if e in GFM:
            g = io.load(f"{a.labels}/gfm_{GFM[e]}.tif"); r["vista_pelo_radar_km2"] = round(float(((g == CHEIA) & fora).sum(1) @ area))
        res["eventos"][e] = r; log.info("%s: %s", e, r)
    y = io.load(f"{a.labels}/ufrgs_s2.tif"); res["eventos"][EVENTO]["vista_pela_sentinel2_km2"] = round(float(((y == CHEIA) & fora).sum(1) @ area))
    for n in (2, 5, 10):
        q = np.load(f"{a.vazao}/exemplo_{n}d.npy"); res["exemplos"][f"200 mm em {n} dias"] = [round(km2(x)) for x in q[:10]]
        log.info("200 mm em %d dias, por dia: %s", n, res["exemplos"][f"200 mm em {n} dias"])
    io.write_meta(f"{a.out}/eventos.json", res)
    return res


def risco(a):
    """Quanto cada faixa do mapa cobre das áreas de risco de inundação mapeadas em campo pelo Serviço Geológico do Brasil, na cheia de
    estudo da região. A vazão é a medida no primeiro posto, em vezes a cheia comum, levada para a bacia toda: mede o mapa, não a chuva."""
    import geopandas as gpd, requests
    from rasterio.features import rasterize
    from vazao_30m import maximos
    cal = json.load(open(f"{regioes.GUAIBA.pasta('valid30')}/calibracao.json", encoding="utf-8")); t = _tabela_trechos(a); g = a.reg.grid; p = np.load(f"{a.vazao}/postos.npz"); v, d = p[next(iter(a.reg.postos))], p["d"]
    ini, fim = (np.datetime64(x) for x in a.reg.eventos[a.reg.evento]); vezes = float(np.nanmax(v[(d >= ini) & (d <= fim)]) / np.nanmedian(maximos(v, d)))
    qc = np.load(f"{a.vazao}/comum.npz")["q_comum"]; h = physics30.niveis(t, qc * vezes, qc, cal["fator"]); res = dict(evento=a.reg.evento, vezes_a_cheia_comum=round(vezes, 2), cidades={})
    for cidade, (url, dentro) in a.reg.risco.items():
        arq = f"{a.reg.pasta('fontes')}/risco_{dentro.split('/')[-1][:-4]}.zip"
        if not os.path.exists(arq):
            r = requests.get(url, timeout=120); r.raise_for_status(); os.makedirs(os.path.dirname(arq), exist_ok=True); open(arq, "wb").write(r.content)
        s = gpd.read_file(f"/vsizip/{arq}/{dentro}").to_crs("EPSG:4326"); s = s[s.TIPOLOGIA.str.startswith("Inund")]; w, so, e, n = s.total_bounds
        r0, r1, c0, c1 = g.window(w - 0.02, so - 0.02, e + 0.02, n + 0.02); rd = lambda x: rasterio.open(x).read(1, window=((r0, r1), (c0, c1))); m = g.res * 111320
        B, R, P, agua = rd(f"{a.fisica}/barreira.tif"), rd(f"{a.fisica}/trecho.tif"), rd(f"{a.susc}/susc.tif"), rd(f"{a.labels}/agua_{a.reg.nome}.tif") == 1; z = chao(rd(f"{a.static}/dem.tif"), rd(f"{a.static}/predios.tif"))
        camadas = [(B, R)] + ([(rd(f"{a.fisica}/barreira_corrego.tif"), rd(f"{a.fisica}/corrego.tif"))] if a.reg.corregos else [])
        f = physics30.mapa(h, camadas, (P >= round(cal["limiar"] * ESCALA)) & (P != 255), agua, z, (m, m * np.cos(np.deg2rad((so + n) / 2))))
        tr = Grid(west=g.west + c0 * g.res, north=g.north - r0 * g.res, res=g.res, width=c1 - c0, height=r1 - r0).transform
        cobre = lambda x: {k: round(float((f[x] >= v).mean()), 2) for k, v in (("vermelho", physics30.VERMELHO), ("com_laranja", physics30.LARANJA), ("com_amarelo", physics30.AMARELO))}
        pinta1 = lambda geo: rasterize(geo, out_shape=f.shape, transform=tr, dtype="uint8") > 0; todos = pinta1(s.geometry)
        res["cidades"][cidade] = dict(setores=len(s), km2=round(float(s.to_crs(s.estimate_utm_crs()).area.sum() / 1e6), 2), moradias=int(s.NUM_MORAD.astype(float).sum()), **cobre(todos), por_setor={l: cobre(x) for l, q in zip(s.LOCAL, s.geometry) if (x := pinta1([q])).any()})
    os.makedirs(a.out, exist_ok=True); io.write_meta(f"{a.out}/risco.json", res)
    return res


ETAPAS = dict(risco=risco, susc=susc, calibrar=calibrar, testar=testar, relevos=relevos, faixas=faixas, eventos=eventos)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS))
    ap.add_argument("--data", default="out/dataset30"); ap.add_argument("--model", default="out/model30")
    ap.add_argument("--unet", action="store_true", help="em susc, usa a U-Net mesmo onde a região diz que ela não vale")
    a = regioes.argumentos(ap, static="static30", labels="labels30", fisica="fisica30", vazao="vazao30", susc="susc30", out="valid30")
    assert a.etapa in ("susc", "risco") or a.reg is regioes.GUAIBA, "fora do Guaíba só há as etapas susc e risco: as outras medem contra a cheia de maio/2024"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with Medidor() as m:
        r = ETAPAS[a.etapa](a)
    print(json.dumps(dict(r, **m.info()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
