"""Calibra e confere o balanço diário de água (startreco/vazao30.py) com os rios medidos.

    python pipeline/vazao_30m.py chuva      chuva diária de 1995 a 2025 na bacia (NASA POWER)
    python pipeline/vazao_30m.py postos     vazão e nível medidos nos postos da ANA
    python pipeline/vazao_30m.py onda       velocidade da onda de cheia entre postos do mesmo rio, sem usar chuva
    python pipeline/vazao_30m.py regua      ajusta a relação entre a vazão medida e o nível do Guaíba com 2006 a 2017
    python pipeline/vazao_30m.py calibrar   ajusta o solo e a encosta com 2006 a 2017
    python pipeline/vazao_30m.py conferir   mede em 2018 a 2025, que não entraram no ajuste
    python pipeline/vazao_30m.py correcao   quanto a régua do dia melhora a previsão, por dias de antecedência
    python pipeline/vazao_30m.py comum      cheia comum de cada trecho (mediana dos máximos de cada ano) e as cheias de estudo
    python pipeline/vazao_30m.py exemplo    200 mm em 2, 5 e 10 dias

Só a calibração depende da região. A chuva, o solo e o relevo cobrem o Brasil, e a ANA tem postos no país todo.
"""
import argparse, json, logging, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
import numba
import numpy as np
from data_static_30m import Medidor
from startreco import io, physics30, vazao30

log = logging.getLogger("vazao_30m")
D64 = np.datetime64
CAIXA = (-54.75, -31.0, -49.75, -28.0)  # W S E N
ANOS = (1995, 2025)
CALIBRA, CONFERE = ("2006-01-01", "2017-12-31"), ("2018-01-01", "2025-12-31")
POWER = "https://power.larc.nasa.gov/api/temporal/daily/regional"
ANA = "http://telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroSerieHistorica"
POSTOS = {  # código: nome, latitude, longitude, área (km²)
    "86510000": ("Taquari em Muçum", -29.1672, -51.8686, 16000), "87380000": ("Sinos em Campo Bom", -29.6917, -51.0461, 2900),
    "87170000": ("Caí em Barca do Caí", -29.59, -51.3833, 3030), "87160000": ("Caí em Nova Palmira", -29.3356, -51.1889, 2030),
    "85900000": ("Jacuí em Rio Pardo", -29.995, -52.3756, 38700), "85642000": ("Jacuí em Passo São Lourenço", -30.0078, -53.0156, 27300),
    "85400000": ("Jacuí em Dona Francisca", -29.6269, -53.3528, 14000)}
REGUA, LAGO = "87450005", (-30.25, -51.2, 85000)  # Guaíba em Porto Alegre: nível (cm)
RIO_ACIMA = ("85900000", "86510000", "87380000")  # Jacuí, Taquari e Sinos: 67% da área que chega ao Guaíba, medidos desde 1940
REGUA_1941, CHEIA_1941 = "87450000", ("1941-04-10", "1941-05-20")  # a outra cheia extrema de Porto Alegre com vazão medida
EVENTOS = {"2020-07": ("2020-06-28", "2020-07-20"), "2023-09": ("2023-08-30", "2023-09-20"), "2024-05": ("2024-04-25", "2024-06-10"),
           "2025-02 (sem cheia)": ("2025-02-01", "2025-02-20"), "2025-06": ("2025-06-10", "2025-06-30")}
