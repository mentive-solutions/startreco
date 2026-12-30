"""Resumo da previsão por município: a conta é a do navegador, só com o que é da cidade."""
import gzip, json, os, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

import cidades_30m as C
from startreco import areas30 as A

FIX = os.path.join(os.path.dirname(__file__), "..", "..", "web", "e2e", "fixtures", "motor")
CAMPO_BOM = "4303905"


@pytest.fixture(scope="module")
def cena():
    """Campo Bom na cheia de maio/2024, com o mapa que o navegador também tem de fazer (esperado.bin)."""
    ar = C.io_json(f"{FIX}/areas30/areas.json"); _, niv = C.niveis(f"{FIX}/previsao30"); r0, c0 = ar["municipios"][CAMPO_BOM]["quadros"][0]
    with open(f"{FIX}/esperado.bin", "rb") as f:
        mapa = np.frombuffer(gzip.decompress(f.read()), np.uint8).reshape(len(niv), A.AREA, A.AREA)
    passo = A.passo_m(ar["grade"]["res"], ar["grade"]["norte"], r0); return dict(ar=ar, niv=niv, r0=r0, c0=c0, mapa=mapa, px=passo[0] * passo[1] / 1e6, abre=C.leitor(f"{FIX}/areas30", ar))


def ret(s, linhas, colunas):
    """Geometria que cobre um pedaço do quadro, em pixels."""
    g = s["ar"]["grade"]; x = lambda c: g["oeste"] + (s["c0"] + c) * g["res"]; y = lambda r: g["norte"] - (s["r0"] + r) * g["res"]; (a, b), (e, d) = linhas, colunas
    return dict(type="Polygon", coordinates=[[[x(e), y(b)], [x(d), y(b)], [x(d), y(a)], [x(e), y(a)], [x(e), y(b)]]])


def test_pior_dia_segue_a_regra_do_site():
    t = lambda *v: np.array(v, float)
    assert C.pior_dia(t([9, 0, 0, 0], [5, 3, 0, 1], [5, 0, 3, 1], [9, 0, 0, 0])) == 2 and C.pior_dia(t([9, 0, 0, 0])) == -1  # os casos do prever.spec.js
    assert C.pior_dia(t([9, 0, 0, 2], [9, 0, 0, 2])) == 0 and C.pior_dia(t([9, 0, 0, 0], [9, 1, 0, 0])) == 1


def test_quadros_cobrem_a_cidade_inteira(cena):
    s = cena; g = s["ar"]["grade"]; r, c = s["r0"], s["c0"]; q = lambda linhas, colunas: C.quadros_da_cidade(g, (r, c), ret(s, linhas, colunas))
    assert q((5, 500), (5, 500)) == [(r, c)] and q((-5, 500), (5, 520)) == [(r - 512, c), (r - 512, c + 512), (r, c), (r, c + 512)]  # a sobra que não está na lista do areas.json também conta
    a, b = ret(s, (5, 500), (5, 500)), ret(s, (5, 500), (1100, 1200)); assert C.quadros_da_cidade(g, (r, c), dict(type="MultiPolygon", coordinates=[a["coordinates"], b["coordinates"]])) == [(r, c), (r, c + 512), (r, c + 1024)]


def test_soma_so_o_que_e_do_municipio(cena):
    s = cena; conta = lambda m: np.array([np.bincount(x.ravel(), minlength=4) for x in m]) * s["px"]
    t, fora = C.quadro(s["ar"], s["abre"], s["r0"], s["c0"], s["niv"], ret(s, (0, 512), (0, 512))); assert np.allclose(t[:, 1:], conta(s["mapa"])[:, 1:]) and t[:, 3].max() > 20 and not fora
    t, _ = C.quadro(s["ar"], s["abre"], s["r0"], s["c0"], s["niv"], ret(s, (100, 400), (50, 300))); assert np.allclose(t[:, 1:], conta(s["mapa"][:, 100:400, 50:300])[:, 1:])


def test_fora_da_bacia_nao_conta(cena):
    s = cena

    def abre(i, j):
        t = s["abre"](i, j); return t and dict(t, susc=np.where(np.arange(A.LADO) + j * A.LADO < s["c0"] + 200, A.FORA, t["susc"]).astype(np.uint8))
    tudo = ret(s, (0, 512), (0, 512)); t, fora = C.quadro(s["ar"], abre, s["r0"], s["c0"], s["niv"], tudo); assert fora and t[:, 3].max() > 1 and t.sum(1).max() <= 512 * 312 * s["px"] + 1e-6


def test_dia_sem_agua_nao_e_calculado(cena, monkeypatch):
    s = cena; niv = s["niv"].copy(); niv[3:] = C.ALTO_CM - 1; vezes = []; original = A.preve
    monkeypatch.setattr(C.A, "preve", lambda *a: vezes.append(1) or original(*a))
    t, _ = C.quadro(s["ar"], s["abre"], s["r0"], s["c0"], niv, ret(s, (0, 512), (0, 512))); assert len(vezes) == 3 and (t[3:] == 0).all() and t[:3, 3].min() > 0
    assert (s["mapa"][0] == 3).sum() * s["px"] == pytest.approx(t[0, 3])


