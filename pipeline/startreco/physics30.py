"""Camada física a 30 m: trechos de rio, barreira, curva cota × volume e nível da água.

As mesmas ideias do physics.py (caminho de menor barreira, volume limitado pela chuva a montante, lâmina mínima),
com estas diferenças:
1. Trecho é um pedaço de rio entre confluências, de até MAX_KM, e não um bloco quadrado da grade.
2. A água vem da vazão de cada dia (vazao30.py), que depende da chuva de cada dia, do solo e do que ainda desce o rio.
3. Até a cheia comum (a que o rio tem em metade dos anos) a água fica na calha. O que passa dela enche a várzea: cada km
   guarda a vazão que sobra dividida pela velocidade da água, que é menor onde o rio é plano ou tem muitas curvas: ali a
   água se acumula e sobe mais. Assim o nível também não depende de onde o rio foi cortado.
4. A várzea que um trecho represa nos afluentes conta no volume dele, e a curva cota × volume é suavizada ao longo do
   rio: a largura da várzea muda aos saltos entre trechos vizinhos, o nível da água não.
5. Um lago é um trecho só, com um nível só, que vem da régua: na água plana o fluxo D8 vira vários rios paralelos.
6. Remanso: a água de um trecho não fica abaixo da superfície do trecho seguinte. É o que enche a foz dos afluentes
   quando o rio principal ou o lago sobe.
7. Calha (opcional, por região): num rio encaixado, a cheia comum já corre metros acima do nível que o relevo mostra. A várzea
   então começa a encher dessa altura, e não do rio.
8. Córregos (opcional, por região): quem tem menos bacia que um rio entra numa camada à parte, com barreira, trechos e água só dele.
   O mapa dos rios não muda. Um córrego enche em uma ou duas horas, com chuva que a conta por dia não vê bem: ele diz onde pode
   alagar, e por isso para no laranja.
"""
import numba
import numpy as np
from . import vazao30

HMAX = 20.0       # m, altura máxima considerada acima do rio
HMAX_CORREGO = 5.0  # m, o mesmo para os córregos: em 30 anos de chuva no Chopim, a água deles não passou de 3,8 m
MIN_DEPTH = 0.30  # m, lâmina mínima
PASSO_M = 0.1     # m, degrau da barreira e da curva cota × volume
MAX_KM = 5.0      # comprimento máximo de um trecho
SEM_B = np.uint16(65535)  # a água não chega nem com HMAX
SUAVE = 4         # passadas da média de três trechos na curva cota × volume (desvio de uns 5 km)
LAGO_PX = 33      # ~1 km: água permanente mais larga que isto é lago
CALHA_RAMPA = 0.1  # a água chega ao alto da calha entre a cheia comum e uma vazão 10% maior: sem isto o mapa piscaria na cheia comum
LAGO_MARGEM = 1.0  # m acima da cheia comum em que o lago passa a alagar tudo que fica abaixo do nível dele
AMARELO, LARANJA, VERMELHO = 1, 2, 3  # faixas do mapa: chance baixa (fique de olho), chance alta, alagamento previsto
FAIXAS = {AMARELO: (500.0, 5.0), LARANJA: (200.0, 1.5), VERMELHO: (60.0, 0.0)}  # até quantos metros da previsão e acima da água dela
TETO_CORREGO = LARANJA  # a cor mais forte que a água de um córrego dá
SEM_PERTO, SEM_CHAO_CM = 32767, 1 << 30
ILHA_PX = 100     # ~8 ha: pedaço seco deste tamanho, todo cercado por alagamento, conta como alagado


@numba.njit(cache=True)
def _trechos(ds, seq, rio, passo_km, max_km):
    """Número do trecho de cada pixel de rio (1..n; 0 fora) e, por trecho, o seguinte e o comprimento (km).
    ds: pixel seguinte de cada pixel; seq: da foz para a nascente. Um trecho novo começa em cada confluência e a
    cada max_km."""
    n = ds.size
    afl = np.zeros(n, np.uint8)
    for i in seq:
        if rio[i] and ds[i] != i and rio[ds[i]]:
            afl[ds[i]] += 1
    lab = np.zeros(n, np.int32); dist = np.zeros(n, np.float32)
    cap = 1024; prox = np.zeros(cap, np.int32); km = np.zeros(cap, np.float32); k = 0
    for i in seq:
        if not rio[i]:
            continue
        j = ds[i]; raiz = j == i or not rio[j]
        if raiz or afl[j] > 1 or dist[j] + passo_km[i] > max_km:
            k += 1
            if k >= cap:
                prox = np.concatenate((prox, np.zeros(cap, np.int32))); km = np.concatenate((km, np.zeros(cap, np.float32)))
                cap *= 2
            prox[k] = 0 if raiz else lab[j]
            lab[i] = k; dist[i] = passo_km[i]
        else:
            lab[i] = lab[j]; dist[i] = dist[j] + passo_km[i]
        km[lab[i]] = max(km[lab[i]], dist[i])
    return lab, prox[:k + 1], km[:k + 1]


