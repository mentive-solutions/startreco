"""Corta a bacia em pacotes de 30 m para o navegador e diz quais quadros de ~15 km cobrem cada município.
Com --regiao, faz o mesmo para outra bacia de startreco/regioes.py, nas pastas dela (out/<região>/...).

    python pipeline/export_areas.py ladrilhos    out/areas30/l/{linha}_{coluna}.bin (formato em startreco/areas30.py)
    python pipeline/export_areas.py municipios   out/areas30/areas.json: quadros de cada município, ladrilhos e regras do mapa
    python pipeline/export_areas.py motor        out/motor30/motor30.npz: o que a previsão diária precisa (previsao_30m.py)
    python pipeline/export_areas.py conferir     compara os quadros montados com a conta na grade inteira
    python pipeline/export_areas.py pacote       out/release30: os dois arquivos da Release (areas30-v1, no Guaíba)
    python pipeline/export_areas.py exemplo      web/e2e/fixtures/motor: Campo Bom em maio/2024, para o teste do site

A cidade que cabe em 512 x 512 pixels tem um quadro só, centrado nela. A maior é coberta por vários, lado a lado, que o site junta.
"""
import argparse, hashlib, json, logging, math, os, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
import rasterio
import vazao_30m
from data_static_30m import Medidor
from physics_30m import chao
from startreco import areas30 as A, hydro30, io, physics30, regioes, vazao30

log = logging.getLogger("export_areas")
IBGE = "https://servicodados.ibge.gov.br/api"
MIN_FRAC = 0.10           # parte do município dentro da bacia para ele entrar
MIN_BLOCO_KM2 = 1.0       # quadro com menos que isto do município não entra na lista (o site calcula mesmo assim)
SITE_MAX_MB = 1000        # limite do GitHub Pages
MAXIMO_SEM_SERIE = 2.5    # posto que só transmite: a maior vazão possível é tomada como isto vezes a cheia comum (nos outros, de 1,8 a 2,5)


def versao(a):
    """Muda quando os trechos mudam: os níveis do dia e os ladrilhos só combinam se a versão for a mesma."""
    t = np.load(f"{a.fisica}/trechos.npz"); h = hashlib.sha256()
    for k in ("prox", "area_km2", "cota"):
        h.update(t[k].tobytes())
    return h.hexdigest()[:12]


def calibracao(a):
    """Fator e limiar: os da região, se ela tiver uma cheia observada para calibrar; senão, os do Guaíba."""
    p = f"{a.valid}/calibracao.json"; return io_json(p if os.path.exists(p) else f"{regioes.GUAIBA.pasta('valid30')}/calibracao.json")


def limiar(a):
    """Suscetibilidade mínima (0 a 250) da calibração."""
    return round(calibracao(a)["limiar"] * 250)


