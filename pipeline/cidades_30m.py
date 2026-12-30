"""Resumo da previsão de 30 m por município, para colorir o mapa do site antes de alguém escolher a cidade.

    python pipeline/cidades_30m.py --areas out/areas30 --previsao out/previsao30

Faz em todas as cidades a mesma conta que o navegador faz em uma (web/src/prever/calculo.js), soma só o que é do município e guarda o pior
dos 10 dias. Sai o cidades30.json, ao lado do niveis30.json. Cidade sem nada previsto não entra em "cidades": "calculados" diz quantas foram vistas.
"limpas" são as sem nada previsto que ficam inteiras na bacia: o site abre o mapa delas sem baixar o relevo.
"""
import argparse, functools, gzip, json, logging, math, multiprocessing, os, sys, time
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import numba
import numpy as np
from startreco import areas30 as A, physics30

log = logging.getLogger("cidades_30m")
MALHA = "https://servicodados.ibge.gov.br/api/v3/malhas/estados/{uf}?formato=application/vnd.geo+json&qualidade=maxima&intrarregiao=municipio"
ALTO_CM = round(physics30.MIN_DEPTH * 100)


def io_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def malha(arq, ufs=("43",)):
    """{código: geometria} dos municípios dos estados, na mesma qualidade do contorno do site. Os limites quase nunca mudam: o arquivo
    guardado serve."""
    if not os.path.exists(arq):
        from previsao_30m import busca
        r = [busca(MALHA.format(uf=uf), None).json() for uf in ufs]; assert all(len(x["features"]) > 100 for x in r), "a malha do IBGE veio incompleta"
        r = dict(r[0], features=[f for x in r for f in x["features"]])
        os.makedirs(os.path.dirname(arq) or ".", exist_ok=True)
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(r, f)
    return {str(f["properties"]["codarea"]): f["geometry"] for f in io_json(arq)["features"]}


def niveis(pasta):
    """(niveis30.json, níveis em cm: dias x trechos)."""
    m = io_json(f"{pasta}/niveis30.json")
    with open(f"{pasta}/{m['arquivo']}", "rb") as f:
        return m, np.frombuffer(gzip.decompress(f.read()), "<u2").reshape(len(m["dias"]), m["trechos"])


def pior_dia(t):
    """Dia com mais vermelho em t (dias x faixas); no empate, com mais laranja e depois amarelo. -1 sem nada. O mesmo do resumo.js."""
    d = max(range(len(t)), key=lambda i: (t[i][3], t[i][2], t[i][1], -i)); return d if t[d][1:].sum() > 0 else -1


def quadros_da_cidade(grade, primeiro, geometria):
    """Quadros que cobrem o município inteiro, na malha do primeiro da lista do areas.json. O mesmo do quadrosDaCaixa, no areas.js."""
    aneis = [p[0] for p in ([geometria["coordinates"]] if geometria["type"] == "Polygon" else geometria["coordinates"])]; x, y = np.concatenate([np.array(a, float)[:, :2] for a in aneis]).T
    faixa = lambda a, b, ini: [ini + k * A.AREA for k in range(math.floor((a - ini) / A.AREA), math.floor((b - ini) / A.AREA) + 1)]; res = grade["res"]
    return [(r, c) for r in faixa((grade["norte"] - y.max()) / res, (grade["norte"] - y.min()) / res, primeiro[0]) for c in faixa((x.min() - grade["oeste"]) / res, (x.max() - grade["oeste"]) / res, primeiro[1])]


