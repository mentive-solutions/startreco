import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import validate as va


def test_event_rain_max_window():
    r = {"points": [{"lat": -30, "lon": -51, "mm": [0, 10, 50, 50, 0, 0, 0, 0]}]}
    assert va.event_rain(r, acc_days=2)[0][2] == 100


def test_metrics_iou_inside_aoi():
    pred = np.array([[1, 1, 0, 1]], bool); obs = np.array([[1, 0, 0, 1]], bool)
    aoi = np.array([[1, 1, 1, 0]], bool); built = np.zeros((1, 4), bool); area = np.ones((1, 4))
    m = va.metrics(pred, obs, aoi, built, area)
    assert m["iou"] == 0.5 and m["obs_km2"] == 1.0 and m["pred_km2"] == 2.0


def test_summary_needs_complete_and_beats_hand():
    ev = dict(hand_5m=dict(obs_km2=47.3, iou=0.383), unet_fisica=dict(iou=0.371), beats_hand=False)
    sm = va.summarize([ev])
    assert not sm["complete"] and not sm["beats_hand"] and not sm["validated"] and len(sm["reasons"]) == 2
    ev2 = dict(hand_5m=dict(obs_km2=900.0, iou=0.40), unet_fisica=dict(iou=0.50), beats_hand=True)
    assert va.summarize([ev2])["validated"]
    assert not va.summarize([])["validated"]
