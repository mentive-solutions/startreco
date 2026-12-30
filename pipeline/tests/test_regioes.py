"""O cadastro das regiões e o que muda no pipeline de uma para outra."""
import argparse, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

import export_areas, validate_30m, vazao_30m
from startreco import hydro30, io, regioes, sources30, vazao30
from startreco.grid import BLOCO, Grid

TODAS = pytest.mark.parametrize("r", regioes.REGIOES.values(), ids=list(regioes.REGIOES))


@TODAS
def test_cadastro_coerente(r):
    w, s, e, n = r.grid.bounds; dentro = lambda lon, lat: w < lon < e and s < lat < n
    assert r.grid.width % BLOCO == 0 and r.grid.height % BLOCO == 0 and r.grid.res == 1 / 3600
    assert abs(r.grid.west * 3600 - round(r.grid.west * 3600)) < 1e-6 and abs(r.grid.north * 3600 - round(r.grid.north * 3600)) < 1e-6
    assert dentro(*r.foz) and (r.limite or dentro(*r.otto[1:])) and all(dentro(lon, lat) for _, lat, lon, _ in [*r.postos.values(), *(r.ao_vivo or {}).values()])
    cw, cs, ce, cn = r.chuva; assert ce - cw >= 2 and cn - cs >= 2 and all(cw <= lon <= ce and cs <= lat <= cn for _, lat, lon, _ in r.postos.values())
    assert set(sum(r.pares, ())) | set(r.rio_acima) | set(r.pesos) <= set(r.postos) and r.evento in r.eventos and bool(r.lago) == bool(r.regua) == bool(r.rio_acima)
    assert set(r.param or {}) | set(r.faixas) <= set(vazao30.PARAM) and all(r.param[k] >= lo and r.param[k] <= hi for k, (lo, hi) in r.faixas.items())
    assert r.corregos is None or 0.1 <= r.corregos < hydro30.STREAM_KM2
    assert all(uf.isdigit() and len(uf) == 2 for uf in r.estados) and all(c[:2] in r.estados and len(c) == 7 for c in r.exemplos.values())


def test_pastas_da_regiao(monkeypatch):
    le = lambda *x: (monkeypatch.setattr(sys, "argv", ["x", *x]), regioes.argumentos(argparse.ArgumentParser(), static="static30", out="fisica30"))[1]
    a = le(); assert a.reg is regioes.GUAIBA and (a.static, a.out) == ("out/static30", "out/fisica30")
    a = le("--regiao", "chopim", "--out", "outra"); assert a.reg is regioes.CHOPIM and (a.static, a.out) == ("out/chopim/static30", "outra")


def _tabela():
    return dict(prox=np.array([0, 0, 1, 2]), area_km2=np.array([0, 300.0, 200.0, 100.0]), lon=np.array([0, -53.0, -53.1, -53.2]), lat=np.array([0, -26.0, -26.0, -26.0]),
                curva=np.zeros((4, 201)), calha=np.array([0.73, 0.39, 6.0]), rios=np.int64(4))


def test_sem_lago_so_ha_postos():
    reg = types.SimpleNamespace(postos={"1": ("A", -26.0, -53.1, 210), "2": ("B", -26.0, -53.0, 300)}, lago=None); t = _tabela()
    i, esc = vazao_30m._alvos(t, reg); assert i.tolist() == [2, 1] and np.allclose(esc, [210 / 200, 1])
    reg.lago = (-26.0, -53.0, 300); assert vazao_30m._alvos(t, reg)[0].tolist() == [2, 1, 1]
    r, novo = vazao_30m.recorta(t, np.array([2])); assert "calha" not in r and "curva" not in r and len(r["prox"]) == 3 and novo.tolist() == [1]


def test_calibracao_do_guaiba_vale_onde_nao_ha_outra(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path); os.makedirs("out/valid30"); io.write_meta("out/valid30/calibracao.json", dict(limiar=0.04, fator=1.0)); a = types.SimpleNamespace(valid="out/chopim/valid30")
    assert export_areas.limiar(a) == 10
    os.makedirs(a.valid); io.write_meta(f"{a.valid}/calibracao.json", dict(limiar=0.2, fator=2.0)); assert export_areas.limiar(a) == 50 and export_areas.calibracao(a)["fator"] == 2


def test_onde_a_unet_nao_vale_a_fisica_decide(tmp_path):
    g = Grid(west=-53.0, north=-26.0, res=1 / 3600, width=BLOCO, height=BLOCO); b = np.zeros((BLOCO, BLOCO), np.uint8); b[100:300, 50:400] = 1
    validate_30m.save(str(tmp_path), "bacia", b, g); a = types.SimpleNamespace(reg=types.SimpleNamespace(unet=False, grid=g), unet=False, static=str(tmp_path), susc=str(tmp_path / "s"))
    assert "física" in validate_30m.susc(a)["modelo"]; p = io.load(f"{a.susc}/susc.tif"); assert (p[b == 1] == validate_30m.ESCALA).all() and (p[b == 0] == 255).all()


class _Ana:
    """O serviço de rios da ANA: 7 trechos, um erro passageiro na primeira resposta e, se pedir, um trecho a menos."""
    def __init__(self, falta=0):
        self.pedidos, self.falta = [], falta

    def post(self, url, data, timeout):
        self.pedidos.append(data)
        if len(self.pedidos) == 1:
            return types.SimpleNamespace(json=lambda: dict(error=dict(code=500)))
        if "returnIdsOnly" in data:
            return types.SimpleNamespace(json=lambda: dict(objectIds=[3, 1, 2, 7, 6, 5, 4]))
        i = [int(x) for x in data["objectIds"].split(",")]; i = i[self.falta:] if 1 in i else i
        return types.SimpleNamespace(json=lambda: dict(features=[dict(attributes=dict(COTRECHO=k, NUAREAMONT=10.0 * k), geometry=dict(paths=[[[-53, -26], [-53.1, -26 - k / 100]]])) for k in i]))


def test_rios_da_ana_em_lotes(monkeypatch):
    import requests, time
    monkeypatch.setattr(time, "sleep", lambda s: None); ana = _Ana(); monkeypatch.setattr(requests, "post", ana.post)
    g = sources30.rios_ana((-54, -27, -52, -25), lote=3); assert sorted(g.cotrecho) == list(range(1, 8)) and set(g.nuareamont) == {10.0 * k for k in range(1, 8)} and len(ana.pedidos) == 5 and g.crs.to_epsg() == 4326
    monkeypatch.setattr(requests, "post", _Ana(falta=1).post)
    with pytest.raises(AssertionError, match="incompleta"):
        sources30.rios_ana((-54, -27, -52, -25), lote=3)
