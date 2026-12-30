"""Física a 30 m em redes pequenas, com resultado conhecido de cabeça."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

pytest.importorskip("pyflwdir")
import physics_30m
from startreco import physics30 as p3, vazao30
from startreco.grid import Grid

G = Grid(west=-51.0, north=-30.0, res=1 / 3600, width=60, height=41)


def _vale(dique=None):
    """Rio reto no meio (linha 20) descendo para leste; o terreno sobe 1 m a cada 5 linhas de distância."""
    lin = np.abs(np.arange(G.height) - 20)[:, None]
    dem = (10 + lin / 5 - 0.001 * np.arange(G.width)[None, :]).astype(np.float32)
    if dique is not None:
        dem[14, :] += dique
    d8 = np.where(np.arange(G.height)[:, None] < 20, 4, 64) * np.ones(G.width, int)  # para o rio
    d8[20] = 1; d8[20, -1] = 0
    rio = np.zeros(dem.shape, bool); rio[20] = True
    return dem, d8.astype(np.uint8), rio


def test_trechos_confluencia_e_comprimento():
    # 0 <- 1 <- 2 <- 3 e 1 <- 4 <- 5: confluência em 1
    ds = np.array([0, 0, 1, 2, 1, 4]); seq = np.arange(6); rio = np.ones(6, bool)
    lab, prox, km = p3._trechos(ds, seq, rio, np.full(6, 1.0, np.float32), 5.0)
    assert lab[0] == lab[1] and len({lab[1], lab[2], lab[4]}) == 3 and lab[2] == lab[3] and lab[4] == lab[5]
    assert prox[lab[2]] == lab[1] and prox[lab[4]] == lab[1] and prox[lab[0]] == 0
    assert km[lab[1]] == 2 and km[lab[2]] == 2
    lab, prox, km = p3._trechos(np.maximum(np.arange(12) - 1, 0), np.arange(12), np.ones(12, bool), np.ones(12, np.float32), 5.0)
    assert km[1:].max() <= 5 and len(prox) - 1 == 3 and all(prox[k] < k for k in range(1, len(prox)))


def test_barreira_respeita_dique():
    dem, d8, rio = _vale(dique=3.0)
    B, R, t = physics_30m.calcula(dem, d8, rio, G, np.full(dem.shape, 75, np.float32))
    assert (B[20] == 0).all() and B[25, 30] == pytest.approx(100, abs=3)  # sem dique: 1 m acima do rio
    assert B[13, 30] >= 400 and B[10, 30] >= 400  # atrás do dique (chão a 1,4 e 2 m) só passando por cima dele
    assert (R > 0).all()


def test_barreira_nao_passa_de_hmax_nem_do_mar():
    hand = np.array([[0, 5, 25, 1, np.nan, 1]], np.float32); lab = np.array([[1, 0, 0, 0, 0, 0]], np.int32)
    B, R = p3.barreira(hand, lab, 2000)
    assert list(B[0, :2]) == [0, 500] and (B[0, 2:] == p3.SEM_B).all() and list(R[0]) == [1, 1, 0, 0, 0, 0]


def test_nivel_enche_a_curva():
    curva = np.array([np.zeros(201), np.arange(201) * 0.1 * 1000.0])  # 1.000 m² de fundo plano
    V = np.array([0.0, 2500.0])
    h = p3.nivel_do_volume(curva, V)
    assert h[0] == 0 and h[1] == pytest.approx(2.5, abs=1e-4)
    assert p3.nivel_do_volume(curva, np.array([0.0, 1e9]))[1] == pytest.approx(p3.HMAX)


def test_volume_conservado_no_vale():
    """O volume da curva no nível calculado é o volume que passou da calha."""
    dem, d8, rio = _vale()
    B, R, t = physics_30m.calcula(dem, d8, rio, G, np.full(dem.shape, 75, np.float32))
    n = len(t["prox"]); q = np.full(n, 30.0); h = p3.niveis(t, q, np.full(n, 10.0), 2.0, com_remanso=False)
    d = p3.profundidade(B, R, h); area = physics_30m.hydro30.cell_area_km2(G)[:, None] * 1e6
    k = 1; entrou = 1000 * 2.0 * 20.0 / vazao30.velocidade_na_varzea(t)[k] * t["km"][k]  # m² de seção x comprimento
    guardado = float((d * area)[R == k].sum())
    assert len(t["prox"]) == 2 and 0 < h[k] < p3.HMAX
    assert guardado == pytest.approx(entrou, rel=0.12)  # degrau de 10 cm na curva


def test_mais_vazao_mais_agua():
    dem, d8, rio = _vale()
    B, R, t = physics_30m.calcula(dem, d8, rio, G, np.full(dem.shape, 75, np.float32))
    n = len(t["prox"]); a = [float(p3.profundidade(B, R, p3.niveis(t, np.full(n, q), np.full(n, 10.0), 2.0)).sum()) for q in (5.0, 20.0, 60.0, 200.0)]
    assert a[0] == 0 and a[1] < a[2] < a[3]


def test_remanso_enche_o_afluente():
    prox = np.array([0, 0, 1, 2]); cota = np.array([0, 10, 11, 14], np.float32); nivel = np.array([0, 5, 0.5, 0.2], np.float32)
    h = p3.remanso(nivel, cota, prox)
    assert h[1] == 5 and h[2] == pytest.approx(4) and h[3] == pytest.approx(1)  # a mesma superfície: cota 15
    assert (p3.remanso(np.array([0, 0.1, 2, 3], np.float32), cota, prox)[2:] == [2, 3]).all()  # rio principal baixo não muda nada


def test_varzea_represada_conta_no_rio_principal():
    curva = np.zeros((4, 201)); curva[1:] = np.arange(201) * 0.1 * 1000
    prox = np.array([0, 0, 1, 1]); area = np.array([0, 100, 80, 20.0]); cota = np.array([0, 0, 0, 1], np.float32)
    princ = p3.principal(prox, area)
    assert princ[1] == 2 and princ[2] == 0
    e = p3.represada(curva, prox, princ, cota, 0.1)
    assert e[1, 50] == pytest.approx(5000 + 4000)  # o afluente entra 1 m mais tarde; o trecho de montante do rio não entra
    assert (e[2:] == curva[2:]).all()


def test_lago_vira_um_trecho():
    #        saída 1 <- 2 <- 3 (sai do miolo) <- 4 <- 5 rio que chega; 6 -> 2 é um riacho paralelo no lago
    prox = np.array([0, 0, 1, 2, 3, 4, 2]); km = np.array([0, 1, 5, 5, 5, 5, 4.0]); area = np.array([0, 99, 98, 90, 89, 80, 3.0])
    novo, p, k = p3.une_lagos(prox, km, area, np.array([0, 0, 7, 0, 7, 0, 7]))
    assert len(p) == 4 and novo[2] == novo[3] == novo[4] == novo[6] == 2 and novo[5] == 3
    assert list(p) == [0, 0, 1, 2] and k[2] == 15 and k[3] == 5


def test_soma_a_montante():
    assert list(p3.soma_a_montante(np.array([0, 0, 1, 2, 1]), np.array([0, 1, 2, 3, 4.0]))) == [0, 10, 5, 3, 4]


def test_suavizacao_conserva_rio_uniforme():
    prox = np.array([0, 0, 1, 2, 3]); km = np.array([0, 2, 4, 1, 3.0]); curva = km[:, None] * np.arange(6)[None, :]
    c = p3.suaviza(curva, km, prox, p3.principal(prox, np.array([0, 5, 4, 3, 2.0])))
    assert np.allclose(c[1:], np.arange(6))  # várzea igual em todo o rio: a curva por km não muda


def test_chao_tira_os_predios():
    """Quarteirão de prédios de 10 m num terreno plano a 3 m; o relevo do satélite mostra 75% da altura deles, borrada."""
    from scipy import ndimage as ndi
    h = np.zeros((40, 40), np.float32); h[10:30, 10:30] = 10
    visto = 3 + physics_30m.PREDIO * ndi.gaussian_filter(h, physics_30m.PREDIO_SIGMA)
    assert np.allclose(physics_30m.chao(visto, h), 3, atol=1e-4)
    assert np.allclose(physics_30m.chao(visto, np.zeros_like(h)), visto)  # sem construção mapeada, nada muda


def test_lago_guarda_a_area_de_agua():
    dem = np.full((80, 200), 5.0, np.float32); dem[15:65, 20:190] = 1.0; g = Grid(west=-51.0, north=-30.0, res=1 / 3600, width=200, height=80)
    d8 = np.where(np.arange(80)[:, None] < 40, 4, 64) * np.ones(200, int); d8[40] = 1; d8[40, -1] = 0; rio = np.zeros(dem.shape, bool); rio[40] = True
    agua = dem == 1.0; dem[40] -= 0.001 * np.arange(200)
    _, _, t = physics_30m.calcula(dem, d8.astype(np.uint8), rio, g, np.full(dem.shape, 75, np.float32), agua, np.ones(dem.shape, bool))
    km2 = float(agua.sum() * physics_30m.hydro30.cell_area_km2(g).mean())
    assert t["lago_km2"].sum() == pytest.approx(km2, rel=0.02) and t["lago_km2"][0] == 0


def _praia(sobe_por_px, n=81):
    """Alagamento de 2 m de lâmina nas 20 primeiras colunas, chão a 10 m; depois o terreno sobe a cada coluna (30 m)."""
    chao = np.full((n, n), 10.0); chao[:, 20:] = 12 + sobe_por_px * np.arange(1, n - 19)
    prev = np.zeros((n, n), bool); prev[:, :20] = True
    return prev, np.zeros((n, n), bool), chao, np.where(prev, 2.0, 0.0)


def test_faixas_param_na_distancia_e_na_altura():
    f = p3.faixas(*_praia(0.0), (30.0, 30.0))[40]  # plano, na altura da água: manda a distância
    assert (f[:22] == p3.VERMELHO).all() and (f[22:26] == p3.LARANJA).all() and (f[26:36] == p3.AMARELO).all() and (f[36:] == 0).all()
    f = p3.faixas(*_praia(1.0), (30.0, 30.0))[40]  # sobe 1 m por pixel: manda a altura
    assert (f[:20] == p3.VERMELHO).all() and f[20] == p3.LARANJA and (f[21:25] == p3.AMARELO).all() and (f[25:] == 0).all()


def test_faixas_ilha_seca_agua_e_dia_sem_cheia():
    prev = np.ones((60, 60), bool); chao = np.full(prev.shape, 10.0); agua = np.zeros_like(prev)
    prev[5:15, 5:15] = False; prev[30:41, 30:41] = False; prev[0:3, 50:53] = False; agua[50:53, 5:8] = True; prev[agua] = False
    chao[~prev] = 90.0  # tudo alto: só a regra da ilha pode pintar
    f = p3.faixas(prev, agua, chao, np.where(prev, 1.0, 0.0), (30.0, 30.0))
    assert (f[5:15, 5:15] == p3.VERMELHO).all() and (f[30:41, 30:41] == 0).all()  # 100 pixels entram, 121 não
    assert (f[0:3, 50:53] == 0).all() and (f[agua] == 0).all() and (f[prev] == p3.VERMELHO).all()
    assert not p3.faixas(np.zeros_like(prev), agua, chao, np.zeros(prev.shape), (30.0, 30.0)).any()


def test_faixas_usam_o_pixel_previsto_mais_perto():
    """Confere a busca com a distância exata do scipy, com o pixel mais estreito que alto, como em Porto Alegre."""
    from scipy import ndimage as ndi
    rng = np.random.default_rng(1); prev = ndi.gaussian_filter(rng.normal(size=(150, 170)), 6) > 0.05; chao = 10 + 40 * ndi.gaussian_filter(rng.normal(size=prev.shape), 8)
    passo = (30.92, 26.65); d, (i, j) = ndi.distance_transform_edt(~prev, sampling=np.round(passo, 2), return_indices=True); sobe = chao - chao[i, j] - 1.0; f = np.zeros(prev.shape, int)
    for k, (longe, alto) in p3.FAIXAS.items():
        f[(d <= longe) & (sobe <= alto)] = np.maximum(f[(d <= longe) & (sobe <= alto)], k)
    f[prev] = p3.VERMELHO; meu = p3.faixas(prev, np.zeros_like(prev), chao, np.where(prev, 1.0, 0.0), passo); fora = meu != f
    assert (f > 0).mean() > 0.6 and (f == p3.LARANJA).any() and fora.mean() < 0.01  # só mudam ilhas pequenas, empates e arredondamento de 1 cm


def test_calha_a_varzea_enche_do_alto_da_margem():
    dem, d8, rio = _vale(); _, _, t = physics_30m.calcula(dem, d8, rio, G, np.full(dem.shape, 75, np.float32)); n = len(t["prox"]); qc = np.full(n, 100.0); c = dict(t, calha=np.array([0.5, 0.39, 6.0]))
    alto = 0.5 * 100 ** 0.39; f = lambda x, q: float(p3.niveis(x, np.full(n, q), qc, 1.0)[1]); assert 3.0 < alto < 3.1
    assert np.allclose(p3.altura_da_calha((0.5, 0.39, 2.0), np.array([0.0, 1.0, 100.0])), [0, 0.5, 2.0])  # o teto
    assert f(c, 90.0) == 0 and f(c, 100.0) == 0 and 0 < f(c, 105.0) < alto  # até a cheia comum, nada; depois sobe rápido até a margem
    q = [110.0, 200.0, 400.0, 1000.0]; h = [f(c, x) for x in q]; assert h[0] >= alto and h == sorted(h) and all(a > f(t, x) for a, x in zip(h, q))
    k = np.arange(n); v = p3.volume_ate(t["curva"], np.full(n, 2.34)); assert np.allclose(p3.nivel_do_volume(t["curva"], v)[1:], 2.34, atol=1e-3) and (p3.volume_ate(t["curva"], np.full(n, 99.0)) == t["curva"][:, -1]).all()


def _corrego():
    """O vale do rio com um córrego na coluna 30, que desce 10 cm por linha até ele."""
    dem, d8, rio = _vale(); lin, col = np.mgrid[:G.height, :G.width]; cima = lin < 20
    dem = np.where(cima, 10 + np.abs(col - 30) / 5 + (20 - lin) * 0.1, dem).astype(np.float32); d8 = np.where(cima, np.where(col < 30, 1, np.where(col > 30, 16, 4)), d8).astype(np.uint8)
    return dem, d8, rio, np.where(cima & (col == 30), 1.0, 0.001)


def test_corregos_sao_uma_camada_a_parte():
    dem, d8, rio, acc = _corrego(); cn = np.full(dem.shape, 75, np.float32); tudo = np.ones(dem.shape, bool); B, R, t = physics_30m.calcula(dem, d8, rio, G, cn); n = len(t["prox"])
    Bc, Rc, c = physics_30m.corregos(dem, d8, acc, rio, tudo, 0.5, G, cn, n); j = physics_30m.com_corregos(t, c)
    assert set(np.unique(Rc)) == {0, n} and (Bc[:20, 30] == 0).all() and (Rc[:20, 30] == n).all() and (Rc[20:] == 0).all() and (Bc[Rc == 0] == p3.SEM_B).all()
    assert Bc[5, 35] == pytest.approx(100, abs=3) and c["prox"].tolist() == [0] and c["incl"][0] == pytest.approx(0.1 / 30.9, rel=0.1)
    assert int(j["rios"]) == n and len(j["prox"]) == n + 1 and all(np.array_equal(j[k][:n], v) for k, v in t.items()) and np.array_equal(vazao30.inclinacao(j)[:n], vazao30.inclinacao(t)) and (j["pico"][:n] == 1).all()
    mm = np.full((200, n + 1), 80.0, np.float32); q, _ = vazao30.vazao(j, mm, 2.0); s, _ = vazao30.vazao(t, mm[:, :n], 2.0)
    assert np.allclose(q[:, :n], s, rtol=1e-6) and q[-1, n] == pytest.approx((80 - 2 * vazao30.PARAM["evapo"]) / 86.4 * float(c["area_km2"][0]), rel=0.01)  # o rio não recebe a água duas vezes; o córrego leva a chuva da bacia dele
    fora = tudo.copy(); fora[:, :40] = False; assert not physics_30m.corregos(dem, d8, acc, rio, fora, 0.5, G, cn, n)[1].any()  # só na bacia


def test_corrego_usa_o_pico_do_dia():
    assert p3.pico_do_dia(1.0) == pytest.approx(3.66) and p3.pico_do_dia(10.0) == pytest.approx(2.33, abs=0.01) and p3.pico_do_dia(300.0) < 1.5
    dem, d8, rio = _vale(); B, R, t = physics_30m.calcula(dem, d8, rio, G, np.full(dem.shape, 75, np.float32)); n = len(t["prox"]); q, qc = np.full(n, 20.0), np.full(n, 10.0)
    assert np.allclose(p3.niveis(dict(t, pico=np.full(n, 3.0)), q, qc, 1.0), p3.niveis(t, 3 * q, 3 * qc, 1.0)) and not p3.niveis(dict(t, pico=np.full(n, 3.0)), qc, qc, 1.0).any()


def test_inclinacao_dos_corregos_vai_ate_o_rio():
    # 3 -> 2 -> 1 -> rio, 1 km cada; o 4 é sozinho e tem 0,5 km
    inc = p3.inclinacao_dos_corregos(np.array([0, 0, 1, 2, 0]), np.array([0, 1, 1, 1, 0.5]), np.array([0, 110.0, 130.0, 160.0, 105.0]), np.array([0, 100.0, 110.0, 130.0, 100.0]))
    assert np.allclose(inc[1:], [0.010, 0.015, 0.025, 0.010])