@numba.njit(cache=True)
def _bacias(ds, seq, lab):
    """Trecho em que cada pixel deságua (o primeiro rio no caminho da água); 0 se sair sem encontrar rio."""
    out = np.zeros(ds.size, np.int32)
    for i in seq:
        out[i] = lab[i] if lab[i] > 0 else (0 if ds[i] == i else out[ds[i]])
    return out


@numba.njit(cache=True)
def barreira(hand, lab, hmax_cm):
    """Menor altura (cm acima do rio) que a água precisa atingir para chegar a cada pixel, e o trecho de onde ela vem.

    Busca a partir dos rios, sempre pelo pixel de menor barreira. A primeira visita já é a melhor, então cada pixel entra
    uma vez só na fila (balde de 1 cm, com ordem de chegada nos empates)."""
    H, W = hand.shape
    B = np.full((H, W), np.uint16(65535)); R = np.zeros((H, W), np.int32)
    ini = np.full(hmax_cm + 1, -1, np.int32); fim = np.full(hmax_cm + 1, -1, np.int32); prox = np.full(H * W, -1, np.int32)
    di = np.array([0, 1, 0, -1, 1, 1, -1, -1]); dj = np.array([1, 0, -1, 0, 1, -1, -1, 1])
    for i in range(H):
        for j in range(W):
            if lab[i, j] > 0:
                B[i, j] = 0; R[i, j] = lab[i, j]; x = i * W + j
                if ini[0] < 0:
                    ini[0] = x
                else:
                    prox[fim[0]] = x
                fim[0] = x
    k = 0
    while k <= hmax_cm:
        x = ini[k]
        if x < 0:
            k += 1
            continue
        ini[k] = prox[x]
        i = x // W; j = x - i * W
        for d in range(8):
            a = i + di[d]; b = j + dj[d]
            if a < 0 or b < 0 or a >= H or b >= W or R[a, b] != 0:
                continue
            h = hand[a, b]
            if not h * 100 <= hmax_cm:  # alto demais ou sem dado
                continue
            q = max(k, int(np.rint(h * 100)))
            B[a, b] = q; R[a, b] = R[i, j]; y = a * W + b
            if ini[q] < 0:
                ini[q] = y
            else:
                prox[fim[q]] = y
            fim[q] = y
    return B, R


@numba.njit(cache=True)
def _area_por_cota(B, R, area_row, n, nb, passo_cm):
    """Área (m²) de cada trecho por degrau de barreira."""
    t = np.zeros((n, nb))
    for i in range(B.shape[0]):
        for j in range(B.shape[1]):
            if R[i, j] > 0:
                k = (B[i, j] + passo_cm - 1) // passo_cm  # arredonda para cima: o pixel enche no degrau seguinte
                if k < nb:
                    t[R[i, j], k] += area_row[i] * 1e6
    return t


def acha_lagos(lab, agua, n, bacia=None):
    """Lago de cada trecho (0 = nenhum): o corpo d'água largo que contém mais da metade dos pixels de rio dele.
    bacia: o limite dela separa corpos ligados com níveis diferentes (o Guaíba e a Lagoa dos Patos, em Itapuã)."""
    from scipy import ndimage as ndi
    corpo = np.zeros(lab.shape, np.int32); m = 0
    for parte in ([agua] if bacia is None else [agua & bacia, agua & ~bacia]):
        miolo = ndi.minimum_filter(parte.astype(np.uint8), LAGO_PX)
        c, k = ndi.label(ndi.maximum_filter(miolo, LAGO_PX))
        corpo[c > 0] = c[c > 0] + m; m += k
    i = np.flatnonzero(lab); r, c = lab.ravel()[i], corpo.ravel()[i]
    px = np.bincount(r, minlength=n); dentro = np.bincount(r, c > 0, n)
    qual = np.zeros(n, np.int32); qual[r[c > 0]] = c[c > 0]
    return np.where(dentro > 0.5 * np.maximum(px, 1), qual, 0)