def previsao(tmp_path, s):
    """Pasta com a mesma previsão e quatro cidades: Campo Bom, uma que começa no quadro ao lado e duas no alto do morro, sem água; a última tem um pedaço fora da bacia."""
    ar = json.loads(json.dumps(s["ar"])); r0, c0 = s["r0"], s["c0"]; ar["municipios"].update({"1": dict(nome="Grande", quadros=[[r0, c0 - 512]]), "2": dict(nome="Seca", quadros=[[r0, c0]]), "3": dict(nome="Seca na divisa", quadros=[[r0, c0]])})
    p = tmp_path / "areas30"; shutil.copytree(f"{FIX}/areas30/l", p / "l"); (p / "areas.json").write_text(json.dumps(ar), encoding="utf-8"); shutil.copytree(f"{FIX}/previsao30", tmp_path / "previsao30")
    y, x = np.unravel_index(np.lib.stride_tricks.sliding_window_view(s["mapa"].max(0)[:, :], (40, 40))[::20, ::20].max((2, 3)).argmin(), (24, 24))
    seco = ret(s, (y * 20, y * 20 + 40), (x * 20, x * 20 + 40)); divisa = dict(type="MultiPolygon", coordinates=[seco["coordinates"], ret(s, (0, 20), (-300, -280))["coordinates"]])
    return str(p), str(tmp_path / "previsao30"), {CAMPO_BOM: ret(s, (0, 512), (0, 512)), "1": ret(s, (0, 512), (-300, 512)), "2": seco, "3": divisa}


def test_resumo_das_cidades(tmp_path, cena):
    a = previsao(tmp_path, cena); r = C.resume(*a); m = C.io_json(f"{a[1]}/niveis30.json")
    assert r["calculados"] == 4 and set(r["cidades"]) == {CAMPO_BOM, "1"} and r["limpas"] == ["2"] and r["dias"] == m["dias"] and r["gerado_em"] == m["gerado_em"] and r["versao"] == m["versao"]
    v = (cena["mapa"] == 3).sum((1, 2)) * cena["px"]; cb = r["cidades"][CAMPO_BOM]
    assert cb["dia"] == int(v.argmax()) and cb["km2"][0] == pytest.approx(v.max(), abs=1e-3) and all(x > 0 for x in cb["km2"])
    assert r["cidades"]["1"]["dia"] == cb["dia"] and r["cidades"]["1"]["km2"][0] >= cb["km2"][0]  # os pedaços somam
    assert C.resume(*a, processos=2) == r  # como roda no GitHub


def test_versoes_diferentes_nao_viram_resumo(tmp_path, cena):
    a = previsao(tmp_path, cena); m = C.io_json(f"{a[1]}/niveis30.json")
    with open(f"{a[1]}/niveis30.json", "w", encoding="utf-8") as f:
        json.dump(dict(m, versao="outra"), f)
    with pytest.raises(AssertionError, match="versões diferentes"):
        C.resume(*a)


def test_malha_guardada_nao_baixa_de_novo(tmp_path, monkeypatch):
    import previsao_30m
    f = lambda n: dict(type="FeatureCollection", features=[dict(properties=dict(codarea=str(k)), geometry=dict(type="Polygon", coordinates=[])) for k in range(n)]); pedidos = []

    def responde(url, params, n=497):
        pedidos.append(url); return type("R", (), dict(json=lambda self: f(n)))()
    monkeypatch.setattr(previsao_30m, "busca", responde); arq = str(tmp_path / "m" / "rs.json")
    assert len(C.malha(arq)) == 497 and len(C.malha(arq)) == 497 and len(pedidos) == 1 and "estados/43" in pedidos[0]
    assert len(C.malha(str(tmp_path / "m" / "41_42.json"), ["41", "42"])) == 497 and [p.split("estados/")[1][:2] for p in pedidos[1:]] == ["41", "42"]  # bacia em dois estados
    monkeypatch.setattr(previsao_30m, "busca", lambda *a: responde(*a, n=3))
    with pytest.raises(AssertionError, match="incompleta"):
        C.malha(str(tmp_path / "outra.json"))
    assert not (tmp_path / "outra.json").exists()


def test_cidade_so_com_corrego_cheio():
    from test_areas30 import cena, corta
    g = cena(corregos=True); lad = corta(g); ar = dict(grade=dict(oeste=-53.5, norte=-25.3, res=1 / 3600), regras=dict(limiar=60)); niv = np.zeros((2, g["corrego"].max() + 1), np.uint16); niv[1, 2000:] = 600
    abre = lambda i, j: A.abre(lad[i, j]) if (i, j) in lad else None; w, n, e, s = -53.5 + 411 / 3600, -25.3 - 300 / 3600, -53.5 + 923 / 3600, -25.3 - 812 / 3600
    t, _ = C.quadro(ar, abre, 300, 411, niv, dict(type="Polygon", coordinates=[[[w, n], [e, n], [e, s], [w, s], [w, n]]]))
    assert not t[0].any() and t[1, 3] == 0 and t[1, 2] > 1 and t[1, 1] > 1  # laranja e amarelo, sem vermelho
