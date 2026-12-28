import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import forecast as fc


def test_scs_runoff_monotonic_and_zero_below_ia():
    cn = np.full(5, 80.0)
    q = fc.scs_runoff(np.array([0, 5, 20, 60, 150.0]), cn)
    assert q[0] == 0 and q[1] == 0 and np.all(np.diff(q[1:]) > 0) and q[-1] < 150


def test_curve_number_weights():
    hsg = np.array([[1.0, 4.0]])
    cn = fc.curve_number({"tree": np.array([[1.0, 0.0]]), "built": np.array([[0.0, 1.0]])}, hsg)
    assert cn[0, 0] == 30 and cn[0, 1] == 92


def test_to_fine_shape_and_fill():
    pts = [(0, 0, 0, 0, ), (1, 1, 0, 0)]
    out = fc.to_fine([10.0, 20.0], pts, 2, 2, (120, 120), step=0.5, grid=fc.GRID)
    assert out.shape == (120, 120) and np.isfinite(out).all() and 10 <= out.min() and out.max() <= 20


def test_run_days_floods_more_with_more_rain():
    h = w = 60
    hand = np.tile(np.abs(np.arange(w) - 30).astype(np.float32) * 0.2, (h, 1))
    log_acc = np.full((h, w), -1.0, np.float32); log_acc[:, 30] = 4.0
    from startreco import physics
    src = physics.river_sources(log_acc)
    B, R = physics.barrier_height(hand, src)
    ph = dict(B=B, R=R, src=src.astype(np.uint8), up_km2=np.power(10, log_acc).astype(np.float32))
    area = np.full((h, w), 0.8, np.float32)
    cn = np.full((h, w), 85.0, np.float32)
    prob = np.full((h, w), 0.9, np.float32)
    rains = [np.zeros((h, w), np.float32), np.full((h, w), 200.0, np.float32)]
    res = list(fc.run_days(["d0", "d1"], lambda d: rains[d], 2, prob, cn, ph, area))
    assert (res[0][1] > 0).sum() <= (res[1][1] > 0).sum() and (res[1][1] > 0).sum() > 0


def test_png_colors(tmp_path):
    from PIL import Image
    cls = np.array([[0, 1], [2, 3]], np.uint8)
    p = tmp_path / "x.png"; fc.to_png(cls, p)
    im = np.array(Image.open(p))
    assert im[0, 0, 3] == 0 and tuple(im[1, 1, :3]) == (0xb9, 0x1c, 0x1c)


def test_png_parts_cover_grid(tmp_path):
    cls = np.zeros((10, 12), np.uint8)
    g = fc.GRID.__class__(west=-50.0, north=-20.0, width=12, height=10)
    parts = fc.to_png_parts(cls, str(tmp_path / "d"), grid=g)
    assert len(parts) == 4 and parts[0]["bounds"][0] == -50.0 and parts[0]["bounds"][3] == -20.0
    assert abs(parts[-1]["bounds"][2] - (-50.0 + 12 * g.res)) < 1e-9


def test_class_thresholds_from_model_threshold():
    lo, mid, hi = fc.class_thresholds(0.4)
    assert lo == 0.4 and lo < mid < hi < 1


def test_model_info_and_check_norm(tmp_path):
    import json
    d = tmp_path
    json.dump({"channels": [{"name": "dem"}, {"name": "hand"}]}, open(d / "norm.json", "w"))
    json.dump({"model_version": "unet-v2", "threshold": 0.35, "channels": ["dem", "hand"],
               "val": {"iou": 0.4}}, open(d / "metrics.json", "w"))
    (d / "release.txt").write_text("model-v2\n")
    assert fc.check_norm(str(d)) == ["dem", "hand"]
    info = fc.model_info(str(d))
    assert info["release"] == "model-v2" and info["threshold"] == 0.35 and info["version"] == "unet-v2"
    json.dump({"channels": ["hand", "dem"]}, open(d / "metrics.json", "w"))
    import pytest
    with pytest.raises(SystemExit):
        fc.check_norm(str(d))


def test_validation_status(tmp_path):
    import json
    assert fc.validation_status(str(tmp_path / "nao_existe.json"))[0] is False
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"summary": {"validated": False, "reasons": ["mancha observada pequena"]}}))
    ok, why = fc.validation_status(str(p))
    assert ok is False and "mancha" in why
    p.write_text(json.dumps({"summary": {"validated": True, "reasons": []}}))
    assert fc.validation_status(str(p)) == (True, None)
    p.write_text(json.dumps({"events": []}))
    assert fc.validation_status(str(p))[0] is False


