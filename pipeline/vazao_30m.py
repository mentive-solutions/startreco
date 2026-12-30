"""Calibra e confere o balanço diário de água (startreco/vazao30.py) com os rios medidos.

    python pipeline/vazao_30m.py chuva      chuva diária de 1995 a 2025 na bacia (NASA POWER)
    python pipeline/vazao_30m.py postos     vazão e nível medidos nos postos da ANA
    python pipeline/vazao_30m.py onda       velocidade da onda de cheia entre postos do mesmo rio, sem usar chuva
    python pipeline/vazao_30m.py regua      ajusta a relação entre a vazão medida e o nível do lago com 2006 a 2017 (só com lago)
    python pipeline/vazao_30m.py calibrar   ajusta o solo e a encosta com 2006 a 2017
    python pipeline/vazao_30m.py conferir   mede em 2018 a 2025, que não entraram no ajuste
    python pipeline/vazao_30m.py correcao   quanto a régua do dia melhora a previsão, por dias de antecedência
    python pipeline/vazao_30m.py comum      cheia comum de cada trecho (mediana dos máximos de cada ano) e as cheias de estudo
    python pipeline/vazao_30m.py exemplo    200 mm em 2, 5 e 10 dias

--regiao escolhe a bacia (startreco/regioes.py): dela vêm os postos, os eventos e, se houver, o lago. Só a calibração depende da
região. A chuva, o solo e o relevo cobrem o Brasil, e a ANA tem postos no país todo.
"""
import argparse, json, logging, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import numba
import numpy as np
from data_static_30m import Medidor
from startreco import io, physics30, regioes, vazao30

log = logging.getLogger("vazao_30m")
D64 = np.datetime64
ANOS = (1995, 2025)
CALIBRA, CONFERE = ("2006-01-01", "2017-12-31"), ("2018-01-01", "2025-12-31")
POWER = "https://power.larc.nasa.gov/api/temporal/daily/regional"
ANA = "http://telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroSerieHistorica"
REGUA_1941, CHEIA_1941 = "87450000", ("1941-04-10", "1941-05-20")  # a outra cheia extrema de Porto Alegre com vazão medida
FAIXAS = dict(solo=(0.5, 6), perda=(0.01, 0.3), lencol=(0.003, 0.15), lencol_dias=(5, 120), encosta_dias=(0.5, 40), encosta_exp=(0.1, 1.5), evapo=(0.7, 1.4))  # procuradas em escala logarítmica
RODADAS, GRUPO = 240, 8  # com faixas da região (regioes.py), que são mais, quatro vezes isso


# ---------- dados ----------
def _json(url, params):
    import requests
    for k in range(5):
        try:
            r = requests.get(url, params=params, timeout=90); r.raise_for_status(); return r
        except requests.RequestException:
            if k == 4:
                raise
            time.sleep(3 * (k + 1))


def chuva(a):
    def ano(y):
        f = _json(POWER, {"parameters": "PRECTOTCORR", "community": "AG", "latitude-min": a.reg.chuva[1], "latitude-max": a.reg.chuva[3],
                          "longitude-min": a.reg.chuva[0], "longitude-max": a.reg.chuva[2], "start": f"{y}0101", "end": f"{y}1231", "format": "JSON"}).json()["features"]
        d = sorted(f[0]["properties"]["parameter"]["PRECTOTCORR"])
        return [x["geometry"]["coordinates"][:2] for x in f], d, np.array([[x["properties"]["parameter"]["PRECTOTCORR"][k] for k in d] for x in f], np.float32)
    with ThreadPoolExecutor(5) as ex:
        r = list(ex.map(ano, range(ANOS[0], ANOS[1] + 1)))
    mm = np.concatenate([x[2] for x in r], 1) * np.float32(a.reg.chuva_vezes); assert (mm >= 0).all() and all(x[0] == r[0][0] for x in r)
    d = np.array([f"{k[:4]}-{k[4:6]}-{k[6:]}" for x in r for k in x[1]], "datetime64[D]")
    np.savez_compressed(f"{a.out}/chuva.npz", d=d, xy=np.array(r[0][0]), mm=mm)
    return dict(pontos=mm.shape[0], dias=mm.shape[1], media_anual_mm=round(float(mm.mean() * 365.25)))