def une_lagos(prox, km, area_km2, lago):
    """Junta os trechos de cada lago no de saída. Devolve (novo número de cada trecho, prox, km). Entram também os trechos
    entre dois do lago, no caminho da água. O comprimento é o do caminho principal; os rios paralelos não contam."""
    n = len(prox); alvo = np.arange(n); km = km.astype(np.float64).copy()
    for g in np.unique(lago[lago > 0]):
        s = np.flatnonzero(lago == g); saida = int(s[np.argmax(area_km2[s])])
        dentro = np.zeros(n, bool)
        for k in s:  # desce de cada trecho do lago até a saída; quem não chega nela fica como estava
            caminho = []
            while k > saida and not dentro[k]:
                caminho.append(k); k = prox[k]
            if k == saida or dentro[k]:
                dentro[caminho] = True
        dentro[saida] = True; s = np.flatnonzero(dentro)
        total, k = 0.0, saida
        while True:
            total += km[k]
            cand = s[prox[s] == k]
            if not len(cand):
                break
            k = cand[np.argmax(area_km2[cand])]
        alvo[s] = saida; km[s] = 0.0; km[saida] = total
    fica = alvo == np.arange(n)
    novo = np.cumsum(fica) - 1  # a ordem fica: o seguinte continua com número menor
    return novo[alvo].astype(np.int32), novo[alvo[prox[fica]]].astype(np.int32), km[fica]


def principal(prox, area_km2):
    """Afluente principal de cada trecho (o de maior área a montante); 0 se for nascente."""
    out = np.zeros(len(prox), np.int32); o = np.argsort(area_km2, kind="stable"); o = o[prox[o] > 0]
    out[prox[o]] = o  # com índice repetido vale o último, o maior
    return out


@numba.njit(cache=True)
def represada(curva, prox, princ, cota, passo):
    """Soma à curva de cada trecho o volume que a água dele, plana, represa nos afluentes que chegam ali."""
    n, nb = curva.shape
    poca = curva.copy(); ext = curva.copy()
    for k in range(n - 1, 0, -1):
        j = prox[k]
        if j == 0:
            continue
        d = max(int(np.ceil((cota[k] - cota[j]) / passo)), 0)
        for h in range(d, nb):
            poca[j, h] += poca[k, h - d]
            if princ[j] != k:  # o próprio rio, para montante, guarda a parte dele
                ext[j, h] += poca[k, h - d]
    return ext


def suaviza(curva, km, prox, princ, vezes=SUAVE):
    """Curva cota × volume por km de rio, com média entre trechos vizinhos do mesmo rio."""
    n = len(prox); seg = np.where((prox > 0) & (princ[prox] == np.arange(n)), prox, 0)
    c = curva.copy(); l = np.asarray(km, np.float64).copy(); c[0] = 0; l[0] = 0
    for _ in range(vezes):
        c = (c + c[seg] + c[princ]) / 3; l = (l + l[seg] + l[princ]) / 3
        c[0] = 0; l[0] = 0
    return c / np.maximum(l, 1e-9)[:, None]


def curva_volume(B, R, area_row, n):
    """Volume (m³) guardado em cada trecho quando a água chega a cada degrau de PASSO_M: (n trechos, HMAX / PASSO_M + 1)."""
    nb = int(round(HMAX / PASSO_M)) + 1
    molhada = np.cumsum(_area_por_cota(B, R, area_row, n, nb, int(round(PASSO_M * 100))), 1)
    v = np.zeros((n, nb))
    v[:, 1:] = np.cumsum(molhada[:, :-1], 1) * PASSO_M
    return v


def nivel_do_volume(curva, V):
    """Altura da água (m acima do rio) em que cada trecho guarda o volume V (m³), com HMAX como teto."""
    n, nb = curva.shape
    k = np.clip((curva < V[:, None]).sum(1), 1, nb - 1)
    i = np.arange(n); a, b = curva[i, k - 1], curva[i, k]
    f = np.where(b > a, (V - a) / np.maximum(b - a, 1e-9), 0.0)
    return (np.where(V > 0, k - 1 + np.clip(f, 0, 1), 0.0) * PASSO_M).astype(np.float32)