def quadro(areas, abre, r0, c0, niv, geometria):
    """Num quadro: km² do município em cada dia e faixa (dias x 4) e se há um pedaço dele fora da bacia. Lá não há previsão: não conta."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    g = areas["grade"]; t = np.zeros((len(niv), 4)); q = A.monta({k: v for k in A.ladrilhos_do_quadro(r0, c0) if (v := abre(*k)) is not None}, r0, c0)
    cheio = niv[:, np.unique([q[k] for k in ("trecho", "corrego") if k in q])].max(1) >= ALTO_CM  # nos outros dias a água não chega a nenhum pixel do quadro
    passo = A.passo_m(g["res"], g["norte"], r0); px = passo[0] * passo[1] / 1e6
    dentro = rasterize([geometria], out_shape=(A.AREA, A.AREA), transform=from_origin(g["oeste"] + c0 * g["res"], g["norte"] - r0 * g["res"], g["res"], g["res"]), dtype="uint8") > 0
    fora = dentro & (q["susc"][A.FOLGA:-A.FOLGA, A.FOLGA:-A.FOLGA] == A.FORA); dentro &= ~fora
    for d in np.flatnonzero(cheio):
        t[d] = np.bincount(A.preve(q, niv[d], areas["regras"]["limiar"], passo)[dentro], minlength=4) * px
    return t, bool(fora.any())


def cidade(areas, abre, primeiro, niv, geometria):
    """O pior dia da cidade, com os km² de vermelho, laranja e amarelo, ou None se nada está previsto; e se ela tem um pedaço fora da bacia."""
    t, fora = zip(*(quadro(areas, abre, r, c, niv, geometria) for r, c in quadros_da_cidade(areas["grade"], primeiro, geometria))); t = sum(t); d = pior_dia(t)
    return None if d < 0 else dict(dia=d, km2=[round(float(v), 3) for v in t[d, :0:-1]]), any(fora)


def leitor(pasta, areas, guarda=48):
    """Abre um ladrilho pelo número; None se é terra fora da bacia. Guarda os últimos: quadros vizinhos dividem ladrilhos."""
    existe = set(areas["ladrilhos"])

    @functools.lru_cache(guarda)
    def abre(i, j):
        if f"{i}_{j}" not in existe:
            return None
        with open(f"{pasta}/l/{i}_{j}.bin", "rb") as f:
            return A.abre(f.read())
    return abre


_c = {}


def _prepara(pasta, previsao):
    numba.set_num_threads(1); ar = io_json(f"{pasta}/areas.json"); _c.update(areas=ar, abre=leitor(pasta, ar), niv=niveis(previsao)[1])


def _uma(x):
    return x[0], *cidade(_c["areas"], _c["abre"], x[1], _c["niv"], x[2])


def resume(pasta, previsao, geo, processos=1):
    ar = io_json(f"{pasta}/areas.json"); m, _ = niveis(previsao); assert ar["versao"] == m["versao"], "os níveis e os pacotes de área são de versões diferentes"
    tarefas = [(k, v["quadros"][0], geo[k]) for k, v in ar["municipios"].items() if k in geo]
    if processos > 1:
        # spawn: processo novo de verdade. A cópia do processo (fork, o padrão do Linux) derruba o numba se ele já rodou neste
        with ProcessPoolExecutor(processos, multiprocessing.get_context("spawn"), _prepara, (pasta, previsao)) as ex:
            r = list(ex.map(_uma, tarefas, chunksize=4))
    else:
        _prepara(pasta, previsao); r = [_uma(x) for x in tarefas]
    return dict(gerado_em=m["gerado_em"], versao=m["versao"], dias=m["dias"], calculados=len(tarefas), cidades={k: v for k, v, _ in r if v}, limpas=[k for k, v, fora in r if not v and not fora])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--areas", default="out/areas30"); ap.add_argument("--previsao", default="out/previsao30"); ap.add_argument("--malha", help="sem ela: out/malha30/<códigos dos estados>.json")
    ap.add_argument("--processos", type=int, default=os.cpu_count() or 1); a = ap.parse_args(); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s"); t0 = time.time()
    ufs = sorted({k[:2] for k in io_json(f"{a.areas}/areas.json")["municipios"]}); r = resume(a.areas, a.previsao, malha(a.malha or f"out/malha30/{'_'.join(ufs)}.json", ufs), a.processos); arq = f"{a.previsao}/cidades30.json"
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, separators=(",", ":"))
    c = r["cidades"]; nomes = {k: v["nome"] for k, v in io_json(f"{a.areas}/areas.json")["municipios"].items()}
    print(json.dumps(dict(calculados=r["calculados"], com_vermelho=sum(v["km2"][0] > 0 for v in c.values()), so_laranja_ou_amarelo=sum(v["km2"][0] == 0 for v in c.values()), limpas=len(r["limpas"]), kb=round(os.path.getsize(arq) / 1e3, 1), segundos=round(time.time() - t0),
                          maiores=[[nomes[k], r["dias"][c[k]["dia"]], *c[k]["km2"]] for k in sorted(c, key=lambda k: -c[k]["km2"][0])[:10]]), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