def _serie(cod, tipo, dias, anos=ANOS):
    """Série diária de um posto. tipo: 3 = vazão (m³/s), 1 = nível (cm). Vale o dado consistido, quando existe."""
    out = np.full(len(dias), np.nan); nivel = np.zeros(len(dias), int); nome = {3: "Vazao", 1: "Cota"}[tipo]
    x = _json(ANA, dict(codEstacao=cod, dataInicio=f"01/01/{anos[0]}", dataFim=f"31/12/{anos[1]}", tipoDados=tipo, nivelConsistencia="")).text
    for m in re.findall(r"<SerieHistorica .*?</SerieHistorica>", x, re.S):
        mes = re.search(r"<DataHora>(\d{4}-\d\d)", m)[1]; c = int((re.search(r"<NivelConsistencia>(\d)", m) or [0, 1])[1])
        i0 = int((D64(mes + "-01") - dias[0]) / np.timedelta64(1, "D")); n = int((D64(mes) + np.timedelta64(1, "M")).astype("datetime64[D]").astype(int) - D64(mes + "-01").astype(int))
        for d, v in re.findall(rf"<{nome}(\d\d)>([-\d.,]+)</", m):
            i = i0 + int(d) - 1
            if int(d) <= n and 0 <= i < len(dias) and c >= nivel[i]:
                out[i] = float(v.replace(",", ".")); nivel[i] = c
    return out


def postos(a):
    dias = np.arange(f"{ANOS[0]}-01-01", f"{ANOS[1] + 1}-01-01", dtype="datetime64[D]"); r = a.reg; todos = [*r.postos, *([r.regua] if r.lago else [])]; s41 = {}
    with ThreadPoolExecutor(4) as ex:
        s = dict(zip(todos, ex.map(lambda c: _serie(c, 1 if c == r.regua else 3, dias), todos)))
    if r.lago:
        d41 = np.arange("1940-01-01", "1942-01-01", dtype="datetime64[D]")
        s41 = dict(d41=d41, **{f"{c} 1941": _serie(c, 1 if c == REGUA_1941 else 3, d41, (1940, 1941)) for c in (*r.rio_acima, REGUA_1941)})
    np.savez_compressed(f"{a.out}/postos.npz", d=dias, **s, **s41)
    return {(r.postos[c][0] if c in r.postos else "nível do lago"): f"{int(np.isfinite(v).sum())} dias" for c, v in s.items()}


# ---------- apoio ----------
def tabela(a):
    return dict(np.load(f"{a.fisica}/trechos.npz"))


def acha(t, lat, lon, area):
    """Trecho de um posto: o mais perto com área a montante parecida."""
    return int(np.argmin(np.hypot(t["lon"] - lon, t["lat"] - lat) / 0.1 + 6 * np.abs(np.log(np.maximum(t["area_km2"], 1) / area))))


def pesos(xy, t):
    """Matriz (trechos, pontos) da interpolação bilinear da grade de chuva para o centro de cada bacia local."""
    from scipy.interpolate import RegularGridInterpolator
    lo, la = np.unique(xy[:, 0]), np.unique(xy[:, 1]); assert len(lo) * len(la) == len(xy)
    m = np.zeros((len(la), len(lo), len(xy)), np.float32); m[np.searchsorted(la, xy[:, 1]), np.searchsorted(lo, xy[:, 0]), np.arange(len(xy))] = 1
    q = np.c_[np.clip(t["lat"], la[0], la[-1]), np.clip(t["lon"], lo[0], lo[-1])]
    return RegularGridInterpolator((la, lo), m)(q).astype(np.float32)


def dia_do_ano(d):
    return (d - d.astype("datetime64[Y]")).astype(int) + 1