@numba.njit(cache=True)
def soma_a_montante(prox, v):
    """Soma de v no trecho e em todos os que deságuam nele. prox[k] < k: o trecho seguinte vem antes."""
    s = v.astype(np.float64).copy()
    for k in range(len(s) - 1, 0, -1):
        if prox[k] > 0:
            s[prox[k]] += s[k]
    return s


@numba.njit(cache=True)
def remanso(nivel, cota, prox):
    """A superfície da água de um trecho não fica abaixo da do trecho seguinte. cota: m, leito de cada trecho."""
    h = nivel.copy()
    for k in range(1, len(h)):
        j = prox[k]
        if j > 0:
            h[k] = max(h[k], h[j] + cota[j] - cota[k])
    return h


def altura_da_calha(calha, q_comum):
    """Quanto (m) a cheia comum corre acima do rio do relevo. calha: (a, b, teto), em a x q_comum^b, até o teto."""
    a, b, teto = (float(x) for x in calha)
    return np.minimum(a * np.maximum(q_comum, 0) ** b, teto)


def volume_ate(curva, h):
    """Volume (m³) que cada trecho guarda com a água na altura h (m): o contrário de nivel_do_volume."""
    x = np.clip(np.asarray(h, np.float64) / PASSO_M, 0, curva.shape[1] - 1); k = np.minimum(x.astype(int), curva.shape[1] - 2); i = np.arange(len(curva))
    return curva[i, k] + (curva[i, k + 1] - curva[i, k]) * (x - k)


def pico_do_dia(area_km2):
    """Quantas vezes o pico da cheia passa da média do dia (Fuller, 1914): 3,7 num córrego de 1 km² e 2,3 num de 10."""
    return 1 + 2.66 * np.maximum(area_km2, 0.1) ** -0.3


def inclinacao_dos_corregos(prox, km, alto, baixo, km_min=2.0):
    """Inclinação (m/m) de cada trecho de córrego, do ponto mais alto dele até km_min abaixo ou até o rio. alto e baixo: m, leito nas pontas."""
    fim = np.arange(len(prox)); dist = np.asarray(km, np.float64).copy()
    for _ in range(12):
        anda = (dist < km_min) & (prox[fim] > 0)
        fim = np.where(anda, prox[fim], fim); dist = np.where(anda, dist + km[fim], dist)
    return np.maximum(alto - baixo[fim], 0) / np.maximum(dist, 0.1) / 1000.0


def niveis(t, q, q_comum, fator, com_remanso=True):
    """Altura da água por trecho. t: tabela do physics_30m.py; q e q_comum: vazão do dia e da cheia comum (m³/s;
    nos lagos, o nível em m), do vazao30.vazao; fator: quanto a água da várzea anda mais devagar que 1 m/s num rio que cai 1 m por km (calibrado no validate_30m.py)."""
    q, q_comum = np.nan_to_num(np.asarray(q, np.float64)), np.nan_to_num(np.asarray(q_comum, np.float64))
    if "pico" in t:  # nos córregos a cheia dura horas: vale o pico, e não a média do dia
        q, q_comum = q * t["pico"], q_comum * t["pico"]
    V = 1000.0 * fator * np.maximum(q - q_comum, 0) / vazao30.velocidade_na_varzea(t)
    if "calha" in t:
        V = np.where(V > 0, V + volume_ate(t["curva"], altura_da_calha(t["calha"], q_comum) * np.clip((q / np.maximum(q_comum, 1e-9) - 1) / CALHA_RAMPA, 0, 1)), 0.0)
    h = nivel_do_volume(t["curva"], V)
    lago = t.get("lago_km2")
    if lago is not None and (lago > 0).any():
        h = np.where(lago > 0, q * np.clip((q - q_comum) / LAGO_MARGEM, 0, 1), h).astype(np.float32)
    if com_remanso:
        h = remanso(h, t["cota"].astype(np.float32), t["prox"])
    return np.minimum(h, HMAX)


@numba.njit(cache=True, parallel=True)
def profundidade(B, R, nivel):
    """Lâmina de água (m) por pixel."""
    out = np.zeros(B.shape, np.float32)
    for i in numba.prange(B.shape[0]):
        for j in range(B.shape[1]):
            if R[i, j] > 0:
                out[i, j] = max(nivel[R[i, j]] - B[i, j] / np.float32(100), np.float32(0))
    return out


