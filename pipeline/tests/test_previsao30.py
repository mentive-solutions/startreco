"""Previsão diária a 30 m com a internet de mentira: leitura da chuva e das réguas, falhas e arquivos para o navegador."""
import gzip, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

import previsao_30m as pv
from startreco import vazao30

HOJE = np.datetime64("2026-12-29")
UM = np.timedelta64(1, "D")
DIAS = np.arange(HOJE - pv.PASSADO * UM, HOJE + pv.DIAS * UM)
CODIGOS = np.array(["86510000", "87380000"])


class Resposta:
    def __init__(self, status=200, texto="", dado=None):
        self.status_code, self.text, self._d = status, texto, dado

    def json(self):
        return self._d


class Sessao:
    """Responde como o Open-Meteo e a ANA. fora: códigos de régua que não respondem."""
    def __init__(self, chuva=None, vazao=100.0, nivel=150.0, fora=(), leituras=24):
        self.chuva, self.vazao, self.nivel, self.fora, self.leituras, self.pedidos = chuva, vazao, nivel, fora, leituras, []

    def get(self, url, params=None, timeout=None):
        self.pedidos.append((url, params))
        if "open-meteo" in url:
            n = len(params["latitude"].split(",")); mm = np.full((len(DIAS), n), 2.0) if self.chuva is None else self.chuva
            return Resposta(dado=[dict(daily=dict(time=[str(d) for d in DIAS], precipitation_sum=[None if np.isnan(v) else float(v) for v in mm[:, j]])) for j in range(n)])
        if params["codEstacao"] in self.fora:
            return Resposta(429)
        a, b = (np.datetime64("-".join(reversed(params[k].split("/")))) for k in ("dataInicio", "dataFim"))
        return Resposta(texto="<x>" + "".join(f"<DadosHidrometereologicos diffgr:id='1'><CodEstacao>{params['codEstacao']}</CodEstacao><DataHora>{d} {h:02d}:00:00 </DataHora>"
                                              f"<Vazao>{self.vazao + (h % 2) * 10 - 5:.2f}</Vazao><Nivel>{self.nivel}</Nivel><Chuva /></DadosHidrometereologicos>"
                                              for d in np.arange(a, b + UM) for h in range(self.leituras)) + "</x>")


def motor(n=8):
    """Rio em linha: 1 é a foz e n - 1 a nascente; o 1 é um lago e os postos ficam no 5 e no 3."""
    prox = np.maximum(np.arange(n) - 1, 0); loc = np.full(n, 200.0); loc[0] = 0; mont = np.r_[0.0, np.cumsum(loc[:0:-1])[::-1]]; lago = np.zeros(n); lago[1] = 500
    return dict(prox=prox, km=np.r_[0.0, np.full(n - 1, 5.0)], local_km2=loc, area_km2=mont, cn=np.full(n, 80.0), cota=np.arange(n) * 5.0, lago_km2=lago,
                curva=np.arange(201)[None, :] * np.full((n, 1), 1e4), q_comum=np.r_[0, 2.0, np.full(n - 2, 60.0)], fator=1.0, versao="abc123",
                xy=np.array([[-51.5, -30.0], [-51.0, -30.0]]), peso=np.tile([0.5, 0.5], (n, 1)).astype(np.float32),
                postos=np.array([5, 3]), lago=1, escala=np.array([1.0, 0.5]), codigos=CODIGOS, maximos=np.array([1000.0, 1000.0]))


def test_chuva_vem_na_ordem_dos_dias_e_tolera_falha_solta():
    mm = np.random.default_rng(0).uniform(0, 30, (len(DIAS), 2)); mm[40, 1] = np.nan; s = Sessao(mm); d, r = pv.chuva(motor()["xy"], s)
    assert (d == DIAS).all() and d[-pv.DIAS] == HOJE and r[40, 1] == pytest.approx(mm[40, 0]) and np.allclose(r[~np.isnan(mm)], mm[~np.isnan(mm)])
    p = s.pedidos[0][1]; assert p["latitude"] == "-30,-30" and p["longitude"] == "-51.5,-51" and p["past_days"] == 92


def test_chuva_com_muita_falha_nao_vira_previsao():
    mm = np.full((len(DIAS), 2), 5.0); mm[-3] = np.nan
    with pytest.raises(RuntimeError, match="falhas demais"):
        pv.chuva(motor()["xy"], Sessao(mm))


def test_telemetria_faz_a_media_do_dia():
    d = DIAS[-15:-10]
    assert np.allclose(pv.telemetria("86510000", "Vazao", d, Sessao()), 100) and np.allclose(pv.telemetria("87450004", "Nivel", d, Sessao()), 150)
    assert np.isnan(pv.telemetria("86510000", "Vazao", d, Sessao(leituras=pv.LEITURAS_MIN - 1))).all()  # poucas leituras não representam o dia


def test_regua_fora_do_ar_ou_quebrada_fica_de_fora():
    d = DIAS[-15:-10]; k = dict(pausa=0, vezes=2, espera=0)
    q, h, usadas = pv.reguas(motor(), d, Sessao(fora=("86510000", "87450004")), **k)
    assert np.isnan(q[:, 0]).all() and np.allclose(q[:, 1], 200) and np.allclose(h, 1.5 + 0.40)  # o Gasômetro cobre o Cais
    assert [u["codigo"] for u in usadas] == ["87380000", "87450020"]
    q, h, usadas = pv.reguas(motor(), d, Sessao(vazao=1e5, nivel=9999), **k); assert np.isnan(q).all() and np.isnan(h).all() and usadas == []