FAIXAS = dict(solo=(0.5, 6), perda=(0.01, 0.3), lencol=(0.003, 0.15), lencol_dias=(5, 120), encosta_dias=(0.5, 40), encosta_exp=(0.1, 1.5), evapo=(0.7, 1.4))  # procuradas em escala logarítmica
RODADAS, GRUPO = 240, 8
PARES = (("85400000", "85642000"), ("85642000", "85900000"), ("87160000", "87170000"))  # posto de cima e o seguinte no mesmo rio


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
        f = _json(POWER, {"parameters": "PRECTOTCORR", "community": "AG", "latitude-min": CAIXA[1], "latitude-max": CAIXA[3],
                          "longitude-min": CAIXA[0], "longitude-max": CAIXA[2], "start": f"{y}0101", "end": f"{y}1231", "format": "JSON"}).json()["features"]
        d = sorted(f[0]["properties"]["parameter"]["PRECTOTCORR"])
        return [x["geometry"]["coordinates"][:2] for x in f], d, np.array([[x["properties"]["parameter"]["PRECTOTCORR"][k] for k in d] for x in f], np.float32)
    with ThreadPoolExecutor(5) as ex:
        r = list(ex.map(ano, range(ANOS[0], ANOS[1] + 1)))
    mm = np.concatenate([x[2] for x in r], 1); assert (mm >= 0).all() and all(x[0] == r[0][0] for x in r)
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
    dias = np.arange(f"{ANOS[0]}-01-01", f"{ANOS[1] + 1}-01-01", dtype="datetime64[D]")
    with ThreadPoolExecutor(4) as ex:
        s = dict(zip([*POSTOS, REGUA], ex.map(lambda c: _serie(c, 1 if c == REGUA else 3, dias), [*POSTOS, REGUA])))
    d41 = np.arange("1940-01-01", "1942-01-01", dtype="datetime64[D]")
    s41 = {c: _serie(c, 1 if c == REGUA_1941 else 3, d41, (1940, 1941)) for c in (*RIO_ACIMA, REGUA_1941)}
    np.savez_compressed(f"{a.out}/postos.npz", d=dias, d41=d41, **s, **{f"{c} 1941": v for c, v in s41.items()})
    return {(POSTOS[c][0] if c in POSTOS else "nível do Guaíba"): f"{int(np.isfinite(v).sum())} dias" for c, v in s.items()}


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
            q, est, dv = vazao30.vazao_com_regua(t, r, ev, regua[0], regua[1][k], regua[2], regua[3][k], param, est, dv, guarda)
        yield y, d, q


def recorta(t, alvo):
    """Só os trechos a montante de alvo (e eles), renumerados na mesma ordem."""
    usa = np.zeros(len(t["prox"]), bool); usa[alvo] = True
    for k in range(1, len(usa)):
        usa[k] |= t["prox"][k] > 0 and usa[t["prox"][k]]
    usa[0] = True; novo = np.cumsum(usa) - 1; p = t["prox"][usa]
    return {**{k: v[usa] for k, v in t.items() if k != "curva"}, "prox": np.where(usa[p], novo[p], 0)}, novo[alvo]


def kge(m, o):
    """Eficiência de Kling-Gupta: 1 é igual ao medido; junta correlação, variação e média."""
    k = np.isfinite(o); m, o = m[k], o[k]
    return float(1 - np.sqrt((np.corrcoef(m, o)[0, 1] - 1) ** 2 + (m.std() / o.std() - 1) ** 2 + (m.mean() / o.mean() - 1) ** 2))


def maximos(v, d):
    """Maior valor de cada ano com pelo menos 300 dias medidos."""
    y = d.astype("datetime64[Y]")
    return np.array([np.nanmax(v[y == k]) for k in np.unique(y) if np.isfinite(v[y == k]).sum() >= 300])


def _obs(a, d):
    p = np.load(f"{a.out}/postos.npz"); i = np.searchsorted(p["d"], d)
    return np.stack([p[c][i] for c in POSTOS] + [p[REGUA][i] / 100], 1)


def _calcula(q, esc):
    """Vazão nos postos, corrigida pela diferença de área, e nível do lago."""
    return np.c_[q[:, :-1] * esc, q[:, -1]]