def por_ano(t, c, inicio, fim, param=None, guarda=None, regua=None):
    """Roda ano a ano, com o estado passando de um para o outro. regua: (postos, medida, lago, nivel) na mesma ordem dos dias de
    c, para corrigir a conta todo dia. Devolve (ano, dias, vazão)."""
    w = pesos(c["xy"], t); est, dv = None, 0.0
    for y in range(inicio, fim + 1):
        k = c["d"].astype("datetime64[Y]") == D64(str(y)); d = c["d"][k]
        r, ev = (w @ c["mm"][:, k]).T, vazao30.evapo_climatica(dia_do_ano(d))
        if regua is None:
            q, est = vazao30.vazao(t, r, ev, param, est, guarda)
        else:
            q, est, dv = vazao30.vazao_com_regua(t, r, ev, regua[0], regua[1][k], regua[2], None if regua[3] is None else regua[3][k], param, est, dv, guarda)
        yield y, d, q


def recorta(t, alvo):
    """Só os trechos a montante de alvo (e eles), renumerados na mesma ordem."""
    usa = np.zeros(len(t["prox"]), bool); usa[alvo] = True
    for k in range(1, len(usa)):
        usa[k] |= t["prox"][k] > 0 and usa[t["prox"][k]]
    usa[0] = True; novo = np.cumsum(usa) - 1; p = t["prox"][usa]
    return {**{k: v[usa] for k, v in t.items() if k not in ("curva", "calha", "rios")}, "prox": np.where(usa[p], novo[p], 0)}, novo[alvo]


def kge(m, o):
    """Eficiência de Kling-Gupta: 1 é igual ao medido; junta correlação, variação e média. NaN com menos de um ano de medida."""
    k = np.isfinite(o); m, o = m[k], o[k]
    if len(o) < 365:
        return float("nan")
    return float(1 - np.sqrt((np.corrcoef(m, o)[0, 1] - 1) ** 2 + (m.std() / o.std() - 1) ** 2 + (m.mean() / o.mean() - 1) ** 2))


def maximos(v, d):
    """Maior valor de cada ano com pelo menos 300 dias medidos."""
    y = d.astype("datetime64[Y]")
    return np.array([np.nanmax(v[y == k]) for k in np.unique(y) if np.isfinite(v[y == k]).sum() >= 300])


def _obs(a, d):
    """Medido em cada dia (NaN sem medida): a vazão dos postos e, na última coluna, o nível do lago, se a região tiver um."""
    p = np.load(f"{a.out}/postos.npz"); i = np.searchsorted(p["d"], d)
    return np.stack([p[c][i] for c in a.reg.postos] + ([p[a.reg.regua][i] / 100] if a.reg.lago else []), 1)


def _calcula(q, esc):
    """Vazão nos postos, corrigida pela diferença de área, e nível do lago, se houver."""
    return np.c_[q[:, :len(esc)] * esc, q[:, len(esc):]]


def _alvos(t, reg, postos=None):
    """Trecho de cada posto (e do lago, no fim) e a razão entre a área do posto e a do trecho."""
    ps = (postos or reg.postos).values(); i = [acha(t, *p[1:]) for p in ps]; esc = np.array([p[3] / t["area_km2"][k] for p, k in zip(ps, i)])
    return np.array(i + ([acha(t, *reg.lago)] if reg.lago else [])), esc


def _regua(i, o, esc):
    """Os argumentos da correção pela régua: trechos dos postos, vazão medida já na área do trecho, trecho e nível do lago."""
    n = len(esc); return i[:n], o[:, :n] / esc, *((i[n], o[:, n]) if len(i) > n else (None, None))


# ---------- etapas ----------
@numba.njit(cache=True)
def _resposta(tempo, prox, de, ate, passos, dias=60):
    """Quanto da água de um dia no trecho de chega ao trecho ate em cada dia seguinte."""
    dt = 1.0 / passos; e = np.zeros(dias * passos); e[:passos] = dt
    while de != ate:
        assert de > 0
        v = 0.0
        for k in range(e.size):
            v += e[k]; e[k] = v * dt / (tempo[de] + dt); v -= e[k]
        de = prox[de]
    return e.reshape(dias, passos).sum(1)


