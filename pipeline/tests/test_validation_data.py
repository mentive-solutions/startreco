import io, json, os, sys, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import validation_data as vd
from startreco.grid import Grid


def _zip_with_shapefile():
    import shapefile
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON)
    w.field("id", "N"); w.poly([[[-51.30, -30.10], [-51.30, -30.00], [-51.20, -30.00], [-51.20, -30.10], [-51.30, -30.10]]]); w.record(1)
    w.close()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("EMSR720_AOI01_DEL_PRODUCT_observedEventA_v1.shp", shp.getvalue())
        z.writestr("EMSR720_AOI01_DEL_PRODUCT_observedEventA_v1.shx", shx.getvalue())
        z.writestr("EMSR720_AOI01_DEL_PRODUCT_observedEventA_v1.dbf", dbf.getvalue())
        z.writestr("EMSR720_AOI01_DEL_PRODUCT_areaOfInterestA_v1.json", json.dumps(
            {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {"type": "Polygon",
             "coordinates": [[[-51.4, -30.2], [-51.4, -29.9], [-51.1, -29.9], [-51.1, -30.2], [-51.4, -30.2]]]}}]}))
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("EMSR720_AOI01.zip", inner.getvalue())
    return outer.getvalue()


def test_iter_vectors_and_classify():
    found = {vd.classify(n): gs for n, gs in vd.iter_vectors(_zip_with_shapefile())}
    assert len(found["obs"]) == 1 and len(found["aoi"]) == 1


def test_frac_raster_area():
    g = Grid(west=-51.4, north=-29.9, width=36, height=36)
    geoms = [{"type": "Polygon", "coordinates": [[[-51.30, -30.10], [-51.30, -30.00], [-51.20, -30.00], [-51.20, -30.10], [-51.30, -30.10]]]}]
    f = vd.frac_raster(geoms, g)
    assert abs(f.sum() - 144) < 3  # 0,1° × 0,1° = 12 × 12 pixels de 30"


def test_pick_second_skips_rs(monkeypatch):
    acts = [dict(code="EMSR720", countries=["Brazil"], category="Flood"),
            dict(code="EMSR900", countries=["Brazil"], category="Flood", eventTime="2025-06-20"),
            dict(code="EMSR901", countries=["Brazil"], category="Flood", eventTime="2024-01-10"),
            dict(code="EMSR902", countries=["Chile"], category="Flood")]
    dets = {"EMSR900": dict(code="EMSR900", aois=[dict(extent=[-51.5, -30.2, -51.0, -29.8])]),
            "EMSR901": dict(code="EMSR901", aois=[dict(extent="POLYGON((-43.5 -21.8, -43.2 -21.8, -43.2 -21.6, -43.5 -21.6, -43.5 -21.8))")])}
    monkeypatch.setattr(vd, "activation", lambda c: dets[c])
    assert vd.pick_second(acts)["code"] == "EMSR901"


def test_classify_aoi_only_area_of_interest():
    import validation_data as vd
    assert vd.classify("EMSR720_AOI03_DEL_PRODUCT_observedEventA_v1.shp") == "obs"
    assert vd.classify("EMSR720_AOI03_DEL_PRODUCT_areaOfInterestA_v1.shp") == "aoi"
    assert vd.classify("EMSR720_AOI03_DEL_PRODUCT_builtUpA_v1.shp") is None