def test_ana_fora_do_ar_nao_prende_a_previsao():
    m = dict(motor(), codigos=np.array(["1", "2", "3", "4", "5"]), maximos=np.full(5, 1000.0), escala=np.ones(5)); s = Sessao(fora=("1", "2", "3", "4", "5", *pv.REGUAS_LAGO))
    q, h, usadas = pv.reguas(m, DIAS[-15:-10], s, pausa=0, vezes=2, espera=0)
    assert np.isnan(q).all() and np.isnan(h).all() and usadas == [] and len(s.pedidos) == 2 * pv.DESISTE
    s = Sessao(fora=("1", "2", "4", "5")); q, h, _ = pv.reguas(m, DIAS[-15:-10], s, pausa=0, vezes=2, espera=0)  # uma que responde zera a conta
    assert np.isfinite(q[:, 2]).all() and np.isfinite(h).all()


def test_previsao_usa_a_chuva_que_vem_e_a_regua():
    m = motor(); seco = np.full((len(DIAS), 2), 2.0); cheia = seco.copy(); cheia[-9:-7] = 120; sem = (np.full((20, 2), np.nan), np.full(20, np.nan))
    a, b = pv.preve(m, DIAS, seco, *sem), pv.preve(m, DIAS, cheia, *sem)
    assert a[0].shape == (10, 8) and np.array_equal(a[0][0], b[0][0]) and b[0][1:, 3].max() > 5 * a[0][:, 3].max()
    assert (a[1] == 0).all() and b[1][:, 3].max() > 0
    alta = np.tile(a[0][0][m["postos"]] * 3, (20, 1)); c = pv.preve(m, DIAS, seco, alta, np.full(20, 3.0))[0]  # os rios medidos estão mais cheios que a conta
    assert c[0, 5] > 1.8 * a[0][0, 5] and c[0, 1] == pytest.approx(3.0, abs=0.25) and c[0, 1] > a[0][0, 1] + 1


def test_arquivos_para_o_navegador(tmp_path):
    m = motor(); mm = np.full((len(DIAS), 2), 2.0); mm[-9:-7] = 120
    q, h = pv.preve(m, DIAS, mm, np.full((20, 2), np.nan), np.full(20, np.nan)); pv.grava(str(tmp_path), m, DIAS, mm, q, h, [])
    r = json.loads((tmp_path / "niveis30.json").read_text(encoding="utf-8")); v = np.frombuffer(gzip.decompress((tmp_path / r["arquivo"]).read_bytes()), "<u2").reshape(len(r["dias"]), r["trechos"])
    assert r["dias"][0] == str(HOJE) and len(r["dias"]) == 10 and r["versao"] == "abc123" and r["provisorio"] is True and np.abs(v / 100 - h).max() <= 0.0051
    assert r["chuva"]["media_da_bacia_mm"][1] == 120 and r["nivel_do_guaiba_m"][0] >= vazao30.LAGO_NIVEL[0] and max(r["trechos_acima_da_cheia_comum"]) > 0


def test_regiao_sem_lago_com_ajuste_e_nomes_proprios(tmp_path):
    m = dict(motor(), lago=0, lago_km2=np.zeros(8), codigos=np.array(["65950200", "65960001"]), nomes=np.array(["Marrecas em Francisco Beltrão", "Chopim em Águas do Verê"]), param=json.dumps(dict(solo=0.5, encosta_dias=0.3)))
    s = Sessao(); q, h, usadas = pv.reguas(m, DIAS[-15:-10], s, pausa=0); assert [u["nome"] for u in usadas] == ["Marrecas em Francisco Beltrão", "Chopim em Águas do Verê"] and len(s.pedidos) == 2 and np.isnan(h).all()
    mm = np.full((len(DIAS), 2), 2.0); mm[-9:-7] = 120; nada = (np.full((20, 2), np.nan), np.full(20, np.nan)); a = pv.preve(m, DIAS, mm, *nada); b = pv.preve({k: v for k, v in m.items() if k != "param"}, DIAS, mm, *nada)
    assert a[0][:, 1].max() > 100 and a[0][:, 5].max() > 1.2 * b[0][:, 5].max()  # no 1 há vazão, e não nível; o solo mais raso da região dá mais cheia
    r = pv.grava(str(tmp_path), m, DIAS, mm, *a, usadas); assert "nivel_do_guaiba_m" not in r and len(r["reguas"]) == 2


def test_corregos_ficam_fora_das_medias_dos_rios(tmp_path):
    m = motor(); m["q_comum"][6:] = 5; m.update(rios=6, incl=np.full(8, 1e-3), pico=np.where(np.arange(8) < 6, 1.0, 3.0), prox=np.array([0, 0, 1, 2, 3, 4, 0, 0]), peso=np.where(np.arange(8)[:, None] < 6, [1.0, 0.0], [0.0, 1.0]).astype(np.float32))
    mm = np.full((len(DIAS), 2), 2.0); mm[-9:-7, 1] = 150; q, h = pv.preve(m, DIAS, mm, np.full((20, 2), np.nan), np.full(20, np.nan)); r = pv.grava(str(tmp_path), m, DIAS, mm, q, h, [])
    assert set(r["chuva"]["media_da_bacia_mm"]) == {2.0} and set(r["trechos_acima_da_cheia_comum"]) == {0} and max(r["corregos_acima_da_cheia_comum"]) == 2 and r["trechos"] == 8