def ladrilhos(a):
    from scipy import ndimage as ndi
    L, F = A.LADO, A.FOLGA; os.makedirs(f"{a.out}/l", exist_ok=True); H, W = a.reg.grid.height, a.reg.grid.width
    rd = lambda p: io.load(p); B, R, P = rd(f"{a.fisica}/barreira.tif"), rd(f"{a.fisica}/trecho.tif"), rd(f"{a.susc}/susc.tif")
    P[rd(f"{a.labels}/agua_{a.reg.nome}.tif") == 1] = A.AGUA; lim = limiar(a); nunca = (P < lim) | (P > 250); R[nunca] = 0  # onde o modelo nunca prevê alagamento, o pacote não leva a barreira
    Bc, Rc = (rd(f"{a.fisica}/barreira_corrego.tif"), rd(f"{a.fisica}/corrego.tif")) if a.reg.corregos else (None, None); alcance = R > 0
    if a.reg.corregos:
        Rc[nunca] = 0; alcance |= Rc > 0
    bacia = rd(f"{a.static}/bacia.tif") > 0; z = chao(rd(f"{a.static}/dem.tif"), rd(f"{a.static}/predios.tif"))
    lista = [(r, c) for r in range(math.ceil(H / L)) for c in range(math.ceil(W / L)) if bacia[r * L:(r + 1) * L, c * L:(c + 1) * L].any()]

    def um(rc):
        r, c = rc[0] * L, rc[1] * L; r0, c0 = max(r - F, 0), max(c - F, 0); q = (slice(r, r + L), slice(c, c + L))
        perto = ndi.binary_dilation(alcance[r0:r + L + F, c0:c + L + F], np.ones((3, 3)), F)[r - r0:r - r0 + L, c - c0:c - c0 + L]  # onde uma faixa pode chegar
        v = z[q]; dm = np.where(perto & np.isfinite(v), np.rint(np.nan_to_num(v) * 10), A.SEM_CHAO).astype(np.int32)
        folga = lambda m, x: m if m.shape == (L, L) else np.pad(m, ((0, L - m.shape[0]), (0, L - m.shape[1])), constant_values=x)
        d = A.empacota(folga(B[q], 0), folga(R[q], 0), folga(dm, A.SEM_CHAO), folga(P[q], A.FORA), (folga(Bc[q], 0), folga(Rc[q], 0)) if a.reg.corregos else None)
        with open(f"{a.out}/l/{rc[0]}_{rc[1]}.bin", "wb") as f:
            f.write(d)
        return len(d)
    for f in os.listdir(f"{a.out}/l"):  # de uma exportação anterior
        os.remove(f"{a.out}/l/{f}")
    with ThreadPoolExecutor(8) as ex:
        tam = np.array(list(ex.map(um, lista)))
    r = dict(versao=versao(a), limiar=lim, ladrilhos=len(lista), total_mb=round(float(tam.sum()) / 1e6, 1), medio_kb=round(float(tam.mean()) / 1e3, 1), maior_kb=round(float(tam.max()) / 1e3, 1))
    assert r["total_mb"] < SITE_MAX_MB / 2, "os pacotes não cabem com folga no site"
    io.write_meta(f"{a.out}/ladrilhos.json", dict(r, lista=[f"{i}_{j}" for i, j in lista]))
    return r


def comeco(ini, fim, n):
    """Começo do primeiro de n quadros em fila que cobrem os pixels de ini a fim: o mais centrado que usa menos ladrilhos."""
    meio = round((ini + fim) / 2 - n * A.AREA / 2); lo, hi = fim - n * A.AREA, ini
    bons = [x for x in range(lo, hi + 1) if (x - A.FOLGA) % A.LADO <= 3 * A.LADO - A.AREA - 2 * A.FOLGA]
    return min(bons or [meio], key=lambda x: abs(x - meio))


def quadros(m, km2):
    """Quadros (linha e coluna do 1º pixel) que cobrem a máscara m, de cima para baixo e da esquerda para a direita."""
    r, c = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0)); r0, r1, c0, c1 = int(r[0]), int(r[-1]) + 1, int(c[0]), int(c[-1]) + 1
    nr, nc = math.ceil((r1 - r0) / A.AREA), math.ceil((c1 - c0) / A.AREA); a, b = comeco(r0, r1, nr), comeco(c0, c1, nc); out = []
    for i in range(nr):
        for j in range(nc):
            p, q = a + i * A.AREA, b + j * A.AREA; s = (slice(max(p, 0), p + A.AREA), slice(max(q, 0), q + A.AREA))
            if (m[s].sum(1) @ km2[s[0]]) >= MIN_BLOCO_KM2 or nr * nc == 1:
                out.append([p, q])
    return out