@numba.njit(cache=True, parallel=True)
def _pinta(prevista, chao, lamina, alto, largo, dist, sobe):
    """Faixas pela distância e pela altura até o pixel previsto mais perto. Tudo inteiro, em cm: o web/src/motor/fisica.js faz a
    mesma conta e tem de dar o mesmo resultado. No empate vale o da coluna mais próxima; depois, o da esquerda e o de cima."""
    H, W = prevista.shape; out = np.zeros((H, W), np.uint8); raio = dist.max(); ry, rx = raio // alto, raio // largo
    perto = np.full((H, W), SEM_PERTO, np.int16)  # linhas até o pixel previsto mais perto na mesma coluna
    for j in numba.prange(W):
        u = -1
        for i in range(H):
            if prevista[i, j]:
                u = i
            if u >= 0 and i - u <= ry:
                perto[i, j] = u - i
        u = -1
        for i in range(H - 1, -1, -1):
            if prevista[i, j]:
                u = i
            if u >= 0 and u - i <= ry and u - i < abs(perto[i, j]):
                perto[i, j] = u - i
    for i in numba.prange(H):
        for j in range(W):
            if chao[i, j] == SEM_CHAO_CM:
                continue
            melhor = raio * raio + 1; a = b = -1
            for k in range(rx + 1):
                if (k * largo) ** 2 >= melhor:
                    break
                for c in (j - k, j + k):
                    if 0 <= c < W and perto[i, c] != SEM_PERTO:
                        d = (perto[i, c] * alto) ** 2 + (k * largo) ** 2
                        if d < melhor:
                            melhor, a, b = d, i + perto[i, c], c
            if a >= 0 and chao[a, b] != SEM_CHAO_CM:
                h = chao[i, j] - chao[a, b] - lamina[a, b]  # acima da água do pixel previsto mais perto
                for f in range(len(dist)):
                    if melhor <= dist[f] ** 2 and h <= sobe[f]:
                        out[i, j] = f + 1
    return out


def junta_corregos(rios, corregos):
    """O mapa final: o dos rios e, onde ele for mais fraco, o dos córregos, que não passa do TETO_CORREGO."""
    return np.maximum(rios, np.minimum(corregos, TETO_CORREGO))


def mapa(h, camadas, pode, agua, chao, passo):
    """Faixas do mapa a partir do nível h de cada trecho. camadas: (barreira, trecho) dos rios e, se houver, dos córregos; pode: onde a
    suscetibilidade deixa prever; o resto, como em faixas."""
    f = []
    for B, R in camadas:
        lam = profundidade(B, R, h); f.append(faixas((lam >= MIN_DEPTH) & pode & ~agua, agua, chao, lam, passo))
    return f[0] if len(f) == 1 else junta_corregos(*f)


def faixas(prevista, agua, chao, lamina, passo):
    """Faixas do mapa em volta da previsão: 0 nada, AMARELO, LARANJA ou VERMELHO.

    prevista: pixels em que o modelo prevê alagamento; agua: rio e lago permanentes; chao: relevo (m); lamina: m;
    passo: altura e largura do pixel em metros. O vermelho corrige o contorno: junta à previsão as ilhas secas pequenas e
    o chão colado nela que está na altura da água ou abaixo. O laranja e o amarelo são só alerta."""
    from scipy import ndimage as ndi
    if not prevista.any():
        return np.zeros(prevista.shape, np.uint8)
    cm = lambda v: np.rint(np.asarray(v, np.float64) * 100).astype(np.int64); regra = cm([FAIXAS[k] for k in (AMARELO, LARANJA, VERMELHO)])
    z = np.where(np.isfinite(chao), np.rint(np.nan_to_num(chao) * 100), SEM_CHAO_CM).astype(np.int32)
    out = _pinta(prevista, z, np.rint(lamina * 100).astype(np.int32), *(int(x) for x in cm(passo)), regra[:, 0], regra[:, 1])
    seco, n = ndi.label(~(prevista | agua)); ilha = np.bincount(seco.ravel(), minlength=n + 1) <= ILHA_PX; ilha[0] = False
    ilha[np.concatenate((seco[0], seco[-1], seco[:, 0], seco[:, -1]))] = False  # na beira do quadro não dá para saber se é ilha
    out[ilha[seco]] = VERMELHO; out[agua] = 0; out[prevista] = VERMELHO
    return out
