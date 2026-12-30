"""Balanço de água dia a dia por trecho de rio: da chuva à vazão (m³/s).

A mesma chuva em 2 ou em 10 dias dá cheias diferentes porque cada dia muda o estado do seguinte:
1. Solo: guarda a chuva até a capacidade dele (da curva-número) e perde água por evaporação e para o lençol. Quanto mais
   cheio, maior a parte da chuva que escorre no mesmo dia.
2. Encosta: o escoamento e a água do lençol chegam ao rio com atraso, maior onde o terreno é plano.
3. Rio: a água desce de trecho em trecho, da nascente à foz, com a velocidade da onda de cheia medida entre postos.
   Quem está rio abaixo alaga com a chuva que caiu na nascente, dias depois, mesmo sem chover ali.
4. Lago: o nível soma a água que chega no dia e a que a lagoa rio abaixo ainda segura, pela régua medida.
5. Régua: no fim de cada dia, a água guardada na bacia de cada posto é corrigida pela vazão que ele mediu, e o dia seguinte
   parte dela. É por aí que entram o erro da chuva, as barragens e tudo mais que a conta não sabe.
As contas são por dia, em PASSOS partes, para a onda não se espalhar demais nos trechos curtos.
"""
import numba
import numpy as np

PASSOS = 4  # partes do dia
# Um ajuste só para a bacia toda, com a vazão e o nível medidos pela ANA de 2006 a 2017. A onda vem só da vazão medida entre
# postos do mesmo rio (vazao_30m.py onda); o solo e a encosta, da chuva até a vazão (vazao_30m.py calibrar)
PARAM = dict(solo=1.64, perda=0.0315, lencol=0.003, lencol_dias=27.4, encosta_dias=8.13, encosta_exp=0.954, onda_kmh=5.0, onda_exp=0.7,
             onda_min=3.5, evapo=0.801)
ONDA_MAX = 15.0  # km/h
INCL_MIN = 1e-5  # m/m: 1 cm por km, o menor que o relevo permite medir
# Nível do Guaíba (m) = a + b x Q^LAGO_POT + c x L, em 10 mil m³/s. Q: vazão do dia; L: vazão guardada na Lagoa dos Patos, que
# responde em uns LAGOA_DIAS. Da régua ANA 87450005 com as vazões medidas rio acima (pipeline/vazao_30m.py regua)
LAGO_NIVEL, LAGO_POT, LAGOA_DIAS = (0.520, 0.302, 1.426), 2.0, 5.0
# Correção pela régua, escolhida com 2006 a 2017 (pipeline/vazao_30m.py correcao): parte da diferença que entra num dia, maior
# correção num dia (vezes) e em quantos dias some a diferença entre o nível medido e o calculado no lago
REGUA_GANHO, REGUA_LIMITE, REGUA_LAGO_DIAS = 0.8, 5.0, 30.0


def capacidade_solo(cn):
    """Água (mm) que o solo ainda guarda na condição média (SCS)."""
    return 25400.0 / np.clip(cn, 1, 100) - 254.0


def evapo_climatica(dia_do_ano):
    """Evapotranspiração de referência (mm/dia) média no Rio Grande do Sul: cerca de 5 em janeiro e 1,4 em julho."""
    return 3.2 + 1.8 * np.cos(2 * np.pi * (np.asarray(dia_do_ano) - 10) / 365.25)


def local(prox, area_km2, valor_montante):
    """Valor médio só da bacia local de cada trecho, a partir da média de toda a bacia a montante."""
    s = valor_montante * area_km2; loc = s.copy(); a = area_km2.astype(np.float64).copy()
    np.subtract.at(loc, prox[1:], s[1:]); np.subtract.at(a, prox[1:], area_km2[1:])
    return np.where(a > 1e-6, loc / np.maximum(a, 1e-6), valor_montante)


def inclinacao(t, km_min=20.0):
    """Inclinação (m/m) de cada trecho, medida em pelo menos km_min rio abaixo: em 5 km de planície o relevo é ruído."""
    if "incl" in t:  # já medida: tabela com córregos (physics_30m.py)
        return t["incl"]
    prox, km, cota = t["prox"], np.asarray(t["km"], np.float64), np.asarray(t["cota"], np.float64)
    fim = np.arange(len(prox)); dist = np.zeros(len(prox))
    for _ in range(12):
        anda = (dist < km_min) & (prox[fim] > 0)
        dist = np.where(anda, dist + (km[fim] + km[prox[fim]]) / 2, dist); fim = np.where(anda, prox[fim], fim)
    inc = np.maximum(cota - cota[fim], 0) / np.maximum(dist, 1.0) / 1000.0
    o = np.argsort(t["area_km2"], kind="stable"); o = o[(prox[o] > 0) & (prox[prox[o]] == 0)]
    inc[prox[o]] = inc[o]  # o último trecho não tem rio abaixo: vale a inclinação do maior afluente dele
    return inc


