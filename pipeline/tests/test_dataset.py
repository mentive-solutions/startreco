import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import dataset as ds


def test_tile_origins_cover_edges():
    o = ds.tile_origins(300, 260, 128, 96)
    assert (0, 0) in o and max(r for r, _ in o) == 300 - 128 and max(c for _, c in o) == 260 - 128


def test_build_splits_and_holdout():
    rng = np.random.default_rng(1)
    h, w, C = 400, 400, len(ds.CHANNELS)
    x = rng.normal(size=(C, h, w)).astype(np.float16)
    y = np.zeros((h, w), np.float32); y[50:120, 50:120] = 0.6; y[250:330, 250:330] = 0.4
    mask = np.ones((h, w), bool)
    basin = ds.block_basins(h, w, res=1.0, deg=100)  # blocos de 100 px
    holdout = int(basin[300, 300])
    out, tiles = ds.build(x, y, mask, basin, holdout, max_tiles=100)
    assert set(out) == {"train", "val", "guaiba"}
    assert all(t["basin"] == holdout for t in tiles if t["split"] == "guaiba")
    assert all(t["basin"] != holdout for t in tiles if t["split"] != "guaiba")
    X, Y, M = out["train"]
    assert X.shape[1:] == (C, 128, 128) and Y.shape[1:] == (1, 128, 128) and M.dtype == np.uint8


def test_apply_norm_fills_nan():
    a = np.array([[1.0, np.nan], [3.0, 4.0]], np.float32)
    z = ds.apply_norm(a, dict(transform="log1p", mean=1.0, std=0.5))
    assert np.isfinite(z).all() and z[0, 1] == 0.0
