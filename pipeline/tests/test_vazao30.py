"""Balanço diário de água em redes pequenas: conservação, solo, intensidade da chuva e lago."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

from startreco import physics30 as p3, vazao30 as vz


def _rede(n=6, km=5.0, area=50.0, cn=80.0, queda=2.0):
    """Rio em linha: 1 é a foz e n - 1 a nascente; cai `queda` metros por km."""
    prox = np.maximum(np.arange(n) - 1, 0); loc = np.full(n, area); loc[0] = 0
    mont = np.r_[0.0, np.cumsum(loc[:0:-1])[::-1]]; k = np.full(n, km); k[0] = 0
    return dict(prox=prox, km=k, local_km2=loc, area_km2=mont, cn=np.full(n, cn), cota=np.arange(n) * km * queda, curva=np.arange(201)[None, :] * np.full((n, 1), 1e4))


def _chuva(t, *mm, dias=60):
    c = np.zeros((dias, len(t["prox"])), np.float32); c[:len(mm)] = np.array(mm)[:, None]
    return c


def test_toda_a_agua_aparece():
    """Chuva = vazão que saiu pela foz + água que ficou no solo, na encosta, no lençol e no rio (sem evaporação)."""
    t = _rede(); c = _chuva(t, 80, 0, 40, dias=30); n = len(t["prox"])
    cap = np.maximum(vz.PARAM["solo"] * vz.capacidade_solo(t["cn"]), 1); ini = vz.estado_inicial(n, cap)
    q, est = vz.vazao(t, c, 0.0, estado=ini); mm = lambda e: (e[:3].sum(0) * t["local_km2"] * 1e3).sum() + e[3, 1:].sum()
    entrou = float((c * t["local_km2"]).sum()) * 1e3; saiu = float(q[:, 1].sum()) * 86400
    assert mm(est) - mm(ini) + saiu == pytest.approx(entrou, rel=1e-4)
    assert (q >= 0).all() and (est >= 0).all()


def test_mesma_chuva_em_menos_dias_da_mais_cheia():
    pico = lambda t: [float(vz.vazao(t, _chuva(t, *[200 / n] * n), 3.0)[0][:, 1].max()) for n in (2, 5, 10)]
    serra, plano = pico(_rede(queda=8.0)), pico(_rede(queda=1.0))
    assert serra[0] > 1.5 * serra[1] > 1.5 * serra[2]
    assert plano[0] > plano[1] > plano[2] and serra[0] / serra[1] > plano[0] / plano[1]  # no plano a água já chega espalhada


def test_solo_encharcado_escorre_mais():
    t = _rede(); seco = vz.vazao(t, _chuva(t, 60), 3.0)[0].max()
    molhado = vz.vazao(t, _chuva(t, 0, 60), 3.0, estado=vz.vazao(t, _chuva(t, *[25] * 8, dias=8), 3.0)[1] * np.array([1, 0, 0, 0, 0])[:, None])[0].max()
    assert molhado > 1.3 * seco


def test_chuva_fraca_fica_no_solo_e_evapora():
    t = _rede(); q, est = vz.vazao(t, _chuva(t, *[2] * 60), 3.0)
    assert q[:, 1].max() * 86400 / (t["area_km2"][1] * 1e3) < 0.8  # menos de 0,8 mm por dia
    assert vz.vazao(t, _chuva(t, 0), 3.0)[1][0, 1] < vz.vazao(t, _chuva(t, 0), 0.0)[1][0, 1]


def test_continuar_do_estado_da_no_mesmo():
    """O que a previsão diária vai fazer: guardar o estado de ontem e rodar só os dias novos."""
    t = _rede(); c = _chuva(t, 30, 90, 0, 50, dias=12); e = vz.evapo_climatica(np.arange(12))
    tudo, _ = vz.vazao(t, c, e); a, est = vz.vazao(t, c[:5], e[:5]); b, _ = vz.vazao(t, c[5:], e[5:], estado=est)
    assert np.allclose(np.r_[a, b], tudo, rtol=1e-5)


def test_serra_corre_mais_que_planicie():
    serra, plano = _rede(queda=8.0), _rede(queda=0.05)
    assert vz.velocidade(serra)[2] > 3 * vz.velocidade(plano)[2] and vz.velocidade(_rede(queda=0.0)).min() == vz.PARAM["onda_min"]
    def centro(t):  # dia médio da água que passa na foz, com chuva só na nascente
        c = _chuva(t, 150, dias=900); c[:, :5] = 0; q = vz.vazao(t, c, 0.0, dict(encosta_exp=0.0), np.zeros((5, 6)))[0][:, 1].astype(np.float64)
        return (q * np.arange(900)).sum() / q.sum()
    viagem = lambda t: vz.tempo_no_trecho(t)[1:].sum()  # 25 km: horas na serra, quase um dia na planície
    assert viagem(plano) > 3 * viagem(serra)
    assert centro(plano) - centro(serra) == pytest.approx(viagem(plano) - viagem(serra), abs=0.1)  # a saída é a média de cada dia


def test_onde_o_rio_e_plano_ou_curvo_a_agua_sobe_mais():
    """A mesma vazão enche mais um rio que cai pouco, e um rio com o dobro do comprimento para a mesma queda (curvas)."""
    qc, q = np.full(16, 100.0), np.full(16, 400.0); h = lambda t: p3.niveis(t, q, qc, 1.0, com_remanso=False)[8]
    assert h(_rede(16, queda=0.1)) > 1.5 * h(_rede(16, queda=2.0))
    curvo = _rede(16, km=10.0, queda=0.5); reto = _rede(16, km=5.0, queda=1.0); assert np.allclose(curvo["cota"], reto["cota"])
    assert vz.inclinacao(reto)[8] == pytest.approx(1e-3) and vz.velocidade_na_varzea(curvo)[8] == pytest.approx(vz.velocidade_na_varzea(reto)[8] / np.sqrt(2))
    assert h(curvo) > 1.3 * h(reto)
    assert vz.atraso_da_encosta(_rede(16, queda=0.1))[8] > vz.atraso_da_encosta(_rede(16, queda=8.0))[8]


def test_media_local_desfaz_a_media_a_montante():
    prox = np.array([0, 0, 1, 1]); mont = np.array([0, 100.0, 30, 20]); loc = np.array([0, 60, 90, 75.0])
    media = np.array([0, (60 * 50 + 90 * 30 + 75 * 20) / 100, 90, 75])
    assert np.allclose(vz.local(prox, mont, media)[1:], loc[1:])


def test_ate_a_cheia_comum_nao_alaga():
    t = _rede(); qc = np.full(6, 100.0)
    assert (p3.niveis(t, qc, qc, 2.0) == 0).all() and (p3.niveis(t, 0.5 * qc, qc, 2.0) == 0).all()
    a, b = p3.niveis(t, 1.5 * qc, qc, 2.0), p3.niveis(t, 3 * qc, qc, 2.0)
    assert (a[1:] > 0).all() and (b[1:] > a[1:]).all()


def test_chuva_so_na_nascente_enche_a_planicie_dias_depois():
    """O caso de uma cidade que alaga sem chover nela: a água cai na serra e chega depois na planície."""
    t = _rede(n=41); t["cota"] = np.where(np.arange(41) > 20, (np.arange(41) - 20) * 5 * 8.0, 0.0)  # 100 km planos e 100 km de serra
    c = np.zeros((30, 41), np.float32); c[:3, 31:] = 80; q, _ = vz.vazao(t, c, 3.0)
    serra, foz = q[:, 31], q[:, 1]
    assert foz.max() > 5 * vz.vazao(t, 0 * c, 3.0)[0][:, 1].max() and foz.argmax() >= serra.argmax() + 1
    h = p3.niveis(t, q.max(0), np.full(41, 0.2 * foz.max()), 1.0); assert h[1] > 0


def test_lago_responde_ao_dia_e_a_lagoa():
    t = _rede(queda=0.0, area=4000.0); t["lago_km2"] = np.array([0, 500.0, 0, 0, 0, 0]); c = _chuva(t, *[60] * 60)
    p = dict(encosta_exp=0.0, encosta_dias=1.0); q, est = vz.vazao(t, c, 0.0, p); rio = vz.vazao({**t, "lago_km2": np.zeros(6)}, c, 0.0, p)[0]
    assert np.array_equal(q[:, 2:], rio[:, 2:])  # só o lago muda de vazão para nível
    vaza = 60 * t["area_km2"][1] * 1e3 / 86400; assert q[-1, 1] == pytest.approx(vz.nivel_do_lago(vaza), rel=0.02)  # chuva que não para
    k = int(np.argmax(rio[:, 1] > 0.8 * vaza)); assert q[k, 1] < 0.85 * q[-1, 1]  # no começo a lagoa ainda não encheu
    seco = vz.vazao(t, _chuva(t, 0, dias=10), 0.0, p, est)[0][:, 1]; assert (np.diff(seco) < 0).all() and seco[4] > vz.LAGO_NIVEL[0]
    assert vz.tempo_no_trecho(t)[1] == pytest.approx(500e6 * vz.LAGO_NIVEL[1] * 1e-4 / 86400)


def test_lago_alaga_pelo_nivel_acima_do_comum():
    t = _rede(queda=0.0); t["lago_km2"] = np.array([0, 500.0, 0, 0, 0, 0]); qc = np.full(6, 100.0); qc[1] = 2.0
    h = lambda n: p3.niveis(t, np.where(np.arange(6) == 1, n, 100.0), qc, 1.0)
    assert (h(2.0) == 0).all() and h(5.33)[1] == pytest.approx(5.33) and 0 < h(2.5)[1] < 2.5
    assert np.allclose(h(5.33)[2:], 5.33)  # o lago cheio represa os rios que chegam nele


def test_grupo_e_o_primeiro_posto_rio_abaixo():
    prox = np.array([0, 0, 1, 2, 3, 2, 0])  # postos no 2 e no 4; o 5 entra no 2; o 6 é outro rio
    assert vz.grupos(prox, [2, 4]).tolist() == [2, 2, 0, 0, 1, 0, 2]


def test_sem_medida_a_regua_nao_muda_nada():
    t = _rede(); c = _chuva(t, 30, 90, 0, 50, dias=12); e = vz.evapo_climatica(np.arange(12))
    q, est, dv = vz.vazao_com_regua(t, c, e, [2], np.full((12, 1), np.nan)); livre, fim = vz.vazao(t, c, e)
    assert np.allclose(q, livre, rtol=1e-6) and np.allclose(est, fim) and dv == 0


def test_regua_corrige_a_chuva_errada_sem_olhar_o_futuro():
    """O rio de verdade recebeu o dobro da chuva que o modelo viu. A medida de ontem traz a conta para perto do rio."""
    t = _rede(12); c = _chuva(t, 40, 60, 50, 0, 30, 0, 0, 20, dias=20); real = vz.vazao(t, 2 * c, 3.0)[0]; m = real[:, [2]].astype(np.float64)
    livre = vz.vazao(t, c, 3.0)[0]; q, _, _ = vz.vazao_com_regua(t, c, 3.0, [2], m); erro = lambda x, k: np.abs(np.log(x[8:, k] / real[8:, k])).mean()
    assert q[0, 2] == pytest.approx(livre[0, 2]) and erro(q, 2) < 0.3 * erro(livre, 2) and erro(q, 1) < 0.5 * erro(livre, 1)
    m2 = m.copy(); m2[10:] = np.nan; assert np.allclose(vz.vazao_com_regua(t, c, 3.0, [2], m2)[0][:11], q[:11])  # o dia só usa medidas de antes


def test_medida_absurda_tem_limite():
    est = np.ones((5, 3)); vz.corrige(est, np.array([1, 0, 1]), np.array([1e6]), np.array([1.0]))
    assert np.allclose(est[1:4, 1], vz.REGUA_LIMITE ** vz.REGUA_GANHO) and (est[[0, 4]] == 1).all() and (est[:, [0, 2]] == 1).all()


def test_nivel_do_lago_volta_aos_poucos_para_o_calculado():
    t = _rede(queda=0.0); t["lago_km2"] = np.array([0, 500.0, 0, 0, 0, 0]); c = _chuva(t, 0, dias=40); n = np.full(40, np.nan); n[4] = 3.0
    livre = vz.vazao(t, c, 3.0)[0][:, 1]; q = vz.vazao_com_regua(t, c, 3.0, [], np.zeros((40, 0)), 1, n)[0][:, 1]; d = q - livre
    assert np.allclose(d[:5], 0) and d[5] == pytest.approx((3.0 - livre[4]) * np.exp(-1 / vz.REGUA_LAGO_DIAS), rel=1e-4)
    assert (np.diff(d[5:]) < 0).all() and d[-1] < 0.35 * d[5]