def _leva(t, q, de, ate, param=None):
    """Série diária q descendo do trecho de até o trecho ate, com o atraso e o achatamento da rede do modelo."""
    return np.convolve(q, _resposta(vazao30.tempo_no_trecho(t, param), t["prox"], de, ate, vazao30.PASSOS))[:len(q)]


def onda(a):
    """Velocidade da onda: a vazão medida no posto de cima, levada pela rede, tem de se parecer com a medida no seguinte, e a
    soma dos postos, com a subida e a descida do lago, se houver. A nota é a correlação média em 2006 a 2017."""
    reg = a.reg; P = reg.postos; t = tabela(a); p = np.load(f"{a.out}/postos.npz"); d = p["d"]; i = np.arange(len(d)); pos = {c: acha(t, *P[c][1:]) for c in P}; lago = acha(t, *reg.lago) if reg.lago else None
    w1, w2 = ((d >= D64(x[0])) & (d <= D64(x[1])) for x in (CALIBRA, CONFERE)); cheia = {c: np.interp(i, np.flatnonzero(np.isfinite(p[c])), p[c][np.isfinite(p[c])]) for c in P}; res = []

    def r(x, y, w):
        k = w & np.isfinite(y); return float(np.corrcoef(x[k], y[k])[0, 1]) if k.sum() >= 365 else np.nan
    media = lambda v: round(float(np.nanmean(v)), 4) if np.isfinite(v).any() else None
    for kmh in (3.5, 5.0, 8.0, 14.0):
        for ex in (0.2, 0.7):
            for mn in (0.5, 1.5, 2.5, 3.5, 5.0, 8.0):
                pr = dict(onda_kmh=kmh, onda_exp=ex, onda_min=mn); s = [(_leva(t, cheia[u], pos[u], pos[v], pr), p[v]) for u, v in reg.pares]
                if reg.lago:
                    s.append((sum(_leva(t, cheia[c], pos[c], lago, pr) for c in reg.rio_acima), p[reg.regua]))
                res.append(dict(**pr, nota=media([r(x, y, w1) for x, y in s]), confere=media([r(x, y, w2) for x, y in s])))
    res.sort(key=lambda x: -x["nota"]); tempo = vazao30.tempo_no_trecho(t); viagem = {}; fim = lago or acha(t, *max(P.values(), key=lambda x: x[3])[1:])
    for c in reg.rio_acima or P:
        k, dias = pos[c], 0.0
        while k > 0 and k != fim:
            dias += tempo[k]; k = t["prox"][k]
        viagem[P[c][0]] = round(dias, 1)
    atual = max((x for x in res if all(abs(x[k] - vazao30.PARAM[k]) < 1e-9 for k in ("onda_kmh", "onda_exp", "onda_min"))), key=lambda x: x["nota"], default=None)
    out = dict(melhores=res[:5], do_codigo=atual, por_piso={str(m): max(x["nota"] for x in res if x["onda_min"] == m) for m in (0.5, 1.5, 2.5, 3.5, 5.0, 8.0)}, dias_ate_o_ultimo=viagem)
    io.write_meta(f"{a.out}/onda.json", out)
    return out


def _chega_ao_lago(t, reg, serie, falha=5, antes=60):
    """Vazão no Guaíba (10 mil m³/s) a partir da medida rio acima, e os dias sem falha maior que 5 dias nos 60 anteriores."""
    q, lago = 0.0, acha(t, *reg.lago); n = len(next(iter(serie.values()))); i = np.arange(n); ok = np.ones(n, bool)
    for c, v in serie.items():
        k = np.flatnonzero(np.isfinite(v)); j = np.clip(np.searchsorted(k, i), 1, len(k) - 1)
        ok &= np.isfinite(v) | (k[j] - k[j - 1] <= falha + 1); q = q + _leva(t, np.interp(i, k, v[k]), acha(t, *reg.postos[c][1:]), lago)
    return q * t["area_km2"][lago] / sum(reg.postos[c][3] for c in serie) / 1e4, np.convolve(~ok, np.ones(antes), "full")[:n] == 0


