"""Dataset, treino e validação a 30 m com dados sintéticos: sem rede e sem as camadas de verdade."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

import dataset
import dataset_30m as d3
from startreco import physics30


def test_alvo_so_sentinel2():
    s2 = np.array([[0, 1, 2, 255, 0, 0, 1]], np.uint8); div = np.array([[1, 1, 1, 1, 1, 3, 0]], np.uint8)
    planet = np.array([[1, 1, 1, 1, 0, 1, 1]], np.uint8)
    y = d3.alvo(s2, [planet], div)
    # seco que a Planet viu inundado sai da perda no treino, mas o teste fica como a Sentinel-2 viu
    assert list(y[0]) == [255, 1, 255, 255, 0, 0, 255]


def test_alvo_todas_so_no_treino():
    s2 = np.array([[0, 255, 2, 0, 0]], np.uint8); div = np.array([[1, 1, 1, 2, 3]], np.uint8); gfm = np.ones((1, 5), np.uint8)
    y = d3.alvo(s2, [], div, extras=[gfm])
    assert list(y[0]) == [1, 1, 255, 0, 0]  # água permanente continua fora; validação e teste não mudam


def test_normaliza_igual_ao_da_previsao():
    rng = np.random.default_rng(0); a = rng.gamma(2, 5, (1500, 40)).astype(np.float32); a[3, 3] = np.nan
    n = d3.normalizacao(dataset.transform(a, "log1p"), "hand", "log1p", np.isfinite(a))
    assert np.abs(d3.normaliza(a, n) - dataset.apply_norm(a, n)).max() < 5e-3  # float16
    assert d3.normaliza(a, n)[3, 3] == 0


def test_recortes_contam_so_a_parte():
    div = np.zeros((600, 900), np.uint8); div[:, :400] = 1; div[:, 500:] = 2
    y = np.zeros_like(div); y[300:, :] = 255
    t = d3.recortes(y, div, 1, 192, 256); v = d3.recortes(y, div, 2, 256, 256)
    conta = lambda r, c, k: ((div == k) & (y != 255))[r:r + 256, c:c + 256].mean()
    assert t and v and all(conta(r, c, 1) >= d3.MIN_VALIDO for r, c in t) and all(conta(r, c, 2) >= d3.MIN_VALIDO for r, c in v)
    todas = dataset.tile_origins(600, 900, 256, 192)
    assert len(t) == sum(conta(r, c, 1) >= d3.MIN_VALIDO for r, c in todas)


def _grade(d, H=160, W=256, C=4, s=32):
    rng = np.random.default_rng(0); x = rng.normal(size=(C, H, W)).astype(np.float16)
    y = (x[0] > 0.5).astype(np.uint8); y[:, 5] = 255
    div = np.ones((H, W), np.uint8); div[:, 160:] = 2
    np.save(d / "x.npy", x); np.save(d / "y_s2.npy", y); np.save(d / "y_todas.npy", y); np.save(d / "divisao.npy", div)
    json.dump(dict(size=s, treino=d3.recortes(y, div, 1, 24, s), validacao=d3.recortes(y, div, 2, s, s)), open(d / "tiles.json", "w"))
    ch = [dict(name=n, transform="none", mean=0.0, std=1.0) for n in ("dem", "hand", "lc_built", "slope")]
    json.dump(dict(channels=ch), open(d / "norm.json", "w"))
    return x, y, div


def test_recortes_sorteados_ficam_alinhados(tmp_path):
    torch = pytest.importorskip("torch")
    import train as tr
    _grade(tmp_path)
    X, Y, M = tr.load_grade(str(tmp_path), "treino", sorteio=9, seed=1)
    for _ in range(3):
        i = torch.randperm(len(X))[:4]; x, y, m = X[i], Y[i], M[i]
        assert x.shape == (4, 4, 32, 32) and torch.equal((x[:, :1] > 0.5)[m > 0], (y > 0)[m > 0])  # mesmo deslocamento
    Xv, Yv, Mv = tr.load_grade(str(tmp_path), "validacao")
    assert len(Xv) == 5 * 3 and Mv[0:len(Mv)].sum() == 160 * 96  # sem sobreposição nem pixel de fora


@pytest.mark.parametrize("device", ["cpu", "cuda"])
def test_treina_da_grade(tmp_path, device):
    torch = pytest.importorskip("torch"); pytest.importorskip("onnxruntime")
    if device == "cuda" and not torch.cuda.is_available():
        pytest.skip("sem GPU")
    import train as tr
    _grade(tmp_path)
    m = tr.train(str(tmp_path), str(tmp_path / "m"), epochs=2, hours=0.05, bs=4, base=4, levels=2, threads=1, binary=True,
                 pos_weight=3.0, select="iou", device=device, amp=device == "cuda")
    assert m["onnx_max_abs_err"] < 1e-3 and np.isfinite(m["val"]["loss"]) and m["alvo"] == "s2" and m["val"]["n"] == 15


def test_iou_por_limiar_e_igual_ao_direto():
    pytest.importorskip("rasterio")
    import validate_30m as v
    rng = np.random.default_rng(0); n = 5000
    p = rng.integers(0, 251, n).astype(np.uint8); y = rng.random(n) < p / 300; molha = rng.random(n) < 0.6; km2 = rng.uniform(0.5, 1, n)
    todos = v.iou_por_limiar(p, molha, y, km2)
    for k in (0, 10, len(v.LIMIARES) - 1):
        m = v.medidas((p >= v.LIMIARES[k]) & molha, y, km2, y)
        assert todos[k] == pytest.approx(m["iou"], abs=6e-4)


def test_chuva_da_bacia_local_e_vazao_a_montante():
    """A chuva da grade vai para a bacia de cada trecho, e o trecho de baixo recebe a de todos os de cima."""
    pytest.importorskip("rasterio")
    import vazao_30m as v
    from startreco import vazao30
    xy = np.array([(lo, la) for la in (-30.0, -29.0) for lo in (-52.0, -51.0)]); mm = np.array([[10.0 * (x > -51.5), 5.0] for x, _ in xy], np.float32)
    t = dict(prox=np.array([0, 0, 1, 1]), lon=np.array([0, -52.0, -51.5, -51.0]), lat=np.array([0, -29.5, -29.5, -29.5]),
             local_km2=np.array([0, 10, 10, 20.0]), area_km2=np.array([0, 40, 10, 20.0]))
    c = (v.pesos(xy, t) @ mm).T
    assert c.shape == (2, 4) and np.allclose(c[0, 1:], [0, 5, 10]) and np.allclose(c[1, 1:], 5)
    t.update(km=np.array([0, 5.0, 5, 5]), cota=np.array([0, 0, 10.0, 10]), cn=np.full(4, 100.0))
    seco = np.zeros((5, 4)); p = dict(encosta_dias=0.02, encosta_exp=0.0, lencol=0.0, perda=0.0)
    q, _ = vazao30.vazao(t, np.r_[c * 20, np.zeros((40, 4), np.float32)], 0.0, p, seco)
    passou = q.sum(0) * 86400 / 1e3  # mm x km²
    assert passou[1] == pytest.approx(passou[2] + passou[3] + 10 * (c[:, 1].sum() * 20 - 1), rel=0.02)  # 1 mm fica no solo mínimo


def test_intervalo_por_blocos():
    pytest.importorskip("rasterio")
    import validate_30m as v
    rng = np.random.default_rng(0); n = 20000; y = rng.random(n) < 0.3; km2 = np.ones(n); bloco = np.arange(n) // 500
    bom, ruim = y ^ (rng.random(n) < 0.05), y ^ (rng.random(n) < 0.3)
    r = v.intervalo(bom, ruim, y, km2, bloco, n=300)
    assert r["ic95"][0] < r["diferenca"] < r["ic95"][1] and r["ic95"][0] > 0 and r["blocos"] == 40


def test_teste_recusa_calibracao_de_outro_modelo(tmp_path):
    pytest.importorskip("rasterio")
    import types
    import validate_30m as v
    json.dump(dict(parte="validacao", modelo="a"), open(tmp_path / "calibracao.json", "w"))
    json.dump(dict(modelo="b"), open(tmp_path / "meta.json", "w"))
    with pytest.raises(AssertionError, match="outro modelo"):
        v.testar(types.SimpleNamespace(out=str(tmp_path), susc=str(tmp_path)))


def test_profundidade_igual_nos_vetores_e_na_grade():
    pytest.importorskip("rasterio")
    import validate_30m as v
    rng = np.random.default_rng(0); R = rng.integers(0, 4, (30, 40)).astype(np.int32); B = rng.integers(0, 900, R.shape).astype(np.uint16)
    B[R == 0] = physics30.SEM_B; nivel = np.array([0, 1.0, 4.0, 7.5], np.float32)
    s = v.Amostra.__new__(v.Amostra); s.trecho, s.barreira = R.ravel(), B.ravel()
    d = physics30.profundidade(B, R, nivel).ravel()
    assert np.allclose(np.maximum(s.profundidade(nivel), 0), d) and (d[R.ravel() == 0] == 0).all()