def municipios(a):
    import requests
    from rasterio.features import rasterize
    pega = lambda u, **p: requests.get(IBGE + u, params=p, timeout=120).json(); G = a.reg.grid
    nomes = {str(m["id"]): m["nome"] for uf in a.reg.estados for m in pega(f"/v1/localidades/estados/{uf}/municipios")}
    malha = [f for uf in a.reg.estados for f in pega(f"/v3/malhas/estados/{uf}", formato="application/vnd.geo+json", qualidade="intermediaria", intrarregiao="municipio")["features"]]
    bacia = io.load(f"{a.static}/bacia.tif") > 0; km2 = hydro30.cell_area_km2(G); lad = io_json(f"{a.out}/ladrilhos.json"); res = {}; assert lad["limiar"] == limiar(a), "a calibração mudou: exporte os ladrilhos de novo"
    for f in malha:
        cod = str(f["properties"]["codarea"])
        lon, lat = np.array([p for pol in ([f["geometry"]["coordinates"]] if f["geometry"]["type"] == "Polygon" else f["geometry"]["coordinates"]) for anel in pol for p in anel]).T
        r0, r1, c0, c1 = G.window(lon.min(), lat.min(), lon.max(), lat.max())
        if r1 <= r0 or c1 <= c0:
            continue
        g = type(G)(west=G.west + c0 * G.res, north=G.north - r0 * G.res, res=G.res, width=c1 - c0, height=r1 - r0)
        m = rasterize([f["geometry"]], out_shape=(g.height, g.width), transform=g.transform, dtype="uint8") > 0; total = float(area_km2(lon, lat, f["geometry"]))
        m &= bacia[r0:r1, c0:c1]; dentro = float(m.sum(1) @ km2[r0:r1])
        if dentro < MIN_FRAC * total:
            continue
        res[cod] = dict(nome=nomes[cod], bacia=round(min(dentro / total, 1.0), 2), quadros=[[p + r0, q + c0] for p, q in quadros(m, km2[r0:r1])])
    existe = set(lad["lista"]); por_quadro = [sum(f"{i}_{j}" in existe for i, j in A.ladrilhos_do_quadro(*q)) for v in res.values() for q in v["quadros"]]
    regras = dict(limiar=lad["limiar"], lamina_cm=round(physics30.MIN_DEPTH * 100), ilha_px=physics30.ILHA_PX,
                  faixas=[[physics30.FAIXAS[k][0], round(physics30.FAIXAS[k][1] * 100)] for k in (physics30.AMARELO, physics30.LARANJA, physics30.VERMELHO)])
    io.write_meta(f"{a.out}/areas.json", dict(versao=lad["versao"], grade=dict(oeste=G.west, norte=G.north, res=G.res), lado=A.LADO, area=A.AREA, folga=A.FOLGA, regras=regras,
                                             ladrilhos=lad["lista"], municipios=dict(sorted(res.items(), key=lambda x: x[1]["nome"]))))
    return dict(municipios=len(res), com_um_quadro=sum(len(v["quadros"]) == 1 for v in res.values()), quadros=len(por_quadro), ladrilhos_por_quadro=round(float(np.mean(por_quadro)), 1),
                **{n: res[c] for n, c in a.reg.exemplos.items()})


def motor(a):
    """Tudo que a previsão diária usa da bacia, num arquivo só: trechos, cheia comum, calibração, pontos de chuva e réguas."""
    vivos = a.reg.ao_vivo or a.reg.postos; t = vazao_30m.tabela(a); i, esc = vazao_30m._alvos(t, a.reg, vivos); k = i[:len(vivos)]; xy = np.load(f"{a.vazao}/chuva.npz")["xy"]; w = vazao_30m.pesos(xy, t); usa = (w * t["local_km2"][:, None]).sum(0) > 0
    p = np.load(f"{a.vazao}/postos.npz"); qc = np.load(f"{a.vazao}/comum.npz")["q_comum"]; os.makedirs(a.motor, exist_ok=True); arq = f"{a.motor}/motor30.npz"
    maximos = np.array([np.nanmax(p[c]) if c in p.files else MAXIMO_SEM_SERIE * qc[r] * e for c, r, e in zip(vivos, k, esc)])
    np.savez_compressed(arq, **t, q_comum=qc, fator=calibracao(a)["fator"], versao=versao(a), xy=xy[usa], peso=w[:, usa], postos=k, lago=i[-1] if a.reg.lago else 0,
                        escala=esc, codigos=np.array(list(vivos)), nomes=np.array([v[0] for v in vivos.values()]), maximos=maximos, param=json.dumps(a.reg.param or {}))
    return dict(versao=versao(a), trechos=len(t["prox"]), pontos_de_chuva=int(usa.sum()), reguas={v[0]: round(float(m)) for v, m in zip(vivos.values(), maximos)}, mb=round(os.path.getsize(arq) / 1e6, 1))