def regua(a):
    """Nível do Guaíba = a + b x Q^p + c x L, com a vazão medida rio acima (assim o erro da chuva não entra). L: média móvel
    exponencial de Q, a água que a Lagoa dos Patos guarda. a, b e c vêm de 2006 a 2017; p e o tempo da lagoa, dos picos das
    cheias medidas depois e em 1941. Maio/2024 só aparece como conferência."""
    assert a.reg.lago, "esta região não tem lago com régua"; rio = a.reg.rio_acima
    t = tabela(a); p = np.load(f"{a.out}/postos.npz"); d, d41 = p["d"], p["d41"]; y, y41 = p[a.reg.regua] / 100, p[f"{REGUA_1941} 1941"] / 100
    q, ok = _chega_ao_lago(t, a.reg, {c: p[c] for c in rio}); q41, _ = _chega_ao_lago(t, a.reg, {c: p[f"{c} 1941"] for c in rio})
    ok &= np.isfinite(y); w1, w2 = ((d >= D64(x[0])) & (d <= D64(x[1])) & ok for x in (CALIBRA, CONFERE)); res = {}

    def X(q, pot, tau):
        L = np.empty(len(q)); x = q[:365].mean()
        for k in range(len(q)):
            x += (q[k] - x) / (1 + tau); L[k] = x
        return np.c_[np.ones(len(q)), q ** pot, L] if tau else np.c_[np.ones(len(q)), q ** pot]
    for pot in (1.0, 1.5, 2.0):
        for tau in (0, 5, 10, 20):
            m = X(q, pot, tau); b = np.linalg.lstsq(m[w1], y[w1], rcond=None)[0]; h = m @ b; pico = {}
            for e, (u, v) in {**{e: x for e, x in a.reg.eventos.items() if "sem" not in e}, "1941": CHEIA_1941}.items():
                dd, hh, yy = (d41, X(q41, pot, tau) @ b, y41) if e == "1941" else (d, h, y); k = (dd >= D64(u)) & (dd <= D64(v))
                pico[e] = [round(float(hh[k].max()), 2), 5.33 if e == "2024-05" else round(float(np.nanmax(yy[k])), 2)]
            erro = [x[0] - x[1] for e, x in pico.items() if e != "2024-05"]; rq = lambda v: round(float(np.sqrt(np.mean(np.square(v)))), 3)
            res[f"expoente {pot:g}, lagoa {tau} dias"] = dict(coef=[round(float(c), 3) for c in b], erro_ajuste=rq((h - y)[w1]), erro_confere=rq((h - y)[w2]),
                                                             kge_confere=round(kge(h[w2], y[w2]), 2), erro_dos_picos=rq(erro), picos_calculado_medido=pico)
    io.write_meta(f"{a.out}/regua.json", res)
    return {k: json.dumps(v, ensure_ascii=False) for k, v in sorted(res.items(), key=lambda x: x[1]["erro_dos_picos"])}


