"""Treino rápido com dados sintéticos (poucos segundos em CPU): confere perda, métricas e export ONNX."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("onnxruntime")


def _fake_dataset(d, n=8, c=4, s=32, seed=0):
    rng = np.random.default_rng(seed)
    for sp, k in (("train", n), ("val", 4), ("guaiba", 2)):
        x = rng.normal(size=(k, c, s, s)).astype(np.float16)
        y = (x[:, :1] > 0.5).astype(np.float16)  # alvo aprendível: canal 0 alto = água
        m = np.ones((k, 1, s, s), np.uint8)
        np.savez_compressed(os.path.join(d, f"{sp}.npz"), x=x, y=y, m=m)
    ch = [dict(name=nm, transform="none", mean=0.0, std=1.0) for nm in ["dem", "hand", "lc_built", "slope"][:c]]
    json.dump(dict(channels=ch, target="gsw_episodic"), open(os.path.join(d, "norm.json"), "w"))


def test_train_synthetic(tmp_path):
    import train as tr
    data, out = tmp_path / "data", tmp_path / "model"
    data.mkdir(); _fake_dataset(str(data))
    m = tr.train(str(data), str(out), epochs=2, hours=0.05, bs=4, base=4, levels=2, threads=1)
    for f in ("model.pt", "model.onnx", "metrics.json", "norm.json"):
        assert (out / f).exists()
    assert m["onnx_max_abs_err"] < 1e-3 and np.isfinite(m["val"]["loss"]) and "guaiba" in m
    assert m["device"] == "cpu"  # padrão: o workflow train do Actions não tem GPU


@pytest.mark.skipif(not torch.cuda.is_available(), reason="sem GPU")
def test_train_synthetic_cuda(tmp_path):
    """Mesmo treino na GPU, com alvo binário e peso nos positivos (o caminho do unet-v2)."""
    import train as tr
    data, out = tmp_path / "data", tmp_path / "model"
    data.mkdir(); _fake_dataset(str(data))
    m = tr.train(str(data), str(out), epochs=2, hours=0.05, bs=4, base=4, levels=2, threads=1, binary=True,
                 pos_weight=3.0, select="iou", device="cuda")
    assert m["device"] == "cuda" and m["onnx_max_abs_err"] < 1e-3 and np.isfinite(m["val"]["loss"])
    sd = torch.load(out / "model.pt", map_location="cpu")  # o modelo da GPU abre numa máquina sem GPU
    assert all(v.device.type == "cpu" for v in sd.values())


def test_auc_basic():
    import train as tr
    assert tr.auc([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1]) == 1.0


def test_loss_binary_and_pos_weight():
    import torch
    import train as tr
    lo = torch.zeros(1, 1, 4, 4); y = torch.full((1, 1, 4, 4), 0.1); m = torch.ones(1, 1, 4, 4)
    a = float(tr.loss_fn(lo, y, m)); b = float(tr.loss_fn(lo, y, m, binary=True, pos_weight=3.0))
    assert b > a
