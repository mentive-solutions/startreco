"""O motor do site (web/src/motor/fisica.js) tem de dar o mesmo mapa que o Python, pixel a pixel."""
import gzip, json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

from startreco import areas30 as A
from startreco.grid import GRID_GUAIBA as G
from test_areas30 import cena, corta

NODE = shutil.which("node") or shutil.which("node", path=r"C:\Program Files\nodejs")
AQUI = os.path.dirname(os.path.abspath(__file__))
REGRAS = dict(limiar=60, lamina_cm=30, ilha_px=100, faixas=[[500, 500], [200, 150], [60, 0]])


def roda(pasta, lad, quadro, cm, regras):
    for (i, j), b in lad.items():
        (pasta / f"{i}_{j}.bin").write_bytes(b)
    (pasta / "niveis.bin").write_bytes(gzip.compress(cm.astype("<u2").tobytes()))
    (pasta / "caso.json").write_text(json.dumps(dict(quadro=quadro, regras=regras, grade=dict(norte=G.north, res=G.res), trechos=cm.shape[1], dias=len(cm), ladrilhos=[f"{i}_{j}" for i, j in lad])))
    r = subprocess.run([NODE, f"{AQUI}/motor_node.mjs", str(pasta)], capture_output=True, text=True, encoding="utf-8"); assert r.returncode == 0, r.stderr
    return np.fromfile(pasta / "classes.bin", np.uint8).reshape(len(cm), A.AREA, A.AREA), json.loads(r.stdout)


@pytest.mark.skipif(NODE is None and not os.environ.get("CI"), reason="sem Node nesta máquina")
@pytest.mark.parametrize("seed,quadro,faltam,corregos", [(0, [300, 411], (), False), (1, [-100, 0], ((0, 1),), False), (2, [700, 790], ((3, 3),), False), (0, [300, 411], (), True), (3, [-60, 640], ((1, 3),), True)])
def test_mesmo_mapa_que_o_python(tmp_path, seed, quadro, faltam, corregos):
    g = cena(seed=seed, corregos=corregos); lad = corta(g, faltam=faltam); n = max(g[k].max() for k in ("trecho", "corrego") if k in g) + 1; rng = np.random.default_rng(seed)
    cm = np.stack([np.zeros(n, int), rng.integers(0, 500, n), rng.integers(300, 1300, n), rng.integers(0, 60, n)]).astype(np.uint16)
    js, info = roda(tmp_path, lad, quadro, cm, REGRAS); passo = A.passo_m(G.res, G.north, quadro[0])
    q = A.monta({k: A.abre(lad[k]) for k in A.ladrilhos_do_quadro(*quadro) if k in lad}, *quadro); py = np.stack([A.preve(q, x, REGRAS["limiar"], passo) for x in cm])
    assert np.array_equal(js, py) and not py[0].any() and all((py == k).mean() > 0.01 for k in (1, 2, 3))
    assert info["passo"] == [round(p * 100) for p in passo] and info["km2"][2][3] == pytest.approx((py[2] == 3).sum() * passo[0] * passo[1] / 1e6, rel=1e-3)