def conferir(a, sorteados=60, margem=150):
    """Monta quadros a partir dos ladrilhos e compara com a mesma conta feita direto na grade, no pior dia da cheia de estudo da região.
    Mede também quanto o navegador baixa por quadro."""
    from rasterio.windows import Window
    t = vazao_30m.tabela(a); ar = io_json(f"{a.out}/areas.json"); e = np.load(f"{a.vazao}/eventos.npz"); q = e[f"q {a.reg.evento}"]; cal = calibracao(a); G = a.reg.grid
    n = physics30.niveis(t, q[int(q[:, vazao_30m.acha(t, *(a.reg.lago or next(iter(a.reg.postos.values()))[1:]))].argmax())], np.load(f"{a.vazao}/comum.npz")["q_comum"], cal["fator"]); cm = A.niveis_cm(n); existe = set(ar["ladrilhos"])
    todos = [(v["nome"], *q) for v in ar["municipios"].values() for q in v["quadros"]]; s = np.random.default_rng(0).choice(len(todos), min(sorteados, len(todos)), replace=False)
    escolha = [x for x in todos if x[0] in a.reg.exemplos] + [todos[i] for i in s]; F, M = A.FOLGA, margem

    def um(x):
        nome, r0, c0 = x; lad = [k for k in A.ladrilhos_do_quadro(r0, c0) if f"{k[0]}_{k[1]}" in existe]; d = {k: open(f"{a.out}/l/{k[0]}_{k[1]}.bin", "rb").read() for k in lad}
        lat = G.north - (r0 + A.AREA / 2) * G.res; passo = A.passo_m(G.res, G.north, r0); f = A.preve(A.monta({k: A.abre(v) for k, v in d.items()}, r0, c0), cm, ar["regras"]["limiar"], passo)
        L = A.AREA + 2 * M; le = lambda p, v: rasterio.open(p).read(1, window=Window(c0 - M, r0 - M, L, L), boundless=True, fill_value=v)
        B, R, P, agua = le(f"{a.fisica}/barreira.tif", 65535), le(f"{a.fisica}/trecho.tif", 0), le(f"{a.susc}/susc.tif", 255), le(f"{a.labels}/agua_{a.reg.nome}.tif", 0) == 1
        z = chao(le(f"{a.static}/dem.tif", np.nan), le(f"{a.static}/predios.tif", 0)); camadas = [(B, R)] + ([(le(f"{a.fisica}/barreira_corrego.tif", 65535), le(f"{a.fisica}/corrego.tif", 0))] if a.reg.corregos else [])
        g = physics30.mapa(n, camadas, (P >= ar["regras"]["limiar"]) & (P <= 250), agua, z, passo)[M:-M, M:-M]
        bacia = le(f"{a.static}/bacia.tif", 0)[M:-M, M:-M] > 0
        return nome, float((f == g)[bacia].mean()), sum(map(len, d.values())) / 1e6, float((g > 0).mean())
    with ThreadPoolExecutor(8) as ex:
        r = list(ex.map(um, escolha))
    ig, mb = np.array([x[1] for x in r]), np.array([x[2] for x in r]); pior = r[int(ig.argmin())]
    return dict(quadros=len(r), iguais_media=round(float(ig.mean()), 5), pior=[pior[0], round(pior[1], 5)], mb_medio=round(float(mb.mean()), 2), mb_maior=round(float(mb.max()), 2),
                exemplos=[dict(nome=x[0], iguais=round(x[1], 5), mb=round(x[2], 2), pintado=round(x[3], 3)) for x in r if x[0] in a.reg.exemplos])


