import json, os
import numpy as np
import rasterio
from .grid import GRID


def save(path, arr, nodata=None, grid=GRID):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    arr = np.asarray(arr)
    dtype = "float32" if arr.dtype.kind == "f" else str(arr.dtype)
    with rasterio.open(path, "w", **grid.profile(dtype=dtype, nodata=nodata)) as dst:
        dst.write(arr.astype(dtype), 1)


def load(path):
    with rasterio.open(path) as src:
        return src.read(1)


def write_meta(path, meta):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