def test_run_days_warmup_and_water():
    import numpy as np
    from startreco import physics
    H = W = 4
    B = np.zeros((H, W), np.float32); R = np.zeros((H, W), np.int32); src = np.zeros((H, W), bool); src[0, 0] = True
    ph = dict(B=B, R=R, src=src, up_km2=np.full((H, W), 100.0, np.float32))
    area = np.ones((H, W), np.float32); prob = np.ones((H, W), np.float32); cn = np.full((H, W), 90.0, np.float32)
    rains = [np.full((H, W), 200.0, np.float32)] * 3
    water = np.zeros((H, W), bool); water[1, 1] = True
    res = list(fc.run_days(["p0", "d0", "d1"], lambda d: rains[d], 3, prob, cn, ph, area, warmup=1, water=water))
    assert [r[0] for r in res] == ["d0", "d1"]
    assert all(r[1][1, 1] == 0 for r in res)
    assert fc.water_mask(np.array([np.nan, 0.2, 0.9])).tolist() == [False, False, True]


def test_fetch_rain_retries_and_past_days():
    class R:
        def __init__(self, code, js=None): self.status_code, self._js = code, js
        def raise_for_status(self): pass
        def json(self): return self._js
    calls = []
    class S:
        def get(self, url, params=None, timeout=None):
            calls.append(params)
            if len(calls) < 3:
                return R(429 if len(calls) == 1 else 503)
            return R(200, {"daily": {"time": ["a", "b", "c"], "precipitation_sum": [1.0, None, 3.0]}})
    dates, out = fc.fetch_rain([(0, 0, -30.0, -51.0)], days=2, session=S(), pause=0, past_days=1, wait=0)
    assert dates == ["a", "b", "c"] and out.tolist() == [[1.0, 0.0, 3.0]]
    assert calls[-1]["past_days"] == 1 and len(calls) == 3


def test_fetch_rain_gives_up_with_reason():
    import pytest
    class S:
        def get(self, url, params=None, timeout=None):
            class R: status_code = 429
            return R()
    with pytest.raises(RuntimeError, match="429"):
        fc.fetch_rain([(0, 0, -30.0, -51.0)], days=1, session=S(), pause=0, wait=0)


def test_summarize_omits_municipios_without_threat():
    import numpy as np
    cls = np.array([[1, 0], [0, 0]], np.uint8); area = np.ones((2, 2), np.float32)
    est = (np.array([[1, 1], [1, 1]], np.int32), {1: "43"})
    mun = (np.array([[1, 2], [2, 2]], np.int32), {1: "4314902", 2: "4300000"})
    s = fc.summarize(cls, area, {"estados": est, "municipios": mun})
    assert s["estados"]["RS"]["area_km2"] == 1.0
    assert list(s["municipios"]) == ["4314902"]


def test_get_json_429_waits_retry_after():
    waits = []
    class R:
        def __init__(self, code): self.status_code, self.headers = code, {"Retry-After": "7"}
        def raise_for_status(self): pass
        def json(self): return {"ok": 1}
    seq = iter([R(429), R(200)])
    class S:
        def get(self, url, params=None, timeout=None): return next(seq)
    orig = fc.time.sleep
    fc.time.sleep = waits.append
    try:
        assert fc._get_json(S(), {}, wait=0) == {"ok": 1}
    finally:
        fc.time.sleep = orig
    assert waits == [7.0]


def test_coarse_grid_fits_open_meteo_limits():
    # 0,75° deve ser múltiplo inteiro do passo da grade e o lote pequeno o bastante para 600 chamadas/min
    from startreco.grid import GRID
    k = fc.COARSE / GRID.res
    assert abs(k - round(k)) < 1e-6
    assert fc.BATCH * 1.5 * 60 / fc.PAUSE <= 600


def test_period_max_keeps_highest_class_of_first_days():
    import numpy as np
    pm = fc.PeriodMax(n=2)
    pm.add("d0", np.array([[1, 0]], np.uint8))
    pm.add("d1", np.array([[0, 3]], np.uint8))
    pm.add("d2", np.array([[3, 3]], np.uint8))  # fora do período
    assert pm.cls.tolist() == [[1, 3]] and pm.dates == ["d0", "d1"]


def test_summarize_keeps_regions_without_threat():
    import numpy as np
    cls = np.array([[1, 0], [0, 0]], np.uint8); area = np.ones((2, 2), np.float32)
    ras = np.array([[1, 1], [2, 2]], np.int32)
    out = fc.summarize(cls, area, {"regioes_intermediarias": (ras, {1: "4301", 2: "4302"}), "municipios": (ras, {1: "1", 2: "2"})})
    assert set(out["regioes_intermediarias"]) == {"4301", "4302"}
    assert set(out["municipios"]) == {"1"}