FONTES = """StarTreco, pacotes de área a 30 m: {titulo}
https://github.com/mentive-solutions/startreco

Protótipo. Previsão provisória: não substitui os avisos da Defesa Civil (199) nem dos órgãos oficiais.
Formato dos arquivos: docs/manifest.md, no repositório.

Licença: Creative Commons Atribuição-NãoComercial-CompartilhaIgual 4.0 Internacional (CC BY-NC-SA 4.0),
https://creativecommons.org/licenses/by-nc-sa/4.0/deed.pt-br
Uso gratuito: é proibido vender estes dados ou usá-los em produto ou serviço pago.
Crédito: "Dados do StarTreco (Mentive), CC BY-NC-SA 4.0", com o endereço acima e as fontes abaixo, que continuam com as licenças delas.

Feito a partir de:
- Relevo: ANADEM v1.0 (UFRGS e ANA, doi 10.5069/G9736P4G), CC BY 4.0, modificado: rios aprofundados e construções retiradas.
- Relevo no mar: Copernicus DEM GLO-30. (c) DLR e.V. 2010-2014 e (c) Airbus Defence and Space GmbH 2014-2018, fornecido pelo Copernicus, União
  Europeia e ESA; todos os direitos reservados.
- Altura das construções: Google Open Buildings 2.5D Temporal, CC BY 4.0.
- Cobertura do solo: ESA WorldCover 2021 v200, CC BY 4.0. Contém dados Copernicus Sentinel modificados (2021), processados pelo consórcio
  ESA WorldCover.
- Solo: ISRIC SoilGrids 2.0, CC BY 4.0.
{fontes}- Manchas de maio de 2024 no Rio Grande do Sul, usadas no treino do modelo: base da UFRGS, Zenodo 14617475, CC BY 4.0.
- Outras cheias usadas no treino: Copernicus Emergency Management Service (GFM e EMSR720). Contém informação modificada do serviço.
- Água permanente: JRC Global Surface Water v1.4 (Pekel et al. 2016).
- Rios, vazões e níveis: ANA. Municípios: IBGE. Chuva da calibração: NASA POWER.
"""


def pacote(a):
    """Os arquivos que vão para a Release: os ladrilhos com as fontes, para o site, e o motor, para a previsão diária."""
    import shutil, tarfile, io as mem
    ar = io_json(f"{a.out}/areas.json"); m = np.load(f"{a.motor}/motor30.npz"); assert str(m["versao"]) == ar["versao"] == versao(a), "exporte de novo: ladrilhos e motor são de versões diferentes"
    os.makedirs(a.release, exist_ok=True); arq, txt = f"{a.release}/areas30.tar.gz", FONTES.format(titulo=a.reg.titulo, fontes=a.reg.fontes).encode()
    with tarfile.open(arq, "w:gz", compresslevel=1) as t:  # os ladrilhos já estão comprimidos
        t.add(f"{a.out}/areas.json", "areas.json"); i = tarfile.TarInfo("FONTES.txt"); i.size = len(txt); t.addfile(i, mem.BytesIO(txt))
        for n in ar["ladrilhos"]:
            t.add(f"{a.out}/l/{n}.bin", f"l/{n}.bin")
    shutil.copy(f"{a.motor}/motor30.npz", f"{a.release}/motor30.npz")
    return dict(versao=ar["versao"], ladrilhos=len(ar["ladrilhos"]), **{f: f"{os.path.getsize(f'{a.release}/{f}') / 1e6:.1f} MB" for f in ("areas30.tar.gz", "motor30.npz")})