def atraso_da_encosta(t, param=None):
    """Dias entre a chuva escorrer e chegar ao rio: encosta_dias onde o rio cai 1 m por km, mais no plano e menos na serra."""
    p = {**PARAM, **(param or {})}
    return np.clip(p["encosta_dias"] * (np.maximum(inclinacao(t), INCL_MIN) / 1e-3) ** -p["encosta_exp"], 0.02, 30.0)


def velocidade(t, param=None):
    """Velocidade da onda de cheia (km/h) por trecho: onda_kmh num rio que cai 1 m por km e nunca menos que
    onda_min: perto da foz o leito é plano, mas a própria cheia inclina a superfície e empurra a água."""
    p = {**PARAM, **(param or {})}
    return np.clip(p["onda_kmh"] * (np.maximum(inclinacao(t), INCL_MIN) / 1e-3) ** p["onda_exp"], p["onda_min"], ONDA_MAX)


def velocidade_na_varzea(t):
    """Velocidade relativa da água fora da calha: 1 num rio que cai 1 m por km, e muda com a raiz da inclinação (Manning). A
    inclinação é medida ao longo do rio: curvas alongam o caminho e a diminuem. Onde a água anda devagar, ela se acumula."""
    return np.sqrt(np.maximum(inclinacao(t), INCL_MIN) / 1e-3)


def tempo_no_trecho(t, param=None):
    """Tempo (dias) que a água leva em cada trecho. No lago, é o volume que ele ganha por m³/s a mais de vazão."""
    k = np.asarray(t["km"], np.float64) / (24.0 * velocidade(t, param)); lago = t.get("lago_km2")
    return k if lago is None else np.where(lago > 0, lago * 1e6 * LAGO_NIVEL[1] * 1e-4 / 86400.0, k)


def estado_inicial(n, cap):
    """Solo pela metade, rios e lençol vazios. Um ano de chuva antes do período apaga o efeito desta escolha."""
    return np.stack([0.5 * np.asarray(cap, np.float64), *np.zeros((4, n))])


@numba.njit(cache=True, nogil=True)
def _dias(chuva, evapo, prox, area, cap, k_rio, perda, lencol, k_lencol, k_enc, est, passos, guarda, lago, regua, pot, lagoa_dias):
    """chuva e evapo: (dias, trechos) em mm; est: (5, trechos), solo, encosta e lençol em mm, rio em m³ e lagoa em m³/s,
    atualizado no lugar. Devolve a vazão média do dia (m³/s) nos trechos de guarda; nos lagos, o nível (m)."""
    nd, n = chuva.shape; dt = 1.0 / passos; pos = np.full(n, -1, np.int64)
    for i in range(guarda.size):
        pos[guarda[i]] = i
    out = np.zeros((nd, guarda.size), np.float32); entra = np.zeros(n); dia = np.zeros(n)
    for d in range(nd):
        dia[:] = 0.0
        for s in range(passos):
            entra[:] = 0.0
            for k in range(n - 1, 0, -1):  # da nascente para a foz: prox[k] < k
                if s == 0:  # o balanço do solo é diário
                    livre = max(cap[k] - est[0, k], 0.0); p = chuva[d, k]; ini = perda * livre; q = 0.0
                    if p > ini:
                        q = (p - ini) ** 2 / (p - ini + livre)
                    w = est[0, k] + p - q
                    w -= min(evapo[d, k] * min(1.0, 2.0 * est[0, k] / cap[k]), w)
                    if w > cap[k]:
                        q += w - cap[k]; w = cap[k]
                    g = lencol * w
                    est[0, k] = w - g; est[2, k] += g; est[1, k] += q
                a = est[1, k] * dt / (k_enc[k] + dt); b = est[2, k] * dt / (k_lencol + dt)
                est[1, k] -= a; est[2, k] -= b
                v = est[3, k] + entra[k] + (a + b) * area[k] * 1e3
                sai = v * dt / (k_rio[k] + dt)
                est[3, k] = v - sai; entra[prox[k]] += sai
                dia[k] += sai / 86400.0
        for k in range(1, n):
            if lago[k]:
                est[4, k] += (dia[k] - est[4, k]) / (1.0 + lagoa_dias)
            if pos[k] >= 0:
                out[d, pos[k]] = regua[0] + regua[1] * (dia[k] / 1e4) ** pot + regua[2] * est[4, k] / 1e4 if lago[k] else dia[k]
    return out