def calibrar(a):
    """Procura ao acaso e depois perto do melhor. A nota junta o KGE de cada posto e o tamanho das cheias; o lago vale por dois."""
    t0 = tabela(a); i, esc = _alvos(t0, a.reg); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz")
    k = (c["d"] >= D64(CALIBRA[0]) - np.timedelta64(365, "D")) & (c["d"] <= D64(CALIBRA[1])); d = c["d"][k]
    r = (pesos(c["xy"], t) @ c["mm"][:, k]).T.copy(); ev = vazao30.evapo_climatica(dia_do_ano(d)); o = _obs(a, d); w = d >= D64(CALIBRA[0])
    cheias = lambda v: np.percentile(maximos(v[w], d[w]), [50, 80]); co = [cheias(o[:, j]) for j in range(o.shape[1])]; peso = np.array([a.reg.pesos.get(c, 1.0) for c in a.reg.postos] + [2.0] * (len(i) - len(esc))); faixas = {**FAIXAS, **a.reg.faixas}

    def nota(p):
        m = _calcula(vazao30.vazao(t, r, ev, p, guarda=g)[0], esc)
        return float(np.average([kge(m[w, j], o[w, j]) - 0.25 * np.abs(np.log(cheias(m[:, j]) / co[j])).sum() for j in range(o.shape[1])], weights=peso))
    rodadas = RODADAS * (4 if a.reg.faixas else 1); rng = np.random.default_rng(0); melhor = {k: vazao30.PARAM[k] for k in faixas}; mn = nota(melhor); log.info("nota inicial %.3f", mn)

    def sorteia(n):
        p = {}
        for k, (lo, hi) in faixas.items():
            lo, hi = np.log(lo), np.log(hi)
            u = rng.uniform(lo, hi) if n < rodadas // 5 else np.log(melhor[k]) + rng.normal() * (hi - lo) / (6 if n < rodadas * 3 // 5 else 16)
            p[k] = float(np.exp(np.clip(u, lo, hi)))
        return p
    with ThreadPoolExecutor(GRUPO) as ex:
        for n in range(0, rodadas, GRUPO):
            ps = [sorteia(n) for _ in range(GRUPO)]
            for p, x in zip(ps, ex.map(nota, ps)):
                if x > mn:
                    melhor, mn = p, x
            log.info("%d rodadas: %.3f", n + GRUPO, mn)
    r = dict(periodo=CALIBRA, rodadas=rodadas, nota=round(mn, 3), param={k: float(f"{v:.3g}") for k, v in melhor.items()})
    io.write_meta(f"{a.out}/parametros.json", r)
    return r


def conferir(a):
    """Com os parâmetros do código (vazao30.PARAM), compara com o medido no ajuste e nos anos que ficaram de fora."""
    t0 = tabela(a); i, esc = _alvos(t0, a.reg); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz")
    r = list(por_ano(t, c, 2005, ANOS[1], guarda=g)); d = np.concatenate([x[1] for x in r]); m = _calcula(np.concatenate([x[2] for x in r]), esc); o = _obs(a, d)
    faixa = lambda p: (d >= D64(p[0])) & (d <= D64(p[1])); res = {}; w1, w2 = faixa(CALIBRA), faixa(CONFERE); lago = a.reg.lago is not None
    for j, nome in enumerate([x[0] for x in a.reg.postos.values()] + ["Nível do lago (m)"] * lago):
        casas = 2 if j == len(esc) else None; num = lambda v, c=2: round(float(v), c) if np.isfinite(v) else None; tem = np.isfinite(o[:, j])
        mx = lambda v, w: num(np.nanmax(v[w]), casas) if np.isfinite(v[w]).any() else None; mediana = lambda v: num(np.median(v), casas) if len(v) else None
        res[nome] = dict(kge_ajuste=num(kge(m[w1, j], o[w1, j])), kge_confere=num(kge(m[w2, j], o[w2, j])), erro_medio=num(np.mean(np.abs(m[w2 & tem, j] - o[w2 & tem, j]))) if (w2 & tem).any() else None,
                         cheia_comum=dict(medida=mediana(maximos(o[w1 | w2, j], d[w1 | w2])), calculada=mediana(maximos(np.where(tem, m[:, j], np.nan)[w1 | w2], d[w1 | w2]))),
                         picos={e: dict(medido=mx(o[:, j], faixa(p)), calculado=mx(m[:, j], faixa(p))) for e, p in a.reg.eventos.items()})
    if a.reg.nome == "guaiba":
        w = faixa(a.reg.eventos["2024-05"]); k = int(np.argmax(m[w, -1])); res["Guaíba em maio/2024"] = dict(maior_nivel=round(float(m[w, -1][k]), 2), dia=str(d[w][k]), medido="5,33 m em 2024-05-05 (Sema-RS)")
    io.write_meta(f"{a.out}/conferencia.json", res)
    return res