def exemplo(a, cod="4303905", inicio="2024-04-30", dias=10):
    """Um quadro de verdade, com 10 dias da cheia de maio/2024 e o mapa que o Python faz dele: o navegador tem de fazer o mesmo."""
    import gzip, shutil
    G = a.reg.grid; assert a.reg is regioes.GUAIBA; t = vazao_30m.tabela(a); ar = io_json(f"{a.out}/areas.json"); e = np.load(f"{a.vazao}/eventos.npz"); d = e["d 2024-05"]; k = int(np.flatnonzero(d == np.datetime64(inicio))[0]); cal = calibracao(a)
    cm = np.array([A.niveis_cm(physics30.niveis(t, x, np.load(f"{a.vazao}/comum.npz")["q_comum"], cal["fator"])) for x in e["q 2024-05"][k:k + dias]]); v = ar["municipios"][cod]; r0, c0 = v["quadros"][0]
    lad = [f"{i}_{j}" for i, j in A.ladrilhos_do_quadro(r0, c0) if f"{i}_{j}" in set(ar["ladrilhos"])]; pasta = "web/e2e/fixtures/motor"; shutil.rmtree(pasta, ignore_errors=True); os.makedirs(f"{pasta}/areas30/l"); os.makedirs(f"{pasta}/previsao30")
    for n in lad:
        shutil.copy(f"{a.out}/l/{n}.bin", f"{pasta}/areas30/l/{n}.bin")
    q = A.monta({tuple(map(int, n.split("_"))): A.abre(open(f"{a.out}/l/{n}.bin", "rb").read()) for n in lad}, r0, c0); usa = np.isin(np.arange(cm.shape[1]), q["trecho"]); cm[:, ~usa] = 0  # só os trechos do quadro
    f = np.stack([A.preve(q, x, ar["regras"]["limiar"], A.passo_m(G.res, G.north, r0)) for x in cm]); z = lambda b: gzip.compress(b, 9, mtime=0); grava = lambda n, b: open(f"{pasta}/{n}", "wb").write(b)
    grava("previsao30/niveis30.bin", z(cm.astype("<u2").tobytes())); grava("esperado.bin", z(f.tobytes())); io.write_meta(f"{pasta}/areas30/areas.json", dict(ar, ladrilhos=lad, municipios={cod: v}))
    io.write_meta(f"{pasta}/previsao30/niveis30.json", dict(gerado_em="2024-04-30T09:00:00Z", versao=ar["versao"], arquivo="niveis30.bin", dias=[str(x) for x in d[k:k + dias]], trechos=cm.shape[1], provisorio=True, chuva=dict(fonte="Open-Meteo", media_da_bacia_mm=[0.0] * dias), reguas=[]))
    return dict(nome=v["nome"], quadro=[r0, c0], kb=round(sum(os.path.getsize(os.path.join(p, x)) for p, _, y in os.walk(pasta) for x in y) / 1e3), vermelho=[round(float((x == 3).mean()), 3) for x in f])


def area_km2(lon, lat, geometria):
    """Área do município (km²) na mesma conta da grade."""
    from shapely.geometry import shape
    s = shape(geometria); return s.area * 111.32 ** 2 * math.cos(math.radians(s.centroid.y))


def io_json(p):
    return json.load(open(p, encoding="utf-8"))


ETAPAS = dict(ladrilhos=ladrilhos, municipios=municipios, motor=motor, conferir=conferir, pacote=pacote, exemplo=exemplo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS))
    a = regioes.argumentos(ap, static="static30", labels="labels30", fisica="fisica30", susc="susc30", vazao="vazao30", valid="valid30", out="areas30", motor="motor30", release="release30")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s"); os.makedirs(a.out, exist_ok=True)
    with Medidor() as m:
        r = ETAPAS[a.etapa](a)
    print(json.dumps(dict(r, **m.info()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