def vazao(t, chuva_mm, evapo_mm, param=None, estado=None, guarda=None):
    """Vazão média de cada dia (m³/s) em cada trecho (nos lagos, o nível em m), e o estado no fim, para continuar no dia seguinte.
    t: tabela de trechos do physics_30m.py; chuva_mm: (dias, trechos), a da bacia local; evapo_mm: número, (dias,) ou
    (dias, trechos); guarda: só estes trechos na saída."""
    roda, est = pronto(t, param, estado)
    return roda(chuva_mm, evapo_mm, est, guarda), est


def pronto(t, param=None, estado=None):
    """Tudo que não muda de um dia para o outro. Devolve a função que roda os dias, mudando o estado no lugar, e o estado."""
    p = {**PARAM, **(param or {})}; n = len(t["prox"])
    cap = np.maximum(p["solo"] * capacidade_solo(local(t["prox"], t["area_km2"], t["cn"])), 1.0)
    est = estado_inicial(n, cap) if estado is None else np.array(estado, np.float64)
    prox, area, rio, enc = t["prox"].astype(np.int64), t["local_km2"].astype(np.float64), tempo_no_trecho(t, p), atraso_da_encosta(t, p)
    lago = np.asarray(t.get("lago_km2", np.zeros(n))) > 0; todos = np.arange(n)

    def roda(chuva_mm, evapo_mm, est, guarda=None):
        e = np.asarray(evapo_mm, np.float32) * np.float32(p["evapo"])
        e = np.broadcast_to(e[:, None] if e.ndim == 1 else e, chuva_mm.shape)
        return _dias(np.ascontiguousarray(chuva_mm, np.float32), np.ascontiguousarray(e), prox, area, cap, rio, p["perda"], p["lencol"], p["lencol_dias"],
                     enc, est, PASSOS, todos if guarda is None else np.asarray(guarda, np.int64), lago, LAGO_NIVEL, LAGO_POT, LAGOA_DIAS)
    return roda, est


def grupos(prox, postos):
    """Para cada trecho, a posição em postos do primeiro posto rio abaixo (ele incluído); len(postos) se não houver."""
    g = np.full(len(prox), len(postos)); onde = {int(k): i for i, k in enumerate(postos)}
    for k in range(1, len(prox)):
        g[k] = onde.get(k, g[prox[k]] if prox[k] > 0 else len(postos))
    return g


def corrige(est, grupo, medida, calculada):
    """Ajusta, no lugar, a água da encosta, do lençol e do rio na bacia de cada posto pela razão entre a vazão medida e a
    calculada. Posto sem medida (NaN ou zero) não corrige nada."""
    ok = np.isfinite(medida) & (np.nan_to_num(medida) > 0)
    r = np.where(ok, np.nan_to_num(medida) / np.maximum(calculada, 1e-3), 1.0)
    est[1:4] *= np.append(np.clip(r, 1 / REGUA_LIMITE, REGUA_LIMITE) ** REGUA_GANHO, 1.0)[grupo]


def vazao_com_regua(t, chuva_mm, evapo_mm, postos, medida, lago=None, nivel=None, param=None, estado=None, desvio=0.0, guarda=None, roda=None):
    """O mesmo que vazao, corrigindo a conta no fim de cada dia medido. postos: trecho de cada posto; medida: (dias, postos) em
    m³/s, já na área do trecho; lago e nivel: trecho do lago e nível medido (dias,) em m. Dia sem medida é NaN, e a previsão
    são os dias depois da última medida. A saída de cada dia só usa medidas de dias anteriores. roda: a função de pronto(), para
    quem chama muitas vezes. Devolve (vazão, estado, desvio)."""
    roda, est = (roda, np.array(estado, np.float64)) if roda else pronto(t, param, estado); grupo = grupos(t["prox"], postos); cai = np.exp(-1.0 / REGUA_LAGO_DIAS); nd, n = chuva_mm.shape
    vai = np.arange(n) if guarda is None else np.asarray(guarda, np.int64); e = np.broadcast_to(np.asarray(evapo_mm, np.float32), nd) if np.ndim(evapo_mm) < 2 else evapo_mm
    out = np.zeros((nd, len(vai)), np.float32)
    for d in range(nd):
        q = roda(chuva_mm[d:d + 1], e[d:d + 1], est)[0]; desvio *= cai
        if lago is not None:
            livre = float(q[lago]); q[lago] = livre + desvio
            if nivel is not None and np.isfinite(nivel[d]):
                desvio = float(nivel[d]) - livre
        out[d] = q[vai]; corrige(est, grupo, medida[d], q[postos])
    return out, est, desvio


def nivel_do_lago(q, lagoa=None):
    """Nível do lago (m, na referência da régua, a mesma do relevo) para a vazão do dia e a que a lagoa guarda (sem ela, a
    de uma cheia que dura muito)."""
    q = np.asarray(q, np.float64); a, b, c = LAGO_NIVEL
    return a + b * (q / 1e4) ** LAGO_POT + c * (q if lagoa is None else np.asarray(lagoa, np.float64)) / 1e4