def _alvos(t):
    i = [acha(t, *POSTOS[c][1:]) for c in POSTOS] + [acha(t, *LAGO)]
    return np.array(i), np.array([POSTOS[c][3] / t["area_km2"][k] for c, k in zip(POSTOS, i)])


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
    soma dos postos, com a subida e a descida do Guaíba. A nota é a correlação média em 2006 a 2017."""
    t = tabela(a); p = np.load(f"{a.out}/postos.npz"); d = p["d"]; i = np.arange(len(d)); pos = {c: acha(t, *POSTOS[c][1:]) for c in POSTOS}; lago = acha(t, *LAGO)
    w1, w2 = ((d >= D64(x[0])) & (d <= D64(x[1])) for x in (CALIBRA, CONFERE)); cheia = {c: np.interp(i, np.flatnonzero(np.isfinite(p[c])), p[c][np.isfinite(p[c])]) for c in POSTOS}
    r = lambda x, y, w: float(np.corrcoef(x[w & np.isfinite(y)], y[w & np.isfinite(y)])[0, 1]); res = []
    for kmh in (3.5, 5.0, 8.0, 14.0):
        for ex in (0.2, 0.7):
            for mn in (0.5, 1.5, 2.5, 3.5, 5.0, 8.0):
                pr = dict(onda_kmh=kmh, onda_exp=ex, onda_min=mn); q = {(u, v): _leva(t, cheia[u], pos[u], pos[v], pr) for u, v in PARES}
                g = sum(_leva(t, cheia[c], pos[c], lago, pr) for c in RIO_ACIMA); s = [(q[u, v], p[v]) for u, v in PARES] + [(g, p[REGUA])]
                res.append(dict(**pr, nota=round(np.mean([r(x, y, w1) for x, y in s]), 4), confere=round(np.mean([r(x, y, w2) for x, y in s]), 4)))
    res.sort(key=lambda x: -x["nota"]); tempo = vazao30.tempo_no_trecho(t); viagem = {}
    for c in RIO_ACIMA:
        k, dias = pos[c], 0.0
        while k != lago:
            dias += tempo[k]; k = t["prox"][k]
        viagem[POSTOS[c][0]] = round(dias, 1)
    out = dict(melhores=res[:5], por_piso={str(m): max(x["nota"] for x in res if x["onda_min"] == m) for m in (0.5, 1.5, 2.5, 3.5, 5.0, 8.0)}, dias_ate_o_guaiba=viagem)
    io.write_meta(f"{a.out}/onda.json", out)
    return out


def _chega_ao_lago(t, serie, falha=5, antes=60):
    """Vazão no Guaíba (10 mil m³/s) a partir da medida rio acima, e os dias sem falha maior que 5 dias nos 60 anteriores."""
    q, lago = 0.0, acha(t, *LAGO); n = len(next(iter(serie.values()))); i = np.arange(n); ok = np.ones(n, bool)
    for c, v in serie.items():
        k = np.flatnonzero(np.isfinite(v)); j = np.clip(np.searchsorted(k, i), 1, len(k) - 1)
        ok &= np.isfinite(v) | (k[j] - k[j - 1] <= falha + 1); q = q + _leva(t, np.interp(i, k, v[k]), acha(t, *POSTOS[c][1:]), lago)
    return q * t["area_km2"][lago] / sum(POSTOS[c][3] for c in serie) / 1e4, np.convolve(~ok, np.ones(antes), "full")[:n] == 0


def regua(a):
    """Nível do Guaíba = a + b x Q^p + c x L, com a vazão medida rio acima (assim o erro da chuva não entra). L: média móvel
    exponencial de Q, a água que a Lagoa dos Patos guarda. a, b e c vêm de 2006 a 2017; p e o tempo da lagoa, dos picos das
    cheias medidas depois e em 1941. Maio/2024 só aparece como conferência."""
    t = tabela(a); p = np.load(f"{a.out}/postos.npz"); d, d41 = p["d"], p["d41"]; y, y41 = p[REGUA] / 100, p[f"{REGUA_1941} 1941"] / 100
    q, ok = _chega_ao_lago(t, {c: p[c] for c in RIO_ACIMA}); q41, _ = _chega_ao_lago(t, {c: p[f"{c} 1941"] for c in RIO_ACIMA})
    ok &= np.isfinite(y); w1, w2 = ((d >= D64(x[0])) & (d <= D64(x[1])) & ok for x in (CALIBRA, CONFERE)); res = {}

    def X(q, pot, tau):
        L = np.empty(len(q)); x = q[:365].mean()
        for k in range(len(q)):
            x += (q[k] - x) / (1 + tau); L[k] = x
        return np.c_[np.ones(len(q)), q ** pot, L] if tau else np.c_[np.ones(len(q)), q ** pot]
    for pot in (1.0, 1.5, 2.0):
        for tau in (0, 5, 10, 20):
            m = X(q, pot, tau); b = np.linalg.lstsq(m[w1], y[w1], rcond=None)[0]; h = m @ b; pico = {}
            for e, (u, v) in {**{e: x for e, x in EVENTOS.items() if "sem" not in e}, "1941": CHEIA_1941}.items():
                dd, hh, yy = (d41, X(q41, pot, tau) @ b, y41) if e == "1941" else (d, h, y); k = (dd >= D64(u)) & (dd <= D64(v))
                pico[e] = [round(float(hh[k].max()), 2), 5.33 if e == "2024-05" else round(float(np.nanmax(yy[k])), 2)]
            erro = [x[0] - x[1] for e, x in pico.items() if e != "2024-05"]; rq = lambda v: round(float(np.sqrt(np.mean(np.square(v)))), 3)
            res[f"expoente {pot:g}, lagoa {tau} dias"] = dict(coef=[round(float(c), 3) for c in b], erro_ajuste=rq((h - y)[w1]), erro_confere=rq((h - y)[w2]),
                                                             kge_confere=round(kge(h[w2], y[w2]), 2), erro_dos_picos=rq(erro), picos_calculado_medido=pico)
    io.write_meta(f"{a.out}/regua.json", res)
    return {k: json.dumps(v, ensure_ascii=False) for k, v in sorted(res.items(), key=lambda x: x[1]["erro_dos_picos"])}


def calibrar(a):
    """Procura ao acaso e depois perto do melhor. A nota junta o KGE de cada posto e o tamanho das cheias; o lago vale por dois."""
    t0 = tabela(a); i, esc = _alvos(t0); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz")
    k = (c["d"] >= D64(CALIBRA[0]) - np.timedelta64(365, "D")) & (c["d"] <= D64(CALIBRA[1])); d = c["d"][k]
    r = (pesos(c["xy"], t) @ c["mm"][:, k]).T.copy(); ev = vazao30.evapo_climatica(dia_do_ano(d)); o = _obs(a, d); w = d >= D64(CALIBRA[0])
    cheias = lambda v: np.percentile(maximos(v[w], d[w]), [50, 80]); co = [cheias(o[:, j]) for j in range(o.shape[1])]; peso = np.array([1.0] * len(POSTOS) + [2.0])

    def nota(p):
        m = _calcula(vazao30.vazao(t, r, ev, p, guarda=g)[0], esc)
        return float(np.average([kge(m[w, j], o[w, j]) - 0.25 * np.abs(np.log(cheias(m[:, j]) / co[j])).sum() for j in range(o.shape[1])], weights=peso))
    rng = np.random.default_rng(0); melhor = {k: vazao30.PARAM[k] for k in FAIXAS}; mn = nota(melhor); log.info("nota inicial %.3f", mn)

    def sorteia(n):
        p = {}
        for k, (lo, hi) in FAIXAS.items():
            lo, hi = np.log(lo), np.log(hi)
            u = rng.uniform(lo, hi) if n < 48 else np.log(melhor[k]) + rng.normal() * (hi - lo) / (6 if n < 144 else 16)
            p[k] = float(np.exp(np.clip(u, lo, hi)))
        return p
    with ThreadPoolExecutor(GRUPO) as ex:
        for n in range(0, RODADAS, GRUPO):
            ps = [sorteia(n) for _ in range(GRUPO)]
            for p, x in zip(ps, ex.map(nota, ps)):
                if x > mn:
                    melhor, mn = p, x
            log.info("%d rodadas: %.3f", n + GRUPO, mn)
    r = dict(periodo=CALIBRA, rodadas=RODADAS, nota=round(mn, 3), param={k: float(f"{v:.3g}") for k, v in melhor.items()})
    io.write_meta(f"{a.out}/parametros.json", r)
    return r


def conferir(a):
    """Com os parâmetros do código (vazao30.PARAM), compara com o medido no ajuste e nos anos que ficaram de fora."""
    t0 = tabela(a); i, esc = _alvos(t0); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz")
    r = list(por_ano(t, c, 2005, ANOS[1], guarda=g)); d = np.concatenate([x[1] for x in r]); m = _calcula(np.concatenate([x[2] for x in r]), esc); o = _obs(a, d)
    faixa = lambda p: (d >= D64(p[0])) & (d <= D64(p[1])); res = {}
    for j, nome in enumerate([POSTOS[x][0] for x in POSTOS] + ["Nível do Guaíba (m)"]):
        w1, w2 = faixa(CALIBRA), faixa(CONFERE); casas = 2 if j == len(POSTOS) else None
        mx = lambda v, w: round(float(np.nanmax(v[w])), casas) if np.isfinite(v[w]).any() else None
        res[nome] = dict(kge_ajuste=round(kge(m[w1, j], o[w1, j]), 2), kge_confere=round(kge(m[w2, j], o[w2, j]), 2),
                         erro_medio=round(float(np.nanmean(np.abs(m[w2, j] - o[w2, j]))), 2),
                         cheia_comum=dict(medida=round(float(np.median(maximos(o[w1 | w2, j], d[w1 | w2]))), casas), calculada=round(float(np.median(maximos(m[w1 | w2, j], d[w1 | w2]))), casas)),
                         picos={e: dict(medido=mx(o[:, j], faixa(p)), calculado=mx(m[:, j], faixa(p))) for e, p in EVENTOS.items()})
    w = faixa(EVENTOS["2024-05"]); k = int(np.argmax(m[w, -1])); res["Guaíba em maio/2024"] = dict(maior_nivel=round(float(m[w, -1][k]), 2), dia=str(d[w][k]), medido="5,33 m em 2024-05-05 (Sema-RS)")
    io.write_meta(f"{a.out}/conferencia.json", res)
    return res


def correcao(a, dias=(1, 2, 3, 5, 7, 10)):
    """Previsões refeitas para todos os dias de 2006 a 2025, com a chuva certa e só com as medidas de antes: KGE médio dos postos e do
    lago por dias de antecedência, com e sem a régua. O ganho e o tempo do lago (vazao30) foram escolhidos com 2006 a 2017."""
    t0 = tabela(a); i, esc = _alvos(t0); t, g = recorta(t0, i); c = np.load(f"{a.out}/chuva.npz"); d = c["d"]; n = max(dias)
    r = (pesos(c["xy"], t) @ c["mm"]).T.copy(); ev = vazao30.evapo_climatica(dia_do_ano(d)); o = _obs(a, d); o[:, :-1] /= esc; res = {}; nada = np.full((n, len(POSTOS)), np.nan); roda, _ = vazao30.pronto(t)
    for nome, (ini, fim) in dict(ajuste=CALIBRA, confere=CONFERE).items():
        k0, k1 = int(np.searchsorted(d, D64(ini))), min(int(np.searchsorted(d, D64(fim))) + 1, len(d) - n)
        for modo in ("sem régua", "com régua"):
            m = o if modo == "com régua" else np.full_like(o, np.nan); prev = np.full((k1 - k0 + n, n, len(i)), np.nan, np.float32)
            _, est, dv = vazao30.vazao_com_regua(t, r[k0 - 400:k0], ev[k0 - 400:k0], g[:-1], m[k0 - 400:k0, :-1], g[-1], m[k0 - 400:k0, -1])

            def daqui(k, est, dv):
                prev[k - k0 + np.arange(n), np.arange(n)] = vazao30.vazao_com_regua(t, r[k:k + n], ev[k:k + n], g[:-1], nada, g[-1], None, estado=est, desvio=dv, guarda=g, roda=roda)[0]
            with ThreadPoolExecutor(GRUPO) as ex:
                f = []
                for k in range(k0, k1):
                    f.append(ex.submit(daqui, k, est, dv))
                    _, est, dv = vazao30.vazao_com_regua(t, r[k:k + 1], ev[k:k + 1], g[:-1], m[k:k + 1, :-1], g[-1], m[k:k + 1, -1], estado=est, desvio=dv, roda=roda)
                [x.result() for x in f]
            w = slice(n, k1 - k0); y = o[k0:k1][w]; kg = {q: [kge(prev[:k1 - k0][w][:, q - 1, j], y[:, j]) for j in range(len(i))] for q in dias}
            picos = {e: {q: [round(float(np.nanmax(prev[int(np.searchsorted(d, D64(u))) - k0:int(np.searchsorted(d, D64(v))) - k0, q - 1, j]) * (esc[j] if j < len(esc) else 1)), 2) for j in (0, len(i) - 1)] for q in (1, 2, 3)}
                     for e, (u, v) in EVENTOS.items() if D64(u) > D64(ini) and D64(v) < D64(fim)}
            res[f"{nome}, {modo}"] = dict(media={q: round(float(np.mean(v)), 3) for q, v in kg.items()}, lago={q: round(v[-1], 3) for q, v in kg.items()}, **({"pico em Muçum (m³/s) e no Guaíba (m)": picos} if picos else {}))
            log.info("%s, %s: %s", nome, modo, res[f"{nome}, {modo}"])
    io.write_meta(f"{a.out}/correcao.json", res)
    return res


def comum(a):
    """Cheia comum: a que o rio tem em metade dos anos. Até ela a água fica na calha; a margem de um rio se forma mais ou
    menos nessa altura. Também grava a vazão diária dos eventos de EVENTOS, para o validate_30m.py. Com a régua, a vazão de cada
    dia é a prevista na véspera com a chuva certa, como na previsão diária; --sem-regua dá a conta só com a chuva (Fase 3)."""
    t = tabela(a); mx, ev, rg = [], {}, None
    c = dict(np.load(f"{a.out}/chuva.npz")); inicio, fim = (int(str(x)[:4]) for x in c["d"][[0, -1]])
    if not a.sem_regua:
        i, esc = _alvos(t); o = _obs(a, c["d"]); rg = (i[:-1], o[:, :-1] / esc, i[-1], o[:, -1])
    for y, d, q in por_ano(t, c, inicio, fim, regua=rg):
        if y > inicio:  # o primeiro ano só enche o solo e os rios
            mx.append(q.max(0))
        for e, (i, f) in EVENTOS.items():
            k = (d >= D64(i)) & (d <= D64(f))
            if k.any():
                ev[e] = (d[k], q[k])
    qc = np.median(mx, 0).astype(np.float32)
    np.savez_compressed(f"{a.out}/comum.npz", q_comum=qc, param=json.dumps(vazao30.PARAM))
    np.savez_compressed(f"{a.out}/eventos.npz", **{f"d {e}": x[0] for e, x in ev.items()}, **{f"q {e}": x[1] for e, x in ev.items()})
    return dict(anos=len(mx), regua=not a.sem_regua, **{POSTOS[c][0]: round(float(qc[acha(t, *POSTOS[c][1:])])) for c in POSTOS})


def exemplo(a, total=200.0, dias=(2, 5, 10)):
    """A mesma chuva em 2, 5 ou 10 dias, igual em toda a bacia, com o solo e os rios do fim de abril de um ano comum (2019)."""
    t = tabela(a); c = dict(np.load(f"{a.out}/chuva.npz")); qc = np.load(f"{a.out}/comum.npz")["q_comum"]; w = pesos(c["xy"], t)
    k = (c["d"] >= D64("2018-05-01")) & (c["d"] <= D64("2019-04-30"))
    _, est = vazao30.vazao(t, (w @ c["mm"][:, k]).T, vazao30.evapo_climatica(dia_do_ano(c["d"][k])))
    res = {}; ps = {POSTOS[x][0]: acha(t, *POSTOS[x][1:]) for x in POSTOS}; ps["Guaíba"] = acha(t, *LAGO)
    for n in dias:
        p = np.zeros((16, len(t["prox"])), np.float32); p[:n] = total / n
        q, _ = vazao30.vazao(t, p, vazao30.evapo_climatica(np.arange(121, 137)), estado=est)
        res[f"{total:.0f} mm em {n} dias"] = {e: f"nível de {q[:, i].max():.2f} m, na cheia comum {qc[i]:.2f} m" if e == "Guaíba" else
                                              f"{q[:, i].max():.0f} m³/s, {q[:, i].max() / qc[i]:.1f}x a cheia comum" for e, i in ps.items()}
        np.save(f"{a.out}/exemplo_{n}d.npy", q)
    return res


ETAPAS = dict(chuva=chuva, postos=postos, onda=onda, regua=regua, calibrar=calibrar, conferir=conferir, correcao=correcao, comum=comum, exemplo=exemplo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("etapa", choices=list(ETAPAS)); ap.add_argument("--fisica", default="out/fisica30"); ap.add_argument("--out", default="out/vazao30")
    ap.add_argument("--sem-regua", action="store_true", help="cheia comum e eventos só com a chuva, como na Fase 3")
    ap.add_argument("--param", help="parametros.json de uma calibração, para testar no lugar de vazao30.PARAM")
    a = ap.parse_args(); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s"); os.makedirs(a.out, exist_ok=True)
    if a.param:
        vazao30.PARAM.update(json.load(open(a.param, encoding="utf-8"))["param"])
    with Medidor() as m:
        r = ETAPAS[a.etapa](a)
    print(json.dumps(dict(r, **m.info()), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