def correcao(a, dias=(1, 2, 3, 5, 7, 10)):
    """Previsões refeitas para todos os dias de 2006 a 2025, com a chuva certa e só com as medidas de antes: KGE médio dos postos (e do
    lago) por dias de antecedência, com e sem a régua. O ganho e o tempo do lago (vazao30) foram escolhidos com 2006 a 2017."""
    t0 = tabela(a); i, esc = _alvos(t0, a.reg); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz"); d = c["d"]; n = max(dias); np_ = len(esc); lago = a.reg.lago is not None
    r = (pesos(c["xy"], t) @ c["mm"]).T.copy(); ev = vazao30.evapo_climatica(dia_do_ano(d)); o = _obs(a, d); res = {}; nada = np.full((n, np_), np.nan); roda, _ = vazao30.pronto(t)
    ps, medida, gl, nivel = _regua(g, o, esc); o = np.c_[medida, o[:, np_:]]
    for nome, (ini, fim) in dict(ajuste=CALIBRA, confere=CONFERE).items():
        k0, k1 = int(np.searchsorted(d, D64(ini))), min(int(np.searchsorted(d, D64(fim))) + 1, len(d) - n)
        for modo in ("sem régua", "com régua"):
            usa = modo == "com régua"; md, nv = (medida if usa else np.full_like(medida, np.nan)), (nivel if usa else None); corta = lambda v, x: None if v is None else v[x]; prev = np.full((k1 - k0 + n, n, len(i)), np.nan, np.float32); antes = slice(k0 - 400, k0)
            _, est, dv = vazao30.vazao_com_regua(t, r[antes], ev[antes], ps, md[antes], gl, corta(nv, antes))

            def daqui(k, est, dv):
                prev[k - k0 + np.arange(n), np.arange(n)] = vazao30.vazao_com_regua(t, r[k:k + n], ev[k:k + n], ps, nada, gl, None, estado=est, desvio=dv, guarda=g, roda=roda)[0]
            with ThreadPoolExecutor(GRUPO) as ex:
                f = []
                for k in range(k0, k1):
                    hoje = slice(k, k + 1); f.append(ex.submit(daqui, k, est, dv))
                    _, est, dv = vazao30.vazao_com_regua(t, r[hoje], ev[hoje], ps, md[hoje], gl, corta(nv, hoje), estado=est, desvio=dv, roda=roda)
                [x.result() for x in f]
            w = slice(n, k1 - k0); y = o[k0:k1][w]; kg = {q: [kge(prev[:k1 - k0][w][:, q - 1, j], y[:, j]) for j in range(len(i))] for q in dias}
            foco = (0, len(i) - 1) if lago else (0,)  # o primeiro posto do cadastro e o lago
            num = lambda v: round(float(np.nanmax(v)), 2) if np.isfinite(v).any() else None
            picos = {e: {q: [num(prev[int(np.searchsorted(d, D64(u))) - k0:int(np.searchsorted(d, D64(v))) - k0, q - 1, j] * (esc[j] if j < np_ else 1)) for j in foco] for q in (1, 2, 3)}
                     for e, (u, v) in a.reg.eventos.items() if D64(u) > D64(ini) and D64(v) < D64(fim)}
            res[f"{nome}, {modo}"] = dict(media={q: round(float(np.nanmean(v)), 3) for q, v in kg.items()}, **({"lago": {q: round(v[-1], 3) for q, v in kg.items()}} if lago else {}),
                                          **({f"pico em {next(iter(a.reg.postos.values()))[0]} (m³/s){' e no lago (m)' if lago else ''}": picos} if picos else {}))
            log.info("%s, %s: %s", nome, modo, res[f"{nome}, {modo}"])
    io.write_meta(f"{a.out}/correcao.json", res)
    return res


def comum(a):
    """Cheia comum: a que o rio tem em metade dos anos. Até ela a água fica na calha; a margem de um rio se forma mais ou
    menos nessa altura. Também grava a vazão diária dos eventos da região, para o validate_30m.py. Com a régua, a vazão de cada
    dia é a prevista na véspera com a chuva certa, como na previsão diária; --sem-regua dá a conta só com a chuva (Fase 3)."""
    t = tabela(a); mx, ev, rg = [], {}, None
    c = dict(np.load(f"{a.out}/chuva.npz")); inicio, fim = (int(str(x)[:4]) for x in c["d"][[0, -1]])
    if not a.sem_regua:
        i, esc = _alvos(t, a.reg); rg = _regua(i, _obs(a, c["d"]), esc)
    for y, d, q in por_ano(t, c, inicio, fim, regua=rg):
        if y > inicio:  # o primeiro ano só enche o solo e os rios
            mx.append(q.max(0))
        for e, (i, f) in a.reg.eventos.items():
            k = (d >= D64(i)) & (d <= D64(f))
            if k.any():
                ev[e] = (d[k], q[k])
    qc = np.median(mx, 0).astype(np.float32)
    np.savez_compressed(f"{a.out}/comum.npz", q_comum=qc, param=json.dumps(vazao30.PARAM))
    np.savez_compressed(f"{a.out}/eventos.npz", **{f"d {e}": x[0] for e, x in ev.items()}, **{f"q {e}": x[1] for e, x in ev.items()})
    return dict(anos=len(mx), regua=not a.sem_regua, **{p[0]: round(float(qc[acha(t, *p[1:])])) for p in a.reg.postos.values()})


def exemplo(a, total=200.0, dias=(2, 5, 10)):
    """A mesma chuva em 2, 5 ou 10 dias, igual em toda a bacia, com o solo e os rios do fim de abril de um ano comum (2019)."""
    t = tabela(a); c = dict(np.load(f"{a.out}/chuva.npz")); qc = np.load(f"{a.out}/comum.npz")["q_comum"]; w = pesos(c["xy"], t)
    k = (c["d"] >= D64("2018-05-01")) & (c["d"] <= D64("2019-04-30"))
    _, est = vazao30.vazao(t, (w @ c["mm"][:, k]).T, vazao30.evapo_climatica(dia_do_ano(c["d"][k])))
    res = {}; ps = {p[0]: acha(t, *p[1:]) for p in a.reg.postos.values()}; ps.update({"Lago": acha(t, *a.reg.lago)} if a.reg.lago else {})
    for n in dias:
        p = np.zeros((16, len(t["prox"])), np.float32); p[:n] = total / n
        q, _ = vazao30.vazao(t, p, vazao30.evapo_climatica(np.arange(121, 137)), estado=est)
        res[f"{total:.0f} mm em {n} dias"] = {e: f"nível de {q[:, i].max():.2f} m, na cheia comum {qc[i]:.2f} m" if e == "Lago" else
                                              f"{q[:, i].max():.0f} m³/s, {q[:, i].max() / qc[i]:.1f}x a cheia comum" for e, i in ps.items()}
        np.save(f"{a.out}/exemplo_{n}d.npy", q)
    return res


ETAPAS = dict(chuva=chuva, postos=postos, onda=onda, regua=regua, calibrar=calibrar, conferir=conferir, correcao=correcao, comum=comum, exemplo=exemplo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS))
    ap.add_argument("--sem-regua", action="store_true", help="cheia comum e eventos só com a chuva, como na Fase 3")
    ap.add_argument("--param", help="parametros.json de uma calibração, para testar no lugar de vazao30.PARAM")
    a = regioes.argumentos(ap, fisica="fisica30", out="vazao30"); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s"); os.makedirs(a.out, exist_ok=True)
    vazao30.PARAM.update(a.reg.param or {})
    if a.param:
        vazao30.PARAM.update(json.load(open(a.param, encoding="utf-8"))["param"])
    with Medidor() as m:
        r = ETAPAS[a.etapa](a)
    print(json.dumps(dict(r, **m.info()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
